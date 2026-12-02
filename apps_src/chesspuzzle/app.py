"""ROG AZOTH II Mate Puzzles -- find the checkmate in one or two moves.

A small chess board with forty mate-in-1 and mate-in-2 puzzles. Move the cursor to a piece, press Enter, move it
to the target square and press Enter again. A right move is answered (in mate-in-2 the defender replies), a wrong
one is refused. Solved puzzles, your current streak and your best streak are saved.
Keys while a puzzle is being played (only these are swallowed): arrows move the cursor, Enter picks / drops a piece
(INS+arrows and INS+ENTER / INS+SPACE too).
  INS pause: gives the arrows and Enter back to other programs   INS+2 next puzzle   INS+3 show the move (ends the
  streak)   INS+ESC quit
  Spare keys: F9 pause   F10 next puzzle   F11 show the move   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "chesspuzzle"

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

# ---------------------------------------------------------------- the app
KEYS = {0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x0D: "ENTER", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x25, 0x26, 0x27, 0x28)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+ENTER": "ENTER", "INS+SPACE": "ENTER", "INS+BACKSPACE": None}

# (position as the first two FEN fields, solution in UCI). Original positions: composed for this app by a search
# over small piece sets around an exposed king, keeping only those with a single mating idea; every other one is
# mirrored so that Black is to move. No castling and no en passant at the start. sim() checks every solution with
# the move generator below: legal moves, mate at the end, and for mate-in-2 that every defence loses.
PUZZLES = (
    ("1R6/q4k2/4p1p1/4Q3/8/8/R3K3/8 w", "a2a7"),
    ("3k4/8/8/8/3B2b1/P7/K7/2q5 b", "g4e6"),
    ("1k6/pp4Q1/8/5Rp1/1Bb5/2K5/8/8 w", "f5f8"),
    ("4B1k1/5p2/1P5p/8/1n2QR2/1K6/8/8 w", "f4f7 g8h8 e4h7"),
    ("8/4b3/k5p1/1b6/7B/5PPP/6KR/r7 b", "e7c5 h2h1 a1a2"),
    ("4r3/2k5/8/N4p2/8/4qP1R/6P1/5K2 b", "e3e1"),
    ("7k/n6p/3Q2p1/8/8/8/4B2K/8 w", "d6f8"),
    ("8/1k6/8/8/8/B3P1p1/5P1q/5K2 b", "h2f2"),
    ("1k6/pp5n/7R/8/1Q5p/8/8/2K5 w", "h6h7 b8a8 h7h8"),
    ("5k2/8/1b5n/8/8/8/2P1P2p/2R1K3 b", "b6e3 c1b1 h2h1q"),
    ("1k6/p3p3/2R1Q3/8/8/1K6/8/8 w", "e6c8"),
    ("3k4/8/4p3/8/2q5/P7/7P/7K b", "c4f1"),
    ("4k3/3p1p2/3B4/1Q6/8/7K/2P5/8 w", "b5b8"),
    ("6k1/1P5p/p1p5/8/8/6K1/3Q1B2/3N4 w", "d2d7 g8f8 b7b8q"),
    ("3k2b1/8/8/2P5/N3n3/1q6/2P5/3K4 b", "b3e3 c2c3 e3d2"),
    ("8/4k3/6q1/1r6/8/8/4PP2/5K2 b", "b5b1"),
    ("2k5/1ppp4/1p3R2/5B2/2N5/8/1K6/8 w", "f6f8"),
    ("8/8/4k3/7q/R7/8/2P3rP/7K b", "h5h2"),
    ("1k6/1p1Q4/p5B1/8/6Np/2K5/8/8 w", "g6e4 b8a8 d7b7"),
    ("4k3/8/1r6/1q1p4/8/5P2/7P/6K1 b", "b5e2 g1h1 e2f1"),
    ("4k2n/3pp3/8/8/6Q1/6N1/8/1K6 w", "g4g8"),
    ("8/5p2/3k4/7q/3n4/4P2P/PP6/1K6 b", "h5d1"),
    ("2k5/1qp4B/3p4/1Q6/8/8/8/1K2R3 w", "e1e8"),
    ("3k4/2p3B1/3p4/2B5/8/5K1Q/7P/8 w", "h3e6 c7c6 c5b6"),
    ("8/6n1/3q1k2/8/8/6P1/7K/7b b", "d6d5 h2g1 d5g2"),
    ("8/8/3k2q1/8/8/6NB/bP1p4/K7 b", "g6b1"),
    ("1k6/ppp5/1N6/8/5B2/4R3/1K6/8 w", "e3e8"),
    ("8/7k/8/8/q4N2/2P4n/2PP2n1/2K5 b", "a4a1"),
    ("3k4/Q7/7P/8/6p1/8/2P5/2K4R w", "h6h7 d8c8 h7h8q"),
    ("4n3/5k2/8/8/2q5/r7/5P2/4K3 b", "a3a2 e1d1 c4f1"),
    ("4k3/3pp3/4B3/8/2R5/1P6/3K4/8 w", "c4c8"),
    ("2k5/8/8/3b3r/4B3/3PPP2/4K3/2r5 b", "h5h2"),
    ("k7/p7/8/7N/8/8/1K6/2Q5 w", "c1c8"),
    ("QB2k3/3p4/8/8/8/7K/5B2/5R2 w", "f2h4 d7d6 a8c6"),
    ("8/5k2/4b3/7r/8/1P5P/K1p5/1n6 b", "c2c1q a2a1 b1c3"),
    ("8/5k2/2r5/8/8/4PPP1/5K2/1r6 b", "c6c2"),
    ("k7/1p6/r7/8/8/Q7/5B2/2K5 w", "a3f8"),
    ("8/8/3k4/q6P/2p5/r7/PP6/K7 b", "a5e1"),
    ("k7/1p6/P7/8/Q6N/5K2/8/8 w", "a4e4 a8b8 e4b7"),
    ("8/8/2k5/8/6Pq/1PPP4/2K3p1/8 b", "h4f2 c2b1 g2g1q"),
)

# ---------------------------------------------------------------- rules (no castling: puzzles never need it)
KN = ((-2, -1), (-2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2), (2, -1), (2, 1))
KG = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
DIAG, ORTH = ((-1, -1), (-1, 1), (1, -1), (1, 1)), ((-1, 0), (1, 0), (0, -1), (0, 1))

def parse_fen(fen):
    """FEN -> position dict {b: 64 chars, w: white to move, ep: en passant square or -1}. Castling is not used."""
    parts = fen.split()
    b = []
    for row in parts[0].split("/"):
        for ch in row:
            b.extend("." * int(ch) if ch.isdigit() else ch)
    if len(b) != 64:
        raise ValueError("bad board")
    ep = -1
    if len(parts) > 3 and parts[3] != "-":
        ep = (8 - int(parts[3][1])) * 8 + "abcdefgh".index(parts[3][0])
    return {"b": b, "w": parts[1] == "w", "ep": ep}

def sq_name(i):
    return "abcdefgh"[i % 8] + str(8 - i // 8)

def sq_index(name):
    return (8 - int(name[1])) * 8 + "abcdefgh".index(name[0])

def attacked(b, i, by_white):
    """Is square i attacked by the given side?"""
    r, f = divmod(i, 8)
    pawn, knight, king = ("P", "N", "K") if by_white else ("p", "n", "k")
    pr = r + 1 if by_white else r - 1                     # white pawns attack upwards (towards row 0)
    if 0 <= pr < 8:
        for df in (-1, 1):
            if 0 <= f + df < 8 and b[pr * 8 + f + df] == pawn:
                return True
    for dr, df in KN:
        if 0 <= r + dr < 8 and 0 <= f + df < 8 and b[(r + dr) * 8 + f + df] == knight:
            return True
    for dr, df in KG:
        if 0 <= r + dr < 8 and 0 <= f + df < 8 and b[(r + dr) * 8 + f + df] == king:
            return True
    for dirs, pieces in ((DIAG, "BQ"), (ORTH, "RQ")):
        if not by_white:
            pieces = pieces.lower()
        for dr, df in dirs:
            rr, ff = r + dr, f + df
            while 0 <= rr < 8 and 0 <= ff < 8:
                p = b[rr * 8 + ff]
                if p != ".":
                    if p in pieces:
                        return True
                    break
                rr += dr; ff += df
    return False

def own(p, white):
    return p != "." and p.isupper() == white

def pseudo(pos):
    """All moves (from, to, promotion) of the side to move, ignoring checks."""
    b, white, out = pos["b"], pos["w"], []
    for i, p in enumerate(b):
        if not own(p, white):
            continue
        r, f, k = i // 8, i % 8, p.upper()
        if k == "P":
            d, start, last = (-1, 6, 0) if white else (1, 1, 7)
            t = i + d * 8
            if 0 <= r + d < 8 and b[t] == ".":
                out.extend((i, t, q) for q in ("q", "r", "b", "n")) if r + d == last else out.append((i, t, ""))
                if r == start and b[t + d * 8] == ".":
                    out.append((i, t + d * 8, ""))
            for df in (-1, 1):
                if 0 <= f + df < 8 and 0 <= r + d < 8:
                    t = (r + d) * 8 + f + df
                    if (b[t] != "." and not own(b[t], white)) or t == pos["ep"]:
                        out.extend((i, t, q) for q in ("q", "r", "b", "n")) if r + d == last else out.append((i, t, ""))
        elif k in "NK":
            for dr, df in (KN if k == "N" else KG):
                if 0 <= r + dr < 8 and 0 <= f + df < 8 and not own(b[(r + dr) * 8 + f + df], white):
                    out.append((i, (r + dr) * 8 + f + df, ""))
        else:
            for dr, df in (DIAG if k == "B" else ORTH if k == "R" else DIAG + ORTH):
                rr, ff = r + dr, f + df
                while 0 <= rr < 8 and 0 <= ff < 8:
                    t = rr * 8 + ff
                    if own(b[t], white):
                        break
                    out.append((i, t, ""))
                    if b[t] != ".":
                        break
                    rr += dr; ff += df
    return out

def play(pos, mv):
    """The position after a move (no legality check)."""
    i, t, q = mv
    b = list(pos["b"])
    p = b[i]
    ep = -1
    if p in "Pp":
        if t == pos["ep"] and b[t] == ".":
            b[t + (8 if p == "P" else -8)] = "."         # en passant: the passed pawn is behind the target square
        if abs(t - i) == 16:
            ep = (i + t) // 2
        if q:
            p = q.upper() if p == "P" else q
    b[t], b[i] = p, "."
    return {"b": b, "w": not pos["w"], "ep": ep}

def in_check(pos, white=None):
    white = pos["w"] if white is None else white
    k = pos["b"].index("K" if white else "k")
    return attacked(pos["b"], k, not white)

def legal(pos):
    out = []
    for mv in pseudo(pos):
        nxt = play(pos, mv)
        if not in_check(nxt, pos["w"]):
            out.append(mv)
    return out

def has_legal(pos):
    for mv in pseudo(pos):
        if not in_check(play(pos, mv), pos["w"]):
            return True
    return False

def is_mate(pos):
    return in_check(pos) and not has_legal(pos)

def uci(mv):
    return sq_name(mv[0]) + sq_name(mv[1]) + mv[2]

def parse_uci(s):
    return (sq_index(s[:2]), sq_index(s[2:4]), s[4:5])

def mates_in_1(pos):
    return [mv for mv in legal(pos) if is_mate(play(pos, mv))]

def forces_mate2(pos, mv):
    """After our move mv, does every reply allow a mate in one? (and there is at least one reply, or it is mate)"""
    nxt = play(pos, mv)
    replies = legal(nxt)
    if not replies:
        return False                                      # mate in 1 or stalemate: not a mate-in-2 key
    for r in replies:
        after = play(nxt, r)
        if not any(is_mate(play(after, m)) for m in legal(after)):
            return False
    return True

def moves_needed(sol):
    return (len(sol.split()) + 1) // 2

class App:
    def __init__(self, now=time.time, persist=True):
        self.now, self.persist = now, persist
        d = {"index": 0, "solved": [], "streak": 0, "best": 0}
        self.s = load_settings(d) if persist else d
        self.s["solved"] = sorted(set(i for i in self.s["solved"] if isinstance(i, int) and 0 <= i < len(PUZZLES)))
        self.paused, self.hint_until = False, self.now() + 6
        self.load(self.s["index"] % len(PUZZLES) if isinstance(self.s["index"], int) else 0)

    def load(self, k):
        self.k = k
        fen, sol = PUZZLES[k]
        self.start_pos, self.line = parse_fen(fen), [parse_uci(m) for m in sol.split()]
        self.pos, self.ply, self.done, self.failed = self.start_pos, 0, False, False
        self.cur, self.sel, self.last, self.msg, self.show = 36 if self.pos["w"] else 27, -1, None, "", None
        self.paused = False
        self._keys()

    def _keys(self):
        """Arrows and Enter are swallowed only while a puzzle is being played."""
        (typing_paused.set if self.paused or self.done else typing_paused.clear)()

    def start(self):
        self._keys()

    def stop(self):
        typing_paused.clear()

    def _save(self):
        self.s["index"] = self.k
        if self.persist:
            save_settings(self.s)

    def flipped(self):
        return not self.start_pos["w"]                  # the side to solve plays from the bottom

    def try_move(self, mv):
        """Play the user's move if it is right; returns 'mate', 'good', 'wrong' or 'illegal'."""
        moves = legal(self.pos)
        if mv not in moves and (mv[0], mv[1], "q") in moves:
            mv = (mv[0], mv[1], "q")                      # a pawn reaching the last rank becomes a queen
        if mv not in moves:
            return "illegal"
        nxt = play(self.pos, mv)
        if is_mate(nxt):                                  # any mate is accepted, also one the line did not list
            self.pos, self.last, self.done = nxt, mv, True
            return "mate"
        if self.ply == 0 and len(self.line) == 3 and (mv == self.line[0] or forces_mate2(self.pos, mv)):
            reply = self.line[1] if mv == self.line[0] else legal(nxt)[0]
            self.pos, self.last, self.ply = play(nxt, reply), reply, 2
            return "good"
        return "wrong"

    def on_key(self, key):
        self.hint_until = self.now() + 6
        if key == "F9":
            if not self.done:
                self.paused = not self.paused
                self._keys()
            return
        if key == "F10":
            self.load((self.k + 1) % len(PUZZLES))
            self._save()
            return
        if self.paused or self.done:
            return
        if key == "F11":
            mv = self.line[self.ply] if self.ply < len(self.line) else None
            if mv:
                self.show, self.failed, self.msg = mv, True, "SHOWN"
                self.s["streak"] = 0
                self._save()
        elif key in ("LEFT", "RIGHT", "UP", "DOWN"):
            r, f = divmod(self.cur, 8)
            dr, df = {"LEFT": (0, -1), "RIGHT": (0, 1), "UP": (-1, 0), "DOWN": (1, 0)}[key]
            if self.flipped():
                dr, df = -dr, -df
            self.cur = (r + dr) % 8 * 8 + (f + df) % 8
        elif key == "ENTER":
            p = self.pos["b"][self.cur]
            if own(p, self.pos["w"]):
                self.sel = -1 if self.sel == self.cur else self.cur
                self.msg = ""
                return
            if self.sel < 0:
                return
            result = self.try_move((self.sel, self.cur, ""))
            if result == "illegal":
                self.msg = "ILLEGAL"
                return
            self.sel, self.show = -1, None
            if result == "wrong":
                self.msg, self.failed = "WRONG", True
                self.s["streak"] = 0
            elif result == "good":
                self.msg = "GOOD"
            else:
                self.msg = "MATE!"
                if self.k not in self.s["solved"]:
                    self.s["solved"] = sorted(self.s["solved"] + [self.k])
                if not self.failed:
                    self.s["streak"] += 1
                    self.s["best"] = max(self.s["best"], self.s["streak"])
                self._keys()
            self._save()

    def snapshot(self):
        targets = [t for f, t, q in legal(self.pos) if f == self.sel] if self.sel >= 0 else []
        hint = self.now() < self.hint_until and not self.msg
        return dict(b="".join(self.pos["b"]), flip=self.flipped(), white=self.start_pos["w"], k=self.k,
                    n=moves_needed(PUZZLES[self.k][1]), cur=self.cur if not (self.paused or self.done) else -1,
                    sel=self.sel, targets=sorted(set(targets)), last=list(self.last[:2]) if self.last else [],
                    show=list(self.show[:2]) if self.show else [], msg=self.msg, done=self.done, paused=self.paused,
                    streak=self.s["streak"], best=self.s["best"], solved=len(self.s["solved"]),
                    hint=int(self.now() - self.hint_until + 6) // 2 % 3 if hint else -1)

# 8x8 piece shapes; each gets a one-pixel outline in the opposite colour so it reads on both square colours
SHAPES = {
    "P": ("........", "...##...", "..####..", "..####..", "...##...", "..####..", ".######.", "........"),
    "N": ("..##....", ".#####..", "#######.", "##.####.", "...####.", "..#####.", ".######.", ".######."),
    "B": ("...##...", "..####..", ".###.##.", ".##.###.", "..####..", "...##...", ".######.", ".######."),
    "R": ("##.##.##", "########", ".######.", "..####..", "..####..", ".######.", "########", "........"),
    "Q": ("#..##..#", "##.##.##", "########", ".######.", "..####..", ".######.", "########", "........"),
    "K": ("...##...", ".######.", "...##...", ".######.", "########", ".######.", "..####..", "########"),
}
_OUT = {}
def outline(k):
    if k not in _OUT:
        fill = set((x, y) for y, row in enumerate(SHAPES[k]) for x, ch in enumerate(row) if ch == "#")
        _OUT[k] = (fill, set((x + dx, y + dy) for x, y in fill for dx in (-1, 0, 1) for dy in (-1, 0, 1)) - fill)
    return _OUT[k]

ACC = SYS_TEAL
SQ, BX, BY = 10, X0, 3
PX = 102
LIGHT, DARK = (112, 112, 118), (58, 58, 62)

def square_xy(i, flip):
    r, f = divmod(i, 8)
    if flip:
        r, f = 7 - r, 7 - f
    return BX + f * SQ, BY + r * SQ

def render(s):
    cv = Canvas()
    for i in range(64):
        x, y = square_xy(i, s["flip"])
        cv.rect(x, y, SQ, SQ, LIGHT if (i // 8 + i % 8) % 2 == 0 else DARK)
        if i in s["last"]:
            for yy in range(y, y + SQ):
                for xx in range(x, x + SQ):
                    cv.blend(xx, yy, SYS_YELLOW, 0.35)
        if i == s["sel"]:
            cv.rect(x, y, SQ, SQ, tuple(c * 2 // 3 for c in ACC))
        if i in s["show"]:
            cv.rframe(x, y, SQ, SQ, 2, SYS_ORANGE, 2)
        p = s["b"][i]
        if p != ".":
            fill, edge = outline(p.upper())
            ink, rim = (LABEL, BLACK) if p.isupper() else ((16, 16, 18), (205, 205, 210))
            for px, py in edge:
                cv.pset(x + 1 + px, y + 1 + py, rim)
            for px, py in fill:
                cv.pset(x + 1 + px, y + 1 + py, ink)
        if i in s["targets"]:
            cv.dot(x + 5, y + 5, 1.8 if p == "." else 2.6, ACC, 0.9)
        if i == s["cur"]:
            cv.rframe(x, y, SQ, SQ, 2, ACC, 1.5)
    draw_smooth(cv, "#%d" % (s["k"] + 1), PX, 2, 8, ACC, 0.17)
    draw_smooth(cv, "MATE", PX, 13, 8, LABEL, 0.16)
    draw_smooth(cv, "IN %d" % s["n"], PX, 23, 8, LABEL, 0.16)
    white = s["white"]
    cv.dot(PX + 2.5, 39.5, 2.5, LABEL if white else (16, 16, 18))
    if not white:
        cv.ring(PX + 2.5, 39.5, 2.5, 1, LABEL2)
    draw_smooth(cv, "WHITE" if white else "BLACK", PX + 7, 36, 7, LABEL2, 0.15)
    if s["paused"]:
        draw_smooth(cv, "PAUSED", PX, 49, 7, ACC, 0.17)
        draw_smooth(cv, "INS", PX, 67, 7, LABEL, 0.17)
        draw_smooth(cv, "PLAY", PX, 76, 7, GRAY1, 0.15)
        return cv
    if s["msg"]:
        good = s["msg"] in ("MATE!", "GOOD")
        color = SYS_GREEN if good else SYS_ORANGE if s["msg"] in ("SHOWN", "ILLEGAL") else SYS_RED
        draw_smooth(cv, s["msg"], PX, 49, fit_size(s["msg"], X1 - PX + 1, (8, 7), 0.17), color, 0.17)
    elif s["hint"] >= 0:
        key, word = (("ENTER", "MOVE"), ("INS+3", "SHOW"), ("INS", "PAUSE"))[s["hint"]]
        draw_smooth(cv, key, PX, 49, 7, LABEL, 0.17)
        draw_smooth(cv, word, PX, 58, 7, GRAY1, 0.15)
    else:
        draw_smooth(cv, "SOLVED", PX, 49, 7, LABEL2, 0.15)
        draw_smooth(cv, "%d/%d" % (s["solved"], len(PUZZLES)), PX, 58, 7, LABEL, 0.16)
    if s["done"]:
        draw_smooth(cv, "INS+2", PX, 67, 7, LABEL, 0.17)
        draw_smooth(cv, "NEXT", PX, 76, 7, GRAY1, 0.15)
    else:
        draw_smooth(cv, "STREAK", PX, 67, 7, LABEL2, 0.15)
        draw_smooth(cv, str(s["streak"]), PX, 76, 7, LABEL, 0.16)
    return cv

def previews():
    t = [0.0]
    a = App(now=lambda: t[0], persist=False)
    a.s.update(streak=3, best=7, solved=list(range(11)))
    a.load(3)                                            # mate in 2, White to move: pick the key move's piece
    a.cur = a.line[0][0]
    a.on_key("ENTER")
    a.cur = a.line[0][1]
    t[0] += 10
    one = a.snapshot()
    a.on_key("ENTER")                                    # right: the defender answers
    t[0] += 10
    two = a.snapshot()
    b = App(now=lambda: t[0], persist=False)
    b.s.update(streak=4, best=7, solved=list(range(12)))
    b.load(1)                                            # mate in 1, Black to move (board turned round)
    b.cur, b.sel = b.line[0][1], b.line[0][0]
    b.on_key("ENTER")
    return [("1_pick.png", one), ("2_reply.png", two), ("3_mate.png", b.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def perft(p, d):
        return 1 if d == 0 else sum(perft(play(p, m), d - 1) for m in legal(p))
    check("move generator: start position", [perft(parse_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w"), d)
                                              for d in (1, 2, 3)], [20, 400, 8902])
    check("move generator: checks, pins, en passant (perft 3)",
          perft(parse_fen("8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - -"), 3), 2812)
    check("en passant capture removes the pawn",
          play(parse_fen("8/8/8/3Pp3/8/8/8/k6K w - e6"), parse_uci("d5e6"))["b"][28], ".")
    check("promotion", play(parse_fen("8/P7/8/8/8/8/8/k6K w"), parse_uci("a7a8q"))["b"][0], "Q")
    check("back rank mate is mate", is_mate(parse_fen("R5k1/5ppp/8/8/8/8/8/6K1 b")), True)
    check("stalemate is not mate", is_mate(parse_fen("7k/5Q2/6K1/8/8/8/8/8 b")), False)
    check("count", (len(PUZZLES), sum(1 for f, s in PUZZLES if len(s.split()) == 1)), (40, 24))
    for k, (fen, sol) in enumerate(PUZZLES):
        pos = parse_fen(fen)
        line = [parse_uci(m) for m in sol.split()]
        name = "puzzle %d" % (k + 1)
        check(name + " start is legal", (pos["b"].count("K"), pos["b"].count("k"), in_check(pos, not pos["w"])),
              (1, 1, False))
        p, good = pos, True
        for mv in line:
            if mv not in legal(p):
                good = False
                break
            p = play(p, mv)
        check(name + " line is legal and ends in mate", good and is_mate(p), True)
        if len(line) == 3:
            check(name + " has no mate in one", mates_in_1(pos), [])
            check(name + " key forces mate in two against every defence", forces_mate2(pos, line[0]), True)
    t = [0.0]
    a = App(now=lambda: t[0], persist=False)
    a.load(0)                                            # mate in 1 for White: a2a7
    check("starts playing", (typing_paused.is_set(), a.flipped()), (False, False))
    a.cur = sq_index("a2"); a.on_key("ENTER")
    check("select a piece", a.sel, sq_index("a2"))
    a.cur = sq_index("a5"); a.on_key("ENTER")
    check("a legal move that does not mate is wrong", (a.msg, a.failed, a.pos is a.start_pos), ("WRONG", True, True))
    a.cur = sq_index("a2"); a.on_key("ENTER")
    a.cur = sq_index("b3"); a.on_key("ENTER")
    check("an illegal move is refused", (a.msg, a.sel), ("ILLEGAL", sq_index("a2")))
    a.cur = sq_index("a2"); a.on_key("ENTER")
    check("Enter on the selected piece drops it", a.sel, -1)
    a.on_key("F9"); a.on_key("ENTER")
    check("pause frees the keys and ignores Enter", (typing_paused.is_set(), a.sel), (True, -1))
    a.on_key("F9")
    a.cur = sq_index("a2"); a.on_key("ENTER"); a.cur = sq_index("a7"); a.on_key("ENTER")
    check("mate after a mistake: solved, streak not raised", (a.done, a.s["solved"], a.s["streak"], typing_paused.is_set()),
          (True, [0], 0, True))
    render(a.snapshot())
    a.on_key("F10")
    check("next puzzle", (a.k, a.done, a.flipped(), typing_paused.is_set()), (1, False, True, False))
    a.cur = sq_index("d8")
    a.on_key("UP")                                       # the board is turned round: up goes towards rank 1
    check("cursor follows the turned board", sq_name(a.cur), "d7")
    a.cur = sq_index("g4"); a.on_key("ENTER"); a.cur = sq_index("e6"); a.on_key("ENTER")
    check("clean solve raises the streak", (a.done, a.s["streak"], a.s["best"]), (True, 1, 1))
    a.load(3)                                            # mate in 2
    a.on_key("F11")
    check("show the move ends the streak", (a.show, a.s["streak"], a.msg), (a.line[0], 0, "SHOWN"))
    render(a.snapshot())
    a.cur, a.sel = a.line[0][1], a.line[0][0]
    a.on_key("ENTER")
    check("right key: the defender replies", (a.msg, a.ply, a.last == a.line[1], a.pos["w"]), ("GOOD", 2, True, True))
    a.cur, a.sel = a.line[2][1], a.line[2][0]
    a.on_key("ENTER")
    check("mate in two solved", (a.done, a.msg), (True, "MATE!"))
    a.load(len(PUZZLES) - 1)                             # black promotes on the last move
    a.cur, a.sel = a.line[0][1], a.line[0][0]; a.on_key("ENTER")
    mv = a.line[2]
    a.cur, a.sel = mv[1], mv[0]; a.on_key("ENTER")
    check("promotion to a queen happens by itself", (a.done, a.pos["b"][mv[1]]), (True, "q"))
    a.on_key("F10")
    check("F10 wraps to the first puzzle", a.k, 0)
    a.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    for _, sn in previews():
        render(sn)
    print("chesspuzzle sim:", "ok" if ok else "FAILED")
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
