"""ROG AZOTH II Idle Cultivation (xiuxian).

An idle cultivation story that plays by itself on the keyboard screen. A cultivator (an original character, twenty
years old when each life begins) meditates on a peak, gathers cultivation, meets fortune and trouble, attempts
breakthroughs through nine realms and ages against a lifespan. When a life ends -- old age, a failed tribulation, a
lost duel, unruly qi -- the next one begins with a new name, spiritual root and background, keeping a little of the
past. Ascension is rare and takes many lives. Time away is made up when the app is opened again (8 hours at most).
Keys: the only input is INS. Typing is not swallowed and not looked at.
  INS tap sends a small random gift of fortune (three can be saved up)   INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
While INS is held, the keys pressed with it are kept from other programs.
Saved on this PC: the story so far. No network. Chinese text is drawn with a Windows font (GDI); where that is not
possible the screen is labelled in English.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, json, math, os, queue, random, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "xiuxian"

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
# Chinese text for apps: Windows' own font when running, a small embedded glyph table for previews and demo.
# A body that says `# uses: cjk` must also list base64 in `# imports:` (ctypes is already imported by the parts).
# ---------------------------------------------------------------- Chinese text (GDI)
def units(s):
    """The length GDI wants: UTF-16 units, so an emoji counts as two."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with English labels."""
    WB, HB = 192, 32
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
                                                                 ctypes.POINTER(wt.SIZE)]),
                              ("GdiFlush", wt.BOOL, [])):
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
    def raster(self, s, px):
        """(width, rows) of the text, `px` pixels to the em."""
        if px not in self.fonts:                       # weight 400, DEFAULT_CHARSET (1), ANTIALIASED_QUALITY (4)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, units(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, units(s))
        self.g.GdiFlush()                              # required before reading a DIB section's bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: previews and demo use it (no Windows).
    tools/appkit/glyphs.py writes the table into the body."""
    def __init__(self, table):
        self.t = table
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows, width = [""] * h, 0
        for ch in s:
            adv, rr = g.get(ch, (px // 2, ()))
            width += adv
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return width, tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                  # not Windows, or GDI refused: English labels
        return None

class Words:
    """Turns a (Chinese, English) pair into something render() can draw: ("R", width, rows, px) from the Windows
    font, cut to the height of a Chinese character, or ("S", english, px) for the kit typeface."""
    def __init__(self, text=None):
        self.text, self.ready = text, text is not None
        self.cache, self.boxes = {}, {}
    def _box(self, px):
        if px not in self.boxes:
            rows = self.text.raster("功", px)[1]
            ink = [i for i, r in enumerate(rows) if r.strip("0")]
            self.boxes[px] = (ink[0], ink[-1] + 2) if ink else (0, px + 2)
        return self.boxes[px]
    def __call__(self, zh, en, px):
        if not self.ready:
            self.text, self.ready = windows_text(), True
        if self.text is not None:
            try:
                if (zh, px) not in self.cache:
                    if len(self.cache) > 200:                # dialog lines and numbers come and go
                        self.cache.clear()
                    top, bottom = self._box(px)
                    w, rows = self.text.raster(zh, px)
                    self.cache[(zh, px)] = ("R", w, rows[top:bottom], px)
                return self.cache[(zh, px)]
            except Exception:
                self.text = None                             # GDI failed: English from now on
        return ("S", en, px)

def cjk_wrap(s, cols):
    """Split a Chinese line into pieces of at most `cols` full-width characters ("\n" forces a break).
    A closing mark never starts a piece."""
    out = []
    for part in s.split("\n"):
        line = ""
        for ch in part:
            if len(line) >= cols and ch not in "\uff0c\u3002\uff01\uff1f\u3001\uff1a\uff1b\uff09\u300d\u2026\uff5e~!?,.":
                out.append(line)
                line = ""
            line += ch
        out.append(line)
    return out

def cjk_draw(cv, item, x, y, color, align="c", a=1.0):
    """Draw what Words() returned: x is the centre ("c"), left ("l") or right ("r") edge, y the top."""
    if item[0] == "R":
        w, rows = item[1], item[2]
        x = x - w // 2 if align == "c" else x - w if align == "r" else x
        for j, row in enumerate(rows):
            for i, d in enumerate(row):
                if d != "0" and X0 <= x + i <= X1:
                    cv.blend(x + i, y + j, color, a * int(d, 16) / 15.0)
    else:
        size = max(7, item[2] - 4)
        w = smooth_width(item[1], size)
        x = x - w // 2 if align == "c" else x - w if align == "r" else x
        draw_smooth(cv, item[1], int(x), y, size, color)

def cjk_table(packed):
    """A GlyphText from the packed CJK_GLYPHS block of a body."""
    return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(packed))).decode("utf-8")))

# ---------------------------------------------------------------- visual styles (parts/viz.py, "# uses: viz")
# Distinct looks for the 160x86 screen: LCD, split flaps, neon, terminal, ink wash, blueprint, dials, charts, isometric
# blocks, skies, particles, comics, tickets, sprites. Pure functions of their arguments: anything that moves takes a time
# `t` in seconds (t = i * 0.5 gives the frames of a demo), so previews and demos come out the same every run.
# Backgrounds, particles and polygons stay inside the safe area X0..X1; call viz_clip(cv) after anything you push
# to an edge yourself. Render times in the docstrings: one typical call on the Linux build machine
# (`viz_gallery.py --times`; up to twice that when it is busy, and the first call of a text look builds its glyphs).
# Every name starts with viz_ / VIZ_ / _viz_ so that a body's own names never collide with these.

VIZ_W = X1 - X0 + 1                                           # width of the safe area

# ---- colour, noise and shape helpers
def viz_rand(i, seed=0):
    """A repeatable number in [0, 1) for (i, seed): the same on every run and every PC. Render: <0.1 ms."""
    h = (int(i) * 374761393 + int(seed) * 668265263 + 1013904223) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFFFF) / 16777216.0

def viz_noise(x, seed=0):
    """Smooth repeatable noise in [0, 1): viz_rand at whole numbers, eased in between. Render: <0.1 ms."""
    i = int(math.floor(x))
    f = x - i
    f = f * f * (3 - 2 * f)
    return viz_rand(i, seed) * (1 - f) + viz_rand(i + 1, seed) * f

def viz_mix(a, b, f):
    """The colour between a (f=0) and b (f=1). Render: <0.1 ms."""
    f = max(0.0, min(1.0, f))
    return (int(a[0] + (b[0] - a[0]) * f), int(a[1] + (b[1] - a[1]) * f), int(a[2] + (b[2] - a[2]) * f))

def viz_ramp(colors, f):
    """A colour at position f (0..1) along a list of colours. Render: <0.1 ms."""
    n = len(colors) - 1
    p = max(0.0, min(1.0, f)) * n
    i = min(int(p), n - 1) if n else 0
    return viz_mix(colors[i], colors[min(i + 1, n)], p - i)

def viz_clip(cv):
    """Blank the two strips beside the safe area (they are not part of the screen). Render: <0.1 ms."""
    cv.rect(0, 0, X0, H, BLACK)
    cv.rect(X1 + 1, 0, W - X1 - 1, H, BLACK)

def viz_vgrad(cv, colors, y=0, h=H, x=X0, w=VIZ_W):
    """Vertical gradient through a list of colours, top to bottom. Render: <0.1 ms."""
    for i in range(h):
        cv.rect(x, y + i, w, 1, viz_ramp(colors, i / max(1.0, h - 1.0)))

_viz_tables = {}
def viz_shade(cv, k, rows=range(H), x0=X0, x1=X1):
    """Multiply the brightness of whole pixel rows by k (0.6 = darker, 1.3 = lighter): scanlines, dimming. Render: <0.1 ms."""
    k = round(max(0.0, min(16.0, k)), 2)                      # steps of 0.01: an animated k cannot fill the cache for ever
    x0, x1 = max(0, x0), min(W - 1, x1)                       # or the slice would reach into the neighbouring lines
    if x1 < x0:
        return
    table = _viz_tables.get(k)
    if table is None:
        table = _viz_tables[k] = bytes(min(255, int(v * k)) for v in range(256))
    for y in rows:
        if 0 <= y < H:
            i, j = (y * W + x0) * 3, (y * W + x1 + 1) * 3
            cv.px[i:j] = cv.px[i:j].translate(table)

def viz_poly(cv, pts, color, a=1.0):
    """Filled polygon through (x, y) points (even-odd rule), smooth left and right edges, clipped to the safe
    area. Render: <0.1 ms."""
    if not pts:
        return
    ys, n = [p[1] for p in pts], len(pts)
    for yy in range(max(0, int(math.floor(min(ys)))), min(H, int(math.ceil(max(ys))))):
        cy, xs = yy + 0.5, []
        for i in range(n):
            (ax, ay), (bx, by) = pts[i], pts[(i + 1) % n]
            if ay <= cy < by or by <= cy < ay:
                xs.append(ax + (cy - ay) * (bx - ax) / float(by - ay))
        xs.sort()
        for xa, xb in zip(xs[::2], xs[1::2]):
            xa, xb = max(xa, float(X0)), min(xb, float(X1 + 1))
            if xb <= xa:
                continue
            ia, ib = int(math.ceil(xa)), int(math.floor(xb))
            if ia > ib:                                       # thinner than one pixel
                cv.blend(ib, yy, color, a * (xb - xa))
                continue
            if a >= 1:
                cv.rect(ia, yy, ib - ia, 1, color)
            else:
                for xx in range(ia, ib):
                    cv.blend(xx, yy, color, a)
            if ia > xa:
                cv.blend(ia - 1, yy, color, a * (ia - xa))
            if xb > ib:
                cv.blend(ib, yy, color, a * (xb - ib))

def _viz_px(cv, x, y, c, a=1.0):
    if X0 <= x <= X1:
        cv.blend(x, y, c, a)

def _viz_trim(s, max_w, size, weight):
    """s cut short until it is at most max_w pixels wide in the smooth typeface."""
    while s and smooth_width(s, size, weight) > max_w:
        s = s[:-1]
    return s

def viz_dash(cv, x0, y0, x1, y1, color, on=3, off=2):
    """Dashed straight line. Render: <0.1 ms."""
    n = max(abs(x1 - x0), abs(y1 - y0), 1)
    for i in range(n + 1):
        if i % (on + off) < on:
            _viz_px(cv, x0 + (x1 - x0) * i // n, y0 + (y1 - y0) * i // n, color)

# ---- seven-segment LCD / LED / VFD
VIZ_LCD = {"lcd": ((158, 174, 136), (22, 30, 18), (143, 159, 123)), "led": ((22, 4, 4), (255, 52, 36), (56, 11, 9)),
           "vfd": ((4, 20, 22), (110, 255, 226), (13, 52, 50)), "amber": ((24, 15, 2), (255, 178, 10), (58, 37, 5)),
           "ice": ((150, 196, 222), (10, 26, 48), (134, 180, 208))}       # theme -> (panel, lit, unlit)
_VIZ_SEG = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc", "7": "abc",
            "8": "abcdefg", "9": "abfgcd", "-": "g", " ": "", "A": "abcefg", "B": "cdefg", "C": "adef", "D": "bcdeg",
            "E": "adefg", "F": "aefg", "H": "bcefg", "L": "def", "N": "ceg", "O": "cdeg", "P": "abefg", "U": "bcdef"}

def _viz_lcd_metrics(h):
    return int(h * 0.56 + 0.5), max(2.0, h / 7.5), max(2, int(h / 10.0 + 0.5))   # digit width, stroke, gap

def viz_lcd_width(s, h=24):
    """Width in pixels of viz_lcd text. Render: <0.1 ms."""
    s = str(s)
    w, t, gap = _viz_lcd_metrics(h)
    return sum((int(t + 0.5) if ch in ":." else w) + gap for ch in s) - gap if s else 0

def viz_lcd(cv, s, x, y, h=24, theme="lcd", ghost=True, slant=0.08, blink=False):
    """Seven-segment readout (digits, ':' '.' '-' and A b C d E F H L n o P U) h pixels tall, unlit segments faintly
    visible like a real panel. x=None centres it (five characters fit up to h=38). theme is a key of VIZ_LCD;
    blink=True hides the colons. Returns the width. Draw the panel first with viz_lcd_panel. Render: 0.8 ms."""
    panel, lit, dim = VIZ_LCD[theme]
    w, t, gap = _viz_lcd_metrics(h)
    s = str(s)
    x = CX - viz_lcd_width(s, h) // 2 if x is None else x
    x0, half = x, t / 2.0
    def lean(px, py):
        return (px + (y + h / 2.0 - py) * slant, py)
    def horiz(cy, on):
        a, b = x + 0.6, x + w - 0.6
        viz_poly(cv, [lean(*p) for p in ((a, cy), (a + half, cy - half), (b - half, cy - half), (b, cy),
                                         (b - half, cy + half), (a + half, cy + half))], lit if on else dim)
    def vert(cx, a, b, on):
        a, b = a + 0.6, b - 0.6
        viz_poly(cv, [lean(*p) for p in ((cx, a), (cx + half, a + half), (cx + half, b - half), (cx, b),
                                         (cx - half, b - half), (cx - half, a + half))], lit if on else dim)
    for ch in s:
        if ch in ":.":
            r = int(t + 0.5)
            for py in ((h * 0.28, h * 0.66) if ch == ":" else (h - r,)):
                col = dim if (blink and ch == ":") else lit
                viz_poly(cv, [lean(*p) for p in ((x, y + py), (x + r, y + py), (x + r, y + py + r), (x, y + py + r))], col)
            x += r + gap
            continue
        on = _VIZ_SEG.get(ch.upper(), "")
        mid, top, bot, lx, rx = y + h / 2.0, y + half, y + h - half, x + half, x + w - half
        for name, cy in (("a", top), ("g", mid), ("d", bot)):
            if ghost or name in on:
                horiz(cy, name in on)
        for name, cx, a, b in (("f", lx, top, mid), ("b", rx, top, mid), ("e", lx, mid, bot), ("c", rx, mid, bot)):
            if ghost or name in on:
                vert(cx, a, b, name in on)
        x += w + gap
    return max(0, x - x0 - gap)

def viz_lcd_panel(cv, theme="lcd", x=X0 + 2, y=2, w=VIZ_W - 4, h=H - 4):
    """The glass an LCD sits in: bezel, panel colour, a soft reflection. Returns the lit colour. Render: 0.3 ms."""
    panel, lit, dim = VIZ_LCD[theme]
    cv.rrect(x, y, w, h, 7, GRAY5)
    cv.rrect(x + 2, y + 2, w - 4, h - 4, 5, panel)
    viz_shade(cv, 1.07, range(y + 3, y + h // 3), x + 4, x + w - 5)
    return lit

# ---- split-flap board and flip clock
def viz_flaps(cv, text, y, x=None, cw=None, ch=18, fg=LABEL, bg=(46, 46, 52), progress=1.0, seed=0):
    """One row of an airport split-flap board (up to 11 characters). progress < 1 is the board still turning: tiles
    settle from the left, the others show passing letters with a flap half way. Returns the tile width. Render: 0.4 ms."""
    text = str(text).upper()[:11]
    n = max(1, len(text))
    cw = cw or max(9, min(13, (VIZ_W + 1) // n - 1))
    x = CX - (n * (cw + 1) - 1) // 2 if x is None else x
    size = min(ch - 7, int(cw * 0.93))
    low = viz_mix(bg, BLACK, 0.28)
    for i, c in enumerate(text):
        tx = x + i * (cw + 1)
        turning = progress < (i + 1.0) / n
        if turning:
            c = "ABCDEFGHKNPRSTVXYZ0123456789"[int(viz_rand(i * 97 + int(progress * 60), seed) * 28)]
        cv.rrect(tx, y, cw, ch, 2, bg)
        cv.rect(tx, y + ch // 2, cw, ch - ch // 2 - 1, low)
        gw = smooth_width(c, size, 0.17)
        draw_smooth(cv, c, tx + (cw - gw) // 2, y + (ch - size) // 2, size, fg, 0.17)
        viz_shade(cv, 0.86, range(y + ch // 2, y + ch), tx, tx + cw - 1)
        for xx in range(tx, tx + cw):                         # the hinge: faint across the letter, black at the sides
            cv.blend(xx, y + ch // 2, BLACK, 1.0 if xx in (tx, tx + cw - 1) else 0.45)
        if turning:                                           # a leaf on its way down
            k = 2 + int(viz_rand(i + int(progress * 40), seed + 5) * (ch // 2 - 3))
            cv.rect(tx, y + ch // 2 - k, cw, k, viz_mix(bg, LABEL, 0.10))
            cv.rect(tx, y + ch // 2 - k, cw, 1, viz_mix(bg, LABEL, 0.4))
    return cw

def _viz_card(cv, x, y, w, h, text, fg, bg):
    cv.rrect(x, y, w, h, 6, bg)
    viz_shade(cv, 0.72, range(y + h // 2, y + h), x, x + w - 1)
    size = fit_size(text, w - 8, (36, 32, 28, 24, 20, 16), 0.17)
    draw_smooth(cv, text, x + (w - smooth_width(text, size, 0.17)) // 2, y + (h - size) // 2, size, fg, 0.17)
    viz_shade(cv, 0.86, range(y + h // 2, y + h), x, x + w - 1)

def viz_flip_card(cv, x, y, w, h, text, old=None, flip=1.0, fg=(238, 238, 232), bg=(48, 48, 54)):
    """One card of a flip clock. With old and 0 <= flip < 1 the leaf is falling from `old` to `text`: its top half
    folds down to the hinge, then the new bottom half opens. Render: 0.7 ms."""
    mid = y + h // 2
    if old is None or flip >= 1 or old == text:
        _viz_card(cv, x, y, w, h, text, fg, bg)
    else:
        new_cv, old_cv = Canvas(), Canvas()
        _viz_card(new_cv, x, y, w, h, text, fg, bg)
        _viz_card(old_cv, x, y, w, h, old, fg, bg)
        xa, xb = max(x, 0), min(x + w, W)                     # a card partly off the canvas is cut at its edge
        def copy(src, src_y, dst_y, k=1.0):
            if xa < xb and 0 <= src_y < H and 0 <= dst_y < H:
                i, j, n = (src_y * W + xa) * 3, (dst_y * W + xa) * 3, (xb - xa) * 3
                cv.px[j:j + n] = src.px[i:i + n]
                if k != 1.0:
                    viz_shade(cv, k, (dst_y,), xa, xb - 1)
        half = h // 2
        for yy in range(y, mid):
            copy(new_cv, yy, yy)
        for yy in range(mid, y + h):
            copy(old_cv, yy, yy)
        f = max(0.0, flip)
        if f < 0.5:                                           # old top half, squashed towards the hinge
            fh = int(half * (1 - 2 * f) + 0.5)
            for i in range(fh):
                copy(old_cv, y + i * half // fh, mid - fh + i, 1.0 - 0.5 * f)
            if fh:
                cv.rect(x + 2, mid - fh, w - 4, 1, viz_mix(bg, LABEL, 0.35))
        else:                                                 # new bottom half, opening below the hinge
            fh = int(half * (2 * f - 1) + 0.5)
            for i in range(fh):
                copy(new_cv, mid + i * (h - half) // fh, mid + i, 0.6 + 0.4 * f)
            if fh:
                cv.rect(x + 2, mid + fh - 1, w - 4, 1, viz_mix(bg, LABEL, 0.35))
    cv.rect(x, mid, w, 1, BLACK)
    for px in (x, x + w - 2):                                 # the axle pins
        cv.rect(px, mid - 3, 2, 7, BLACK)

def viz_flip_clock(cv, hh, mm, y=12, h=58, old=None, flip=1.0, fg=(238, 238, 232), bg=(48, 48, 54)):
    """Two big flip cards, hours and minutes (strings, or whole numbers shown with two digits). old=(hh, mm) with
    flip 0..1 animates the change. Render: 1.0 ms."""
    w = 55
    two = lambda v: "%02d" % v if isinstance(v, int) else v
    hh, mm, old = two(hh), two(mm), old and (two(old[0]), two(old[1]))
    for i, (text, x) in enumerate(((hh, X0 + 2), (mm, X1 - 1 - w))):
        viz_flip_card(cv, x, y, w, h, text, old[i] if old else None, flip, fg, bg)

# ---- neon tubes
def _viz_strokes(s, x, y, size, weight):
    """The centre lines of a string in the smooth typeface, as polylines."""
    out = []
    t = max(1.0, size * weight)
    k = size - t
    for ch in s:
        for pts in GLYPHS.get(ch, GLYPHS[" "])[1]:
            out.append([(x + t / 2.0 + px * k, y + t / 2.0 + py * k) for px, py in pts])
        x += _glyph(ch, size, weight)[0]
    return out

def viz_neon_path(cv, paths, color, width=1.8, glow=5.0, on=True):
    """Glowing tube along polylines (each a list of (x, y)); on=False is the tube switched off.
    Render: 3.8 ms."""
    near, hw = {}, width / 2.0
    glow = max(0.6, glow)                                     # glow=0: just the tube, with a soft edge
    reach = hw + (glow if on else 1.0)
    for pts in filter(None, paths):
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]) if len(pts) > 1 else [(pts[0], pts[0])]:
            dx, dy = x1 - x0, y1 - y0
            n = dx * dx + dy * dy
            for yy in range(max(0, int(min(y0, y1) - reach)), min(H, int(max(y0, y1) + reach) + 1)):
                for xx in range(max(X0, int(min(x0, x1) - reach)), min(X1, int(max(x0, x1) + reach)) + 1):
                    px, py = xx + 0.5 - x0, yy + 0.5 - y0
                    u = 0.0 if n == 0 else max(0.0, min(1.0, (px * dx + py * dy) / n))
                    d = ((px - u * dx) ** 2 + (py - u * dy) ** 2) ** 0.5
                    if d < near.get((xx, yy), reach):
                        near[(xx, yy)] = d
    hot, off = viz_mix(color, LABEL, 0.7), viz_mix(BLACK, color, 0.26)
    for (xx, yy), d in near.items():
        core = _cov(hw - d)
        if not on:
            cv.blend(xx, yy, off, core)
            continue
        f = 1.0 - max(0.0, d - hw) / glow
        cv.blend(xx, yy, color, 0.8 * f * f * f if core < 1 else 1.0)
        if core > 0:
            cv.blend(xx, yy, hot, core * _cov(hw - d * 1.5 + 0.3))

def viz_neon_text(cv, s, y, size, color, x=None, glow=5.0, on=True, weight=0.11):
    """Text as a neon sign, centred unless x is given. Returns (x, width). Render: 5.7 ms."""
    s = str(s)
    wd = smooth_width(s, size, weight)
    x = CX - wd // 2 if x is None else x
    viz_neon_path(cv, _viz_strokes(s, x, y, size, weight), color, max(1.4, size * weight * 0.85), glow, on)
    return x, wd

def viz_neon_frame(cv, x, y, w, h, color, r=8, glow=4.0, on=True):
    """A neon rounded rectangle. Render: 4.7 ms."""
    pts = []
    for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        pts += _arc(cx, cy, r, r, a0, a0 + 90, 4)
    viz_neon_path(cv, [pts + pts[:1]], color, 1.6, glow, on)

# ---- CRT terminal
def viz_scanlines(cv, k=0.62, step=2):
    """Darken every step-th row, like an old tube. Render: <0.1 ms."""
    viz_shade(cv, k, range(1, H, step))

def viz_crt(cv, lines, t=0.0, color=(70, 255, 120), cursor=True, typed=None):
    """A terminal: up to 7 lines of 18 characters in phosphor colour with bloom, a blinking cursor, scanlines and a
    bright band rolling down with t. typed = number of characters shown so far (a typing effect). Render: 1.0 ms."""
    cv.rect(X0, 0, VIZ_W, H, viz_mix(BLACK, color, 0.09))
    halo = viz_mix(BLACK, color, 0.34)
    left, shown, last = X0 + 6, int(typed) if typed is not None else 10 ** 6, (X0 + 6, 6)
    for i, line in enumerate(lines[:7]):
        line = str(line)
        s = line.upper()[:18][:max(0, shown)]
        shown -= len(line)
        y = 6 + i * 11
        draw_text(cv, s, left + 1, y, 1, halo)
        draw_text(cv, s, left, y + 1, 1, halo)
        draw_text(cv, s, left, y, 1, color)
        last = (left + len(s) * 6, y)
        if shown <= 0:
            break
    if cursor and int(t * 2) % 2 == 0:
        cv.rect(min(last[0], X1 - 7), last[1], 5, 7, color)
    viz_scanlines(cv, 0.6)
    band = int(t * 26) % (H + 30) - 15
    viz_shade(cv, 1.35, range(band, band + 7))
    for y, dx in enumerate((7, 4, 3, 2, 1, 1, 1)):            # the rounded corners of the tube
        for yy in (y, H - 1 - y):
            cv.rect(X0, yy, dx, 1, BLACK)
            cv.rect(X1 + 1 - dx, yy, dx, 1, BLACK)

# ---- paper and ink
def viz_paper(cv, tone=(236, 228, 208), seed=1):
    """Grainy paper over the safe area, with a few fibres. Render: 1.4 ms."""
    bank = []
    for k in range(12):
        row = bytearray()
        for i in range(VIZ_W):
            d = int(viz_rand(i + k * 500, seed) * 13) - 7
            row += bytes(max(0, min(255, tone[c] + d)) for c in (2, 1, 0))
        bank.append(bytes(row))
    for y in range(H):
        row = bank[int(viz_rand(y, seed + 1) * 12)]
        cut = int(viz_rand(y, seed + 2) * VIZ_W) * 3
        i = (y * W + X0) * 3
        cv.px[i:i + VIZ_W * 3] = row[cut:] + row[:cut]
    for k in range(26):
        x, y = X0 + int(viz_rand(k, seed + 3) * (VIZ_W - 4)), int(viz_rand(k, seed + 4) * H)
        for i in range(2 + int(viz_rand(k, seed + 5) * 3)):
            cv.blend(x + i, y, (120, 100, 70), 0.22)

def viz_inkwash(cv, t=0.0, seed=3, sun=True, birds=True):
    """Ink-wash mountains in three layers of mist, a red sun and drifting birds. Draw viz_paper first.
    Render: 6.3 ms."""
    if sun:
        cv.dot(X1 - 24, 17, 8.5, (198, 62, 42), 0.92)
    for n, (base, amp, ink, strength, fade, speed) in enumerate((
            (48, 30, (96, 112, 124), 0.62, 20, 0.4), (62, 27, (62, 72, 80), 0.80, 18, 0.8),
            (83, 24, (24, 28, 34), 0.94, 24, 1.4))):
        for x in range(X0, X1 + 1):
            p = x + t * speed
            v = 0.72 * viz_noise(p / 19.0, seed + n * 7) + 0.28 * viz_noise(p / 6.0, seed + n * 7 + 1)
            top = base - amp * v * v * 1.25
            y0 = int(top)
            cv.blend(x, y0, ink, strength * (1 - (top - y0)))
            for yy in range(y0 + 1, min(H, y0 + fade)):
                f = 1 - (yy - top) / fade
                cv.blend(x, yy, ink, strength * f * (0.86 + 0.28 * viz_rand(x * 131 + yy, seed)))
    if birds:
        for i in range(3):
            x = X0 + 44 + (int(viz_rand(i, seed + 9) * 40) + int(t * 4) + i * 9) % (VIZ_W - 52)
            y = 21 + i * 5 % 11
            up = (int(t * 2) + i) % 2
            cv.polyline([(x, y + up), (x + 3, y + 2), (x + 6, y + up)], 1.0, (40, 36, 34))

def viz_seal(cv, x, y, text, size=15, color=(178, 44, 32)):
    """A red name seal (chop) with one or two letters cut out of it. Render: 0.1 ms."""
    cv.rrect(x, y, size, size, 2, color)
    s = str(text)[:2]
    if len(s) == 1:                                           # one letter leaves room for the carved border
        cv.rframe(x + 2, y + 2, size - 4, size - 4, 1, (240, 228, 204), 1.0, 0.8)
    room = size - (6 if len(s) == 1 else 3)
    h = fit_size(s, room, tuple(range(max(5, size - 7), 4, -1)), 0.17)
    csmooth(cv, s, y + (size - h) // 2, h, (246, 236, 214), 0.17, x + size / 2.0)

# ---- blueprint
def viz_blueprint(cv, t=0.0, bg=(16, 50, 108), line=(170, 214, 255)):
    """Blueprint paper: fine and heavy grid lines, a frame, a cursor line sweeping with t. Render: 0.2 ms."""
    cv.rect(X0, 0, VIZ_W, H, bg)
    fine, heavy = viz_mix(bg, line, 0.13), viz_mix(bg, line, 0.30)
    for i, x in enumerate(range(X0 + 3, X1, 8)):
        cv.rect(x, 0, 1, H, heavy if i % 4 == 0 else fine)
    for i, y in enumerate(range(3, H, 8)):
        cv.rect(X0, y, VIZ_W, 1, heavy if i % 4 == 0 else fine)
    cv.frame(X0 + 2, 2, VIZ_W - 4, H - 4, viz_mix(bg, line, 0.75))
    if t:
        x = X0 + 3 + int(t * 14) % (VIZ_W - 6)
        viz_dash(cv, x, 3, x, H - 4, viz_mix(bg, line, 0.6), 2, 2)

def viz_dimension(cv, x0, x1, y, label="", color=(235, 244, 255)):
    """A drawing's dimension line with arrow heads, end ticks and its measure above. Render: <0.1 ms."""
    cv.rect(x0, y, x1 - x0 + 1, 1, color)
    for x, d in ((x0, 1), (x1, -1)):
        cv.rect(x, y - 3, 1, 7, color)
        for i in (1, 2, 3):
            cv.rect(x + d * i, y - i // 2 - (i > 2), 1, 1 + 2 * (i // 2 + (i > 2)), color)
    if label:
        ctext(cv, label, y - 9, 1, color, (x0 + x1 + 1) // 2)

# ---- analog dial
def viz_gauge(cv, cx, cy, r, frac, label="", unit="", lo=0, hi=100,
              zones=((0.6, SYS_GREEN), (0.85, SYS_ORANGE), (1.0, SYS_RED)), needle=LABEL):
    """A speedometer: 270 degree scale with coloured zones, ticks, end numbers, a tapered needle at frac (0..1) and a
    reading underneath (`label`, by default the value between lo and hi). r about 24..38. Render: 17 ms."""
    frac = max(0.0, min(1.0, frac))
    prev = 0.0
    for upto, col in zones:
        cv.ring(cx, cy, r, 3.0, viz_mix(BLACK, col, 0.95 if frac > prev else 0.35), 0.75 * (upto - prev) - 0.004,
                135 + 270 * prev)
        prev = upto
    for i in range(21):
        a = math.radians(135 + 13.5 * i)
        inner = r - (8 if i % 5 == 0 else 5)
        cv.polyline([(cx + inner * math.cos(a), cy + inner * math.sin(a)),
                     (cx + (r - 3) * math.cos(a), cy + (r - 3) * math.sin(a))], 1.0, LABEL2 if i % 5 == 0 else GRAY2)
    end = int(cy + r * 0.707)
    draw_big(cv, str(int(lo)), int(cx - r * 0.707) - 3, min(H - 6, end + 3), 1, LABEL3)
    draw_big(cv, str(int(hi)), int(cx + r * 0.707) - big_width(str(int(hi)), 1) + 4, min(H - 6, end + 3), 1, LABEL3)
    a = math.radians(135 + 270 * frac)
    c, s = math.cos(a), math.sin(a)
    viz_poly(cv, [(cx + (r - 6) * c, cy + (r - 6) * s), (cx - 2.6 * s, cy + 2.6 * c), (cx - 6 * c, cy - 6 * s),
                  (cx + 2.6 * s, cy - 2.6 * c)], SYS_RED if needle is None else needle)
    cv.polyline([(cx, cy), (cx + (r - 6) * c, cy + (r - 6) * s)], 1.2, SYS_RED)
    cv.dot(cx, cy, 3.6, GRAY3)
    cv.dot(cx, cy, 1.6, SYS_RED)
    text = str(label or int(round(lo + (hi - lo) * frac)))
    room = max(0, min(VIZ_W, 2 * min(cx - X0, X1 - cx)))      # what fits on the screen centred under the dial
    size = fit_size(text, int(r * 1.3), (13, 11, 9, 8), 0.17)
    text = _viz_trim(text, room, size, 0.17)
    ty = min(H - size - (8 if unit else 1), int(cy + r * 0.36))
    csmooth(cv, text, ty, size, LABEL, 0.17, cx)
    if unit:
        csmooth(cv, _viz_trim(str(unit), room, 6, 0.16), ty + size + 2, 6, LABEL2, 0.16, cx)

# ---- radar
def viz_radar(cv, cx, cy, r, t, blips=(), color=(48, 240, 110), speed=80.0):
    """A radar scope: rings, cross hairs, a sweep with its fading trail (speed degrees per second) and blips
    [(bearing in degrees from the top, distance 0..1; farther ones are left out)] that light up as the sweep passes.
    Render: 6.8 ms."""
    sweep = (t * speed) % 360.0
    bg, deg = viz_mix(BLACK, color, 0.10), 180.0 / math.pi
    for yy in range(max(0, cy - r), min(H, cy + r + 1)):
        for xx in range(max(X0, cx - r), min(X1, cx + r) + 1):
            dx, dy = xx + 0.5 - cx, yy + 0.5 - cy
            edge = _cov(r - (dx * dx + dy * dy) ** 0.5)
            if edge > 0:
                behind = (sweep - math.atan2(dx, -dy) * deg) % 360.0
                cv.blend(xx, yy, viz_mix(bg, color, 0.7 * (1 - behind / 100.0) ** 2) if behind < 100 else bg, edge)
    faint = viz_mix(BLACK, color, 0.42)
    for k in (1.0, 0.66, 0.33):
        cv.ring(cx, cy, r * k - 0.5, 1.0, faint)
    cv.rect(cx - r, cy, 2 * r, 1, faint)
    cv.rect(cx, cy - r, 1, 2 * r, faint)
    a = math.radians(sweep - 90)
    cv.polyline([(cx, cy), (cx + (r - 1) * math.cos(a), cy + (r - 1) * math.sin(a))], 1.4, viz_mix(color, LABEL, 0.4))
    for bearing, dist in blips:
        if not 0 <= dist <= 1:
            continue
        age = ((sweep - bearing) % 360.0) / 360.0
        a = math.radians(bearing - 90)
        x, y = cx + r * dist * math.cos(a), cy + r * dist * math.sin(a)
        cv.dot(x, y, 3.4, color, 0.35 * (1 - age))
        cv.dot(x, y, 1.8, viz_mix(color, LABEL, 0.7 * (1 - age)), max(0.22, 1 - age))
    viz_clip(cv)                                              # a blip at the rim of a big scope glows past it

# ---- rings, charts
def viz_rings(cv, values, cx=57, cy=43, r=33, thick=6, gap=1):
    """Concentric progress rings, outside in: values = [(fraction, colour), ...], at most 4. Render: 13 ms."""
    for i, (frac, col) in enumerate(values[:4]):
        rr = r - i * (thick + gap)
        cv.ring(cx, cy, rr, thick, viz_mix(BLACK, col, 0.22))
        cv.ring(cx, cy, rr, thick, col, frac)

VIZ_HEAT = {"green": (GRAY6, (14, 68, 41), (0, 109, 50), (38, 166, 65), (86, 230, 100)),
            "fire": (GRAY6, (90, 26, 12), (176, 50, 20), (255, 122, 26), (255, 214, 80)),
            "ice": (GRAY6, (18, 48, 90), (24, 96, 168), (60, 170, 230), (190, 236, 255)),
            "sakura": (GRAY6, (90, 34, 62), (160, 56, 104), (236, 106, 156), (255, 196, 216))}

def viz_heatmap(cv, cols, x, y, cell=6, gap=1, ramp="green", mark=None):
    """A grid of rounded cells, cols = list of columns, each a list of values 0..1 (None leaves a hole).
    mark=(column, row) gets a white outline. Render: 1.2 ms."""
    colors = VIZ_HEAT[ramp]
    for i, col in enumerate(cols):
        for j, v in enumerate(col):
            if v is not None:
                step = 0 if v <= 0 else min(4, 1 + int(v * 3.999))
                cv.rrect(x + i * (cell + gap), y + j * (cell + gap), cell, cell, 1.5, colors[step])
    if mark:
        cv.rframe(x + mark[0] * (cell + gap), y + mark[1] * (cell + gap), cell, cell, 1.5, LABEL)

def viz_area(cv, values, x, y, w, h, color=SYS_CYAN, lo=None, hi=None, grid=True, dot=True):
    """A smooth line chart with a fading fill underneath and the latest point marked. Render: 2.5 ms."""
    if len(values) < 2:
        return
    lo = min(values) if lo is None else lo
    hi = max(values) if hi is None else hi
    span = float(hi - lo) or 1.0
    pts = [(x + i * (w - 1.0) / (len(values) - 1), y + (h - 1) * (1 - max(0.0, min(1.0, (v - lo) / span))))
           for i, v in enumerate(values)]
    if grid:
        for k in (0, 1, 2):
            viz_dash(cv, x, y + k * (h - 1) // 2, x + w - 1, y + k * (h - 1) // 2, GRAY5, 1, 2)
    seg = 0
    for xx in range(x, x + w):
        while seg < len(pts) - 2 and xx + 0.5 > pts[seg + 1][0]:
            seg += 1
        (ax, ay), (bx, by) = pts[seg], pts[seg + 1]
        top = ay + (by - ay) * max(0.0, min(1.0, (xx - ax) / (bx - ax or 1.0)))
        for yy in range(int(top) + 1, y + h):
            cv.blend(xx, yy, color, 0.5 * (1 - (yy - top) / (y + h - top)) + 0.04)
    cv.polyline(pts, 1.6, color)
    if dot:
        cv.dot(pts[-1][0], pts[-1][1], 3.2, color, 0.45)
        cv.dot(pts[-1][0], pts[-1][1], 1.8, LABEL)
        viz_clip(cv)

def viz_bars(cv, values, x, y, w, h, color=SYS_BLUE, hi=None, labels=None, mark=None):
    """Column chart with rounded tops; mark = index to light up, labels = one short string per bar. Render: 0.4 ms."""
    n = len(values)
    if not n:
        return
    hi = float(hi or max(values) or 1)
    hi = hi if hi > 0 else 1.0                                # all negative: empty columns, not full ones
    step = w / float(n)
    bw = max(2, int(step) - 2)
    base = y + h - (8 if labels else 0)
    for i, v in enumerate(values):
        bx = x + int(i * step + (step - bw) / 2)
        bh = max(2, int((base - y) * max(0.0, min(1.0, v / hi)) + 0.5))
        col = color if mark is None or i == mark else viz_mix(BLACK, color, 0.45)
        cv.rrect(bx, base - bh, bw, bh, min(3, bw // 2), col)
        cv.rect(bx, base - min(bh, 2), bw, min(bh, 2), col)      # square at the foot
        if labels and i < len(labels):
            ctext(cv, str(labels[i]), base + 2, 1, LABEL if i == mark else LABEL3, bx + bw // 2)
    cv.rect(x, base, w, 1, GRAY4)

def viz_donut(cv, cx, cy, r, parts, thick=9):
    """A ring cut into shares: parts = [(value, colour), ...], clockwise from the top with thin gaps. Write the
    headline number in the hole yourself. Render: 2.6 ms."""
    if not parts:
        return
    total = float(sum(p[0] for p in parts)) or 1.0
    ends, acc = [], 0.0
    for v, col in parts:
        acc += v / total
        ends.append((acc, col))
    lim, mid = int(r + 2), r - thick / 2.0
    for yy in range(cy - lim, cy + lim + 1):
        for xx in range(cx - lim, cx + lim + 1):
            dx, dy = xx + 0.5 - cx, yy + 0.5 - cy
            d = (dx * dx + dy * dy) ** 0.5
            cov = _cov(thick / 2.0 - abs(d - mid))
            if cov <= 0:
                continue
            f, prev = (math.atan2(dx, -dy) / (2 * math.pi)) % 1.0, 0.0
            for end, col in ends:
                if f <= end:
                    break
                prev = end
            edge = min(f - prev, end - f) * 2 * math.pi * d
            _viz_px(cv, xx, yy, col, cov * (1.0 if len(parts) == 1 else max(0.0, min(1.0, edge))))

# ---- isometric blocks
def viz_iso_block(cv, x, y, w, h, color, edge=True):
    """One isometric block: w wide, h tall, (x, y) the front corner of its base. Render: 0.2 ms."""
    a, b = w / 2.0, w / 4.0
    top = [(x, y - h), (x + a, y - b - h), (x, y - 2 * b - h), (x - a, y - b - h)]
    viz_poly(cv, [(x - a, y - b - h), (x, y - h), (x, y), (x - a, y - b)], viz_mix(BLACK, color, 0.45))
    viz_poly(cv, [(x, y - h), (x + a, y - b - h), (x + a, y - b), (x, y)], viz_mix(BLACK, color, 0.68))
    viz_poly(cv, top, color)
    if edge:
        cv.polyline([top[3], top[0], top[1]], 1.0, LABEL, 0.45)

def viz_iso(cv, heights, color=SYS_TEAL, cx=CX, y=78, w=18, colors=None):
    """A little city: heights[row][col] in pixels on an isometric grid whose front corner is (cx, y), drawn back to
    front. colors[row][col] overrides the colour per block; height 0 is a flat tile. Render: 4.7 ms."""
    if not heights:
        return
    rows, cols = len(heights), len(heights[0])
    for depth in range(rows + cols - 1):
        for i in range(rows):
            j = depth - i
            if 0 <= j < cols:
                di, dj = rows - 1 - i, cols - 1 - j
                bx, by = cx + (dj - di) * w / 2.0, y - (di + dj) * w / 4.0
                c = colors[i][j] if colors else color
                if heights[i][j] > 0:
                    viz_iso_block(cv, bx, by, w - 1, heights[i][j], c)
                else:
                    viz_poly(cv, [(bx, by), (bx + w / 2.0 - 1, by - w / 4.0), (bx, by - w / 2.0 + 1),
                                  (bx - w / 2.0 + 1, by - w / 4.0)], viz_mix(BLACK, c, 0.25))

# ---- sky and landscape
VIZ_SKY = ((0, (3, 5, 18), (16, 24, 52)), (4.5, (10, 14, 42), (40, 36, 78)), (6.2, (46, 66, 132), (250, 138, 100)),
           (8.5, (52, 122, 222), (170, 214, 250)), (16, (40, 108, 210), (186, 220, 246)), (18.2, (52, 46, 118), (255, 122, 64)),
           (19.8, (14, 16, 50), (80, 46, 96)), (24, (3, 5, 18), (16, 24, 52)))     # hour, top colour, horizon colour

def viz_sky(cv, hour, t=0.0, body=True):
    """The sky at an hour of the day (0..24, fractions welcome): gradient, the sun on its arc by day, moon and stars
    by night. Render: 0.6 ms."""
    hour %= 24.0
    for (h0, top0, low0), (h1, top1, low1) in zip(VIZ_SKY, VIZ_SKY[1:]):
        if h0 <= hour <= h1:
            f = (hour - h0) / float(h1 - h0)
            viz_vgrad(cv, (viz_mix(top0, top1, f), viz_mix(low0, low1, f)))
            break
    day = 6.0 <= hour < 18.0
    if hour < 5.5 or hour >= 19.0:
        viz_stars(cv, t, 34, area=(X0, 0, VIZ_W, 52))
    if body:
        f = ((hour - 6.0) % 12.0) / 12.0
        x, y = X0 + 12 + f * (VIZ_W - 24), 58 - 44 * math.sin(math.pi * f)
        if day:
            low = 1 - math.sin(math.pi * f)
            sun = viz_mix((255, 236, 150), (255, 120, 60), low * low)
            cv.dot(x, y, 12, sun, 0.22)
            cv.dot(x, y, 7, sun)
        else:
            i = (int(y - 2) * W + int(x + 3)) * 3
            behind = (cv.px[i + 2], cv.px[i + 1], cv.px[i])
            cv.dot(x, y, 10, (210, 220, 255), 0.12)
            cv.dot(x, y, 6, (232, 236, 246))
            cv.dot(x + 3, y - 2, 5, behind)

def viz_hills(cv, t=0.0, colors=((74, 112, 132), (38, 84, 78), (14, 44, 40)), base=58, seed=2, trees=True):
    """Parallax hills scrolling with t: far layers slowly, the near one fastest, with little pines. Render: 2.0 ms."""
    n = len(colors)
    for k, col in enumerate(colors):
        top0 = base + k * ((H - base - 4) // n)
        amp, speed = 17 - 4 * k, 2.0 + 5.0 * k
        for x in range(X0, X1 + 1):
            p = x + t * speed
            top = top0 - amp * viz_noise(p / (30.0 - 6 * k), seed + k) + 4
            y = int(top)
            cv.blend(x, y, col, 1 - (top - y))
            cv.rect(x, y + 1, 1, H - y - 1, col)
        if trees and k == n - 1:
            dark = viz_mix(col, BLACK, 0.3)
            shift = t * speed
            for i in range(int((X0 + shift) // 17), int((X1 + shift) // 17) + 2):
                px = int(i * 17 + viz_rand(i, seed + 8) * 9 - shift)
                foot = int(top0 - amp * viz_noise((px + shift) / (30.0 - 6 * k), seed + k) + 6)
                tall = 7 + int(viz_rand(i, seed + 9) * 6)
                viz_poly(cv, [(px, foot - tall), (px + 4.5, foot), (px - 4.5, foot)], dark)

def viz_synthwave(cv, t=0.0, horizon=50, sun=True):
    """Retro sunset: banded sun over a neon grid floor that rushes towards you with t. Render: 18 ms."""
    viz_vgrad(cv, ((14, 6, 40), (70, 14, 84), (196, 42, 112), (255, 118, 80)), 0, horizon)
    viz_stars(cv, t, 16, area=(X0, 0, VIZ_W, 22))
    if sun:
        r, cy = 21, horizon - 9
        for y in range(cy - r, horizon):
            d = y - cy
            if d > -4 and (d + 4 - int(t * 4)) % 6 < 1 + (d > 4) + (d > 9):
                continue
            half = (r * r - d * d) ** 0.5 if abs(d) < r else 0
            viz_poly(cv, [(CX - half, y), (CX + half, y), (CX + half, y + 1), (CX - half, y + 1)],
                     viz_ramp(((255, 236, 110), (255, 148, 60), (255, 52, 124)), (d + r) / (r + 13.0)))
    cv.rect(X0, horizon, VIZ_W, H - horizon, (16, 4, 34))
    grid = (236, 50, 200)
    for k in range(-6, 7):
        cv.polyline([(CX + k * 5, horizon), (CX + k * 26, H + 2)], 1.0, grid, 0.75)
    for k in range(6):
        f = (k + (t * 1.1) % 1.0) / 6.0
        y = horizon + int((H - horizon) * f * f)
        for x in range(X0, X1 + 1):
            cv.blend(x, y, grid, 0.35 + 0.65 * f)
    cv.rect(X0, horizon, VIZ_W, 1, (120, 240, 255))
    viz_clip(cv)

# ---- particles: every position follows from t, so the same t always gives the same picture
_VIZ_AREA = (X0, 0, VIZ_W, H)

def viz_rain(cv, t, n=55, color=(130, 180, 255), seed=1, area=_VIZ_AREA, splash=True):
    """Slanted rain streaks with splashes on the ground line. Render: 0.2 ms."""
    x0, y0, w, h = area
    if w <= 0 or h <= 0:
        return
    for i in range(n):
        depth = 0.35 + 0.65 * viz_rand(i, seed)
        length = 2 + int(depth * 6)
        y = (viz_rand(i, seed + 1) * (h + 16) + t * (55 + 70 * depth)) % (h + 16) - 8
        x = x0 + (viz_rand(i, seed + 2) * w - y * 0.25) % w
        for k in range(length):
            _viz_px(cv, int(x - k * 0.25), int(y0 + y + k), color, depth * (0.25 + 0.75 * k / length))
    if splash:
        for i in range(7):
            x = x0 + 2 + int(viz_rand(i + int(t * 2) * 13, seed + 3) * (w - 4))
            for dx, dy in ((-2, 0), (-1, -1), (1, -1), (2, 0)):
                _viz_px(cv, x + dx, y0 + h - 2 + dy, color, 0.6)

def viz_snow(cv, t, n=60, color=(236, 244, 255), seed=2, area=_VIZ_AREA, ground=True):
    """Snow in three depths, swaying as it falls, with a drift on the ground. Render: 0.7 ms."""
    x0, y0, w, h = area
    if w <= 0 or h <= 0:
        return
    for i in range(n):
        depth = viz_rand(i, seed)
        y = (viz_rand(i, seed + 1) * (h + 8) + t * (5 + 12 * depth)) % (h + 8) - 4
        x = x0 + (viz_rand(i, seed + 2) * w + 3 * math.sin(t * 0.9 + i)) % w
        if depth > 0.75:
            cv.dot(x, y0 + y, 1.5, color, 0.95)
        else:
            _viz_px(cv, int(x), int(y0 + y), color, 0.35 + 0.6 * depth)
    if ground:
        for x in range(x0, x0 + w):
            y = int(y0 + h - 3 - 4 * viz_noise(x / 14.0, seed + 3))
            cv.rect(x, y, 1, y0 + h - y, viz_mix(color, (120, 150, 190), 0.25))
    viz_clip(cv)

def viz_stars(cv, t, n=60, color=(255, 255, 255), seed=3, area=_VIZ_AREA, shooting=False):
    """A twinkling star field, the brightest with little rays; shooting=True adds a meteor now and then. Render: 0.2 ms."""
    x0, y0, w, h = area
    for i in range(n):
        x, y = x0 + int(viz_rand(i, seed) * w), y0 + int(viz_rand(i, seed + 1) * h)
        size = viz_rand(i, seed + 2)
        a = 0.2 + 0.55 * size + 0.25 * math.sin(t * (1.5 + 2 * viz_rand(i, seed + 3)) + i)
        col = viz_mix(color, ((255, 214, 160), (170, 200, 255))[i % 2], viz_rand(i, seed + 4) * 0.7)
        _viz_px(cv, x, y, col, a)
        if size > 0.91:
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                _viz_px(cv, x + dx, y + dy, col, a * 0.5)
    if shooting:
        phase = t % 6.0
        if phase < 1.5:
            k = int(t // 6)
            hx = x0 + viz_rand(k, seed + 5) * w * 0.6 + 16 + phase * 34
            hy = y0 + 6 + viz_rand(k, seed + 6) * h * 0.3 + phase * 17
            for i in range(14):
                _viz_px(cv, int(hx - i), int(hy - i * 0.5), color, 1 - i / 14.0)

def viz_embers(cv, t, n=40, seed=4, area=_VIZ_AREA, fire=True):
    """Sparks rising from a fire bed, cooling from yellow to red as they climb. Render: 2.5 ms."""
    x0, y0, w, h = area
    if w <= 0 or h <= 0:
        return
    if fire:
        for x in range(x0, x0 + w):
            tall = 4 + 12 * viz_noise(x / 5.0 + t * 1.7, seed) * viz_noise(x / 13.0 - t, seed + 1)
            for k in range(int(tall) + 1):
                f = k / tall
                cv.blend(x, y0 + h - 1 - k, viz_ramp(((255, 230, 120), (255, 120, 20), (150, 22, 8)), f), 1.0 - 0.6 * f)
    for i in range(n):
        speed = 9 + 20 * viz_rand(i, seed + 2)
        age = ((viz_rand(i, seed + 3) * h + t * speed) % h) / float(h)
        x = x0 + (viz_rand(i, seed + 4) * w + 5 * math.sin(t * 1.3 + i * 2.1) * age) % w
        col = viz_ramp(((255, 244, 180), (255, 150, 30), (190, 36, 10)), age)
        y = y0 + h - 5 - age * (h - 6)
        cv.dot(x, y, 2.2, col, 0.22 * (1 - age))
        cv.dot(x, y, 0.9, col, 1 - age * 0.8)
    viz_clip(cv)

def viz_confetti(cv, t, n=46, seed=5, area=_VIZ_AREA,
                 colors=(SYS_RED, SYS_YELLOW, SYS_GREEN, SYS_CYAN, SYS_PURPLE, SYS_PINK, SYS_ORANGE)):
    """Paper confetti tumbling down: each piece narrows and widens as it turns. Render: 0.7 ms."""
    x0, y0, w, h = area
    if w <= 0 or h <= 0:
        return
    for i in range(n):
        y = (viz_rand(i, seed) * (h + 10) + t * (9 + 18 * viz_rand(i, seed + 1))) % (h + 10) - 5
        x = x0 + (viz_rand(i, seed + 2) * w + 4 * math.sin(t * 2 + i)) % w
        turn = math.sin(t * (2 + 3 * viz_rand(i, seed + 3)) + i)
        a, col = t * 1.4 + i, colors[i % len(colors)]
        c, s = math.cos(a), math.sin(a)
        lx, ly, sx, sy = 2.8 * c, 2.8 * s, -s * 1.6 * turn, c * 1.6 * turn
        viz_poly(cv, [(x - lx - sx, y0 + y - ly - sy), (x + lx - sx, y0 + y + ly - sy), (x + lx + sx, y0 + y + ly + sy),
                      (x - lx + sx, y0 + y - ly + sy)], col if turn > 0 else viz_mix(col, BLACK, 0.35))

# ---- LED dot matrix
def viz_dot_width(s):
    """Width of a viz_dotmatrix string in LED columns (39 fit on the screen). Render: <0.1 ms."""
    return len(s) * 6 - 1 if s else 0

def viz_dotmatrix(cv, s, y, color=SYS_ORANGE, scroll=None, pitch=3):
    """A row of an LED sign (5x7 letters, unlit LEDs showing), 21 px tall at pitch 3. Centred, or a marquee when
    scroll is given: the number of columns moved so far (try int(t * 12)). Render: 0.2 ms."""
    cols = VIZ_W // pitch
    left = X0 + (VIZ_W - cols * pitch + 1) // 2
    off, led = viz_mix(BLACK, color, 0.14), max(1, pitch - 1)
    s = str(s).upper()
    start = -((cols - viz_dot_width(s)) // 2) if scroll is None else None
    total = (len(s) + 3) * 6
    for c in range(cols):
        p = start + c if scroll is None else (c + int(scroll)) % total
        bits = FONT.get(s[p // 6]) if 0 <= p // 6 < len(s) and 0 <= p and p % 6 < 5 else None
        for r in range(7):
            on = bits is not None and bits[r * 5 + p % 6] == "1"
            cv.rect(left + c * pitch, y + r * pitch, led, led, color if on else off)
            if on and led > 1:
                cv.blend(left + c * pitch, y + r * pitch, LABEL, 0.45)

# ---- speech bubble, ticket, comic
def viz_bubble(cv, text, x=X0 + 3, y=4, w=VIZ_W - 6, h=50, tail="left", fill=(250, 250, 252), ink=(20, 20, 26), size=9):
    """A speech bubble with wrapped, centred text; tail = "left", "right" or "none" points down at a speaker.
    A word too long for the bubble is cut. Render: 0.7 ms."""
    text = str(text)
    cv.rrect(x, y, w, h, 11, fill)
    if tail != "none":
        d, bx = (1, x + 16) if tail == "left" else (-1, x + w - 16)
        viz_poly(cv, [(bx, y + h - 1), (bx + d * 11, y + h - 1), (bx - d * 4, y + h + 10)], fill)
    while True:
        lines, cur = [], ""
        for word in text.upper().split():
            trial = (cur + " " + word).strip()
            if cur and smooth_width(trial, size, 0.15) > w - 12:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        lines.append(cur)
        fits = len(lines) * (size + 4) - 4 <= h - 8 and all(smooth_width(s, size, 0.15) <= w - 8 for s in lines)
        if fits or size <= 7:
            break
        size -= 1
    lines = lines[:max(1, (h - 4) // (size + 4))]
    top = y + (h - len(lines) * (size + 4) + 4) // 2
    for i, s in enumerate(lines):
        csmooth(cv, _viz_trim(s, w - 8, size, 0.15), top + i * (size + 4), size, ink, 0.15, x + w / 2.0)

def viz_barcode(cv, x, y, w, h, seed=7, color=(30, 28, 26)):
    """Bars of a made-up barcode (it does not scan). Render: <0.1 ms."""
    px, i = x, 0
    while px < x + w:
        bw = 1 + int(viz_rand(i, seed) * 2.3)
        cv.rect(px, y, min(bw, x + w - px), h, color)
        px += bw + 1 + int(viz_rand(i, seed + 1) * 1.7)
        i += 1

def viz_ticket(cv, title, rows, total=("", ""), seed=7, paper=(244, 240, 228)):
    """A printed receipt: title, up to 4 (label, value) rows, a total line and a barcode, torn top and bottom.
    Render: 0.8 ms."""
    ink, faint = (34, 30, 28), (150, 142, 128)
    x, w = X0 + 7, VIZ_W - 14
    cv.rect(x, 2, w, H - 4, paper)
    for i in range(x, x + w, 6):                              # the torn edges
        viz_poly(cv, [(i, 2), (i + 6, 2), (i + 3, 5)], BLACK)
        viz_poly(cv, [(i, H - 2), (i + 6, H - 2), (i + 3, H - 5)], BLACK)
    ctext(cv, str(title).upper()[:14], 8, 1, ink, x + w // 2)
    viz_dash(cv, x + 4, 18, x + w - 5, 18, faint, 2, 2)
    y = 22
    for label, value in rows[:4]:
        value = str(value).upper()[:9]
        draw_text(cv, str(label).upper()[:max(0, (w - 12 - text_width(value)) // 6)], x + 5, y, 1, ink)
        rtext(cv, value, x + w - 6, y, 1, ink)
        y += 9
    name, amount = str(total[0]).upper(), str(total[1]).upper()
    if name or amount:
        viz_dash(cv, x + 4, 57, x + w - 5, 57, faint, 2, 2)
        amount = _viz_trim(amount, w - 10, 10, 0.18)
        name = _viz_trim(name, w - 14 - (smooth_width(amount, 10, 0.18) if amount else 0), 8, 0.18)
        draw_smooth(cv, name, x + 5, 62, 8, ink, 0.18)
        rsmooth(cv, amount, x + w - 6, 61, 10, ink, 0.18)
    viz_barcode(cv, x + 9, 73, w - 18, 7, seed, ink)

def viz_halftone(cv, x, y, w, h, color, pitch=5, grow="down", a=1.0):
    """Comic screen tone: a staggered grid of dots that grow towards one side ("down", "up", "left", "right").
    Render: 2.8 ms."""
    if w <= 0 or h <= 0:
        return
    for j in range(h // pitch + 1):
        for i in range(w // pitch + 1):
            px, py = x + i * pitch + (j % 2) * pitch / 2.0, y + j * pitch
            f = {"down": (py - y) / float(h), "up": 1 - (py - y) / float(h),
                 "right": (px - x) / float(w), "left": 1 - (px - x) / float(w)}[grow]
            r = pitch * 0.52 * max(0.0, min(1.0, f))
            if r > 0.35 and X0 + r <= px <= X1 - r and r <= py <= H - r:
                cv.dot(px, py, r, color, a)

def viz_speedlines(cv, t=0.0, cx=CX, cy=43, hole=30, color=(16, 14, 18), n=44, seed=9):
    """Manga focus lines bursting from (cx, cy), redrawn differently every half second; hole = clear radius.
    Draw over a light background, then put the word in the middle. Render: 1.2 ms."""
    k = int(t * 2) * 101
    for i in range(n):
        a = (i + viz_rand(i + k, seed) * 0.8) * 2 * math.pi / n
        near = hole * (1.0 + 0.55 * viz_rand(i + k, seed + 1))
        half = 0.012 + 0.04 * viz_rand(i + k, seed + 2)
        viz_poly(cv, [(cx + near * 1.45 * math.cos(a), cy + near * 0.9 * math.sin(a)),
                      (cx + 110 * math.cos(a - half), cy + 110 * math.sin(a - half)),
                      (cx + 110 * math.cos(a + half), cy + 110 * math.sin(a + half))], color)

# ---- game HUD
def viz_slant(cv, x, y, w, h, color, skew=6, a=1.0):
    """A leaning panel (parallelogram), the building block of game HUDs; skew > 0 leans like "/". Render: <0.1 ms."""
    viz_poly(cv, [(x + skew, y), (x + w + skew, y), (x + w, y + h), (x, y + h)], color, a)

def viz_chevrons(cv, x, y, n, color, t=0.0, right=True, size=4):
    """A row of arrow heads that light up one after another. Render: <0.1 ms."""
    if n <= 0:
        return
    d = 1 if right else -1
    lit = int(t * 4) % n
    for i in range(n):
        px = x + i * (size + 2) * d
        k = 1.0 if (i == lit) else 0.35
        viz_poly(cv, [(px, y), (px + 2.5 * d, y), (px + (2.5 + size * 0.8) * d, y + size), (px + 2.5 * d, y + 2 * size),
                      (px, y + 2 * size), (px + size * 0.8 * d, y + size)], viz_mix(BLACK, color, k))

def viz_scoreboard(cv, left, right, info="", sub="", t=0.0, colors=(SYS_CYAN, SYS_ORANGE)):
    """An esports scoreboard: left and right = (name, score), a caption on top and a line below. Render: 4.5 ms."""
    cv.rect(X0, 0, VIZ_W, H, (10, 12, 20))
    for i in range(-2, 16):
        viz_slant(cv, X0 + i * 11, 0, 3, H, (26, 30, 46), 34, 0.55)
    viz_slant(cv, X0 - 6, 15, 58, 15, colors[0], 7)
    viz_slant(cv, CX + 2, 15, 68, 15, colors[1], 7)
    for (name, _), x0, x1 in ((left, X0 + 3, CX - 7), (right, CX + 9, X1 - 2)):
        name = str(name).upper()
        size = fit_size(name, x1 - x0, (9, 8, 7), 0.19)
        while smooth_width(name, size, 0.19) > x1 - x0 and len(name) > 1:
            name = name[:-1]
        csmooth(cv, name, 15 + (15 - size) // 2, size, (8, 10, 16), 0.19, (x0 + x1) / 2.0)
    for (_, score), cx, col in ((left, X0 + 27, colors[0]), (right, X1 - 27, colors[1])):
        s = str(score)
        size = fit_size(s, 46, (30, 24, 18), 0.17)
        csmooth(cv, s, 37 + (30 - size) // 2, size, viz_mix(col, LABEL, 0.75), 0.17, cx)
    cv.rrect(CX - 2, 46, 5, 5, 1, GRAY1)
    cv.rrect(CX - 2, 56, 5, 5, 1, GRAY1)
    if info:
        csmooth(cv, str(info).upper(), 4, 7, LABEL, 0.17)
    viz_slant(cv, X0 + 14, 72, VIZ_W - 34, 12, (34, 40, 62), 5)
    csmooth(cv, str(sub).upper(), 74, 7, LABEL2, 0.16)
    viz_chevrons(cv, X0 + 14, 73, 2, colors[0], t, False)
    viz_chevrons(cv, X1 - 14, 73, 2, colors[1], t, True)
    viz_clip(cv)

# ---- pixel sprites: characters of a sprite name roles, a palette gives the roles colours
# k outline   w white / shine   m main   s shade   a accent   . nothing
VIZ_PALETTES = {
    "candy": {"k": (48, 20, 48), "w": (255, 250, 252), "m": (255, 92, 138), "s": (196, 48, 108), "a": (255, 214, 82)},
    "sky": {"k": (16, 28, 62), "w": (240, 250, 255), "m": (76, 188, 255), "s": (34, 112, 204), "a": (255, 226, 110)},
    "leaf": {"k": (14, 40, 26), "w": (240, 255, 232), "m": (96, 216, 106), "s": (38, 144, 82), "a": (255, 168, 76)},
    "gold": {"k": (86, 46, 6), "w": (255, 250, 214), "m": (255, 200, 48), "s": (206, 132, 16), "a": (255, 116, 62)},
    "ghost": {"k": (34, 22, 70), "w": (255, 255, 255), "m": (168, 140, 255), "s": (112, 84, 210), "a": (255, 140, 190)},
    "gameboy": {"k": (15, 56, 15), "w": (155, 188, 15), "m": (48, 98, 48), "s": (15, 56, 15), "a": (139, 172, 15)},
    "mono": {"k": (60, 40, 0), "w": (255, 226, 150), "m": (255, 176, 0), "s": (166, 108, 0), "a": (255, 210, 90)},
}
VIZ_SPRITES = {
    "heart": (".kk...kk.", "kwwk.kmmk", "kwmmkmmmk", "kmmmmmmmk", "kmmmmmmsk", ".kmmmmsk.", "..kmmsk..", "...ksk...",
              "....k...."),
    "star": ("....k....", "...kmk...", "...kmk...", "kkkmwmkkk", "kmmwmmmmk", ".kmmmmmk.", "..kmmmk..", ".kmmkmmk.",
             ".kkk.kkk."),
    "coin": ("..kkkkk..", ".kmwwmmk.", "kmwmmmmsk", "kwmmssmsk", "kwmmsmmsk", "kmmmsmmsk", "kmmssmmsk", ".kmmmmsk.",
             "..kkkkk.."),
    "ghost": ("...kkkkk...", "..kmmmmmk..", ".kmmmmmmmk.", "kmwwmmmwwmk", "kwwkkmwwkkm", "kmwwmmmwwmk", "kmmmmmmmmmk",
              "kmmmmmmmmsk", "kmmmmmmmssk", "kmkmmkmmksk", "k.k.kk.k.kk"),
    "slime": ("....kkk....", "..kkmmmkk..", ".kmwwmmmmk.", "kmwmmmmmmmk", "kmmkmmmkmmk", "kmmkmmmkmmk", "kmaammmaamk",
              "ksmmmkmmmsk", "kssmmmmmssk", ".kkkkkkkkk."),
    "cat": ("kk.......kk", "kmk.....kmk", "kmakkkkkamk", "kmmmmmmmmmk", "kmkwmmmkwmk", "kmkkmmmkkmk", "kmmmmammmmk",
            "kwwmkwkmwwk", ".kwwwwwwwk.", "..kkkkkkk.."),
    "sword": (".......kkk", "......kwwk", ".....kwwk.", "....kwwk..", ".k.kwwk...", ".kakwk....", "..kaak....",
              ".kskaak...", "kssk.kk...", "kkk......."),
    "potion": ("...kkkk...", "...kaak...", "....kk....", "...kwwk...", "..kwkkwk..", ".kmwmmmmk.", "kmwmmmmmmk",
               "kmmmmmmssk", ".kmmmmssk.", "..kkkkkk.."),
}

def viz_sprite_size(name, sc=1):
    """(width, height) of a sprite (a VIZ_SPRITES name or a list of rows) at a scale. Render: <0.1 ms."""
    rows = VIZ_SPRITES[name] if isinstance(name, str) else name
    return max((len(r) for r in rows), default=0) * sc, len(rows) * sc

def viz_sprite(cv, name, x, y, palette="candy", sc=2, flip=False, shadow=False, silhouette=None):
    """A pixel sprite: a VIZ_SPRITES name or your own rows, coloured by a VIZ_PALETTES name or a dict. flip mirrors it,
    shadow draws an oval under it, silhouette paints it all one colour (hit flash, locked item). Render: 0.1 ms."""
    rows = VIZ_SPRITES[name] if isinstance(name, str) else name
    ink = VIZ_PALETTES[palette] if isinstance(palette, str) else palette
    if silhouette:
        ink = {k: silhouette for k in ink}
    w, h = viz_sprite_size(rows, sc)
    if shadow:
        for i, k in enumerate((0.30, 0.42, 0.30)):
            cv.rrect(x + w // 8, y + h + i - 1, w * 3 // 4, 1, 0, BLACK, k)
    if flip:                                                  # short rows are filled up first, or they would shift
        rows = [r.ljust(w // sc if sc else 0, ".")[::-1] for r in rows]
    cv.sprite(rows, x, y, ink, sc)

# ---------------------------------------------------------------- the app
KEYS = {0x7C: "F13"}                               # a chord-only name: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                   # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}

# ---------------------------------------------------------------- the world
# name, English, seconds of meditation at an ordinary root, lifespan in years, chance of the breakthrough out of it,
# chance that a failed breakthrough ends the life
REALMS = (("煉氣", "QI", 150, 120, 0.70, 0.00), ("築基", "BASE", 230, 200, 0.62, 0.10),
          ("金丹", "CORE", 340, 500, 0.54, 0.14), ("元嬰", "SOUL", 480, 1000, 0.48, 0.16),
          ("化神", "SPIRIT", 640, 2000, 0.44, 0.18), ("煉虛", "VOID", 820, 3500, 0.40, 0.20),
          ("合體", "UNION", 1000, 6000, 0.36, 0.22), ("大乘", "SAGE", 1250, 10000, 0.32, 0.25),
          ("渡劫", "TRIAL", 1500, 15000, 0.02, 0.80))
STAGES = (("初期", "I"), ("中期", "II"), ("後期", "III"), ("圓滿", "MAX"))
SLACK = 1.7                        # a realm's share of the lifespan, in multiples of its meditation time
START_AGE = 20
# spiritual roots: name, English, speed, breakthrough bonus, weight
ROOTS = (("雜靈根", "MIXED ROOT", 0.65, -0.08, 30), ("三靈根", "TRIPLE ROOT", 0.85, -0.03, 30),
         ("雙靈根", "DUAL ROOT", 1.05, 0.00, 22), ("單靈根", "SINGLE ROOT", 1.35, 0.05, 13),
         ("天靈根", "HEAVEN ROOT", 1.75, 0.10, 5))
# backgrounds: name, English, what it starts with
ORIGINS = (("藥鋪學徒", "HERBALIST", {"pills": 1}), ("書院書生", "SCHOLAR", {"pages": 1}),
           ("邊城鏢師", "GUARD", {"fight": 0.10}), ("商行帳房", "MERCHANT", {"stones": 60}),
           ("渡口船夫", "FERRYMAN", {"luck": 1}), ("山中樵夫", "WOODCUTTER", {"years": 12}),
           ("鑄劍匠人", "SMITH", {"fight": 0.06, "stones": 20}), ("茶樓說書人", "TELLER", {"calm": 0.12}))
SECTS = (("青嵐宗", "GALE HALL"), ("丹霞谷", "DAWN VALE"), ("聽雨樓", "RAIN TOWER"), ("玄霜門", "FROST GATE"),
         ("松風觀", "PINE SHRINE"))
SURNAMES = (("林", "LIN"), ("蘇", "SU"), ("陸", "LU"), ("沈", "SHEN"), ("顧", "GU"), ("秦", "CHIN"), ("楚", "CHU"),
            ("雲", "YUN"), ("江", "JIANG"), ("謝", "XIE"), ("溫", "WEN"), ("許", "XU"), ("岑", "CEN"), ("柳", "LIU"),
            ("裴", "PEI"))
GIVEN = (("長風", "FENG"), ("若塵", "CHEN"), ("知遙", "YAO"), ("聽雪", "XUE"), ("子墨", "MO"), ("歸真", "ZHEN"),
         ("照夜", "YE"), ("晚舟", "ZHOU"), ("望舒", "SHU"), ("明河", "HE"), ("懷瑾", "JIN"), ("青禾", "QING"),
         ("言蹊", "XI"), ("扶光", "GUANG"), ("疏影", "YING"))
CAUSES = {"age": ("壽元耗盡", "TIME RAN OUT"), "sky": ("未能渡過天劫", "LOST TO THUNDER"),
          "break": ("衝關失敗", "BREAKTHROUGH LOST"), "duel": ("不敵山中妖獸", "BEAST TOO STRONG"),
          "qi": ("走火入魔", "QI WENT WILD")}
# what the bottom line says; %d is a number. An event has several lines, so hours on a desk do not read as a loop.
LINES = {
    "herb": (("採得一株靈草", "FOUND A HERB"), ("崖邊尋得靈草", "CLIFFSIDE HERB"), ("藥圃新芽初長", "NEW SPROUTS"),
             ("雨後拾得靈菇", "RAIN MUSHROOM")),
    "herb2": (("百年靈芝入手", "OLD LINGZHI"), ("掘得千年首烏", "ANCIENT ROOT")),
    "stone": (("拾得靈石 %d 枚", "STONES +%d"), ("溪底撈起靈石 %d 枚", "CREEK STONES +%d"), ("代人畫符賺 %d 靈石", "SOLD CHARMS +%d")),
    "pill": (("煉成一爐丹藥", "BREWED A PILL"), ("丹爐火候正好", "PERFECT FLAME"), ("這爐丹藥沒炸", "NO BOOM TODAY")),
    "page": (("悟得功法殘頁", "FOUND A MANUAL"), ("舊書攤淘到祕笈", "OLD BOOK FIND"), ("石壁刻痕有所悟", "CARVED WISDOM")),
    "cave": (("奇遇！古仙洞府", "ANCIENT CAVE!"), ("奇遇！瀑後石室", "HIDDEN GROTTO!"), ("奇遇！仙人棋局", "IMMORTAL CHESS!")),
    "win": (("斬退山中妖獸", "BEAST DRIVEN OFF"), ("一劍嚇退赤瞳狼", "WOLF SCARED OFF"), ("黑風嶺降伏山魈", "OGRE SUBDUED"),
            ("妖獸知難而退", "BEAST GAVE UP")),
    "lose": (("遇妖獸負傷而退", "HURT, FELL BACK"), ("打不過，先撤了", "RAN FOR IT"), ("妖獸兇猛，暫避", "TOO FIERCE")),
    "heart_ok": (("心魔來襲，守住了", "HELD OFF DOUBT"), ("雜念一掃而空", "MIND SWEPT CLEAN"), ("靜坐破妄見本心", "SAW THROUGH IT")),
    "heart_bad": (("心魔擾神，修為退", "DOUBT SETS IN"), ("一念之差氣息亂", "BREATH SLIPPED"), ("胡思亂想退步了", "MIND WANDERED")),
    "meet": (("宗門大比得勝", "WON THE CONTEST"), ("師門任務辦妥", "ERRAND DONE"), ("聽長老講道", "ELDER'S LECTURE")),
    "buy": (("坊市購得丹藥", "BOUGHT A PILL"), ("砍價成功買丹藥", "HAGGLED A PILL")),
    "stroll": (("坊市閒逛一日", "A DAY AT MARKET"), ("只逛不買也開心", "JUST BROWSING"), ("市集聽了段評書", "STREET STORIES")),
    "friend": (("與道友論道", "TALKED THE WAY"), ("一盤棋下到天黑", "CHESS TILL DARK"), ("道友來訪煮新茶", "A FRIEND CALLS"),
               ("切磋劍法各有得", "SPARRED A BIT")),
    "peach": (("服下延壽仙果", "LONG-LIFE FRUIT"), ("飲得千年靈泉", "SPIRIT SPRING")),
    "calm": (("閉目吐納中", "BREATHING"), ("松下聽雨", "RAIN IN THE PINES"), ("雲海翻湧如潮", "SEA OF CLOUDS"),
             ("一壺清茶，一輪月", "TEA AND MOONLIGHT"), ("今天也想下山吃麵", "NOODLES WOULD DO"), ("打坐腿麻了", "LEGS WENT NUMB"),
             ("大道三千，慢慢走", "NO NEED TO RUSH"), ("鶴鳴山更幽", "A CRANE CALLS"), ("山風拂過衣袖", "A MOUNTAIN BREEZE"),
             ("數了一夜星星", "COUNTING STARS"), ("松果砸到頭了", "BONK! PINE CONE"), ("餓了，先吃顆野果", "SNACK BREAK"),
             ("蒲團該換新的了", "FLAT OLD CUSHION"), ("雲開見遠山", "THE CLOUDS PART")),
}
MSG = {
    "sect": ("拜入%s", "JOINED %s"),
    "g_stone": ("機緣：靈石 %d 枚", "GIFT: STONES +%d"), "g_herb": ("機緣：靈草一束", "GIFT: HERBS"),
    "g_qi": ("機緣：回氣丹", "GIFT: QI PILL"), "g_frag": ("機緣：功法殘頁", "GIFT: A PAGE"),
    "g_frag2": ("殘頁集齊，頓悟！", "PAGES COMPLETE!"), "g_pill": ("大機緣：破境丹", "GIFT: RARE PILL"),
    "g_wait": ("靈氣未聚，稍候", "GIFT NOT READY"),
    # a tap at a moment that takes no gift (none is used up)
    "g_break": ("衝關要緊，莫擾", "DO NOT DISTURB"), "g_dead": ("此生已了，緣留來世", "NEXT LIFE, THEN"),
    "g_born": ("初入紅塵，稍候", "JUST ARRIVED"), "g_ascend": ("仙凡兩隔，心領了", "BEYOND GIFTS NOW"),
    "hint": ("按 INS 贈與機緣", "INS SENDS A GIFT"),
}
# MSG["herb.0"], MSG["herb.1"] ...; the part before the dot picks the picture
MSG.update({"%s.%d" % (k, i): pair for k, v in LINES.items() for i, pair in enumerate(v)})
RECENT = 12                        # so many event lines must pass before one may come back

# ---------------------------------------------------------------- the story (pure logic: a dict and a random generator)
T_BORN, T_DEAD, T_ASCEND, T_WIN, T_FAIL = 10, 10, 14, 5, 5
MSG_S = 7
BUSY_S = 3                         # how long "not now" stays up
PHASES = ("sit", "born", "break", "win", "fail", "dead", "ascend")
MERCY = 270                        # seconds at the start of a life in which nothing can end it
CHARGES, CHARGE_S = 3, 30          # gifts saved up, and how long one takes to gather
FRAGS = 8                          # gifted pages that make one manual
MAX_PILLS, MAX_PAGES = 3, 6
LEGACY_CAP = 100

def weighted(rng, weights):
    x = rng.random() * sum(weights)
    for i, w in enumerate(weights):
        x -= w
        if x < 0:
            return i
    return len(weights) - 1

def new_life(rng, no):
    origin = rng.randrange(len(ORIGINS))
    perk = ORIGINS[origin][2]
    return {"name": [rng.randrange(len(SURNAMES)), rng.randrange(len(GIVEN))], "no": no,
            "root": weighted(rng, [r[4] for r in ROOTS]), "origin": origin, "realm": 0, "xp": 0.0,
            "age": float(START_AGE), "extra": float(perk.get("years", 0)), "stones": perk.get("stones", 0),
            "pills": perk.get("pills", 0), "pages": perk.get("pages", 0), "frags": 0, "sect": -1, "lived": 0,
            "ev": rng.randint(12, 24)}

def new_game(rng):
    return {"life": new_life(rng, 1), "phase": "born", "left": T_BORN, "msg": "hint", "arg": 0, "msg_left": 0,
            "cause": "", "legacy": 0, "gained": 0, "best": 0, "ascended": 0, "charges": CHARGES, "wait": 0,
            "clock": 0, "recent": []}

def valid_game(g):
    """Is this a saved game the code can run? A damaged or hand-edited file starts a new story instead of crashing."""
    try:
        ref = new_game(random.Random(0))
        for d, r in ((g, ref), (g["life"], ref["life"])):
            for k, v in r.items():
                have = type(d[k])
                if have is not type(v) and not (type(v) is float and have is int):
                    return False
                if have in (int, float) and k != "sect" and not 0 <= d[k] < 10 ** 9:      # also refuses NaN and infinity
                    return False
        life = g["life"]
        n = life["name"]
        return (len(n) == 2 and type(n[0]) is int and type(n[1]) is int and 0 <= n[0] < len(SURNAMES)
                and 0 <= n[1] < len(GIVEN) and life["root"] < len(ROOTS) and life["origin"] < len(ORIGINS)
                and life["realm"] < len(REALMS) and -1 <= life["sect"] < len(SECTS)
                and len(g["recent"]) <= RECENT and all(type(k) is str for k in g["recent"])
                and g["msg"] in MSG and g["phase"] in PHASES and g["left"] <= T_ASCEND and g["msg_left"] <= MSG_S)
    except (KeyError, TypeError, IndexError, AttributeError):
        return False

def stage_of(xp):
    return 0 if xp < 0.34 else 1 if xp < 0.68 else 2 if xp < 0.95 else 3

def lifespan(life):
    return int(REALMS[life["realm"]][3] + life["extra"])

def speed(g):
    life = g["life"]
    return (ROOTS[life["root"]][2] * (1.0 + 0.004 * min(LEGACY_CAP, g["legacy"])) * (1.12 if life["sect"] >= 0 else 1.0)
            * (1.0 + 0.04 * life["pages"]))

def chance(g):
    """Chance that the breakthrough under way succeeds (before pills)."""
    life = g["life"]
    final = life["realm"] == len(REALMS) - 1                # heaven's last trial listens to very little
    help_ = ROOTS[life["root"]][3] + 0.0007 * min(LEGACY_CAP, g["legacy"])
    if final:
        help_ = 0.3 * ROOTS[life["root"]][3] + 0.001 * min(LEGACY_CAP, g["legacy"])
    return REALMS[life["realm"]][4] + help_

def say(g, key, arg=0):
    g["msg"], g["arg"], g["msg_left"] = key, int(arg), MSG_S

def tell(g, rng, kind, arg=0):
    """Say one of the lines of a kind of event, one that has not been heard lately."""
    keys = ["%s.%d" % (kind, i) for i in range(len(LINES[kind]))]
    fresh = [k for k in keys if k not in g["recent"]]
    if not fresh:                                          # a kind with few lines: the one heard longest ago
        fresh = [min(keys, key=g["recent"].index)]
    key = rng.choice(fresh)
    g["recent"] = (g["recent"] + [key])[-RECENT:]
    say(g, key, arg)

def gain(life, share):
    """Cultivation from fortune: a share of the current realm's need. Never past the threshold by itself."""
    life["xp"] = max(0.0, min(1.0, life["xp"] + share))

def die(g, cause):
    life = g["life"]
    g["gained"] = life["realm"] + 1
    g["legacy"] += g["gained"]
    g["phase"], g["left"], g["cause"], g["msg_left"] = "dead", T_DEAD, cause, 0

def happen(g, rng):
    """One thing that happens to a cultivator."""
    life = g["life"]
    perk = ORIGINS[life["origin"]][2]
    safe = life["lived"] < MERCY
    kind = ("herb", "stone", "pill", "page", "cave", "beast", "heart", "sect", "market", "friend", "peach", "calm")[
        weighted(rng, (15, 13, 6, 5, 2 + 2 * perk.get("luck", 0), 13, 8, 7, 8, 7, 2, 18))]
    if kind == "herb":
        old = rng.random() < 0.25
        gain(life, 0.09 if old else 0.04)
        tell(g, rng, "herb2" if old else "herb")
    elif kind == "stone":
        n = rng.randint(4, 18)
        life["stones"] += n
        tell(g, rng, "stone", n)
    elif kind == "pill":
        life["pills"] = min(MAX_PILLS, life["pills"] + 1)
        tell(g, rng, "pill")
    elif kind == "page":
        life["pages"] = min(MAX_PAGES, life["pages"] + 1)
        tell(g, rng, "page")
    elif kind == "cave":
        gain(life, rng.uniform(0.15, 0.28))
        life["stones"] += 25
        tell(g, rng, "cave")
    elif kind == "beast":
        p = 0.70 + perk.get("fight", 0) + min(0.12, life["stones"] * 0.0006)        # better gear with more stones
        if rng.random() < p:
            life["stones"] += rng.randint(5, 15)
            gain(life, 0.03)
            tell(g, rng, "win")
        elif not safe and rng.random() < 0.10:
            die(g, "duel")
        else:
            gain(life, -0.14)
            tell(g, rng, "lose")
    elif kind == "heart":
        if rng.random() < 0.66 + perk.get("calm", 0) + 0.03 * life["pages"]:
            gain(life, 0.05)
            tell(g, rng, "heart_ok")
        elif not safe and rng.random() < 0.06:
            die(g, "qi")
        else:
            gain(life, -0.18)
            tell(g, rng, "heart_bad")
    elif kind == "sect":
        if life["sect"] < 0:
            life["sect"] = rng.randrange(len(SECTS))
            say(g, "sect", life["sect"])
        else:
            gain(life, 0.06)
            life["stones"] += 10
            tell(g, rng, "meet")
    elif kind == "market":
        if life["stones"] >= 40 and life["pills"] < MAX_PILLS:
            life["stones"] -= 40
            life["pills"] += 1
            tell(g, rng, "buy")
        else:
            tell(g, rng, "stroll")
    elif kind == "friend":
        gain(life, 0.05)
        tell(g, rng, "friend")
    elif kind == "peach":
        life["extra"] += REALMS[life["realm"]][3] * 0.05
        tell(g, rng, "peach")
    else:
        tell(g, rng, "calm")

def resolve(g, rng):
    """The breakthrough's outcome."""
    life = g["life"]
    realm = life["realm"]
    used = min(2, life["pills"])
    life["pills"] -= used
    final = realm == len(REALMS) - 1
    g["msg_left"] = 0
    if rng.random() < chance(g) + (0.02 if final else 0.07) * used:
        if final:
            g["ascended"] += 1
            g["gained"] = 12
            g["legacy"] += g["gained"]
            g["best"] = len(REALMS)
            g["phase"], g["left"] = "ascend", T_ASCEND
        else:
            life["realm"] += 1
            life["xp"] = 0.0
            g["best"] = max(g["best"], life["realm"])
            g["phase"], g["left"] = "win", T_WIN
    elif life["lived"] >= MERCY and rng.random() < REALMS[realm][5]:
        die(g, "sky" if final or realm >= 2 else "break")
    else:
        life["xp"] = 0.55 if realm < 2 else 0.45
        g["phase"], g["left"] = "fail", T_FAIL

def step(g, rng):
    """One second of the story."""
    g["clock"] += 1
    g["msg_left"] = max(0, g["msg_left"] - 1)
    if g["charges"] < CHARGES:
        g["wait"] += 1
        if g["wait"] >= CHARGE_S:
            g["charges"], g["wait"] = g["charges"] + 1, 0
    life, phase = g["life"], g["phase"]
    if phase != "sit":
        g["left"] = max(0, g["left"] - 1)
        if g["left"] > 0:
            return
        if phase == "break":
            resolve(g, rng)
        elif phase in ("dead", "ascend"):
            g["life"] = new_life(rng, life["no"] + 1)
            g["phase"], g["left"], g["msg_left"] = "born", T_BORN, 0
        else:
            g["phase"] = "sit"
            if phase == "born" and life["no"] <= 2:
                say(g, "hint")
        return
    life["lived"] += 1
    realm = life["realm"]
    name, _, need, years, _, _ = REALMS[realm]
    life["xp"] = min(1.0, life["xp"] + speed(g) / need)
    life["age"] += (years - (REALMS[realm - 1][3] if realm else START_AGE)) / (need * SLACK)
    if life["age"] >= lifespan(life):
        die(g, "age")
    elif life["xp"] >= 1.0:
        g["phase"], g["left"], g["msg_left"] = "break", 6 if realm >= 2 else 4, 0
    else:
        life["ev"] -= 1
        if life["ev"] <= 0:
            life["ev"] = rng.randint(20, 45)
            happen(g, rng)

def gift(g, rng):
    """The player's one move: a small random bit of fortune. It helps a little and never decides anything."""
    life = g["life"]
    if g["phase"] not in ("sit", "win", "fail"):
        say(g, "g_" + g["phase"])
        g["msg_left"] = BUSY_S
        return
    if g["charges"] <= 0:
        say(g, "g_wait")
        return
    g["charges"] -= 1
    kind = ("stone", "herb", "qi", "frag", "pill")[weighted(rng, (40, 28, 18, 11, 3))]
    if kind == "stone":
        n = rng.randint(1, 5)
        life["stones"] += n
        say(g, "g_stone", n)
    elif kind == "herb":
        gain(life, 0.006)
        say(g, "g_herb")
    elif kind == "qi":
        gain(life, 0.012)
        say(g, "g_qi")
    elif kind == "frag":
        life["frags"] += 1
        if life["frags"] >= FRAGS:
            life["frags"] = 0
            life["pages"] = min(MAX_PAGES, life["pages"] + 1)
            say(g, "g_frag2")
        else:
            say(g, "g_frag")
    else:
        life["pills"] = min(MAX_PILLS, life["pills"] + 1)
        say(g, "g_pill")

# ---------------------------------------------------------------- every line of text, built in one place
def msg_line(key, arg):
    zh, en = MSG[key]
    if key == "sect":
        return zh % SECTS[arg % len(SECTS)][0], en % SECTS[arg % len(SECTS)][1]
    if "%d" in zh:
        return zh % arg, en % arg
    return zh, en

def name_line(name):
    s, g = SURNAMES[name[0]], GIVEN[name[1]]
    return s[0] + g[0], s[1] + " " + g[1]

def realm_line(realm, stage):
    return "%s%s" % (REALMS[realm][0], STAGES[stage][0]), "%s %s" % (REALMS[realm][1], STAGES[stage][1])

def life_no(no):
    no = min(9999, no)
    return "第%d世" % no, "LIFE %d" % no

def years_line(age, span):
    return "壽元 %d/%d" % (age, span), "AGE %d/%d" % (age, span)

def span_text(seconds):
    m = max(1, seconds // 60)
    if m < 60:
        return "%d分鐘" % m, "%d MIN" % m
    if not m % 60:
        return "%d小時" % (m // 60), "%dH" % (m // 60)
    return "%d小時%d分" % (m // 60, m % 60), "%dH %dM" % (m // 60, m % 60)

NOTE_SLOTS = {"break": ("foot",), "win": ("foot",), "fail": ("foot",), "born": ("c",), "dead": ("c",), "ascend": ("a", "b")}

def lines_for(kind, g, extra=None):
    """The text of one screen as {slot: (chinese, english, px)}: the one place the app's sentences come from, so that
    the checks can draw every one of them."""
    life = g["life"]
    realm, stage = life["realm"], stage_of(life["xp"])
    name_zh, name_en = name_line(life["name"])
    if kind == "sit":
        out = {"realm": realm_line(realm, stage) + (12,), "no": life_no(life["no"]) + (12,)}
        if g["msg_left"]:
            out["foot"] = msg_line(g["msg"], g["arg"]) + (12,)
        else:
            out["foot"] = years_line(int(life["age"]), lifespan(life)) + (12,)
    elif kind == "break":
        sky = realm >= 2
        final = realm == len(REALMS) - 1
        out = {"realm": realm_line(realm, stage) + (12,), "no": life_no(life["no"]) + (12,)}
        out["foot"] = (("九重天劫降臨！", "THE LAST TRIAL!") if final else ("雷劫降臨！", "HEAVEN'S THUNDER!") if sky
                       else ("衝擊瓶頸中", "BREAKING THROUGH")) + (12,)
    elif kind == "win":
        out = {"big": ("突破成功", "SUCCESS!", 16), "foot": ("晉升%s期" % REALMS[realm][0], "NOW " + REALMS[realm][1], 12)}
    elif kind == "fail":
        out = {"big": ("突破失敗", "IT FAILED", 16), "foot": ("修為受損，再來", "TRY AGAIN", 12)}
    elif kind == "dead":
        cause = CAUSES.get(g["cause"], CAUSES["age"])
        out = {"big": ("身死道消", "A LIFE ENDS", 16), "a": (name_zh + " " + cause[0], cause[1], 12),
               "b": ("享年 %d 歲" % int(life["age"]), "AGE %d" % int(life["age"]), 12),
               "c": ("止步" + realm_line(realm, stage)[0], "AT " + realm_line(realm, stage)[1], 12)}
    elif kind == "born":
        root, origin = ROOTS[life["root"]], ORIGINS[life["origin"]]
        no_zh, no_en = life_no(life["no"])
        first = life["no"] == 1
        out = {"a": (("踏入仙途 " if first else "輪迴轉世 ") + no_zh, ("A PATH: " if first else "REBORN: ") + no_en, 12),
               "big": (name_zh, name_en, 16), "b": ("二十歲 " + origin[0], "20, " + origin[1], 12),
               "c": (root[0] + ("" if first else " 道韻+%d" % g["gained"]), root[1], 12)}
    elif kind == "ascend":
        out = {"big": ("飛升成仙", "ASCENDED!", 16), "a": (name_zh + " 位列仙班", name_en + " ROSE", 12),
               "b": ("歷經 %d 世" % min(9999, life["no"]), "AFTER %d LIVES" % min(9999, life["no"]), 12)}
    elif kind == "sheet":
        sect = SECTS[life["sect"]] if life["sect"] >= 0 else ("散修", "NO SECT")
        best = ("仙人", "IMMORTAL") if g["best"] >= len(REALMS) else (REALMS[g["best"]][0], REALMS[g["best"]][1])
        stones, legacy, risen = min(9999, life["stones"]), min(9999, g["legacy"]), min(999, g["ascended"])
        out = {"big": (name_zh, name_en, 12), "no": (life_no(life["no"])[0], "#%d" % min(9999, life["no"]), 12),
               "a": ("%s %s" % (ROOTS[life["root"]][0], sect[0]), sect[1], 12),
               "b": ("靈石%d 丹藥%d" % (stones, life["pills"]), "ST %d PILL %d" % (stones, life["pills"]), 12),
               "c": ("功法%d 道韻%d" % (life["pages"], legacy), "ART %d LEG %d" % (life["pages"], legacy), 12),
               "d": ("最高%s 飛升%d" % (best[0], risen), "BEST %s %d" % (best[1], risen), 12)}
    else:                                                       # "away": back after a while
        secs, lives, asc = extra
        t_zh, t_en = span_text(secs)
        now_zh, now_en = realm_line(realm, stage)
        out = {"big": ("閉關歸來", "WELCOME BACK", 16), "a": ("歷時 " + t_zh, t_en + " PASSED", 12),
               "b": (("飛升 %d 次！" % asc, "ASCENDED %d!" % asc, 12) if asc else
                     ("輪迴 %d 次" % lives, "%d REBIRTHS" % lives, 12) if lives else
                     ("道心安穩", "ALL IS CALM", 12)),
               "c": ("如今" + now_zh, "NOW " + now_en, 12)}
    # the answer to a tap on the screens that have no event line: it takes the last line's place for a moment
    if g["msg_left"] and g["msg"].startswith("g_") and kind in NOTE_SLOTS:
        for slot in NOTE_SLOTS[kind]:
            out[slot] = msg_line(g["msg"], g["arg"]) + (12,)
    return out

# ---------------------------------------------------------------- the app
CJK_GLYPHS = (
    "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"
    "uU6FZtuoBYGe2maQyPcO6sDcGQ4ORLUIg4FjcVrin/hfc/3JF4J/Dn2kloct1Qc5K29Bmqy4uH7n93UbI5F2hzWPkHCUAp7cgMPpOabYhc8jiI"
    "fvZ3X4VlPu8Y6zNb0VOBVPyiD+Z+h4jGnZui0psq6ony27X6+Xe+8ImHld/RgJ/Kr6LkVYfyOcNV/LsrcKApM7Vt26yKrIExH6ktvajn1U2dRc"
    "zQTJEYXcpl5f/lYeVbOCm/ipViy3VRHjyPqTwsATi37Rwu2MyxLGWIWodFxO+aImYO/HwvVhsRFeQDI//Frz2kPEcbQp/JxPwE552QdXO9net1"
    "PxWbVsOuFQQ/Bg5sMPCviBs8GnBskAcXRe3RH1am4wqx40/tZgwuESxRKV1EzEDtectG/INh0/VSlvadL9+ieJ8IzANvPu9VfEkkb01I3ijZxa"
    "wTLM2jE1rBZmxS84VbRGOapWDlsfMD1TF6sbI4CZ3xk/c6bUd7Ykup26lKQ2LI5uI5/+Xv3Bp546bymd2vJLcoSIwmyhuqtWMcSo3njmcqn0Sc"
    "vPUAp3yiVOCkDrM1NZj2Q7QKEViwqIQYzCANg251F1y8umHkfPlmK5cw1vzh1hEwVXpKeVH+ND7I3Yr1pFwJXTEDUVyvBERkOkwgD4uji3p5L2"
    "xwDF8KnC8wT0Y+SD3jUlF5Vfmv/OvDLq2XcpCuPMUd0zaUL0pJBLai7UH2ngymkPvLrCHiL2TNbUNUO/aumWSooHxk0ae++/dQ4iI2SeGq/Qr7"
    "6Ttf/afLyudt5auJyeQwQvH2cGBnd9CKQmxSQ85iDjbhk0lLb+0aQkkhLJwZGPdN044+0/e3Y1+ar7q6x062jmyLFALkFjIKa/9wSdlLRN/vfP"
    "V69Fb3BJYUvcMGtdedZiPyVmudmq5iroP7iun6ykzluF/FDVsKmrmqq0ClN2q6jlwrXHWiOSS0D0y2gWkUl5J4sw8mHI0tyI2K8J8Hmvi889XL"
    "Rx3BLrQEzHnKO2zNOFpNoMPilfD+uMNp1BYXhUsGHN7ceiEx9qgwxA6baLj8EZEcr+fqCoKPevZeYaEmbnp8FY6BiGWU48VU7lCxOp397hNd45"
    "JvfF75q3TPlug+jcxV7F21gzffCe1t1BmpsDpHM5Y4kvKMOsRJEFsf6j3CPxmVD1wq12xQpV9VGje8Cq9xPO1hzutxFWZ9xHXNogJlQyHlM4k0"
    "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"
)
OFFLINE_CAP = 8 * 3600             # seconds of absence that are made up
AWAY_MIN = 120                     # a shorter gap is just caught up, without a summary
AWAY_SHOW = 20
SAVE_EVERY = 60
SHEET_EVERY, SHEET_FOR = 60, 7     # now and then the record of the life is shown for a few seconds

class App:
    def __init__(self, now=time.time, rng=None, persist=True, load=None, save=None, text=None):
        """load(defaults)/save(d): the save file; rng: the fortune; text: a GdiText-like object (None: Windows' font)."""
        self.now, self.rng = now, rng or random.Random()
        self.load = load or (load_settings if persist else dict)
        self.save = save or (save_settings if persist else lambda d: None)
        self.words = Words(text)
        d = self.load({"game": {}, "saved": 0.0})
        t = now()
        self.last = self.saved_at = t
        self.away, self.away_until = None, 0.0
        g = d.get("game")
        if g and valid_game(g):
            self.g = g
            gap = t - d.get("saved", 0.0)
            if d.get("saved", 0.0) > 0 and gap >= 1:
                self.catch_up(int(min(gap, OFFLINE_CAP)))
        else:
            self.g = new_game(self.rng)
        self.marker = self.mark()
    def start(self):
        pass
    def stop(self):
        self.tick()
        self.write()
    def mark(self):
        """What makes the story worth writing down at once."""
        return (self.g["life"]["no"], self.g["life"]["realm"], self.g["phase"] == "dead", self.g["ascended"])
    def write(self):
        self.saved_at = self.now()
        self.save({"game": self.g, "saved": float(self.saved_at)})
    def catch_up(self, n):
        no, asc = self.g["life"]["no"], self.g["ascended"]
        for _ in range(n):
            step(self.g, self.rng)
        if n >= AWAY_MIN:
            self.away = (n, self.g["life"]["no"] - no, self.g["ascended"] - asc)
            self.away_until = self.now() + AWAY_SHOW
    def tick(self):
        t = self.now()
        gap = t - self.last
        if gap < 0 or gap != gap:                              # the PC's clock was set back
            # times remembered from before would lie in the future: no more saving, and a summary that never leaves
            self.last = self.saved_at = t
            self.away = None
            return
        n = int(gap)
        if n >= AWAY_MIN:                                      # the PC slept
            self.last = t
            self.catch_up(min(n, OFFLINE_CAP))
        elif n:
            self.last += n
            for _ in range(n):
                step(self.g, self.rng)
    def on_key(self, key):
        if key != "F13":
            return
        had = self.away
        self.tick()
        if self.away is not had and self.away:                 # this tap found the PC just awake: show what happened
            return
        if self.away and self.now() < self.away_until:         # the first tap only puts the summary away
            self.away = None
            return
        gift(self.g, self.rng)
    def screen(self):
        g = self.g
        if self.away and self.now() < self.away_until:
            return "away"
        if g["phase"] != "sit":
            return g["phase"]
        if not g["msg_left"] and g["clock"] % SHEET_EVERY >= SHEET_EVERY - SHEET_FOR:
            return "sheet"
        return "sit"
    def snapshot(self):
        self.tick()
        mark = self.mark()
        if mark != self.marker and self.now() - self.saved_at >= 5 or self.now() - self.saved_at >= SAVE_EVERY:
            self.marker = mark
            self.write()
        return self.picture(self.screen())
    def picture(self, kind):
        """The snapshot of one screen: plain data only."""
        g, life = self.g, self.g["life"]
        texts = {k: self.words(zh, en, px) for k, (zh, en, px) in lines_for(kind, g, self.away).items()}
        t = 0 if kind in ("sheet", "away") else g["clock"]     # still pictures are sent once
        return dict(kind=kind, t=t, realm=life["realm"], xp=int(life["xp"] * 100),
                    msg=g["msg"] if g["msg_left"] and kind == "sit" else "", left=g["left"] if g["phase"] != "sit" else 0,
                    charges=g["charges"], final=life["realm"] == len(REALMS) - 1, sect=life["sect"], text=texts)

# ---------------------------------------------------------------- drawing
AURA = ((140, 235, 205), (105, 195, 255), (255, 200, 70), (255, 145, 95), (200, 140, 255), (125, 155, 255),
        (255, 120, 190), (255, 232, 160), (160, 225, 255))
# skies: top, middle, horizon, far range, near range, cloud, celestial body
SKIES = (((22, 44, 92), (78, 128, 168), (246, 184, 146), (86, 122, 150), (36, 70, 92), (255, 226, 214), (255, 236, 200)),
         ((38, 30, 84), (150, 74, 112), (255, 168, 92), (112, 72, 112), (58, 38, 72), (255, 190, 160), (255, 214, 130)),
         ((4, 8, 32), (20, 30, 78), (66, 70, 132), (44, 52, 100), (18, 24, 56), (120, 134, 196), (230, 238, 255)),
         ((24, 6, 46), (82, 30, 108), (206, 96, 150), (92, 48, 118), (44, 20, 66), (226, 160, 220), (255, 220, 240)),
         ((8, 8, 18), (30, 32, 54), (78, 82, 108), (44, 48, 70), (20, 22, 36), (96, 100, 128), (150, 160, 190)))
SKIN, SKIN_LO, HAIR, HAIR_HI = (248, 208, 176), (214, 160, 132), (28, 22, 40), (86, 74, 116)
ROBE, ROBE_MID, ROBE_LO = (240, 244, 250), (188, 200, 224), (126, 140, 178)
ROCK, ROCK_HI = (30, 30, 46), (70, 74, 100)
GOLD = (255, 208, 96)

def tier(realm):
    return min(4, realm // 2)

def ellipse(cv, cx, cy, rx, ry, c, a=1.0):
    """Smooth filled ellipse, kept inside the safe area."""
    k = min(rx, ry)
    for yy in range(max(0, int(cy - ry - 1)), min(H, int(cy + ry + 2))):
        for xx in range(max(X0, int(cx - rx - 1)), min(X1 + 1, int(cx + rx + 2))):
            d = math.hypot((xx + 0.5 - cx) / rx, (yy + 0.5 - cy) / ry)
            cv.blend(xx, yy, c, a * _cov((1.0 - d) * k))

def glow(cv, cx, cy, r, c, a):
    """A soft round light that fades to nothing at radius r."""
    for yy in range(max(0, int(cy - r)), min(H, int(cy + r + 1))):
        for xx in range(max(X0, int(cx - r)), min(X1 + 1, int(cx + r + 1))):
            d = math.hypot(xx + 0.5 - cx, yy + 0.5 - cy) / r
            if d < 1.0:
                cv.blend(xx, yy, c, a * (1.0 - d) * (1.0 - d * 0.4))

_backdrops = {}

def backdrop(n):
    """Sky, sun or moon, two mountain ranges and mist of one tier; computed once."""
    if n not in _backdrops:
        top, mid, low, far, near, _, orb = SKIES[n]
        cv = Canvas()
        viz_vgrad(cv, (top, mid, low), 0, 62)
        viz_vgrad(cv, (low, viz_mix(low, near, 0.7)), 62, H - 62)
        if n >= 2:
            for i in range(38):
                x, y = X0 + int(viz_rand(i, 11) * VIZ_W), int(viz_rand(i, 12) * 40)
                cv.blend(x, y, (255, 255, 255), 0.3 + 0.6 * viz_rand(i, 13))
        if n < 4:
            glow(cv, 121, 25, 17, orb, 0.55)
            cv.dot(121, 25, 6.5, orb)
            if n == 2:                                       # a crescent moon
                cv.dot(124.5, 22.5, 5.5, viz_mix(top, mid, 0.75))
        viz_poly(cv, ((21, 52), (30, 40), (37, 46), (48, 29), (55, 38), (61, 34), (73, 55), (90, 48), (101, 33),
                      (106, 40), (112, 36), (127, 50), (134, 43), (140, 47), (140, 86), (21, 86)), far)
        viz_poly(cv, ((48, 29), (52, 34.4), (49, 34), (47, 37), (45, 33.5)), viz_mix(far, (255, 255, 255), 0.45))
        viz_poly(cv, ((101, 33), (104, 37), (101.5, 36.5), (99, 39), (98, 36.5)), viz_mix(far, (255, 255, 255), 0.45))
        for i, y in enumerate((52, 55, 58)):                 # mist between the ranges
            cv.rect(X0, y, VIZ_W, 3, viz_mix(far, low, 0.22 + 0.1 * i))
        viz_poly(cv, ((21, 57), (27, 52), (33, 60), (41, 50), (45, 54), (58, 68), (70, 72), (96, 70), (112, 58),
                      (117, 61), (126, 50), (131, 56), (140, 53), (140, 86), (21, 86)), near)
        _backdrops[n] = bytes(cv.px)
    return _backdrops[n]

def cloud(cv, x, y, s, c, a):
    ellipse(cv, x, y, 13 * s, 3.2 * s, c, a)
    ellipse(cv, x - 4 * s, y - 2 * s, 6 * s, 3.5 * s, c, a)
    ellipse(cv, x + 3 * s, y - 1.5 * s, 5 * s, 3 * s, c, a)

def drift(t, speed_, start):
    """Where a cloud is: across the safe area and round again."""
    return X0 - 16 + (start + t * speed_) % (VIZ_W + 32)

def draw_sky(cv, realm, t):
    n = tier(realm)
    cv.px = bytearray(backdrop(n))
    c = SKIES[n][5]
    cloud(cv, drift(t, 1.0, 22), 21, 0.8, c, 0.34)
    cloud(cv, drift(t, 2.0, 104), 45, 1.0, c, 0.42)

def draw_peak(cv):
    """The flat-topped crag the cultivator sits on, with a small old pine."""
    viz_poly(cv, ((55, 66), (63, 63.5), (97, 63.5), (107, 66), (102, 72), (110, 86), (52, 86), (59, 74)), ROCK)
    cv.polyline([(56, 66), (63, 64), (97, 64), (106, 66)], 1.4, ROCK_HI)
    cv.polyline([(64, 70), (60, 80)], 1.2, ROCK_HI, 0.6)
    cv.polyline([(94, 69), (100, 82)], 1.2, ROCK_HI, 0.6)
    cv.polyline([(31, 86), (33, 66), (31, 55), (36, 47)], 2.4, (44, 28, 30))      # the pine
    for x, y, rx in ((37, 46, 10), (29, 54, 8), (40, 59, 7)):
        ellipse(cv, x, y, rx, 3.0, (18, 58, 52))
        ellipse(cv, x - 1, y - 1, rx - 2, 1.8, (40, 96, 78))

def draw_aura(cv, realm, t, strength=1.0, cx=80, cy=48):
    c = AURA[realm]
    pulse = (0.0, 1.6, 2.6, 1.6)[t % 4]
    glow(cv, cx, cy, 22 + realm * 1.6 + pulse, c, min(0.9, (0.42 + realm * 0.04) * strength))
    if realm >= 2:
        cv.ring(cx, 40, 13.5, 1.2, c, a=0.85)                           # a halo from the golden core on
    if realm >= 4:
        cv.ring(cx, 40, 18.0, 1.0, c, 0.72, start=t * 40.0, a=0.6)
    if realm >= 6:
        cv.ring(cx, 40, 22.0, 1.0, (255, 255, 255), 0.4, start=180 - t * 30.0, a=0.45)
    for i in range(min(8, realm + 2)):                                  # motes of qi circling
        a = t * 0.55 + i * 2 * math.pi / min(8, realm + 2)
        x, y = cx + math.cos(a) * 27, cy + math.sin(a) * 13
        cv.dot(x, y, 2.4, c, 0.35)
        cv.dot(x, y, 1.1, (255, 255, 255), 0.9)

def draw_cultivator(cv, realm, cx=80, dy=0, sash=None, eyes=True):
    """Our own cultivator sitting cross-legged: top-knot with a pin, pale robe with wide sleeves, a sash and the
    light at the dantian in the colour of the realm. (cx, dy) moves the figure."""
    c = sash or AURA[realm]
    def p(pts):
        return [(cx + x, y + dy) for x, y in pts]
    # hair behind the shoulders
    viz_poly(cv, p(((-6.5, 34), (6.5, 34), (9, 49), (5, 47), (-5, 47), (-9, 49))), HAIR)
    # the crossed legs
    viz_poly(cv, p(((-19, 63), (-15, 58), (-7, 54), (7, 54), (15, 58), (19, 63), (13, 65.5), (-13, 65.5))), ROBE_MID)
    cv.polyline(p(((-17, 62.5), (-3, 60.5), (8, 64))), 1.3, ROBE_LO)
    cv.polyline(p(((17, 62.5), (6, 60.5))), 1.3, ROBE_LO)
    # torso, with a collar trimmed in the realm's colour
    viz_poly(cv, p(((-8, 56), (-7, 45), (-3, 42.5), (3, 42.5), (7, 45), (8, 56))), ROBE)
    trim = viz_mix(c, (40, 50, 90), 0.3)
    cv.polyline(p(((-3.5, 43), (1.5, 50))), 1.7, trim)
    cv.polyline(p(((3.5, 43), (-0.5, 47.5))), 1.7, trim)
    # wide sleeves resting on the knees
    for s in (-1, 1):
        viz_poly(cv, p(((5 * s, 44), (9 * s, 46), (15 * s, 57), (10 * s, 61), (2 * s, 58.5), (7 * s, 53))), ROBE)
        cv.polyline(p(((7 * s, 46.5), (10 * s, 54), (3 * s, 57.8))), 1.2, ROBE_LO)
    # hands in the lap, and the light of the core above them
    ellipse(cv, cx - 1.8, 58.4 + dy, 2.8, 1.6, SKIN)
    ellipse(cv, cx + 1.8, 58.4 + dy, 2.8, 1.6, SKIN_LO)
    glow(cv, cx, 54 + dy, 7, c, 0.95)
    cv.dot(cx, 54 + dy, 2.3, c)
    cv.dot(cx - 0.4, 53.6 + dy, 1.2, (255, 255, 255))
    # neck and head
    cv.rect(cx - 2, 40 + dy, 4, 3, SKIN_LO)
    ellipse(cv, cx, 35.5 + dy, 5.6, 6.2, SKIN)
    # hair: fringe, side locks, top-knot and pin
    viz_poly(cv, p(((-6, 36), (-5.8, 31), (-3, 28.6), (3, 28.6), (5.8, 31), (6, 36), (4.4, 32.6), (0.6, 31), (-1.5, 33),
                    (-4.6, 33.4))), HAIR)
    cv.polyline(p(((-5.6, 33), (-6.2, 42))), 1.6, HAIR)
    cv.polyline(p(((5.6, 33), (6.2, 42))), 1.6, HAIR)
    ellipse(cv, cx, 26.8 + dy, 3.4, 2.8, HAIR)
    cv.polyline(p(((-5.5, 27.8), (5.5, 25.6))), 1.1, GOLD)
    cv.dot(cx + 5.6, 25.5 + dy, 1.3, GOLD)
    cv.polyline(p(((-3, 30), (-0.5, 29.4))), 1.0, HAIR_HI)
    if eyes:                                                             # closed in meditation
        cv.polyline(p(((-3.6, 36), (-2.6, 36.8), (-1.4, 36.2))), 0.9, HAIR)
        cv.polyline(p(((1.4, 36.2), (2.6, 36.8), (3.6, 36))), 0.9, HAIR)
        cv.blend(cx, 39 + dy, (200, 96, 96), 0.8)
    if realm == 3 or realm >= 7:                                         # a mark on the brow
        cv.dot(cx, 33.6 + dy, 0.9, (235, 70, 90))

def sparkle(cv, x, y, r, c, a=1.0):
    cv.polyline([(x - r, y), (x + r, y)], 1.0, c, a)
    cv.polyline([(x, y - r), (x, y + r)], 1.0, c, a)
    cv.dot(x, y, 1.2, (255, 255, 255), a)

GIFT_ART = ("g_stone", "g_herb", "g_qi", "g_frag", "g_frag2", "g_pill")

def draw_gift(cv, msg, x, y):
    """The thing itself, coming down in a shaft of light: what a tap brought is seen before it is read."""
    cv.polyline([(x + 14, 20), (x, y)], 5.0, GOLD, 0.22)
    cv.polyline([(x + 10, 25), (x + 2, y - 4)], 1.2, (255, 255, 255), 0.7)
    glow(cv, x, y, 14, GOLD, 0.95)
    if msg == "g_stone":
        viz_poly(cv, ((x, y - 9), (x + 6, y - 3), (x + 3.5, y + 7), (x - 3.5, y + 7), (x - 6, y - 3)), (60, 170, 235))
        viz_poly(cv, ((x, y - 9), (x, y + 7), (x - 3.5, y + 7), (x - 6, y - 3)), (185, 242, 255))
    elif msg == "g_herb":
        cv.polyline([(x, y + 8), (x, y - 4)], 1.8, (34, 110, 56))
        for dx, dy in ((-4.5, 1), (4.5, -1), (-3.5, -5), (3.5, -7)):
            ellipse(cv, x + dx, y + dy, 4.6, 2.3, (58, 190, 90))
    elif msg in ("g_qi", "g_pill"):
        body = (80, 210, 190) if msg == "g_qi" else (232, 66, 82)
        cv.dot(x, y, 7.5, (90, 48, 20))
        cv.dot(x, y, 6.3, body)
        cv.dot(x - 2, y - 2.2, 2.0, (255, 255, 255))
        if msg == "g_pill":
            cv.ring(x, y, 10.0, 1.2, GOLD)
    else:
        for k in ((-3, 2), (0, 0)) if msg == "g_frag" else ((-5, 3), (-2, 1), (1, -1)):
            cv.rrect(x - 6 + k[0], y - 7 + k[1], 12, 14, 1.5, (150, 100, 56))
            cv.rrect(x - 5 + k[0], y - 6 + k[1], 10, 12, 1, (250, 238, 204))
        for i in range(3):
            cv.rect(x - 3, y - 4 + i * 3, 7, 1, (130, 90, 60))
    sparkle(cv, x + 10, y - 9, 3, GOLD)
    sparkle(cv, x - 10, y + 6, 2.2, (255, 255, 255))

def draw_event(cv, msg, t, sect):
    """What just happened, shown beside the cultivator."""
    x, y = 116, 52
    bob = t % 2
    msg = msg.split(".")[0]                                           # which line of its kind does not matter here
    if msg.startswith("g_"):                                          # a gift falls from above
        if msg in GIFT_ART:
            draw_gift(cv, msg, 108, 36 + bob * 2)
    elif msg in ("herb", "herb2"):
        glow(cv, x, y, 13, (130, 255, 150), 0.5)
        cv.polyline([(x, y + 11), (x + 1, y + 2), (x, y - 5)], 1.6, (60, 150, 80))
        for s, yy in ((-1, 0), (1, -3), (-1, -6)):
            ellipse(cv, x + 4 * s, y + yy + bob, 4.2, 2.0, (110, 220, 120))
        cv.dot(x, y - 7, 2.3, (255, 110, 120))
        if msg == "herb2":
            ellipse(cv, x, y + 5, 7, 3, (214, 90, 60))
            ellipse(cv, x, y + 4, 5, 1.6, (240, 150, 90))
    elif msg == "stone":
        glow(cv, x, y + 3, 14, (120, 220, 255), 0.5)
        for dx, dy_, s in ((-5, 6, 0.8), (6, 7, 0.7), (0, 1, 1.25)):
            a, b = x + dx, y + dy_
            viz_poly(cv, ((a, b - 8 * s), (a + 4 * s, b - 3 * s), (a + 2.5 * s, b + 4 * s), (a - 2.5 * s, b + 4 * s),
                          (a - 4 * s, b - 3 * s)), (90, 200, 250))
            viz_poly(cv, ((a, b - 8 * s), (a, b + 4 * s), (a - 2.5 * s, b + 4 * s), (a - 4 * s, b - 3 * s)), (180, 240, 255))
        sparkle(cv, x + 9, y - 6 + bob * 2, 2.5, (255, 255, 255))
    elif msg in ("pill", "buy"):
        glow(cv, x, y, 13, (255, 170, 80), 0.55)
        ellipse(cv, x, y + 5, 8, 7, (190, 84, 40))                   # a gourd of pills
        ellipse(cv, x, y - 4, 5, 4.6, (214, 108, 48))
        ellipse(cv, x - 3, y + 3, 2.2, 3, (250, 170, 100), 0.8)
        cv.rect(x - 1, y - 11, 3, 3, (120, 80, 40))
        cv.polyline([(x - 4, y), (x + 4, y)], 1.4, (230, 50, 60))
        cv.dot(x + 10, y - 7 + bob, 2.4, GOLD)
    elif msg == "page":
        glow(cv, x, y, 13, (255, 240, 180), 0.5)
        cv.rrect(x - 8, y - 7 + bob, 17, 14, 2, (236, 222, 186))
        for i in range(3):
            cv.rect(x - 5, y - 4 + i * 4 + bob, 11 - i * 2, 1, (130, 100, 70))
        cv.polyline([(x - 9, y - 8 + bob), (x + 9, y - 8 + bob)], 2.6, (170, 60, 50))
        cv.polyline([(x - 9, y + 7 + bob), (x + 9, y + 7 + bob)], 2.6, (170, 60, 50))
    elif msg == "cave":
        ellipse(cv, x + 2, y + 5, 17, 17, (52, 46, 70))
        ellipse(cv, x + 2, y + 9, 10, 12, (255, 196, 90))
        ellipse(cv, x + 2, y + 11, 6, 9, (255, 240, 190))
        cv.rect(x - 16, 64, 36, 3, (52, 46, 70))
        for i, (dx, dy_) in enumerate(((-13, -13), (12, -15), (0, -18))):
            sparkle(cv, x + dx, y + dy_ + (t + i) % 2 * 2, 2.5, GOLD)
    elif msg in ("win", "lose"):
        dx = 6 if msg == "win" else -3
        a, b = x + dx, y + bob
        dark = (26, 10, 34)
        viz_poly(cv, ((a - 13, b + 12), (a - 11, b - 2), (a - 12, b - 13), (a - 5, b - 7), (a + 3, b - 7), (a + 9, b - 14),
                      (a + 9, b - 2), (a + 15, b + 3), (a + 13, b + 12)), dark)
        cv.polyline([(a - 12, b - 13), (a - 5, b - 7), (a + 3, b - 7), (a + 9, b - 14)], 1.2, (190, 110, 220))
        for ex in (-6, 3):
            glow(cv, a + ex, b, 4.5, (255, 70, 60), 0.9)
            cv.polyline([(a + ex - 1.6, b - 0.8), (a + ex + 1.6, b + 0.6 if ex < 0 else b - 2.2)], 1.6, (255, 190, 80))
        viz_poly(cv, ((a - 5, b + 5), (a - 2, b + 8), (a, b + 5), (a + 2, b + 8), (a + 4, b + 5)), (240, 240, 250))
        if msg == "win":
            cv.polyline([(98, 30), (112, 48), (124, 62)], 2.6, (180, 235, 255), 0.6)      # a sword light
            cv.polyline([(98, 30), (112, 48), (124, 62)], 1.0, (255, 255, 255))
    elif msg in ("heart_ok", "heart_bad"):
        a = 0.85 if msg == "heart_bad" else 0.5
        for i, (hx, hy, r) in enumerate(((112, 34, 10), (120, 46, 7), (108, 49, 5))):
            hx += (t + i) % 2
            glow(cv, hx, hy, r + 5, (150, 40, 190), a)
            ellipse(cv, hx, hy, r * 0.8, r * 0.8, (40, 6, 58), a)
        for ex in (108, 116):
            cv.polyline([(ex - 1.5, 31), (ex + 1.5, 33 if ex < 112 else 29)], 1.6, (255, 90, 200))
        cv.polyline([(108, 39), (110, 37.6), (112, 39), (114, 37.6), (116, 39)], 1.0, (255, 90, 200), a)
    elif msg in ("sect", "meet"):
        cv.polyline([(x - 7, 65), (x - 7, y - 20)], 1.6, (200, 180, 140))
        col = ((60, 150, 190), (214, 110, 80), (110, 120, 200), (150, 200, 230), (80, 150, 100))[sect % len(SECTS)]
        viz_poly(cv, ((x - 6, y - 19), (x + 12, y - 17 + bob), (x + 8, y - 11), (x + 12, y - 5 + bob), (x - 6, y - 4)), col)
        cv.ring(x, y - 11.5, 3.5, 1.4, (255, 255, 255))
        cv.dot(x - 7, y - 21, 1.8, GOLD)
    elif msg == "stroll":
        cv.polyline([(x, 24), (x, y - 12)], 1.0, (200, 180, 140))
        glow(cv, x, y - 3, 15, (255, 140, 70), 0.55)
        ellipse(cv, x + bob, y - 3, 8, 9, (222, 64, 52))
        ellipse(cv, x + bob, y - 3, 3.5, 8, (250, 120, 80), 0.8)
        cv.rect(x - 4 + bob, y - 13, 9, 2, GOLD)
        cv.rect(x - 4 + bob, y + 6, 9, 2, GOLD)
        cv.polyline([(x + bob, y + 8), (x + bob, y + 13)], 1.4, GOLD)
    elif msg == "friend":                                              # a fellow seeker with a cup of tea
        ellipse(cv, x + 4, y + 10, 10, 4.5, (80, 130, 120))
        viz_poly(cv, ((x - 1, y + 10), (x + 1, y - 2), (x + 7, y - 2), (x + 9, y + 10)), (120, 180, 160))
        ellipse(cv, x + 4, y - 6, 4.4, 4.8, SKIN)
        viz_poly(cv, ((x - 0.8, y - 6), (x, y - 10), (x + 4, y - 11.6), (x + 8, y - 10), (x + 9, y - 3), (x + 7, y - 8)), HAIR)
        ellipse(cv, x + 4, y - 12.4, 2.4, 2.0, HAIR)
        cv.rect(x + 2, y - 6, 2, 1, HAIR)
        cv.rect(x + 6, y - 6, 2, 1, HAIR)
        cv.rrect(x - 6, y + 2, 5, 4, 1.5, (240, 240, 230))
        cv.blend(x - 4, y - 1 - bob, (255, 255, 255), 0.7)
        cv.blend(x - 3, y - 3 - bob, (255, 255, 255), 0.5)
    elif msg == "peach":
        glow(cv, x, y, 14, (255, 150, 170), 0.6)
        ellipse(cv, x - 2.5, y + 1 + bob, 6.5, 7, (255, 130, 140))
        ellipse(cv, x + 2.5, y + 1 + bob, 6.5, 7, (255, 160, 150))
        viz_poly(cv, ((x - 4, y - 3 + bob), (x, y - 9 + bob), (x + 4, y - 3 + bob)), (255, 130, 140))
        ellipse(cv, x + 7, y + 7, 5, 2.4, (90, 180, 90))
    elif msg == "hint":
        cv.rrect(102, 42 - bob, 30, 13, 4, (250, 250, 252), 0.95)
        csmooth(cv, "INS", 45 - bob, 7, (24, 24, 34), 0.19, cx=117)
    elif msg == "calm":
        for i in range(3):                                             # petals on the wind
            px, py = drift(t, 5, 30 + i * 41), 24 + i * 11 + (t + i) % 3 * 3
            if px < 62 or px > 98:
                ellipse(cv, px, py, 2.4, 1.4, (255, 180, 200), 0.9)

def blit(cv, rows, x, y, color, a=1.0):
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != "0" and X0 <= x + dx <= X1:
                cv.blend(x + dx, y + dy, color, a * int(ch, 16) / 15.0)

def item_width(item):
    return item[1] if item[0] == "R" else smooth_width(item[1], max(7, item[2] - 4))

def put(cv, item, x, y, color, align="c", shadow=False):
    """A text item whose line starts at y; x is its left edge, centre or right edge (align l, c, r)."""
    w = item_width(item)
    x0 = int(x if align == "l" else x - w / 2.0 if align == "c" else x - w + 1)
    x0 = max(X0 + 1, min(x0, X1 - w))
    if shadow:
        put(cv, item, x0 + 1, y + 1, (0, 0, 0), "l")
    if item[0] == "R":
        blit(cv, item[2], x0, y, color)
    else:
        size = max(7, item[2] - 4)
        draw_smooth(cv, item[1], x0, y + max(0, (item[2] + 1 - size) // 2), size, color)

def chip(cv, item, x, color, align):
    """A label on a dark pill, so that it reads against any sky."""
    w = item_width(item)
    x0 = x if align == "l" else x - w - 5
    cv.rrect(x0, 2, w + 6, 15, 6, (6, 6, 14), 0.62)
    put(cv, item, x0 + 3, 3, color, "l")

def foot_card(cv, item, color, xp=None, realm=0):
    cv.rrect(X0 + 1, 68, VIZ_W - 2, 18, 5, (6, 6, 14), 0.78)
    put(cv, item, CX, 69, color)
    if xp is not None:
        bar(cv, X0 + 8, 83, VIZ_W - 16, 2, xp / 100.0, AURA[realm], GRAY4)

def bolt(cv, x0, x1, y1, seed, a=1.0):
    """A jagged stroke of lightning from the clouds down to (x1, y1)."""
    pts = [(x0, 8.0)]
    n = 6
    for i in range(1, n):
        f = i / n
        pts.append((x0 + (x1 - x0) * f + (viz_rand(i, seed) - 0.5) * 17, 8 + (y1 - 8) * f))
    pts.append((x1, y1))
    cv.polyline(pts, 5.0, (110, 140, 255), 0.4 * a)
    cv.polyline(pts, 2.2, (190, 215, 255), a)
    cv.polyline(pts, 0.9, (255, 255, 255), a)
    mid = pts[3]
    cv.polyline([mid, (mid[0] + (9 if seed % 2 else -9), mid[1] + 6), (mid[0] + (10 if seed % 2 else -10), mid[1] + 13)],
                1.2, (200, 220, 255), 0.85 * a)

def storm(cv, t, final):
    cv.rrect(X0, -10, VIZ_W, 24, 8, (14, 12, 30), 0.85)
    for i in range(7):
        x = X0 + 6 + i * 18 + (t + i) % 2 * 2
        ellipse(cv, x, 11 + (i % 2) * 3, 13, 6, (34, 30, 62))
        ellipse(cv, x - 3, 8 + (i % 2) * 3, 8, 3.5, (60, 54, 100), 0.8)

def rays(cv, cx, cy, t, c, n=12, a=0.3, reach=95):
    for i in range(n):
        ang = (i + (t % 2) * 0.5) * 2 * math.pi / n
        d = 0.09
        viz_poly(cv, ((cx, cy), (cx + math.cos(ang - d) * reach, cy + math.sin(ang - d) * reach),
                      (cx + math.cos(ang + d) * reach, cy + math.sin(ang + d) * reach)), c, a)

def render(s):
    cv = Canvas()
    kind, t, realm, text = s["kind"], s["t"], s["realm"], s["text"]
    c = AURA[realm]
    if kind == "sit":
        msg = s["msg"]
        kind_ = msg.split(".")[0]
        behind = kind_ in ("heart_ok", "heart_bad", "cave")            # drawn behind the cultivator
        draw_sky(cv, realm, t)
        draw_peak(cv)
        if behind:
            draw_event(cv, msg, t, s["sect"])
        draw_aura(cv, realm, t)
        draw_cultivator(cv, realm)
        if msg and not behind:
            draw_event(cv, msg, t, s["sect"])
        chip(cv, text["realm"], X0 + 1, c, "l")
        chip(cv, text["no"], X1, LABEL, "r")
        color = GOLD if msg.startswith("g_") or kind_ in ("cave", "hint") else LABEL if msg else (196, 196, 206)
        foot_card(cv, text["foot"], color, s["xp"], realm)
        for i in range(CHARGES):                                       # gifts ready to send, under the realm
            x, y = 26 + i * 6, 21
            cv.dot(x, y, 2.8, (6, 6, 14), 0.65)
            cv.dot(x, y, 1.8, GOLD if i < s["charges"] else GRAY3)
    elif kind == "break":
        sky = realm >= 2
        draw_sky(cv, 8 if sky else realm, t)
        draw_peak(cv)
        k = t % 3
        for i in range(3):                                             # qi drawn upwards
            x = 80 + (i - 1) * 17
            cv.polyline([(x, 66 - (k + i) % 3 * 6), (x, 44 - (k + i) % 3 * 6)], 2.0, c, 0.45)
        glow(cv, 80, 46, 36 + t % 2 * 5, c, 0.8)
        viz_poly(cv, ((72, 0), (88, 0), (92, 64), (68, 64)), c, 0.2)
        cv.ring(80, 47, 24 + t % 3 * 3, 1.4, (255, 255, 255), a=0.55)
        draw_cultivator(cv, realm, eyes=True)
        if sky:
            storm(cv, t, s["final"])
            bolt(cv, (58, 104, 72, 96)[t % 4], 80 + (-3, 3, 0, 2)[t % 4], 26, t % 7 + 1)
            if s["final"] or t % 2:
                bolt(cv, (122, 36)[t % 2], (108, 52)[t % 2], 63, t % 5 + 9, 0.8)
            glow(cv, 80, 26, 10, (220, 235, 255), 0.85)
        if not sky:
            chip(cv, text["realm"], X0 + 1, c, "l")
            chip(cv, text["no"], X1, LABEL, "r")
        foot_card(cv, text["foot"], (255, 236, 150) if sky else LABEL)
    elif kind == "win":
        draw_sky(cv, realm, t)
        rays(cv, 80, 46, t, c, 14, 0.28)
        draw_peak(cv)
        draw_aura(cv, realm, t, 1.5)
        draw_cultivator(cv, realm)
        for i in range(9):
            x = X0 + 6 + viz_rand(i, 5) * (VIZ_W - 12)
            y = 22 + (viz_rand(i, 6) * 46 - t * 6) % 46
            if not 66 < x < 94:
                sparkle(cv, x, y, 2.0 + i % 2, c)
        cv.rrect(38, 2, 85, 21, 8, (6, 6, 14), 0.72)
        put(cv, text["big"], CX, 4, (255, 232, 140))
        foot_card(cv, text["foot"], c)
    elif kind == "fail":
        draw_sky(cv, realm, t)
        draw_peak(cv)
        glow(cv, 80, 48, 20, (120, 40, 60), 0.6)
        draw_cultivator(cv, realm, dy=1, sash=(150, 110, 130))
        for i in range(5):                                             # the gathered qi scatters
            a = i * 1.27 + 0.4
            r = 16 + (s["left"] * -4 + i * 3) % 14
            cv.dot(80 + math.cos(a) * r * 1.4, 44 - abs(math.sin(a)) * r * 0.8, 1.6, c, 0.8)
        viz_shade(cv, 0.6, range(0, 68))
        cv.rrect(38, 2, 85, 21, 8, (6, 6, 14), 0.8)
        put(cv, text["big"], CX, 4, (255, 130, 120))
        foot_card(cv, text["foot"], (210, 210, 222))
    elif kind == "dead":
        viz_vgrad(cv, ((4, 4, 12), (14, 10, 30), (40, 24, 48)))
        for i in range(16):                                            # motes of spirit drifting up
            x = X0 + 4 + viz_rand(i, 21) * (VIZ_W - 8)
            y = (viz_rand(i, 22) * H - t * (3 + i % 3)) % H
            cv.dot(x, y, 0.8 + viz_rand(i, 23), (170, 190, 255), 0.45)
        cv.polyline([(36, 25), (124, 25)], 1.0, (150, 60, 80), 0.8)
        put(cv, text["big"], CX, 4, (236, 96, 100))
        put(cv, text["a"], CX, 30, LABEL)
        put(cv, text["b"], CX, 48, (188, 188, 204))
        put(cv, text["c"], CX, 66, AURA[realm])
    elif kind == "born":
        viz_vgrad(cv, ((8, 14, 34), (20, 44, 66), (52, 74, 82)))
        for r, sweep, spin, a in ((52, 0.7, 34, 0.35), (44, 0.55, -46, 0.3), (60, 0.5, 20, 0.22)):
            cv.ring(80, 30, r, 2.0, (150, 236, 220), sweep, start=(t * spin) % 360, a=a)
        for i in range(12):
            x = X0 + 3 + viz_rand(i, 31) * (VIZ_W - 6)
            y = (viz_rand(i, 32) * H + t * 3) % H
            cv.dot(x, y, 0.9, (255, 226, 150), 0.6)
        cv.rrect(32, 18, 96, 21, 8, (6, 8, 18), 0.66)
        put(cv, text["a"], CX, 2, (150, 236, 220), shadow=True)
        put(cv, text["big"], CX, 20, (255, 236, 170))
        put(cv, text["b"], CX, 46, LABEL, shadow=True)
        put(cv, text["c"], CX, 65, (255, 200, 120), shadow=True)
    elif kind == "ascend":
        viz_vgrad(cv, ((255, 214, 130), (255, 240, 196), (170, 196, 236)))
        rays(cv, 80, 34, t, (255, 255, 255), 16, 0.45)
        k = T_ASCEND - s["left"]
        cloud(cv, 40, 66, 1.3, (255, 255, 255), 0.95)
        cloud(cv, 122, 62, 1.1, (255, 255, 255), 0.9)
        dy = 2 - min(4, k) - t % 2
        glow(cv, 80, 46 + dy, 30, (255, 255, 255), 0.9)
        draw_cultivator(cv, 7, dy=dy, sash=(230, 160, 50))
        cloud(cv, 80, 66 + dy, 1.5, (255, 255, 255), 1.0)
        cv.rrect(36, 1, 89, 19, 8, (90, 40, 20), 0.88)
        put(cv, text["big"], CX, 2, (255, 232, 140))
        which = "b" if k >= 7 else "a"
        foot_card(cv, text[which], (255, 236, 170))
    elif kind == "sheet":
        viz_vgrad(cv, ((30, 20, 16), (16, 12, 14)))
        cv.rrect(X0 + 1, 1, VIZ_W - 2, 84, 6, (44, 32, 26))
        cv.rframe(X0 + 1, 1, VIZ_W - 2, 84, 6, (170, 128, 70), 1.2)
        put(cv, text["big"], X0 + 7, 3, (255, 226, 150), "l")
        put(cv, text["no"], X1 - 7, 3, c, "r")
        cv.rect(X0 + 7, 18, VIZ_W - 14, 1, (120, 90, 56))
        for k, y, col in (("a", 21, LABEL), ("b", 37, (150, 220, 255)), ("c", 53, (190, 240, 180)), ("d", 69, (255, 180, 150))):
            put(cv, text[k], CX, y, col)
    else:                                                              # away
        draw_sky(cv, realm, t)
        viz_shade(cv, 0.45)
        cv.rrect(X0 + 3, 2, VIZ_W - 6, 82, 8, (8, 8, 18), 0.75)
        cv.rframe(X0 + 3, 2, VIZ_W - 6, 82, 8, c, 1.2)
        put(cv, text["big"], CX, 6, (255, 232, 140))
        put(cv, text["a"], CX, 29, LABEL)
        put(cv, text["b"], CX, 47, (255, 190, 150))
        put(cv, text["c"], CX, 65, c)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- samples: previews, demo and the glyph table
SAMPLE_AT = 1000000.0

def sample_app(**life):
    """An app with a fixed cultivator, for previews, the demo and the checks."""
    a = App(now=lambda: SAMPLE_AT, rng=random.Random(7), persist=False, text=cjk_table(CJK_GLYPHS) if CJK_GLYPHS else None)
    a.g = new_game(random.Random(3))
    a.g["life"].update({"name": [1, 2], "no": 3, "root": 3, "origin": 0, "sect": 0, "stones": 86, "pills": 2, "pages": 2})
    a.g["life"].update(life)
    a.g.update(phase="sit", left=0, legacy=9, best=3, clock=5)
    return a

def shot(a, kind, t, **g):
    a.g.update(g)
    a.g["clock"] = t
    return a.picture(kind)

def previews():
    a = sample_app(realm=2, xp=0.55, age=212.0)
    one = shot(a, "sit", 9, msg="stone.0", arg=12, msg_left=5, charges=2)
    two = shot(sample_app(realm=3, xp=1.0, age=430.0), "break", 2, phase="break", left=3)
    b = sample_app(no=4, name=[9, 6], root=4, origin=4)
    three = shot(b, "born", 6, phase="born", left=6, gained=4)
    return [("1_meditating.png", one), ("2_tribulation.png", two), ("3_rebirth.png", three)]

def demo():
    """A short story: a life begins, a gift, the record, a breakthrough, a beast, the trial, the end and the next
    life -- and, many lives later, ascension."""
    frames = []
    a = sample_app(xp=0.05, age=20.0, stones=0, pills=1, pages=0, sect=-1)
    frames += [shot(a, "born", t, phase="born", left=10 - t, gained=4) for t in (1, 2, 3)]
    a.g["life"].update(realm=1, xp=0.7, age=96.0, sect=0, stones=40)
    frames.append(shot(a, "sit", 4, phase="sit", left=0, msg="herb.0", msg_left=5, charges=3))
    a.g["life"]["xp"] = 0.73
    frames.append(shot(a, "sit", 5, msg="hint", msg_left=4))
    frames.append(shot(a, "sit", 6, msg="g_stone", arg=3, msg_left=7, charges=2))
    a.g["life"].update(xp=0.86, stones=43)
    frames.append(shot(a, "sit", 7, msg="g_stone", msg_left=6))
    a.g["life"].update(xp=1.0, age=131.0)
    frames += [shot(a, "break", t, phase="break", left=12 - t, msg_left=0) for t in (8, 9)]
    a.g["life"].update(realm=2, xp=0.0)
    frames += [shot(a, "win", t, phase="win", left=15 - t) for t in (10, 11)]
    a.g["life"].update(xp=0.4, age=240.0)
    frames += [shot(a, "sit", t, phase="sit", left=0, msg="win.0", msg_left=5) for t in (12, 13)]
    frames.append(shot(a, "sheet", 14, msg_left=0))
    a.g["life"].update(xp=1.0, age=388.0)
    frames += [shot(a, "break", t, phase="break", left=21 - t) for t in (15, 16, 17)]
    frames += [shot(a, "dead", t, phase="dead", left=28 - t, cause="sky") for t in (18, 19, 20)]
    b = sample_app(no=4, name=[9, 6], root=4, origin=4)
    frames += [shot(b, "born", t, phase="born", left=31 - t, gained=3) for t in (21, 22, 23)]
    c = sample_app(no=37, name=[9, 6], root=4, realm=8, xp=1.0, age=9120.0)
    frames += [shot(c, "break", t, phase="break", left=30 - t) for t in (24, 25)]
    frames += [shot(c, "ascend", t, phase="ascend", left=40 - t) for t in (26, 28, 33, 34)]
    return frames

def all_lines():
    """Every line the app can put on the screen, as (screen, slot, chinese, english, px), with the widest numbers."""
    out = []
    def take(kind, g, extra=None):
        for slot, (zh, en, px) in lines_for(kind, g, extra).items():
            out.append((kind, slot, zh, en, px))
    g = new_game(random.Random(1))
    life = g["life"]
    for key in MSG:
        for arg in (0, 1, 2, 3, 4) if key == "sect" else (18,):
            g.update(msg=key, arg=arg, msg_left=1)
            take("sit", g)
    g["msg_left"] = 0
    life.update(no=10 ** 8, age=18000.0, extra=9000.0, stones=10 ** 8, pills=3, pages=6)
    g.update(legacy=10 ** 8, ascended=10 ** 8, gained=12)
    for key in MSG:
        if key.startswith("g_"):
            g.update(msg=key, arg=5, msg_left=1)
            for kind in NOTE_SLOTS:
                take(kind, g)
    g["msg_left"] = 0
    for realm in range(len(REALMS)):
        for xp in (0.0, 0.5, 0.8, 1.0):
            life.update(realm=realm, xp=xp)
            g["best"] = realm
            for kind in ("sit", "break", "win", "fail", "dead", "sheet"):
                take(kind, g)
            take("away", g, (OFFLINE_CAP, 0, 0))
    for cause in CAUSES:
        for i in range(len(SURNAMES) * len(GIVEN)):
            life["name"] = [i % len(SURNAMES), i // len(SURNAMES)]
            g["cause"] = cause
            take("dead", g)
    for i in range(len(SURNAMES) * len(GIVEN)):
        life["name"] = [i % len(SURNAMES), i // len(SURNAMES)]
        life.update(origin=i % len(ORIGINS), root=i % len(ROOTS), sect=i % (len(SECTS) + 1) - 1)
        for no in (1, 10 ** 8):
            life["no"] = no
            for kind in ("born", "ascend", "sheet"):
                take(kind, g)
    g["best"] = len(REALMS)
    take("sheet", g)
    for secs, lives, asc in ((150, 0, 0), (3599, 2, 0), (OFFLINE_CAP, 88, 0), (OFFLINE_CAP - 1, 88, 3)):
        take("away", g, (secs, lives, asc))
    return out

def glyph_texts():
    seen = {(12, "0123456789/+"), (16, "0123456789")}
    seen.update((px, zh) for _, _, zh, _, px in all_lines())
    return sorted(seen)

# ---------------------------------------------------------------- checks
def play(seed, lives, legacy=0):
    """Run the story for a number of lives. -> (list of (seconds, realm reached, cause, years), ascensions)."""
    rng = random.Random(seed)
    g = new_game(rng)
    g["legacy"] = legacy
    out, secs, last = [], 0, "born"
    while len(out) < lives:
        step(g, rng)
        secs += 1
        if g["phase"] != last and g["phase"] in ("dead", "ascend"):
            life = g["life"]
            out.append((secs, life["realm"], g["cause"] if g["phase"] == "dead" else "ascend", int(life["age"])))
            secs = 0
        last = g["phase"]
    return out, g["ascended"]

def sim():
    ok = [True]
    def check(name, got, want):
        if got != want:
            ok[0] = False
            print("xiuxian sim FAIL:", name, "got", got, "want", want)

    # ---- the balance, over many lives
    runs = [play(seed, 60) for seed in range(12)]
    lives = sorted(x for r, _ in runs for x in r)
    secs = [x[0] for x in lives]
    check("no life is over in less than four minutes", secs[0] >= 240, True)
    check("no life lasts more than five hours", secs[-1] <= 5 * 3600, True)
    check("a middling life takes a while", 420 <= secs[len(secs) // 2] <= 3600, True)
    check("every way to die happens", sorted({x[2] for x in lives} - {"ascend"}), ["age", "break", "duel", "qi", "sky"])
    firsts = [next((i + 1 for i, x in enumerate(r) if x[2] == "ascend"), 0) for r, _ in runs]
    check("hardly anyone ascends at the first try", sum(f == 1 for f in firsts) <= 1, True)
    rate = sum(n for _, n in runs) / float(len(lives))
    check("ascension is rare", 0.002 <= rate <= 0.10, True)
    check("yet reachable over many lives", sum(1 for f in firsts if f) >= 8, True)
    fresh = [x for seed in range(200, 500) for x in play(seed, 1)[0]]
    check("ascension in a first life is next to unheard of", sum(x[2] == "ascend" for x in fresh) <= 9, True)

    # ---- the gifts: a little help, never decisive
    g = new_game(random.Random(2))
    g.update(phase="sit", left=0)
    for _ in range(CHARGES):
        gift(g, random.Random(5))
    check("three gifts in a row", g["charges"], 0)
    before = (g["life"]["xp"], g["life"]["stones"], g["life"]["pills"])
    gift(g, random.Random(5))
    check("no fourth", (g["msg"], (g["life"]["xp"], g["life"]["stones"], g["life"]["pills"])), ("g_wait", before))
    for _ in range(CHARGE_S):
        step(g, random.Random(5))
    check("one gathers again", g["charges"], 1)
    worst = 0.0
    for seed in range(200):
        g = new_game(random.Random(seed))
        g.update(phase="sit", left=0)
        x = g["life"]["xp"]
        gift(g, random.Random(seed))
        worst = max(worst, g["life"]["xp"] - x)
    check("one gift is under 2% of a realm", 0 < worst < 0.02, True)
    g = new_game(random.Random(2))
    g.update(phase="dead", left=5)
    gift(g, random.Random(1))
    check("no gift for the departed", (g["msg"], g["charges"]), ("g_dead", CHARGES))
    for phase in ("dead", "born", "break", "ascend"):               # a tap is always answered on the screen
        a = sample_app()
        plain = a.picture(phase)
        a.g.update(phase=phase, left=5)
        a.on_key("F13")
        check("a tap shows during " + phase, a.picture(phase)["text"] != plain["text"], True)

    # ---- hours of events: a line does not come back soon
    g, rng, heard, last = new_game(random.Random(8)), random.Random(8), [], None
    for _ in range(6 * 3600):
        step(g, rng)
        if g["recent"][-1:] != last:
            last = g["recent"][-1:]
            heard += last
    back = min(j - i for i, k in enumerate(heard) for j in [next((n for n in range(i + 1, len(heard)) if heard[n] == k), 10 ** 9)])
    check("no event line twice in a row or soon after", back >= 3 and len(heard) > 300, True)
    check("the memory of lines stays small", len(g["recent"]) <= RECENT, True)

    # ---- death and rebirth
    rng = random.Random(4)
    g = new_game(rng)
    g.update(phase="sit", left=0)
    g["life"]["age"] = 119.9
    step(g, rng)
    check("old age", (g["phase"], g["cause"], g["gained"], g["legacy"]), ("dead", "age", 1, 1))
    for _ in range(T_DEAD):
        step(g, rng)
    life = g["life"]
    check("reborn", (g["phase"], life["no"], life["realm"], life["age"], g["legacy"]), ("born", 2, 0, 20.0, 1))
    for _ in range(T_BORN):
        step(g, rng)
    check("sits down again", g["phase"], "sit")

    # ---- the saved story
    stored = {}
    clock = [5000.0]
    def make(rng_seed=9):
        return App(now=lambda: clock[0], rng=random.Random(rng_seed), load=lambda d: dict(d, **json.loads(json.dumps(stored))),
                   save=lambda d: stored.update(json.loads(json.dumps(d))))
    a = make()
    for _ in range(100):
        clock[0] += 1
        a.snapshot()
    check("written while running", sorted(stored), ["game", "saved"])
    a.stop()
    seen = json.dumps(stored["game"], sort_keys=True)
    check("saved on exit", (stored["saved"], a.g["clock"]), (5100.0, 100))
    b = make()
    check("comes back as it was", (json.dumps(b.g, sort_keys=True), b.away), (seen, None))
    clock[0] += 3600
    b = make()
    check("an hour away is made up", (b.g["clock"], b.away[0], b.screen()), (3700, 3600, "away"))
    b.on_key("F13")
    check("a tap puts the summary away", (b.away, b.screen() != "away", b.g["charges"]), (None, True, CHARGES))
    clock[0] += 10 ** 7
    b = make()
    check("absence is capped", b.g["clock"], 100 + OFFLINE_CAP)
    clock[0] = stored["saved"] - 500
    b = make()
    check("a clock set back changes nothing", b.g["clock"], 100)
    b.tick()
    b.away, b.away_until = (500, 0, 0), clock[0] + 10
    clock[0] -= 3600
    b.snapshot()
    check("set back while running: no summary stuck on screen", b.screen() == "away", False)
    clock[0] += 61
    b.snapshot()
    check("and saving goes on", stored["saved"], clock[0])
    b.g["clock"] = 100
    stored["game"]["clock"] = 100
    b.last = clock[0]
    clock[0] -= 50
    b.tick()
    check("nor while running", b.g["clock"], 100)
    clock[0] += 900
    b.tick()
    check("after the PC slept", (b.g["clock"], b.away[0]), (1000, 900))
    check("a good save passes", valid_game(json.loads(seen)), True)
    for bad in ({}, {"life": 3}, dict(json.loads(seen), legacy="9"), dict(json.loads(seen), clock=-5),
                dict(json.loads(seen), life=dict(json.loads(seen)["life"], realm=12))):
        check("a damaged save is refused", valid_game(bad), False)
    for sect in (-1, 0, len(SECTS) - 1):
        d = json.loads(seen)
        d["life"]["sect"] = sect
        check("sect %d is fine" % sect, valid_game(d), True)
    d = json.loads(seen)
    d["life"]["sect"] = 9
    check("sect 9 is refused", valid_game(d), False)
    for k, v in (("msg", "nope"), ("phase", "nap"), ("left", 10 ** 6)):
        check("an unknown %s is refused" % k, valid_game(dict(json.loads(seen), **{k: v})), False)
    stored["game"] = {"life": "?"}
    check("and starts a new story", make().g["life"]["no"], 1)
    wrote, real = [], save_settings
    globals()["save_settings"] = wrote.append
    try:
        p = App(now=lambda: 0.0, persist=False)
        p.on_key("F13")
        p.snapshot()
        p.stop()
    finally:
        globals()["save_settings"] = real
    check("persist=False writes nothing", wrote, [])

    # ---- keys
    a = make()
    a.on_key("F9")
    check("other keys do nothing", a.g["charges"], CHARGES)

    # ---- every line of text fits, in Chinese and in English
    table = cjk_table(CJK_GLYPHS)
    words, wide, missing, odd = Words(table), set(), set(), set()
    room = {"realm": 66, "no": 57, "big": 112}                # 57: the two chips still do not touch
    for kind, slot, zh, en, px in all_lines():
        missing.update(ch for ch in zh if ch not in table.t.get(str(px), {}))
        item = words(zh, en, px)
        limit = room.get(slot, 113)
        if kind == "sheet":
            limit = {"big": 68, "no": 57}.get(slot, 111)
        if item_width(item) > limit:
            wide.add((kind, slot, zh, item_width(item)))
        if item[0] == "R" and len(item[2]) > px + 3:
            wide.add((kind, slot, zh, "tall"))
        odd.update(ch for ch in en if ch not in GLYPHS)
        if smooth_width(en, max(7, px - 4)) > limit:
            wide.add((kind, slot, en, smooth_width(en, max(7, px - 4))))
    check("glyphs for every character (run tools/appkit/glyphs.py)", sorted(missing), [])
    check("English uses the kit's characters", sorted(odd), [])
    check("every line fits", sorted(wide)[:8], [])
    top = [lines_for("sheet", dict(g_, life=dict(g_["life"], name=[i, j], no=10 ** 8)))
           for g_ in [new_game(random.Random(0))] for i in range(len(SURNAMES)) for j in range(len(GIVEN))]
    check("name and life number on the record do not meet",      # 105 px between the two margins, less a gap
          max(item_width(words(*t["big"])) + item_width(words(*t["no"])) for t in top) <= 102 and
          max(smooth_width(t["big"][1], 8) + smooth_width(t["no"][1], 8) for t in top) <= 102, True)
    check("dialogue is 12 px or larger", min(x[4] for x in all_lines()) >= 12, True)

    # ---- every screen draws, inside the safe area
    shots = [s for _, s in previews()] + demo()
    for msg in MSG:
        shots.append(shot(sample_app(), "sit", 3, msg=msg, arg=2, msg_left=3))
    for phase in NOTE_SLOTS:
        shots.append(shot(sample_app(), phase, 3, phase=phase, left=5, msg="g_dead", msg_left=2))
    a = sample_app(realm=1, xp=0.9)
    shots += [shot(a, "fail", 4, phase="fail", left=3), shot(a, "break", 5, phase="break", left=2), shot(a, "sit", 6)]
    a.away = (4000, 3, 0)
    shots.append(a.picture("away"))
    for realm in range(len(REALMS)):
        shots.append(shot(sample_app(realm=realm), "sit", realm, msg_left=0))
    dark = bytes(3 * X0)
    spill = 0
    for s in shots:
        px = render(s).px
        spill += any(px[y * W * 3:(y * W + X0) * 3] != dark or px[(y * W + X1 + 1) * 3:(y + 1) * W * 3] != bytes(3 * (W - X1 - 1))
                     for y in range(H))
    check("nothing beside the safe area", spill, 0)
    check("demo length", 16 <= len(demo()) <= 32, True)
    if ok[0]:
        mins = lambda s: s / 60.0
        print("xiuxian sim: ok  (lives %.0f..%.0f min, middle %.0f; %.1f%% end in ascension; first one after %s lives)"
              % (mins(secs[0]), mins(secs[-1]), mins(secs[len(secs) // 2]), 100 * rate,
                 "/".join(str(f or "-") for f in firsts)))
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
