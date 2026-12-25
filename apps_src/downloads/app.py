"""ROG AZOTH II Downloads.

What is arriving in the Downloads folder right now: a cardboard box on a conveyor belt for the file that is growing,
with its size on the box, the speed it grows at, and a taped-up box with a tick when it is finished. Only file names,
sizes and times are read, never what is inside a file. No total size is known, so there is no percentage.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next file   INS+LEFT previous file   INS+ENTER recent list / belt   INS+ESC quit   (F12 is not taken)
Data: the folder's listing on this PC. Nothing is sent anywhere.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, zlib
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
APP = "downloads"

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
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15"}
PARTIAL = (".crdownload", ".part", ".partial", ".download", ".opdownload", ".tmp", ".!ut", ".aria2__temp")
SCAN_S = 1.5
WINDOW_S = 6.0                  # the speed is the growth over about this long
STALL_S = 5.0                   # a partial file that stops growing this long is stalled
STOP_S = 8.0                    # a file without a partial name that stops growing this long has simply stopped
GIVE_UP_S = 600.0               # a stalled partial file is forgotten after this
FRESH_S = 8.0                   # how long the finished box is celebrated
MAX_FILES = 4000
HINT_S = 6.0
BG = (12, 16, 30)
CARD, CARD_DARK, CARD_LIGHT, INK = (196, 146, 90), (150, 106, 62), (222, 178, 122), (48, 28, 14)
AMBER_HOT = (255, 184, 64)

# ---------------------------------------------------------------- names (Latin with the kit typeface, others with GDI)
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper().replace("[", "(").replace("]", ")")
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def needs_font(s):
    """True when the text has letters the kit typeface cannot show even without accents (Chinese, kana, Hangul ...)."""
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

def utf16_len(s):
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f."""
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
                              ("GdiFlush", wt.BOOL, []),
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
    def _size(self, s, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 500, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz
    def width(self, s, px):
        return self._size(s, px).cx
    def raster(self, s, px):
        sz = self._size(s, px)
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

class Names:
    """Turns a name into something render() can draw: ("K", latin) for the kit typeface or ("R", width, rows)."""
    def __init__(self, gdi=None):
        self.gdi, self.cache = gdi, {}
    def item(self, s, max_w, px, fallback):
        key = (s, max_w, px, fallback)
        out = self.cache.get(key)
        if out is None:
            if len(self.cache) > 200:
                self.cache.clear()
            out = None
            if self.gdi is not None and needs_font(s):
                try:
                    cut = s
                    while len(cut) > 1 and self.gdi.width(cut + ("" if cut == s else ".."), px) > max_w:
                        cut = cut[:-1]
                    out = ("R",) + self.gdi.raster(cut if cut == s else cut + "..", px)
                except Exception:
                    out = None
            if out is None:
                out = ("K", ascii_only(s) or fallback)
            self.cache[key] = out
        return out

def trim(s, max_w, size, weight=0.15):
    if smooth_width(s, size, weight) <= max_w:
        return s
    while s and smooth_width(s + "..", size, weight) > max_w:
        s = s[:-1]
    return s.rstrip() + ".."

def draw_item(cv, item, x, y, size, color, max_w, centre=None, weight=0.15):
    """A name from Names.item() with its capitals' top at y; centre = x of the middle instead of a left edge."""
    if item[0] == "R":
        w, rows = item[1], item[2]
        x = int(centre - min(w, max_w) / 2) if centre is not None else x
        for dy, row in enumerate(rows):
            for dx, ch in enumerate(row[:max_w]):
                if ch != "0" and X0 <= x + dx <= X1:
                    cv.blend(x + dx, y - 2 + dy, color, int(ch, 16) / 15.0)
    else:
        s = trim(item[1], max_w, size, weight)
        if centre is not None:
            csmooth(cv, s, y, size, color, weight, centre)
        else:
            draw_smooth(cv, s, x, y, size, color, weight)

# ---------------------------------------------------------------- reading the folder
def is_partial(name):
    return name.lower().endswith(PARTIAL)

def stem(name):
    """The name a browser's working file will get: "movie.mp4.part" -> "movie.mp4"."""
    low = name.lower()
    for ext in PARTIAL:
        if low.endswith(ext):
            return name[:-len(ext)]
    return name

def downloads_folder(chosen=""):
    """The folder to watch: the one from the settings, else Windows' Downloads folder (it may have been moved)."""
    chosen = (chosen or "").strip().strip('"')
    if chosen:
        return os.path.expandvars(os.path.expanduser(chosen))
    if os.name == "nt":
        try:
            import winreg
            sub = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as k:
                v = winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0]
            if isinstance(v, str) and v:
                return os.path.expandvars(v)
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Downloads")

