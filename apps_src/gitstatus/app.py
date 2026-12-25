"""ROG AZOTH II Git Workspace.

The state of the local Git repositories you choose: the branch, how far it is ahead of and behind its upstream (drawn
as a small commit graph), and how many files are staged, edited, new or in conflict.
It only reads: it runs `git status` and `git rev-parse` without a window, with optional locks and the fsmonitor hook
switched off, and never fetches, pulls, commits or writes anything. "Behind" is therefore as of your last fetch.
Keys: hold INS (only INS chords are taken, normal typing is untouched; F12 is not taken):
  INS or INS+RIGHT next page   INS+LEFT previous page   INS+ENTER read again now   INS+ESC quit
  Ctrl+Alt+Q or the store's stop button quit too.
Nothing is sent anywhere. Needs Git, Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom
Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, shutil, struct, subprocess, sys, tempfile, threading, time, unicodedata, zlib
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
APP = "gitstatus"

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

# ---------------------------------------------------------------- the app
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}       # chord-only names: the keyboard has no F13-F15, no real key is taken
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15"}
DEFAULTS = {"repos": [], "every": 30}
MAX_REPOS = 8
ROWS = 4
TIMEOUT_S = 20

# ---------------------------------------------------------------- names (kit typeface for Latin, Windows GDI for the rest)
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
    """The length Windows counts: an emoji or a rare CJK letter is two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with the kit typeface (as in Now Playing)."""
    WB, HB = 256, 28
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")                         # our own instance: argtypes stay ours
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

def label(gdi, s, max_w, size, fallback):
    """A name ready to draw, at most max_w pixels wide: ["T", text, size] for the kit typeface, ["R", width, rows]
    for a GDI raster; `fallback` (Latin) where the name cannot be drawn at all."""
    if needs_font(s):
        if gdi:
            try:
                px, cut = size + 3, s
                while cut and gdi.width(cut, px) > max_w:
                    cut = cut[:-1]
                w, rows = gdi.raster(cut, px)
                return ["R", w, rows]
            except Exception:
                pass
        s = ""
    text = ascii_only(s) or fallback
    for z in (size, size - 1, size - 2):
        if z >= 7 and smooth_width(text, z, 0.17) <= max_w:
            return ["T", text, z]
    while text and smooth_width(text, 7, 0.17) > max_w:
        text = text[:-1]
    return ["T", text, 7]

def draw_label(cv, item, x, y, color, centre=False):
    """Draw a label() with its capitals' top near y; centre=True centres it on x."""
    y = int(round(y))
    if item[0] == "T":
        w = smooth_width(item[1], item[2], 0.17)
        draw_smooth(cv, item[1], x - w / 2.0 if centre else x, y, item[2], color, 0.17)
        return
    w, rows = item[1], item[2]
    left = int(x - w / 2.0) if centre else int(x)
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:max(0, X1 + 1 - left)]):
            if ch != "0":
                cv.blend(left + dx, y - 2 + dy, color, int(ch, 16) / 15.0)

# ---------------------------------------------------------------- reading git (never writing)
def parse_status(text):
    """`git status --porcelain=v2 --branch --show-stash` -> plain counts."""
    r = {"branch": "", "oid": "", "upstream": "", "ahead": 0, "behind": 0, "gone": False, "staged": 0, "edited": 0,
         "new": 0, "clash": 0, "stash": 0}
    has_ab = False
    for line in text.split("\n"):
        f = line.rstrip("\r").split(" ")
        if f[0] == "#" and len(f) >= 3:
            if f[1] == "branch.head":
                r["branch"] = " ".join(f[2:])
            elif f[1] == "branch.oid":
                r["oid"] = f[2]
            elif f[1] == "branch.upstream":
                r["upstream"] = " ".join(f[2:])
            elif f[1] == "branch.ab" and len(f) >= 4:
                try:
                    r["ahead"], r["behind"], has_ab = abs(int(f[2])), abs(int(f[3])), True
                except ValueError:
                    pass
            elif f[1] == "stash":
                r["stash"] = int(f[2]) if f[2].isdigit() else 0
        elif f[0] in ("1", "2") and len(f) > 1 and len(f[1]) == 2:
            r["staged"] += f[1][0] != "."
            r["edited"] += f[1][1] != "."
        elif f[0] == "u":
            r["clash"] += 1
        elif f[0] == "?":
            r["new"] += 1
    r["gone"] = bool(r["upstream"]) and not has_ab
    if r["branch"] == "(detached)":
        r["branch"] = "DETACHED " + r["oid"][:7]
    return r

