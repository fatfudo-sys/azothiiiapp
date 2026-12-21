"""ROG AZOTH II sundial.

A simulated stone sundial that tells your PC's time: a tilted round dial with Roman numerals around the rim, a
raised triangular gnomon and a dark shadow whose direction and length follow the sun for the latitude you set.
It is an idealised drawing, not a real sundial in real sunlight: the shadow shows the clock of this PC. In "clock time"
mode the shadow points exactly at the numeral of the hour; "true solar" adds the longitude and equation-of-time
correction. Between sunset and sunrise the shadow is gone and a night dial with a moon shows the time.
Keys (hold INS; only INS chords are swallowed, normal typing is untouched):
  INS style (STONE / BRONZE / NIGHT-BLUE)   INS+LEFT / INS+RIGHT shown time -1 h / +1 h   INS+ENTER back to now
  INS+ESC quit   Spare keys: F9 style   F10 -1 h   F11 +1 h   F12 quit
Latitude, longitude, mode, style, digital time, 12/24 h and per-second shadow are options on the store page.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, datetime, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "sundial"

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
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13"}       # F13 is a chord-only name (INS+ENTER)
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+LEFT": "F10", "INS+RIGHT": "F11", "INS+ENTER": "F13", "INS+BACKSPACE": None}

STYLES = ("stone", "bronze", "night-blue")
STYLE_NAME = {"stone": "STONE", "bronze": "BRONZE", "night-blue": "NIGHT-BLUE"}
DEFAULTS = {"lat": 25.0, "lon": 121.5, "mode": "clock", "style": "stone", "show_digital": True, "time_format": 24,
            "seconds_sweep": False}
OPT_EVERY = 3.0                      # the store page's options are read again this often
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
ROMAN = ("XII", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI")

# dial geometry on the screen: an ellipse (a round dial seen at an angle, about 3:2), its thickness below it
DCY, RX, RY, LIP = 44, 55.0, 31.0, 3
R_IN, R_NUM, R_RIM = 0.66, 0.805, 0.93          # inner disc, numeral ring, rim band (share of the radius)
GN_LEN, GN_LIFT, GN_LEAN = 0.42, 13.0, 10.0      # gnomon: base length (share of the radius), height and lean in pixels
SH_MIN, SH_MAX = 0.30, 0.80                     # shadow length (share of the radius): short at noon, long at dawn

# colours per style: face (inner disc), ring (numeral ring), rim, outline, ink (numerals), line (hour lines), lip (side),
# shadow, fin (gnomon face), hot (the numeral the shadow points at), acc (accent of the text)
PAL = {
    "stone": dict(face=(188, 184, 176), ring=(168, 164, 156), rim=(212, 208, 200), outline=(52, 50, 48), ink=(54, 52, 50),
                  line=(78, 76, 72), lip=(118, 114, 108), shadow=(12, 12, 16), fin=(226, 222, 214), hot=(184, 40, 30),
                  acc=SYS_TEAL),
    "bronze": dict(face=(170, 124, 70), ring=(148, 106, 58), rim=(204, 158, 92), outline=(48, 30, 14), ink=(46, 28, 12),
                   line=(70, 44, 20), lip=(100, 68, 34), shadow=(20, 10, 4), fin=(220, 176, 108), hot=(150, 24, 16),
                   acc=SYS_ORANGE),
    "night-blue": dict(face=(76, 100, 150), ring=(62, 84, 130), rim=(118, 142, 198), outline=(12, 18, 40),
                       ink=(226, 234, 255), line=(206, 220, 255), lip=(36, 48, 88), shadow=(4, 6, 20), fin=(160, 182, 232),
                       hot=(255, 214, 10), acc=SYS_CYAN),
}
NIGHT = dict(face=(26, 36, 70), ring=(20, 28, 56), rim=(54, 68, 112), outline=(6, 8, 20), ink=(132, 150, 214),
             line=(86, 104, 168), lip=(12, 16, 34), shadow=(2, 3, 10), fin=(74, 90, 136), hot=(255, 214, 10), acc=SYS_INDIGO)

# ---------------------------------------------------------------- the astronomy
def day_of_year(dt):
    return dt.timetuple().tm_yday

def declination(n):
    """Sun's declination in degrees on day of year n (the usual cosine approximation, good to about half a degree)."""
    return 23.44 * math.sin(math.radians(360.0 / 365.0 * (284 + n)))