class Folder:
    """Lists the folder as {name: (size, modified)}. Files are never opened."""
    def __init__(self):
        self.known = {}
    def scan(self, path, wall, watch=()):
        out = {}
        with os.scandir(path) as it:
            for n, e in enumerate(it):
                if n >= MAX_FILES:
                    break
                name = e.name
                if name.startswith(".") or name.lower() == "desktop.ini":
                    continue
                try:
                    if not e.is_file():
                        continue
                    st = e.stat()
                    size, mt = st.st_size, st.st_mtime
                    if name in watch or is_partial(name) or name not in self.known or wall - max(mt, st.st_ctime) < 600:
                        st = os.stat(e.path)           # the listing's size of a file being written lags behind on NTFS
                        size, mt = st.st_size, st.st_mtime
                except OSError:
                    continue
                out[name] = (size, mt)
        self.known = out
        return out

# ---------------------------------------------------------------- what is arriving
class Tracker:
    """Plain logic over successive listings: which files grow, how fast, and which of them have just been finished."""
    def __init__(self):
        self.prev, self.prev_t, self.live, self.done = None, 0.0, {}, []

    def _new(self, now, size, before=None):
        t0, s0 = before if before else (now, size)
        samples = [(t0, s0), (now, size)] if before else [(now, size)]
        return {"samples": samples, "grew": now, "since": t0, "base": s0, "size": size, "moved": bool(before)}

    def update(self, now, wall, files):
        """One listing taken at monotonic time `now` (wall clock `wall`). Returns the files finished just now."""
        if self.prev is None:                                   # first look: a fresh partial file is already under way
            for name, (size, mt) in files.items():
                if is_partial(name) and wall - mt < 60:
                    self.live[name] = self._new(now, size)
            self.prev, self.prev_t = files, now
            return []
        prev, finished = self.prev, []
        gone = [n for n in self.live if n not in files]
        for name in gone:
            f = self.live.pop(name)
            if not is_partial(name):
                continue
            # A rename gives a new name, or fills the placeholder (empty, or with the final name). A file that was
            # already there with data of its own (another download, a log) is not what this one turned into.
            then = [n for n, (s, _) in files.items() if s >= f["size"] * 0.98 and s > 0
                    and (n not in prev or prev[n][0] != s and (prev[n][0] == 0 or n == stem(name)))]
            if not then:
                continue                                        # cancelled or removed: nothing to celebrate
            best = min(then, key=lambda n: (n != stem(name), files[n][0] - f["size"]))
            if is_partial(best):                                # renamed to another working name: keep following it
                f["samples"].append((now, files[best][0]))
                f["size"] = files[best][0]
                self.live[best] = f
            else:
                self.live.pop(best, None)
                finished.append({"name": best, "size": files[best][0], "at": now, "kind": "done"})
        just = {d["name"] for d in finished}                    # finished a moment ago: not a new arrival
        for name, (size, mt) in files.items():
            if name in just:
                continue
            f = self.live.get(name)
            if f is None:
                old = prev.get(name)
                if old is not None and size > old[0]:
                    self.live[name] = self._new(now, size, (self.prev_t, old[0]))
                elif old is None and is_partial(name) and wall - mt < 600:
                    self.live[name] = self._new(now, size)
                continue
            if size > f["size"]:
                f["grew"], f["moved"] = now, True
            elif size < f["size"]:
                f["samples"], f["base"] = [], size
            f["size"] = size
            f["samples"] = [p for p in f["samples"] if now - p[0] <= WINDOW_S] or f["samples"][-1:]
            f["samples"].append((now, size))
            quiet = now - f["grew"]
            if is_partial(name):
                if quiet > GIVE_UP_S:
                    del self.live[name]
            elif quiet >= STOP_S:
                del self.live[name]
                finished.append({"name": name, "size": size, "at": now, "kind": "stopped"})
        self.prev, self.prev_t = files, now
        self.done = (finished[::-1] + self.done)[:6]
        return finished

    def items(self, now):
        """The files under way, the growing ones first, then oldest first: {"name", "size", "speed" (bytes a second),
        "st", "since", "got"}."""
        out = []
        for name, f in self.live.items():
            (t0, s0), size = f["samples"][0], f["size"]
            quiet = now - f["grew"]
            speed = max(0.0, (size - s0) / (now - t0)) if now - t0 >= 0.5 and quiet < STALL_S else 0.0
            st = "down" if speed > 0 else "stall" if f["moved"] and quiet >= STALL_S else "wait"
            out.append({"name": name, "size": size, "speed": speed, "st": st, "since": f["since"],
                        "got": max(0, size - f["base"])})
        out.sort(key=lambda d: (d["st"] != "down", d["since"], d["name"]))
        return out