def git_command(git, path, *args):
    """Read-only by construction: no optional locks (status then leaves the index file alone), no fsmonitor program."""
    return [git, "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", path] + list(args)

def git_env(base):
    env = {k: v for k, v in base.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", LC_ALL="C")
    return env

def run_git(cmd):
    """-> (exit code, stdout, stderr). No window, no input, never waits for ever."""
    p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT_S, env=git_env(os.environ),
                       creationflags=0x08000000 if os.name == "nt" else 0)          # CREATE_NO_WINDOW
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

def find_git():
    found = shutil.which("git")
    if found:
        return os.path.abspath(found)
    for root in (os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        for sub in (("Git", "cmd", "git.exe"), ("Programs", "Git", "cmd", "git.exe")):
            p = os.path.join(root or "", *sub)
            if root and os.path.isfile(p):
                return p
    return None

def fetch_age(git_dir, now):
    """Seconds since the last fetch (the age of FETCH_HEAD), or None if there never was one."""
    try:
        return max(0, int(now - os.path.getmtime(os.path.join(git_dir, "FETCH_HEAD"))))
    except OSError:
        return None

def read_repo(git, path, run, now):
    """One repository -> counts, or {"error": text}."""
    if not git:
        return {"error": "GIT NOT FOUND"}
    if not os.path.isdir(path):
        return {"error": "NO FOLDER"}
    try:
        code, out, err = run(git_command(git, path, "status", "--porcelain=v2", "--branch", "--show-stash",
                                         "--untracked-files=normal", "--ignore-submodules=dirty"))
        if code != 0:
            low = err.lower()
            return {"error": "NOT A REPO" if "not a git repository" in low else
                    "NOT TRUSTED BY GIT" if "safe.directory" in low or "dubious" in low else "GIT ERROR %d" % code}
        r = parse_status(out)
        code, out, _ = run(git_command(git, path, "rev-parse", "--git-dir"))
        r["fetched"] = fetch_age(os.path.join(path, out.strip()), now) if code == 0 and out.strip() else None
        return r
    except subprocess.TimeoutExpired:
        return {"error": "TOO SLOW"}
    except OSError:
        return {"error": "CANNOT RUN GIT"}

def repo_paths(value):
    out = []
    for s in value if isinstance(value, list) else []:
        s = str(s).strip().strip('"').strip()
        if s and s not in out:
            out.append(s)
    return out[:MAX_REPOS]

def folder_name(path):
    parts = [p for p in path.replace("\\", "/").split("/") if p and not p.endswith(":")]
    return parts[-1] if parts else path

def age_text(sec):
    if sec is None:
        return ""
    if sec >= 100 * 86400:
        return "99D+"
    for div, unit, top in ((60, "M", 3600), (3600, "H", 86400), (86400, "D", 10 ** 9)):
        if sec < top:
            return "%d%s" % (sec // div, unit)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, now=time.time, run=run_git, options=None, persist=True, git=None):
        self.now, self.run, self.persist, self.fixed, self.git = now, run, persist, options, git
        o = dict(DEFAULTS, **(options or {}))
        self.paths, self.every = repo_paths(o["repos"]), o["every"]
        self.found = {}                                # path -> read_repo result; replaced, never changed in place
        self.page, self.read_at, self.busy = 0, -1e9, False
        self.gdi, self.labels = None, {}
        self.wake, self.quit = threading.Event(), threading.Event()

    def start(self):
        self.gdi = windows_text()
        self.git = self.git or find_git()
        self.options()
        threading.Thread(target=self.watch, daemon=True).start()

    def stop(self):
        self.quit.set()
        self.wake.set()

    def watch(self):
        while not self.quit.is_set():
            self.wake.clear()
            self.scan()
            self.wake.wait(self.every)

    def scan(self):
        self.busy = True
        for path in list(self.paths):
            if self.quit.is_set():
                break
            found = read_repo(self.git, path, self.run, self.now())
            self.found = dict(self.found, **{path: found})
        self.busy = False

    def options(self):
        if self.persist and self.fixed is None:
            o = load_options(DEFAULTS)
            paths = repo_paths(o["repos"])
            every = o["every"] if o["every"] in (10, 30, 60, 300) else 30
            if paths != self.paths or every != self.every:
                self.paths, self.every, self.labels = paths, every, {}
                self.wake.set()

    def pages(self):
        """[("list", first row)] + [("repo", index)]; one repository needs no list."""
        n = len(self.paths)
        lists = [("list", i) for i in range(0, n, ROWS)] if n > 1 else []
        return lists + [("repo", i) for i in range(n)]

    def on_key(self, key):
        pages = self.pages()
        if key in ("F13", "F14") and pages:
            self.page = (self.page + (1 if key == "F13" else -1)) % len(pages)
        elif key == "F15":
            self.busy = True
            self.wake.set()

    def name(self, i, max_w, size):
        key = (self.paths[i], max_w, size)
        if key not in self.labels:
            self.labels[key] = label(self.gdi, folder_name(self.paths[i]), max_w, size, "REPO %d" % (i + 1))
        return self.labels[key]

    def branch(self, text, max_w):
        key = ("branch", text, max_w)
        if key not in self.labels:
            self.labels[key] = label(self.gdi, text, max_w, 8, "BRANCH")
        return self.labels[key]

    def snapshot(self):
        now = self.now()
        if not 0 <= now - self.read_at < 3:
            self.read_at = now
            self.options()
        pages = self.pages()
        if not pages:
            return {"kind": "empty", "t": int(now)}
        self.page %= len(pages)
        kind, i = pages[self.page]
        s = {"kind": kind, "page": self.page, "pages": len(pages), "busy": self.busy}
        if kind == "list":
            rows = []
            for k in range(i, min(i + ROWS, len(self.paths))):
                r = self.found.get(self.paths[k])
                rows.append({"name": self.name(k, 97 - badges_width(r), 9), "r": r})
            s.update(rows=rows, total=len(self.paths))
        else:
            r = self.found.get(self.paths[i])
            s.update(name=self.name(i, 84, 10), r=r, t=int(now), no=i + 1, total=len(self.paths))
            if r and "error" not in r:
                ago = age_text(r.get("fetched"))
                right = smooth_width(ago + " AGO", 7, 0.15) if ago and r["upstream"] else 10    # or the "..." while reading
                s["branch"] = self.branch(r["branch"], int(R - L - right - 5))
                s["r"] = dict(r, fetched=ago)
        return s

# ---------------------------------------------------------------- drawing
MINE, THEIRS, RAIL = (64, 222, 128), (80, 160, 255), (92, 100, 122)
EDIT, CLASH, FRESH, STASH = (255, 164, 40), (255, 72, 64), (170, 178, 196), (190, 130, 255)

def mood(r):
    """The colour of a repository's lamp."""
    if r is None:
        return GRAY3
    if "error" in r or r["clash"]:
        return CLASH
    if r["staged"] or r["edited"] or r["new"]:
        return EDIT
    return THEIRS if r["ahead"] or r["behind"] else MINE

def files_of(r):
    return r["staged"] + r["edited"] + r["new"] + r["clash"]

def node(cv, x, y, c, hollow=False):
    cv.dot(x, y, 4.3, c)
    cv.dot(x, y, 2.2, BLACK if hollow else (235, 245, 255))

def badges_width(r):
    """How much of a list row the figures on its right take."""
    if r is None:
        return 10
    if "error" in r:
        return smooth_width("ERROR", 7, 0.17)
    w = smooth_width(str(min(files_of(r), 99)), 8, 0.18) + 9 if files_of(r) else 0
    for count in (r["ahead"], r["behind"]):
        if count:
            w += smooth_width(str(min(count, 99)), 8, 0.18) + 10
    return w or 10

def arrow(cv, x, y, up, c):
    for k in range(4):
        cv.rect(x + 3 - k, y + (k if up else 6 - k), 1 + 2 * k, 1, c)
    cv.rect(x + 2, y + (4 if up else 0), 3, 3, c)

def render_list(cv, s):
    draw_smooth(cv, "GIT", L, 2, 9, (240, 100, 60), 0.19)
    rsmooth(cv, "READING" if s["busy"] else "%d REPOS" % s["total"], R, 3, 7, LABEL2, 0.16)
    for k, row in enumerate(s["rows"]):
        y, r = 14 + k * 18, row["r"]
        cv.rrect(X0 + 1, y, 117, 16, 5, GRAY6)
        cv.dot(28.5, y + 8, 3.8, mood(r))
        draw_label(cv, row["name"], 36, y + 4, LABEL)
        if r is None:
            rsmooth(cv, "...", 135, y + 5, 7, LABEL2)
        elif "error" in r:
            rsmooth(cv, "ERROR", 135, y + 5, 7, CLASH, 0.17)
        else:
            x = 135
            n = files_of(r)
            if n:
                text = str(min(n, 99))
                w = smooth_width(text, 8, 0.18) + 7
                cv.rrect(x - w, y + 2, w, 12, 4, CLASH if r["clash"] else EDIT)
                draw_smooth(cv, text, x - w + 4, y + 4, 8, (20, 10, 0), 0.19)
                x -= w + 2
            for count, up, c in ((r["behind"], False, THEIRS), (r["ahead"], True, MINE)):
                if count:
                    text = str(min(count, 99))
                    x -= smooth_width(text, 8, 0.18)
                    draw_smooth(cv, text, x, y + 4, 8, c, 0.18)
                    x -= 8
                    arrow(cv, x, y + 4, up, c)
                    x -= 2
            if not n and not r["ahead"] and not r["behind"]:
                cv.polyline([(126, y + 8), (129, y + 11), (134, y + 5)], 2.0, MINE)

def count_label(cv, text, n, x, y, c, right=False):
    s = "%s %d" % (text, min(n, 999))
    (rsmooth if right else draw_smooth)(cv, s, x, y, 7, c, 0.17)

def graph(cv, r, t):
    """Where the branch stands: the shared history on the left, your commits going up, the upstream's going on."""
    low, high, fork = 50, 33, 46
    pulse = 6.0 + (t % 2) * 1.8
    cv.polyline([(22, low), (fork, low)], 2.6, RAIL)
    node(cv, 28, low, RAIL, True)
    if not r["upstream"] or r["gone"]:
        cv.polyline([(fork, low), (112, low)], 2.6, MINE)
        node(cv, fork + 2, low, MINE)
        cv.dot(112, low, pulse, MINE, 0.3)
        node(cv, 112, low, MINE)
        csmooth(cv, "UPSTREAM GONE" if r["gone"] else "NO UPSTREAM", 29, 7, EDIT if r["gone"] else LABEL2, 0.17)
        return
    ahead, behind = r["ahead"], r["behind"]
    node(cv, fork, low, (200, 208, 228))
    if not ahead and not behind:
        cv.polyline([(fork, low), (100, low)], 2.6, MINE)
        cv.dot(100, low, pulse, MINE, 0.3)
        node(cv, 100, low, MINE)
        csmooth(cv, "IN SYNC", 30, 9, MINE, 0.19, 100)
        return
    if behind:
        k = min(behind, 4)
        cv.polyline([(fork, low), (fork + 14 * k, low)], 2.6, THEIRS)
        for i in range(k):
            node(cv, fork + 14 * (i + 1), low, THEIRS)
        count_label(cv, "BEHIND", behind, 137, 55, THEIRS, True)
    if ahead:
        k = min(ahead, 4)
        end = fork + 14 + 16 * (k - 1)
        cv.polyline([(fork, low), (fork + 6, low - 4), (fork + 9, high + 3), (fork + 14, high), (max(end, fork + 15), high)],
                    2.6, MINE)
        cv.dot(end, high, pulse, MINE, 0.3)
        for i in range(k):
            node(cv, fork + 14 + 16 * i, high, MINE)
        count_label(cv, "AHEAD", ahead, 137, 22, MINE, True)

def chips(cv, r):
    items = [("STAGED", r["staged"], MINE), ("EDITED", r["edited"], EDIT), ("NEW", r["new"], FRESH)]
    if r["clash"]:
        items = [("CLASH", r["clash"], CLASH)] + items[:2]
    if not files_of(r):
        cv.rrect(34, 66, 92, 17, 8, (16, 62, 36))
        cv.polyline([(43, 74), (47, 78), (55, 70)], 2.2, MINE)
        draw_smooth(cv, "CLEAN TREE", 61, 71, 8, MINE, 0.18)
        return
    for k, (name, n, c) in enumerate(items):
        x = 21 + k * 40
        on = n > 0
        cv.rrect(x, 64, 38, 22, 5, tuple(v // 4 for v in c) if on else GRAY6)
        csmooth(cv, str(min(n, 999)), 66, 10, c if on else GRAY2, 0.19, x + 19)
        ctext(cv, name, 78, 1, LABEL if on else GRAY2, x + 19)

def render(s):
    cv = Canvas()
    if s["kind"] == "empty":
        t = s["t"]
        cv.polyline([(30, 24), (130, 24)], 2.6, RAIL)
        cv.polyline([(46, 24), (58, 11), (108, 11)], 2.6, MINE)
        node(cv, 46, 24, (200, 208, 228))
        for i in range(t % 4):
            node(cv, 66 + i * 16, 11, MINE)
        csmooth(cv, "GIT WORKSPACE", 37, 9, LABEL, 0.18)
        csmooth(cv, "ADD REPO FOLDERS", 55, 8, (240, 100, 60), 0.18)
        csmooth(cv, "ON THE STORE PAGE", 68, 7, LABEL2, 0.16)
    elif s["kind"] == "list":
        render_list(cv, s)
    else:
        r = s["r"]
        cv.dot(26, 6.5, 3.6, mood(r))
        draw_label(cv, s["name"], 33, 2, LABEL)
        if s["total"] > 1:
            rsmooth(cv, "%d/%d" % (s["no"], s["total"]), R, 3, 7, LABEL2, 0.16)
        if r is None:
            csmooth(cv, "READING...", 40, 9, LABEL2)
        elif "error" in r:
            cv.ring(CX, 37, 14, 3.5, CLASH)
            cv.rrect(CX - 2, 29, 4, 11, 2, CLASH)
            cv.dot(CX, 45, 2.4, CLASH)
            csmooth(cv, r["error"], 62, fit_size(r["error"], 112, (10, 9, 8, 7), 0.17), LABEL, 0.17)
        else:
            draw_label(cv, s["branch"], L, 13, (110, 214, 255))
            if s["busy"]:
                rsmooth(cv, "...", R, 13, 7, LABEL2)
            elif r["fetched"] and r["upstream"]:
                rsmooth(cv, r["fetched"] + " AGO", R, 13, 7, GRAY1, 0.15)
            graph(cv, r, s["t"])
            if r["stash"]:
                count_label(cv, "STASH", r["stash"], L, 56, STASH)
            chips(cv, r)
    cv.rect(0, 0, X0, H, BLACK)                        # the side strips stay black
    cv.rect(X1 + 1, 0, W - X1 - 1, H, BLACK)
    return cv

# ---------------------------------------------------------------- previews, demo, checks
def sample(branch, ahead=0, behind=0, staged=0, edited=0, new=0, clash=0, stash=0, upstream="origin/main",
           fetched=7200):
    return {"branch": branch, "oid": "0" * 40, "upstream": upstream, "ahead": ahead, "behind": behind, "gone": False,
            "staged": staged, "edited": edited, "new": new, "clash": clash, "stash": stash, "fetched": fetched}

def sample_app(now, repos):
    a = App(now=lambda: now[0], run=None, options={"repos": ["D:/code/" + n for n in repos]}, persist=False, git="git")
    a.found = {"D:/code/" + n: v for n, v in repos.items()}
    return a

def previews():
    now = [1000.0]
    repos = {"web-shop": sample("feature/cart", ahead=3, behind=1, staged=2, edited=4, new=1, stash=1),
             "api-server": sample("main"), "notes": sample("main", ahead=2), "firmware": sample("fix/usb", edited=1, clash=2)}
    a = sample_app(now, repos)
    listing = a.snapshot()
    a.on_key("F13")
    detail = a.snapshot()
    a.on_key("F13")
    return [("1_graph.png", detail), ("2_list.png", listing), ("3_clean.png", a.snapshot())]

def demo():
    now = [1000.0]
    repos = {"web-shop": sample("feature/cart", edited=3, new=1), "api-server": sample("main"),
             "notes": sample("main", behind=2)}
    a = sample_app(now, repos)
    path = "D:/code/web-shop"
    steps = {2: dict(edited=1, staged=2, new=1), 4: dict(edited=1, staged=3, new=0), 6: dict(edited=0, staged=0, ahead=1),
             9: dict(edited=2, ahead=2), 11: dict(ahead=2, behind=1, edited=2), 13: dict(behind=1, edited=0, ahead=3)}
    frames = []
    for i in range(20):
        if i in steps:
            a.found = dict(a.found, **{path: dict(a.found[path], **steps[i])})
        if i in (2, 16, 18):
            a.on_key("F13")                            # list -> web-shop ... -> api-server, notes
        if i == 15:
            a.on_key("F14")                            # back to the list
        frames.append(a.snapshot())
        now[0] += 1
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("gitstatus sim: %s: got %r, want %r" % (name, got, want))
    text = "\n".join(["# branch.oid 1234567890abcdef", "# branch.head main", "# branch.upstream origin/main",
                      "# branch.ab +2 -5", "# stash 3", "1 M. N... 100644 100644 100644 a b one.txt",
                      "1 .M N... 100644 100644 100644 a b two words.txt", "1 MM N... 100644 100644 100644 a b c.txt",
                      "2 R. N... 100644 100644 100644 a b R100 new.txt\told.txt",
                      "u UU N... 100644 100644 100644 100644 a b c d clash.txt", "? fresh.txt", "! ignored.txt", ""])
    r = parse_status(text)
    check("branch", (r["branch"], r["ahead"], r["behind"], r["stash"], r["gone"]), ("main", 2, 5, 3, False))
    check("files", (r["staged"], r["edited"], r["new"], r["clash"]), (3, 2, 1, 1))
    r = parse_status("# branch.oid abcdef0123\r\n# branch.head (detached)\r\n")
    check("detached", r["branch"], "DETACHED abcdef0")
    check("upstream gone", parse_status("# branch.head x\n# branch.upstream origin/x\n")["gone"], True)
    cmd = git_command("git", "p", "status")
    check("no locks, no fsmonitor", cmd[1:4], ["--no-optional-locks", "-c", "core.fsmonitor=false"])
    env = git_env({"GIT_DIR": "elsewhere", "PATH": "x"})
    check("env", ("GIT_DIR" in env, env["GIT_OPTIONAL_LOCKS"], env["PATH"]), (False, "0", "x"))
    calls = []
    def run(c):
        calls.append(c[6:])
        if "fail" in c[5]:
            return 128, "", "fatal: not a git repository"
        return 0, ".git\n" if "rev-parse" in c else "# branch.head main\n", ""
    here = os.path.dirname(os.path.abspath(__file__))
    check("read", read_repo("git", here, run, 0)["branch"], "main")
    check("only reading commands", [c[0] for c in calls], ["status", "rev-parse"])
    check("no folder", read_repo("git", os.path.join(here, "nope-nope"), run, 0)["error"], "NO FOLDER")
    check("no git", read_repo(None, here, run, 0)["error"], "GIT NOT FOUND")
    def slow(c):
        raise subprocess.TimeoutExpired(c, 1)
    check("too slow", read_repo("git", here, slow, 0)["error"], "TOO SLOW")
    check("not a repo", read_repo("git", here, lambda c: (128, "", "fatal: not a git repository"), 0)["error"], "NOT A REPO")
    check("paths", repo_paths([' "C:\\a b" ', "", "C:\\a b", "x"]), ["C:\\a b", "x"])
    check("names", (folder_name("C:\\code\\my-app\\"), folder_name("/srv/x"), folder_name("C:\\")), ("my-app", "x", "C:\\"))
    check("ages", (age_text(None), age_text(120), age_text(7200), age_text(200000), age_text(10 ** 9)),
          ("", "2M", "2H", "2D", "99D+"))
    long = sample_app([0.0], {"r": sample("feature/a-very-long-branch-name-indeed", fetched=86400 * 45)}).snapshot()
    check("branch leaves room for the age", L + smooth_width(long["branch"][1], long["branch"][2], 0.17)
          < R - smooth_width("45D AGO", 7, 0.15) - 2, True)
    now = [50.0]
    shots = [App(now=lambda: 0.0, run=None, options={}, persist=False).snapshot()]
    a = sample_app(now, {"a": sample("main", ahead=99, behind=12, staged=1000, stash=2), "b": {"error": "NOT A REPO"},
                         "c": sample("x", upstream=""), "d": sample("main"), "\u7db2\u7ad9": sample("m", behind=2)})
    check("pages", [p[0] for p in a.pages()], ["list", "list"] + ["repo"] * 5)
    for _ in range(len(a.pages())):
        shots.append(a.snapshot())
        a.on_key("F13")
    check("wraps", a.page, 0)
    a.on_key("F14")
    check("back", (a.snapshot()["kind"], a.snapshot()["name"][:2]), ("repo", ["T", "REPO 5"]))
    one = sample_app(now, {"solo": sample("main", ahead=1)})
    check("one repo, no list", one.snapshot()["kind"], "repo")
    one.found = {}
    shots.append(one.snapshot())
    for s in shots:
        cv = render(s)
        side = any(cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                   for c in range(3))
        check("inside the safe area", side, False)
    check("chord-only keys", (set(KEYS) <= {0x7C, 0x7D, 0x7E, 0x7F}, QUIT_KEY), (True, False))
    if ok:
        print("gitstatus sim: ok")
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