def eot_minutes(n):
    """Equation of time in minutes (sundial time minus clock time): -14 in mid February, +16 in early November."""
    b = math.radians(360.0 / 364.0 * (n - 81))
    return 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)

def shadow_angle(lat, hour_angle):
    """Direction of the shadow on a horizontal dial in degrees clockwise from the top (north): tan = sin(lat) tan(H).
    atan2 keeps the right quadrant after +-90 degrees. A negative latitude mirrors the dial."""
    s = math.sin(math.radians(lat))
    h = math.radians(hour_angle)
    return math.degrees(math.atan2(s * math.sin(h), math.cos(h)))

def day_span(lat, n):
    """(sunrise, sunset) in solar hours on day n, or ("night", None) in polar night and ("day", None) in midnight sun."""
    c = -math.tan(math.radians(lat)) * math.tan(math.radians(declination(n)))
    if c >= 1.0:
        return "night", None
    if c <= -1.0:
        return "day", None
    h0 = math.degrees(math.acos(c)) / 15.0
    return 12.0 - h0, 12.0 + h0

def solar_hour(dt, mode, lon):
    """Hour of the day (0..24) that the dial shows. "clock": the PC's clock itself, i.e. noon is 12:00. "solar": local
    solar time = clock + longitude correction against the time-zone meridian + equation of time."""
    h = dt.hour + dt.minute / 60.0 + dt.second / 3600.0
    if mode == "solar":
        off = dt.utcoffset()
        meridian = (off.total_seconds() / 3600.0 * 15.0) if off is not None else lon
        h += (4.0 * (lon - meridian) + eot_minutes(day_of_year(dt))) / 60.0
    return h % 24.0

def shadow_len(sin_alt):
    """Shadow length as a share of the dial radius: short when the sun is high, long (never past the numerals) when low."""
    if sin_alt <= 0:
        return SH_MAX
    c = math.sqrt(max(0.0, 1 - sin_alt * sin_alt)) / sin_alt
    return SH_MIN + (SH_MAX - SH_MIN) * c / (c + 0.8)

def sun(dt, lat, lon, mode):
    """Everything the picture needs for one moment: shadow angle and length, whether the sun is up, hour angle."""
    h = solar_hour(dt, mode, lon)
    ha = (15.0 * (h - 12.0) + 180.0) % 360.0 - 180.0
    dec = math.radians(declination(day_of_year(dt)))
    la = math.radians(lat)
    sa = math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(math.radians(ha))
    return dict(theta=shadow_angle(lat, ha), d=shadow_len(sa), night=sa <= 0.0, ha=ha, alt=math.degrees(math.asin(sa)),
                solar=h)

def slot_angle(h, lat):
    """Where the numeral of hour h (0..23) sits on the rim: exactly where the shadow points at that solar hour."""
    return shadow_angle(lat, 15.0 * (h - 12))

def hit_hour(theta, lat, tol=3.0):
    """The hour (0..23) whose line the shadow lies on, within tol degrees, else None."""
    best = min(range(24), key=lambda h: abs((slot_angle(h, lat) - theta + 180.0) % 360.0 - 180.0))
    err = abs((slot_angle(best, lat) - theta + 180.0) % 360.0 - 180.0)
    return best if err <= tol else None

# ---------------------------------------------------------------- the app
def real_clock():
    return datetime.datetime.now().astimezone()

def clean(o):
    """Options from the store page, forced into range."""
    out = dict(DEFAULTS)
    try:
        out["lat"] = max(-90.0, min(90.0, float(o.get("lat", 25.0))))
        out["lon"] = max(-180.0, min(180.0, float(o.get("lon", 121.5))))
    except (TypeError, ValueError):
        pass
    out["mode"] = o.get("mode") if o.get("mode") in ("clock", "solar") else "clock"
    out["style"] = o.get("style") if o.get("style") in STYLES else "stone"
    out["show_digital"] = bool(o.get("show_digital", True))
    out["time_format"] = 12 if o.get("time_format") in (12, "12") else 24
    out["seconds_sweep"] = bool(o.get("seconds_sweep", False))
    return out