# ---------------------------------------------------------------- formatting
def size_parts(n):
    """(number, unit) as Windows counts: 1 KB = 1024 bytes."""
    n = float(max(0, n))
    for unit, step in (("KB", 1024.0), ("MB", 1024.0 ** 2), ("GB", 1024.0 ** 3)):
        v = n / step
        if v < 999.5 or unit == "GB":
            return ("%.0f" % v if v >= 99.5 or unit == "KB" else "%.1f" % v if v >= 9.95 else "%.2f" % v), unit

def size_text(n):
    return "%s %s" % size_parts(n)

def clock_text(s):
    s = int(max(0, s))
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)

# ---------------------------------------------------------------- the app
OPTION_DEFAULTS = {"folder": "", "hide_names": False, "beep": False}

class App:
    def __init__(self, now=time.monotonic, wall=time.time, lister=None, options=None, text=None, persist=True):
        self.now, self.wall, self.persist = now, wall, persist
        self.opts = dict(OPTION_DEFAULTS, **(options or {}))
        self.lister, self.folder, self.path = lister, Folder(), None
        self.names = Names(text)
        self.tracker, self.lock, self.quit = Tracker(), threading.Lock(), threading.Event()
        self.state = "scan"
        self.view, self.sel, self.sel_name = "belt", 0, ""
        self.hint_until, self.fresh = now() + HINT_S, None

    def start(self):
        if self.names.gdi is None:
            self.names.gdi = windows_text()
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self.quit.set()

    def _run(self):
        n = 0
        while not self.quit.is_set():
            if self.persist and n % 4 == 0:
                self.opts = load_options(OPTION_DEFAULTS)
            n += 1
            self.scan()
            self.quit.wait(SCAN_S)

    def scan(self):
        now, wall = self.now(), self.wall()
        try:
            if self.lister is not None:
                files = self.lister()
            else:
                path = downloads_folder(self.opts["folder"])
                if self.path not in (None, path):
                    with self.lock:
                        self.tracker, self.folder = Tracker(), Folder()
                self.path = path
                files = self.folder.scan(path, wall, tuple(self.tracker.live))
        except (OSError, ValueError):                   # ValueError: a path typed with a character no path can hold
            self.state = "nofolder"
            return
        with self.lock:
            finished = self.tracker.update(now, wall, files)
            self.state = "ok"
        if finished:
            self.fresh = finished[-1]
            if self.opts["beep"] and finished[-1]["kind"] == "done":
                beep((880, 90), (1320, 140))

    def on_key(self, key):
        self.hint_until = self.now() + HINT_S
        with self.lock:
            files = self.tracker.items(self.now())
        if key == "F15":
            self.view = "list" if self.view == "belt" else "belt"
        elif files and key in ("F13", "F14"):
            self.sel = (self.sel + (1 if key == "F13" else -1)) % len(files)
            self.sel_name = files[self.sel]["name"]
            self.view = "belt"

    def _label(self, name, max_w, kind="FILE"):
        if self.opts["hide_names"]:
            ext = os.path.splitext(stem(name))[1]
            return ("K", (ascii_only(ext[1:])[:5] + " " if ext else "") + kind)
        return self.names.item(stem(name), max_w, 11, kind)

    def snapshot(self):
        now = self.now()
        with self.lock:
            files = self.tracker.items(now)
            done = list(self.tracker.done)
        names = [f["name"] for f in files]
        if self.sel_name in names:
            self.sel = names.index(self.sel_name)
        self.sel = min(self.sel, max(0, len(files) - 1))
        fresh = self.fresh if self.fresh and now - self.fresh["at"] < FRESH_S else None
        moving = any(f["st"] == "down" for f in files)
        shown = files[:4]
        if self.view == "belt" and files:                  # the chosen one first, whichever of however many it is
            shown = [files[self.sel]] + (files[:self.sel] + files[self.sel + 1:])[:2]
        return {"state": self.state, "view": self.view, "sel": self.sel,
                "t": int(now) if moving or fresh else 0, "hint": now < self.hint_until,
                "files": [{"name": self._label(f["name"], 84 if len(files) > 1 else 108), "st": f["st"],
                           "size": size_text(f["size"]), "bytes": int(f["size"]) >> 20,
                           "speed": size_parts(f["speed"]), "rate": int(f["speed"] / 65536),
                           "got": size_text(f["got"]), "age": clock_text(now - f["since"])} for f in shown],
                "count": len(files),
                "done": [{"name": self._label(d["name"], 68), "size": size_text(d["size"]), "kind": d["kind"],
                          "bytes": int(d["size"]) >> 20} for d in done[:4]],
                "fresh": {"name": self._label(fresh["name"], 112), "size": size_text(fresh["size"]),
                          "bytes": int(fresh["size"]) >> 20, "kind": fresh["kind"]} if fresh else None}

# ---------------------------------------------------------------- drawing
FLOOR = 71                      # boxes stand on this line, the belt is right below

def box_height(mb):
    """A box grows with the file, on a log scale (1 MB small, 4 GB and more full size)."""
    return int(17 + min(13.0, math.log2(max(1, mb)) * 1.15))

def draw_box(cv, x, w, h, label, closed=False, tape=None):
    y = FLOOR - h
    cv.rrect(x, y, w, h, 2, CARD)
    cv.rect(x + w - 5, y + 1, 4, h - 2, CARD_DARK)
    cv.rect(x + 1, y, w - 2, 2, CARD_LIGHT)
    if closed:
        cv.rect(x + w // 2 - 3, y, 7, h, tape or CARD_LIGHT)
        cv.rrect(x + 3, y + h // 2 - 6, w - 6, 13, 3, (240, 232, 214))
        csmooth(cv, label, y + h // 2 - 3, 7, INK, 0.17, x + w // 2)
    else:                                                        # the two flaps stand open
        viz_flap(cv, x, y, -5)
        viz_flap(cv, x + w, y, 5)
        csmooth(cv, label, y + h // 2 - 3, 8 if w >= 40 else 7, INK, 0.18, x + (w - 3) // 2)

def viz_flap(cv, x, y, dx):
    cv.polyline([(x, y + 1), (x + dx, y - 4)], 2.6, CARD_DARK)

def draw_belt(cv, phase):
    cv.rrect(X0 + 1, FLOOR, 117, 5, 2, (66, 70, 88))
    for x in range(X0 + 3 + phase % 10, X1 - 4, 10):
        cv.polyline([(x, FLOOR + 1.5), (x + 3, FLOOR + 3.5)], 1.4, (132, 138, 160))
    for i in range(6):
        cx = X0 + 9 + i * 20
        cv.dot(cx, 80.5, 4.6, (44, 48, 66))
        cv.ring(cx, 80.5, 4.0, 1.2, (104, 110, 134))
        a = phase * 0.7 + i
        cv.polyline([(cx - 2.6 * math.cos(a), 80.5 - 2.6 * math.sin(a)),
                     (cx + 2.6 * math.cos(a), 80.5 + 2.6 * math.sin(a))], 1.2, (150, 156, 180))

def draw_check(cv, cx, cy, r, color):
    cv.dot(cx, cy, r, color)
    cv.polyline([(cx - r * 0.5, cy), (cx - r * 0.12, cy + r * 0.4), (cx + r * 0.52, cy - r * 0.36)], max(1.5, r * 0.28), BG)

def render_list(cv, s):
    draw_smooth(cv, "RECENT", L, 2, 8, AMBER_HOT, 0.17)
    rsmooth(cv, "%d NOW" % s["count"], R, 2, 8, LABEL2)
    rows = [("go", f["name"], f["size"]) for f in s["files"][:4]]
    rows += [(d["kind"], d["name"], d["size"]) for d in s["done"]]
    if not rows:
        csmooth(cv, "NOTHING YET", 38, 10, LABEL2)
        csmooth(cv, "THIS SESSION", 54, 8, GRAY2)
    for i, (kind, name, size) in enumerate(rows[:4]):
        y = 15 + i * 17
        cv.rrect(X0 + 1, y, 117, 15, 4, (26, 32, 52))
        if kind == "done":
            draw_check(cv, X0 + 9, y + 7.5, 4.5, SYS_GREEN)
        elif kind == "go":
            cv.polyline([(X0 + 9, y + 3.5), (X0 + 9, y + 10)], 1.8, AMBER_HOT)
            cv.polyline([(X0 + 6, y + 7.5), (X0 + 9, y + 11), (X0 + 12, y + 7.5)], 1.6, AMBER_HOT)
        else:
            cv.rrect(X0 + 6, y + 5, 6, 6, 1, GRAY1)
        draw_item(cv, name, X0 + 17, y + 4, 7, LABEL, 62)
        rsmooth(cv, size, X1 - 4, y + 4, 7, LABEL2, 0.16)

def render(s):
    cv = Canvas()
    cv.rect(X0, 0, X1 - X0 + 1, H, BG)
    if s["view"] == "list":
        render_list(cv, s)
        return cv
    files, fresh, t = s["files"], s["fresh"], s["t"]
    f = files[0] if files else None                                    # on the belt the chosen file comes first
    if s["state"] == "nofolder":
        csmooth(cv, "NO FOLDER", 14, 13, SYS_ORANGE, 0.17)
        csmooth(cv, "CHECK THE SETTINGS", 33, 8, LABEL2)
        draw_box(cv, CX - 20, 40, 22, "?", closed=True)
        draw_belt(cv, 0)
    elif fresh:
        draw_item(cv, fresh["name"], 0, 3, 8, LABEL, 114, CX)
        done = fresh["kind"] == "done"
        csmooth(cv, "DONE!" if done else "STOPPED", 15, 17 if done else 13, SYS_GREEN if done else LABEL2, 0.18)
        h = box_height(fresh["bytes"])
        draw_box(cv, CX - 25, 50, h, fresh["size"], closed=True, tape=SYS_GREEN if done else GRAY1)
        if done:
            for i in range(10):                                   # a few sparks around the finished box
                x = X0 + 4 + int(viz_hash(i, t) * 110)
                y = 16 + int(viz_hash(i + 40, t) * 46)
                if not (50 < x < 112):
                    cv.dot(x, y, 1.6, (SYS_GREEN, AMBER_HOT, SYS_CYAN)[i % 3])
        draw_belt(cv, 0)
    elif f is None:
        csmooth(cv, "SCANNING" if s["state"] == "scan" else "NO DOWNLOADS", 8, 11, LABEL, 0.17)
        if s["done"]:
            d = s["done"][0]
            draw_check(cv, X0 + 8, 31, 4.5, SYS_GREEN if d["kind"] == "done" else GRAY1)
            draw_item(cv, d["name"], X0 + 16, 28, 7, LABEL2, 98)
        else:
            csmooth(cv, "THE BELT IS WAITING", 27, 7, LABEL2)
        cv.rrect(CX - 17, FLOOR - 19, 34, 19, 2, (58, 62, 82))
        cv.rect(CX - 16, FLOOR - 19, 32, 2, (88, 94, 118))
        draw_smooth(cv, "Z", CX + 21, 46, 9, GRAY1, 0.17)
        draw_smooth(cv, "Z", CX + 30, 36, 7, GRAY2, 0.17)
        draw_belt(cv, 0)
    else:
        moving = f["st"] == "down"
        many = s["count"] > 1
        draw_item(cv, f["name"], L, 2, 8, LABEL, 84 if many else 112)
        if many:
            rsmooth(cv, "%d/%d" % (s["sel"] + 1, s["count"]), R, 2, 8, AMBER_HOT, 0.17)
        if moving:
            num, unit = f["speed"]
            draw_smooth(cv, num, L, 14, 16, AMBER_HOT, 0.18)
            draw_smooth(cv, unit + "/S", L + smooth_width(num, 16, 0.18) + 3, 23, 7, AMBER_HOT, 0.17)
        else:
            stall = f["st"] == "stall"
            draw_smooth(cv, "STALLED" if stall else "WAITING", L, 15, 12, SYS_ORANGE if stall else LABEL2, 0.18)
        rsmooth(cv, "+" + f["got"], R, 14, 7, LABEL2, 0.16)
        rsmooth(cv, f["age"], R, 24, 7, GRAY1, 0.16)
        h = box_height(f["bytes"])
        if moving:                                                # pieces of data drop into the box
            for i in range(min(6, 2 + f["rate"] // 24)):
                x = 36 + (i * 17) % 32
                top, bottom = 31, FLOOR - h - 3
                y = top + (t * 7 + i * 11) % max(1, bottom - top)
                cv.rrect(x, y, 4, 4, 1, AMBER_HOT if i % 2 else SYS_CYAN)
        draw_box(cv, 28, 50, h, f["size"])
        others = files[1:3]
        for i, g in enumerate(others):
            x = 89 + i * 25
            num, unit = g["size"].split()
            cv.rrect(x, FLOOR - 21, 22, 21, 2, CARD_DARK)
            cv.rect(x + 1, FLOOR - 21, 20, 2, CARD)
            csmooth(cv, num, FLOOR - 16, 7, LABEL, 0.17, x + 11)
            csmooth(cv, unit, FLOOR - 8, 6, CARD_LIGHT, 0.18, x + 11)
        if not others:
            csmooth(cv, "NO TOTAL", 49, 6, GRAY2, 0.18, 110)
            csmooth(cv, "SIZE KNOWN", 58, 6, GRAY2, 0.18, 110)
        draw_belt(cv, t * (3 + min(4, f["rate"] // 16)) if moving else 0)
    return cv

def viz_hash(i, t):
    """A repeatable number 0..1 for the sparks."""
    return ((i * 2654435761 + t * 97531) % 1009) / 1009.0

# ---------------------------------------------------------------- samples, previews, demo, checks
MB = 1 << 20

def sample_app(script, **options):
    """An app on a fake clock whose folder follows `script(seconds)` -> {name: MB}."""
    clock = [1000.0]
    a = App(now=lambda: clock[0], wall=lambda: 5000.0 + clock[0], options=options, persist=False,
            lister=lambda: {n: (int(v * MB), 5000.0 + clock[0]) for n, v in script(clock[0] - 1000.0).items()})
    a.hint_until = 0

    def run(until):
        while clock[0] - 1000.0 < until:
            a.scan()
            clock[0] += 1.0
        clock[0] = 1000.0 + until
        return a
    return a, clock, run

def story(s):
    """Invented downloads: a video that finishes at 16 s, and a slower disk image."""
    files = {"holiday photos.zip": 812}
    if s >= 1:
        if s < 16:
            files["sample video.mp4.crdownload"] = 40 + 12.4 * min(s, 16) + (3 if int(s) % 3 == 0 else 0)
        else:
            files["sample video.mp4"] = 40 + 12.4 * 16
    if s >= 4:
        files["linux demo.iso.part"] = 300 + 6.8 * (min(s, 60) - 4)
    return files

def earlier(a):
    """Invented older entries, so that the recent list in the pictures is not nearly empty."""
    a.tracker.done = a.tracker.done + [{"name": "user manual.pdf", "size": 4 * MB, "at": 0.0, "kind": "done"},
                                       {"name": "team photo.jpg", "size": 7 * MB, "at": 0.0, "kind": "done"}]

def previews():
    a, _, run = sample_app(story)
    run(9)
    one = a.snapshot()
    run(17)
    done = a.snapshot()
    earlier(a)
    a.on_key("F15")
    a.hint_until = 0
    lst = a.snapshot()
    return [("1_downloading.png", one), ("2_done.png", done), ("3_recent.png", lst)]

def demo():
    a, _, run = sample_app(story)
    frames = []
    for i, when in enumerate((1, 3, 4, 5, 6, 7, 8, 9, 10, 12, 16, 17, 18, 25, 26, 27, 28, 29, 30, 31)):
        run(when)
        if i == 16:
            earlier(a)
        if i in (16, 18):                                        # a look at the recent list, then back to the belt
            a.on_key("F15")
        frames.append(dict(a.snapshot(), hint=False))
    return frames

def sim():
    ok = [True]
    def check(name, got, want):
        if got != want:
            ok[0] = False
            print("downloads sim FAIL %s: got %r want %r" % (name, got, want))
    check("partial names", [is_partial(n) for n in ("a.crdownload", "b.MP4.PART", "c.zip")], [True, True, False])
    check("stem", stem("movie.mp4.part"), "movie.mp4")
    check("sizes", [size_text(n) for n in (0, 1536, 5 * MB, 123 * MB, 1500 * MB)],
          ["0 KB", "2 KB", "5.00 MB", "123 MB", "1.46 GB"])
    check("clock", [clock_text(5), clock_text(3725)], ["0:05", "1:02:05"])

    def run(steps):
        tr, out = Tracker(), []
        for i, files in enumerate(steps):
            out += tr.update(float(i), 100.0 + i, {n: (s, 100.0 + i) for n, s in files.items()})
        return tr, out
    tr, fin = run([{"old.zip": 9}, {"old.zip": 9, "x.iso.crdownload": 100}, {"old.zip": 9, "x.iso.crdownload": 300},
                   {"old.zip": 9, "x.iso.crdownload": 500}])
    it = tr.items(3.0)[0]
    check("growing", (it["name"], it["st"], it["speed"]), ("x.iso.crdownload", "down", 200.0))
    check("stalled", tr.items(20.0)[0]["st"], "stall")
    check("nothing done yet", fin, [])
    tr.update(4.0, 104.0, {"old.zip": (9, 0), "x.iso": (600, 104.0)})
    check("renamed to final = done", [(d["name"], d["kind"]) for d in tr.done], [("x.iso", "done")])
    check("nothing left", tr.items(4.0), [])
    tr, fin = run([{}, {"a.tmp": 10}, {"a.tmp": 50}, {"Unconfirmed 1.crdownload": 80}, {"Unconfirmed 1.crdownload": 90},
                   {"setup.exe": 90}])
    check("tmp -> crdownload -> final", [(d["name"], d["kind"]) for d in fin], [("setup.exe", "done")])
    tr, fin = run([{}, {"v.mp4": 0, "v.mp4.part": 10}, {"v.mp4": 0, "v.mp4.part": 80}, {"v.mp4": 85}])
    check("firefox style", [(d["name"], d["size"]) for d in fin], [("v.mp4", 85)])
    check("and it is not listed twice", tr.items(3.0), [])
    tr, fin = run([{"keep.txt": 5}, {"keep.txt": 5, "c.part": 10}, {"keep.txt": 5, "c.part": 40}, {"keep.txt": 5}])
    check("cancelled is silent", (fin, tr.items(3.0)), ([], []))
    tr, fin = run([{"app.log": 900}, {"app.log": 900, "a.crdownload": 5}, {"app.log": 900, "a.crdownload": 6},
                   {"app.log": 901}])
    check("cancelled beside a growing file", fin, [])
    tr, fin = run([{}, {"a.crdownload": 5, "b.part": 700}, {"a.crdownload": 6, "b.part": 701}, {"b.part": 702}])
    check("cancelled beside another download", [(d["name"], d["speed"]) for d in tr.items(3.0)], [("b.part", 1.0)])
    tr, fin = run([{}, {"v.mp4": 0, "v.a1b2.mp4.part": 10}, {"v.mp4": 0, "v.a1b2.mp4.part": 80}, {"v.mp4": 85}])
    check("placeholder with a random part name", [d["name"] for d in fin], ["v.mp4"])
    tr, fin = run([{"log.txt": 1}, {"log.txt": 2}] + [{"log.txt": 3}] * 12)
    check("a plain file only stops", [d["kind"] for d in fin], ["stopped"])
    tr, fin = run([{"same.bin": 7}] * 4)
    check("unchanged files are ignored", (fin, tr.items(3.0)), ([], []))

    a, clock, go = sample_app(story)
    go(9)
    s = a.snapshot()
    check("two files", (s["count"], s["files"][0]["st"], s["t"] > 0), (2, "down", True))
    a.on_key("F13")
    check("next file", a.snapshot()["sel"], 1)
    a.on_key("F14")
    check("previous file", a.snapshot()["sel"], 0)
    a.on_key("F15")
    check("list view", a.snapshot()["view"], "list")
    a.on_key("F15")
    go(17)
    check("finished shown", a.snapshot()["fresh"]["kind"], "done")
    h, _, go2 = sample_app(story, hide_names=True)
    go2(9)
    check("hidden names", h.snapshot()["files"][0]["name"], ("K", "MP4 FILE"))

    six, _, go3 = sample_app(lambda s: {"%s.part" % n: 100 * (i + 1) + s for i, n in enumerate("abcdef")})
    go3(3)
    seen = []
    for i in range(6):
        s = six.snapshot()
        seen.append((s["sel"], s["files"][0]["name"][1]))
        six.on_key("F13")
    check("every one of six files can be shown", seen, list(enumerate("ABCDEF")))

    def gone():
        raise OSError("no folder")
    b = App(now=lambda: 0.0, wall=lambda: 0.0, lister=gone, persist=False)
    b.scan()
    check("no folder", b.snapshot()["state"], "nofolder")
    check("real listing", sorted(Folder().scan(os.path.dirname(os.path.abspath(__file__)), time.time()))[:1] != [], True)
    check("chosen folder", downloads_folder(' "%s" ' % tempfile.gettempdir()), tempfile.gettempdir())
    check("keys are chords only", (all(0x7C <= k <= 0x7F for k in KEYS), QUIT_KEY), (True, False))
    empty = App(now=lambda: 0.0, lister=dict, persist=False)
    snaps = [empty.snapshot(), b.snapshot()] + [p[1] for p in previews()] + demo()
    empty.scan()
    empty.view = "list"
    for snap in snaps + [empty.snapshot()]:
        cv = render(snap)
        for x in (0, X0 - 1, X1 + 1, W - 1):
            if any(cv.px[(y * W + x) * 3 + k] for y in range(H) for k in range(3)):
                check("safe area column %d" % x, "drawn", "black")
                break
    print("downloads sim: %s" % ("ok" if ok[0] else "FAIL"))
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