class App:
    def __init__(self, clock=real_clock, mono=time.monotonic, options=None, persist=True, style=None, off=0):
        self.clock, self.mono, self.persist = clock, mono, persist
        self.get_options = options or (load_options if persist else dict)
        self.opt = clean(self.get_options(DEFAULTS))
        self.seen_style = self.opt["style"]
        saved = load_settings({"style": ""}) if persist else {"style": ""}
        self.style = style or (saved["style"] if saved["style"] in STYLES else self.opt["style"])
        self.off = off
        self.next_opt = self.mono() + OPT_EVERY
        self.hint_until = self.mono() + 8 if persist else 0
    def start(self): pass
    def stop(self): pass
    def _save(self):
        if self.persist:
            save_settings({"style": self.style})
    def on_key(self, key):
        if key == "F9":
            self.style = STYLES[(STYLES.index(self.style) + 1) % len(STYLES)]
            self._save()
        elif key == "F10":
            self.off = (self.off - 1 + 12) % 25 - 12
        elif key == "F11":
            self.off = (self.off + 1 + 12) % 25 - 12
        elif key == "F13":
            self.off = 0
        self.hint_until = self.mono() + 6
    def snapshot(self):
        now = self.mono()
        if now >= self.next_opt:
            self.next_opt = now + OPT_EVERY
            new = clean(self.get_options(DEFAULTS))
            if new["style"] != self.seen_style:                # the store page's style wins when it changes
                self.seen_style, self.style = new["style"], new["style"]
            self.opt = new
        o = self.opt
        dt = self.clock() + datetime.timedelta(hours=self.off)
        if not o["seconds_sweep"]:
            dt = dt.replace(second=0, microsecond=0)
        sv = sun(dt, o["lat"], o["lon"], o["mode"])
        if o["time_format"] == 24:
            hm = "%02d:%02d" % (dt.hour, dt.minute) + (":%02d" % dt.second if o["seconds_sweep"] else "")
        else:
            hm = "%d:%02d" % (dt.hour % 12 or 12, dt.minute) + (":%02d" % dt.second if o["seconds_sweep"] else "")
            hm += " AM" if dt.hour < 12 else " PM"
        return dict(style=self.style, night=sv["night"], theta=round(sv["theta"] * 4) / 4.0, d=round(sv["d"], 2),
                    lat=round(o["lat"], 1), hm=hm, date="%s %d %s" % (DAYS[dt.weekday()], dt.day, MONTHS[dt.month - 1]),
                    digital=o["show_digital"], off=self.off, hint=now < self.hint_until)

# ---------------------------------------------------------------- drawing
def _mul(c, f):
    return tuple(max(0, min(255, int(v * f))) for v in c)

def _noise(x, y):
    n = (x * 73856093 ^ y * 19349663) & 0xFFFF
    return ((n * 2654435761) >> 8 & 255) / 255.0

def _ecov(x, y, dy=0):
    """Coverage of pixel (x, y) by the dial ellipse (moved down dy pixels): smooth edge."""
    u, v = (x + 0.5 - CX) / RX, (y + 0.5 - DCY - dy) / RY
    r = math.sqrt(u * u + v * v)
    if r < 0.001:
        return 1.0
    g = math.sqrt((u / RX) ** 2 + (v / RY) ** 2) / r
    return _cov((1.0 - r) / g)

def _pt(r, theta, dz=0.0):
    t = math.radians(theta)
    return (CX + r * math.sin(t) * RX, DCY - r * math.cos(t) * RY - dz)

def _ellipse(cv, r, t, c, a=1.0):
    cv.polyline([_pt(r, 360.0 * i / 48) for i in range(49)], t, c, a)

def _tri(cv, pts, c, a, clip=False, ss=3):
    """Filled triangle with smooth edges (supersampled); clip=True keeps it inside the dial."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    (ax, ay), (bx, by), (cx_, cy_) = pts
    den = (by - cy_) * (ax - cx_) + (cx_ - bx) * (ay - cy_)
    if abs(den) < 1e-6:
        return
    for y in range(int(min(ys)) - 1, int(max(ys)) + 2):
        for x in range(int(min(xs)) - 1, int(max(xs)) + 2):
            n = 0
            for j in range(ss):
                py = y + (j + 0.5) / ss
                for i in range(ss):
                    px = x + (i + 0.5) / ss
                    w1 = ((by - cy_) * (px - cx_) + (cx_ - bx) * (py - cy_)) / den
                    w2 = ((cy_ - ay) * (px - cx_) + (ax - cx_) * (py - cy_)) / den
                    if w1 >= 0 and w2 >= 0 and w1 + w2 <= 1:
                        n += 1
            if n:
                cv.blend(x, y, c, a * n / float(ss * ss) * (_ecov(x, y) if clip else 1.0))

_layouts = {}

def layout(lat):
    """Numerals around the rim: [(hour, x, y, text)]; crowded hours (near noon) are dropped, most important first."""
    key = round(lat, 1)
    if key in _layouts:
        return _layouts[key]
    order = [12, 6, 18, 9, 15, 8, 10, 14, 16, 7, 17, 11, 13, 0, 3, 21, 2, 4, 5, 19, 20, 22, 1, 23]
    boxes, out = [], []
    for h in order:
        txt = ROMAN[h % 12]
        w = smooth_width(txt, 7, 0.17)
        x, y = _pt(R_NUM, slot_angle(h, lat))
        box = (x - w / 2.0 - 1.5, y - 4.5, w + 3.0, 9.0)
        if any(box[0] < b[0] + b[2] and b[0] < box[0] + box[2] and box[1] < b[1] + b[3] and b[1] < box[1] + box[3]
               for b in boxes):
            continue
        boxes.append(box)
        out.append((h, x - w / 2.0, y - 3.5, txt))
    _layouts[key] = out
    return out

def draw_dial(cv, s, P, night):
    # stone, lip below it, speckled like engraved stone
    for y in range(DCY - int(RY) - 2, DCY + int(RY) + LIP + 3):
        for x in range(CX - int(RX) - 2, CX + int(RX) + 3):
            cm = _ecov(x, y)
            cl = _ecov(x, y, LIP)
            if cm <= 0 and cl <= 0:
                continue
            u, v = (x + 0.5 - CX) / RX, (y + 0.5 - DCY) / RY
            r = math.sqrt(u * u + v * v)
            n = _noise(x, y)
            if cm < 1.0 and cl > 0:
                cv.blend(x, y, _mul(P["lip"], 0.8 + 0.4 * n - 0.25 * max(0.0, v)), cl)
            if cm > 0:
                base = P["face"] if r < R_IN else P["ring"] if r < R_RIM else P["rim"]
                f = 1.0 - 0.10 * (u * 0.7 + v * 0.5) + (n - 0.5) * 0.20
                if n > 0.94:
                    f *= 0.74
                cv.blend(x, y, _mul(base, f), cm)
    # engraved rings
    _ellipse(cv, 0.996, 1.3, P["outline"])
    _ellipse(cv, R_RIM, 1.0, P["outline"], 0.8)
    _ellipse(cv, R_IN, 1.0, P["line"], 0.8)
    _ellipse(cv, 0.40, 0.8, P["line"], 0.28)
    _ellipse(cv, 0.24, 0.8, P["line"], 0.28)
    lat = s["lat"]
    for h in range(24):                                     # hour lines: day hours strong, night hours faint
        th = slot_angle(h, lat)
        day = 5 <= h <= 19
        cv.polyline([_pt(0.10, th), _pt(R_IN, th)], 1.25 if h == 12 else 0.95, P["line"], (0.85 if day else 0.25))
    hot = None if night or s["theta"] is None else hit_hour(s["theta"], lat)
    for h, x, y, txt in layout(lat):
        col = P["hot"] if h == hot else P["ink"] if 5 <= h <= 19 else tuple((p + q) // 2 for p, q in zip(P["ink"], P["ring"]))
        draw_smooth(cv, txt, x, int(round(y)), 7, col, 0.19 if h == hot else 0.17)
    if not night:
        a, b = _pt(0, 0), _pt(GN_LEN, 0)
        t = math.radians(s["theta"])
        d = s["d"]
        tip = (CX + d * math.sin(t) * RX, DCY - d * math.cos(t) * RY)
        _tri(cv, [a, b, tip], P["shadow"], 0.92, True)
        cv.polyline([a, tip], 2.4, P["shadow"], 0.92)
    # the gnomon: a raised triangular fin standing on the dial centre
    a, b = (CX + 1.5, DCY), (CX + 1.5, DCY - GN_LEN * RY)
    c = (b[0] + GN_LEAN, b[1] - GN_LIFT)
    _tri(cv, [(a[0] + 2.5, a[1]), (b[0] + 2.5, b[1]), (c[0] + 2.5, c[1])], _mul(P["fin"], 0.55), 1.0)    # the fin's thickness
    _tri(cv, [a, b, c], P["fin"], 1.0)
    cv.polyline([a, b, c, a], 1.0, P["outline"], 0.95)
    cv.polyline([(a[0] + 2.5, a[1]), (c[0] + 2.5, c[1]), (b[0] + 2.5, b[1])], 0.8, P["outline"], 0.7)
    cv.polyline([(a[0] + 1.2, a[1] - 1.5), (c[0] - 0.6, c[1] + 1.0)], 0.8, _mul(P["fin"], 1.15), 0.9)
    cv.dot(CX, DCY, 2.2, P["outline"])
    cv.dot(CX, DCY - 0.5, 1.2, P["fin"])

STARS = []
def _stars():
    if not STARS:
        seed = 12345
        while len(STARS) < 18:
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            x = 21 + (seed >> 8) % 119
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            y = 11 + (seed >> 8) % 66
            u, v = (x - CX) / RX, (y - DCY) / RY
            if u * u + v * v > 1.25 and (y > 12 or x < 60):
                STARS.append((x, y, 0.35 + (seed >> 5) % 5 / 8.0))
    return STARS

def footer_pill(cv, text, color):
    w = smooth_width(text, 7, 0.15)
    cv.rrect(CX - w // 2 - 5, 76, w + 10, 10, 5, (0, 0, 0), 0.85)
    csmooth(cv, text, 77, 7, color, 0.15)

def render(s):
    cv = Canvas()
    night = s["night"]
    P = NIGHT if night else PAL[s["style"]]
    if night:
        for x, y, b in _stars():
            cv.blend(x, y, (220, 228, 255), b)
        cv.dot(127, 23, 5.2, (244, 238, 205))                 # a crescent moon in the dark corner
        cv.dot(124.6, 21.4, 4.6, (0, 0, 0))
    draw_dial(cv, s, P, night)
    acc = PAL[s["style"]]["acc"]
    if night:                                                 # the time in small text on the dial
        w = smooth_width(s["hm"], 9, 0.16)
        cv.rrect(CX - w // 2 - 4, DCY + 6, w + 8, 14, 5, (10, 14, 30), 0.82)
        csmooth(cv, s["hm"], DCY + 8, 9, LABEL, 0.16)
        draw_smooth(cv, s["date"], L, 3, 7, LABEL2, 0.15)
        rsmooth(cv, "NO SHADOW", R, 3, 7, GRAY1, 0.15)
    elif s["digital"]:
        size = 8 if smooth_width(s["hm"], 8, 0.17) + smooth_width(s["date"], 8, 0.14) < 112 else 7
        draw_smooth(cv, s["hm"], L, 2, size, acc, 0.17)
        rsmooth(cv, s["date"], R, 2, size, LABEL2, 0.14)
    parts = []
    if s["off"]:
        parts.append("OFFSET %+dH" % s["off"])
    if s["hint"]:
        parts.append("INS+ENTER NOW" if s["off"] else "INS STYLE  INS+< > 1H")
    if parts:
        text = "  ".join(parts)
        while smooth_width(text, 7, 0.15) > R - L and len(parts) > 1:
            parts.pop()
            text = "  ".join(parts)
        footer_pill(cv, text, SYS_ORANGE if s["off"] else LABEL2)
    return cv

# ---------------------------------------------------------------- previews and checks
def fixed(y, mo, d, h, mi, tz=8):
    t = datetime.datetime(y, mo, d, h, mi, tzinfo=datetime.timezone(datetime.timedelta(hours=tz)))
    return lambda: t

def previews():
    out = []
    for name, args, kw in (("1_morning.png", (2026, 4, 12, 7, 40), {}),
                           ("2_noon.png", (2026, 4, 12, 12, 0), {"style": "bronze"}),
                           ("3_night.png", (2026, 4, 12, 12, 15), {"style": "night-blue", "off": 10})):
        a = App(fixed(*args), lambda: 0.0, dict, False, **kw)
        out.append((name, a.snapshot()))
    return out

def sim():
    bad = []
    def check(name, got, want):
        ok = (abs(got - want) < 1e-6) if isinstance(want, float) else got == want
        if not ok:
            bad.append(name)
            print("FAIL", name, "got", got, "want", want)
    def near(name, got, want, tol):
        if abs(got - want) > tol:
            bad.append(name)
            print("FAIL", name, "got", got, "want", want, "+-", tol)
    # the formula: noon points north, morning and afternoon are mirror images, 6 o'clock is due west / east
    check("noon is north", shadow_angle(25, 0), 0.0)
    check("symmetry", all(abs(shadow_angle(25, h) + shadow_angle(25, -h)) < 1e-9 for h in range(0, 180, 7)), True)
    near("6 am due west", shadow_angle(25, -90), -90.0, 1e-9)
    near("6 pm due east", shadow_angle(25, 90), 90.0, 1e-9)
    want = math.degrees(math.atan(math.sin(math.radians(25)) * math.tan(math.radians(15))))
    near("1 pm Taipei", shadow_angle(25, 15), want, 1e-9)
    check("shadow turns clockwise", all(shadow_angle(25, h) < shadow_angle(25, h + 5) for h in range(-90, 175, 5)), True)
    near("pole = hour angle", shadow_angle(90, 40), 40.0, 1e-9)
    eq = (shadow_angle(0, -45), shadow_angle(0, 45), shadow_angle(0, 120))
    check("equator is degenerate but finite", eq, (0.0, 0.0, 180.0))
    mirror = all(abs(shadow_angle(-33, h) + shadow_angle(33, h)) < 1e-9 for h in range(-170, 171, 10))
    check("south mirrors north", mirror, True)
    check("south noon still top", shadow_angle(-33, 0), 0.0)
    check("south afternoon turns counter-clockwise", shadow_angle(-33, 30) < 0 < shadow_angle(33, 30), True)
    # clock mode hits the right numeral for every hour, in both hemispheres
    for lat in (25.0, 45.0, -33.0, 64.0):
        for h in range(24):
            dt = datetime.datetime(2026, 3, 20, h, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
            sv = sun(dt, lat, 121.5, "clock")
            if hit_hour(sv["theta"], lat) != h:
                check("numeral for %d h at %g" % (h, lat), hit_hour(sv["theta"], lat), h)
    check("every numeral label is a roman numeral", {t for _, _, _, t in layout(25.0)} <= set(ROMAN), True)
    check("XII and VI are always labelled", {t for h, _, _, t in layout(25.0) if h in (12, 6, 18)}, {"XII", "VI"})
    check("no crash on odd latitudes", all(len(layout(la)) >= 2 for la in (0.0, 2.0, 89.0, -60.0)), True)
    # solar mode: longitude + equation of time are a modest correction
    tz = datetime.timezone(datetime.timedelta(hours=8))
    worst = 0.0
    for n in range(1, 366):
        dt = datetime.datetime(2026, 1, 1, 12, 0, tzinfo=tz) + datetime.timedelta(days=n - 1)
        worst = max(worst, abs(solar_hour(dt, "solar", 121.5) - 12.0) * 60)
    check("solar correction under 25 min all year", worst < 25.0, True)
    def corr(mo, d, lon, mode="solar"):
        return (solar_hour(datetime.datetime(2026, mo, d, 12, 0, tzinfo=tz), mode, lon) - 12) * 60
    near("Taipei 12:00 early Nov", corr(11, 3, 121.5), 16.4 + 6.0, 2.0)
    near("Taipei 12:00 mid Feb", corr(2, 11, 121.5), -14.2 + 6.0, 2.0)
    near("on the meridian only EoT", corr(6, 1, 120.0), eot_minutes(152), 1e-6)
    check("clock mode ignores longitude", corr(6, 1, 10.0, "clock"), 0.0)
    check("naive time works in solar mode", 0 <= solar_hour(datetime.datetime(2026, 6, 1, 12, 0), "solar", 121.5) < 24, True)
    # sunrise and sunset
    r, st = day_span(25.0, 355)
    near("Taipei winter day length h", st - r, 10.4, 0.5)
    r, st = day_span(25.0, 172)
    near("Taipei summer day length h", st - r, 13.6, 0.5)
    r, st = day_span(64.1, 172)
    check("Reykjavik midsummer: long day", 19.0 < st - r < 23.5, True)
    r, st = day_span(64.1, 355)
    check("Reykjavik midwinter: short day", 2.5 < st - r < 5.0, True)
    check("polar night", day_span(80.0, 355), ("night", None))
    check("midnight sun", day_span(80.0, 172), ("day", None))
    check("equator is 12 h", abs(day_span(0.0, 80)[1] - day_span(0.0, 80)[0] - 12.0) < 0.2, True)
    for lat, m, d in ((64.1, 6, 21), (64.1, 12, 21), (80.0, 12, 21), (80.0, 6, 21), (-33.0, 12, 21), (0.0, 3, 20),
                      (90.0, 6, 21)):
        for h in range(24):
            sv = sun(datetime.datetime(2026, m, d, h, 30, tzinfo=tz), lat, 20.0, "solar")
            if not (math.isfinite(sv["theta"]) and SH_MIN - 1e-9 <= sv["d"] <= SH_MAX + 1e-9):
                check("finite %g %d %d" % (lat, m, d), sv, "finite")
    def pol(mo, h):
        return sun(datetime.datetime(2026, mo, 21, h, 0, tzinfo=tz), 80.0, 0.0, "clock")["night"]
    check("polar night: always night", all(pol(12, h) for h in range(24)), True)
    check("midnight sun: never night", not any(pol(6, h) for h in range(24)), True)
    # night follows the computed sunrise and sunset
    def night(h, mi, mo=6, d=21):
        return sun(datetime.datetime(2026, mo, d, h, mi, tzinfo=tz), 25.0, 121.5, "clock")["night"]
    check("noon is day", night(12, 0), False)
    check("23:00 is night", night(23, 0), True)
    check("03:00 is night", night(3, 0), True)
    check("summer 18:30 still day", night(18, 30), False)
    check("summer 19:30 night", night(19, 30), True)
    check("winter 17:30 night", night(17, 30, 12, 21), True)
    check("winter 16:30 day", night(16, 30, 12, 21), False)
    n = day_of_year(datetime.date(2026, 6, 21))
    rise, setv = day_span(25.0, n)
    rh, rm, sh, sm = int(rise), int(rise % 1 * 60), int(setv), int(setv % 1 * 60)
    check("night flips at sunrise", (night(rh, rm - 1), night(rh, rm + 2)), (True, False))
    check("night flips at sunset", (night(sh, sm - 2), night(sh, sm + 1)), (False, True))
    # shadow length: short at noon, longer towards the evening and morning, symmetric, strictly increasing
    ds = [sun(datetime.datetime(2026, 4, 12, 12, 0, tzinfo=tz) + datetime.timedelta(minutes=m), 25.0, 121.5, "clock")["d"]
          for m in range(0, 300, 30)]
    check("length grows away from noon", all(a < b for a, b in zip(ds, ds[1:])), True)
    a = sun(datetime.datetime(2026, 4, 12, 9, 0, tzinfo=tz), 25.0, 121.5, "clock")["d"]
    b = sun(datetime.datetime(2026, 4, 12, 15, 0, tzinfo=tz), 25.0, 121.5, "clock")["d"]
    near("morning and afternoon equal", a, b, 1e-9)
    check("length in range", all(SH_MIN <= v <= SH_MAX for v in ds), True)
    check("dawn longer than noon", ds[-1] > ds[0] + 0.15, True)
    wd = sun(datetime.datetime(2026, 12, 21, 12, 0, tzinfo=tz), 25.0, 121.5, "clock")["d"]
    sd = sun(datetime.datetime(2026, 6, 21, 12, 0, tzinfo=tz), 25.0, 121.5, "clock")["d"]
    check("winter noon shadow longer than summer", wd > sd, True)
    # the app: keys, offset, style, options, snapshots
    clk = [fixed(2026, 4, 12, 10, 20)()]
    t = [100.0]
    opts = dict(DEFAULTS)
    a = App(lambda: clk[0], lambda: t[0], lambda d: dict(opts), False)
    s = a.snapshot()
    check("snapshot hm", s["hm"], "10:20")
    check("snapshot date", s["date"], "SUN 12 APR")
    check("no hint without persist", s["hint"], False)
    check("snapshot is plain data", all(isinstance(v, (str, int, float, bool)) for v in s.values()), True)
    a.on_key("F11")
    s = a.snapshot()
    check("INS+RIGHT +1 h", (s["off"], s["hm"], s["hint"]), (1, "11:20", True))
    a.on_key("F10"); a.on_key("F10")
    check("INS+LEFT x2", (a.snapshot()["off"], a.snapshot()["hm"]), (-1, "09:20"))
    a.on_key("F13")
    check("INS+ENTER resets", (a.snapshot()["off"], a.snapshot()["hm"]), (0, "10:20"))
    for _ in range(14):
        a.on_key("F11")
    check("offset wraps at 12", a.off, -11)
    a.on_key("F13")
    a.on_key("F10")
    clk[0] = fixed(2026, 4, 12, 0, 20)()
    check("offset crosses midnight", (a.snapshot()["hm"], a.snapshot()["date"]), ("23:20", "SAT 11 APR"))
    a.on_key("F13")
    check("style cycle", [(a.on_key("F9"), a.style)[1] for _ in range(4)], ["bronze", "night-blue", "stone", "bronze"])
    t[0] += 10
    opts.update(lat=-33.9, mode="solar", style="night-blue", time_format=12, seconds_sweep=True)
    clk[0] = fixed(2026, 4, 12, 15, 5)() + datetime.timedelta(seconds=9)
    s = a.snapshot()
    check("options apply within seconds", (s["lat"], s["hm"], s["style"]), (-33.9, "3:05:09 PM", "night-blue"))
    check("store page style wins when changed", a.style, "night-blue")
    opts.update(show_digital=False, lat=500, lon="x", mode="bad", style="nope", time_format=7)
    t[0] += 10
    s = a.snapshot()
    got = (s["lat"], s["digital"], a.opt["mode"], a.opt["time_format"])
    check("bad options fall back", got, (90.0, False, "clock", 24))
    opts.update(lat=25.0)
    t[0] += 10
    a.snapshot()
    keyset = set(KEYS.values())
    check("INS_KEYS names real keys", all(v is None or v in keyset for v in INS_KEYS.values()), True)
    # every state draws inside x 21..139
    def inside(cv):
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                return False
        return True
    ok, n = True, 0
    for style in STYLES:
        for lat in (25.0, -33.9, 64.1, 0.0, 80.0, 90.0):
            for h in (0, 4, 7, 12, 15, 18, 21):
                for mode in ("clock", "solar"):
                    o = dict(lat=lat, mode=mode, seconds_sweep=(h % 2 == 0))
                    b = App(fixed(2026, 6 if lat > 60 else 12, 21, h, 7), lambda: 0.0, lambda d: o, False, style=style,
                            off=(h % 5) - 2)
                    b.hint_until = 5.0 if h in (4, 12) else 0
                    cv = render(b.snapshot())
                    n += 1
                    if not inside(cv):
                        ok = False
                        print("outside the safe area:", style, lat, h, mode)
    check("every state inside the safe area (%d renders)" % n, ok, True)
    for name, snap in previews():
        check("preview inside " + name, inside(render(snap)), True)
    p = previews()
    check("preview states", (p[0][1]["night"], p[1][1]["night"], p[2][1]["night"]), (False, False, True))
    check("noon shadow points north", p[1][1]["theta"], 0.0)
    check("morning shadow points west and is longer", p[0][1]["theta"] < -30 and p[0][1]["d"] > p[1][1]["d"], True)
    check("offset shows in the night preview", p[2][1]["off"], 10)
    print("sundial sim:", "ok" if not bad else "FAILED " + ", ".join(bad))
    return not bad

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
