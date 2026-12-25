"""ROG AZOTH II Model Prices.

What AI models cost per million tokens, for the models you choose: each one a dumbbell on a log scale, from its input
price to its output price, or a price tag with both numbers and the context length. A change since last time is marked.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next model   INS+LEFT previous   INS+ENTER chart / price tag   INS+BACKSPACE fetch now   INS+ESC quit
  (F12 is not taken)
Data: OpenRouter's public model list (openrouter.ai/api/v1/models), US dollars, no key or account. These are
OpenRouter's list prices; a provider's own price may differ.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.request, zlib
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
APP = "modelprice"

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
REPEAT = ("F13", "F14")
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15", "INS+BACKSPACE": "F16"}
API = "https://openrouter.ai/api/v1/models"
# the id prefixes of six providers, alphabetical; Meta publishes under two
VENDORS = (("anthropic",), ("deepseek",), ("google",), ("meta", "meta-llama"), ("mistralai",), ("openai",))
PER_PAGE = 2
STEP_S = 6                      # the highlighted model moves on by itself ...
MANUAL_S = 30                   # ... unless a key was used this recently
MAX_MODELS = 18
BG, GRID = (16, 14, 40), (44, 40, 86)
IN_C, OUT_C = (70, 220, 255), (255, 110, 180)
TAG, TAG_INK, TAG_SOFT = (250, 222, 128), (46, 30, 10), (134, 98, 32)

# ---------------------------------------------------------------- the list
def plain(s, n=60):
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", s).replace("[", "(").replace("]", ")").upper()
    return " ".join("".join(c if c in FONT or c == " " else " " for c in s).split())[:n]

def per_million(v):
    """OpenRouter gives dollars per token as a string. None when unknown or variable (a negative marker)."""
    try:
        x = float(v) * 1e6
    except (TypeError, ValueError, OverflowError):
        return None
    return round(x, 9) if 0 <= x < 1e6 else None            # or 0.10 comes out as 0.09999999999999999

def unpriced(pricing, pin, pout):
    """Why a listed model has no price per token, or "". Routers are marked -1; music generators have zero token prices
    and a fee per request, which must not read as FREE."""
    try:
        if float(pricing.get("prompt")) < 0 or float(pricing.get("completion")) < 0:
            return "PRICE VARIES"
        return "PER REQUEST" if pin == 0 and pout == 0 and float(pricing.get("request") or 0) > 0 else ""
    except (TypeError, ValueError, OverflowError):
        return ""

def parse(j):
    """The model list -> [{"id", "name", "in", "out", "why", "ctx", "created", "text"}]."""
    data = j.get("data") if isinstance(j, dict) else None
    if not isinstance(data, list):
        raise ValueError("unexpected answer")
    out = []
    for m in data[:5000]:
        if not isinstance(m, dict) or not isinstance(m.get("id"), str) or not isinstance(m.get("pricing"), dict):
            continue
        pin, pout = per_million(m["pricing"].get("prompt")), per_million(m["pricing"].get("completion"))
        why = unpriced(m["pricing"], pin, pout)
        if why:
            pin = pout = None
        elif pin is None or pout is None:
            continue
        name = m.get("name") if isinstance(m.get("name"), str) else m["id"]
        arch = m.get("architecture") if isinstance(m.get("architecture"), dict) else {}
        makes = arch.get("output_modalities")
        ctx, created = m.get("context_length"), m.get("created")
        out.append({"id": m["id"].lower(), "name": plain(name.split(": ", 1)[-1]) or plain(m["id"]), "in": pin, "out": pout,
                    "why": why,
                    "ctx": ctx if isinstance(ctx, int) and 0 < ctx < 10 ** 9 else 0,
                    "created": created if isinstance(created, (int, float)) else 0,
                    "text": makes == ["text"] if isinstance(makes, list) else True})
    if not out:
        raise ValueError("no models in the answer")
    return out

def pick(models, wanted):
    """The rows to show. Each line of the settings is a model id, or part of one (the newest match). With no lines:
    the newest paid text model of each of six large providers, in alphabetical order."""
    wanted = [w.strip().lower() for w in wanted if isinstance(w, str) and w.strip()] if isinstance(wanted, list) else []
    rows = []
    for want in wanted[:MAX_MODELS]:
        found = [m for m in models if m["id"] == want]
        if not found:
            found = [m for m in models if want in m["id"] or want.upper() in m["name"]]
            found = [m for m in found if ":" not in m["id"]] or found          # not the ":free" kind unless asked for
        if found:
            rows.append(max(found, key=lambda m: m["created"]))
        else:
            rows.append({"id": want, "name": plain(want), "in": None, "out": None, "ctx": 0})
    if not wanted:
        for vendor in VENDORS:
            found = [m for m in models if m["id"].split("/")[0] in vendor and ":" not in m["id"] and m["text"]
                     and (m["out"] or 0) > 0]
            if found:
                rows.append(max(found, key=lambda m: m["created"]))
    return rows

def money(v):
    """Two decimals, more only when the price has them (0.075, 0.0375, 0.125)."""
    if v is None:
        return "?"
    if v == 0:
        return "FREE"
    if v < 0.001:
        return "<$0.001"
    if v >= 100:
        return "$%.0f" % v
    text = ("%.4f" if v < 0.1 else "%.3f") % v
    return "$" + (text[:-1] if text.endswith("0") else text)

def context_text(n):
    if n >= 1_000_000:
        return ("%.1f" % (n / 1e6)).rstrip("0").rstrip(".") + "M"
    return "%dK" % (n // 1000) if n >= 1000 else str(n)

def span(rows):
    """The ends of the log scale as powers of ten: just outside the cheapest and dearest price, at least 1.5 apart."""
    prices = [r[k] for r in rows for k in ("in", "out") if r[k]]
    if not prices:
        return -1.0, 2.0
    lo, hi = math.log10(min(prices)) - 0.1, math.log10(max(prices)) + 0.1
    lo, hi = max(-4.0, min(lo, 3.0)), max(-3.0, min(hi, 5.0))
    if hi - lo < 1.5:
        mid = (lo + hi) / 2.0
        lo, hi = mid - 0.75, mid + 0.75
    return round(lo, 3), round(hi, 3)

class Memory:
    """The prices seen last time, so that a change can be pointed out."""
    def __init__(self, persist):
        self.persist = persist
        self.d = load_settings({"seen": {}, "was": {}}) if persist else {"seen": {}, "was": {}}

    def note(self, rows):
        changed = False
        for r in rows:
            if r["in"] is None:
                continue
            cur, old = [round(r["in"], 6), round(r["out"], 6)], self.d["seen"].get(r["id"])
            if old != cur:
                if isinstance(old, list) and len(old) == 2:
                    self.d["was"][r["id"]] = old
                self.d["seen"][r["id"]] = cur
                changed = True
        if changed and self.persist:
            save_settings(self.d)

    def was(self, r):
        old = self.d["was"].get(r["id"])
        ok = isinstance(old, list) and len(old) == 2 and all(isinstance(v, (int, float)) for v in old)
        return old if ok and r["in"] is not None and old != [round(r["in"], 6), round(r["out"], 6)] else None

# ---------------------------------------------------------------- the app
OPTION_DEFAULTS = {"models": [], "every": 6}

class App:
    def __init__(self, now=time.time, fetch=None, options=None, persist=True):
        self.now, self.persist = now, persist
        self.opts = dict(OPTION_DEFAULTS, **(options or {}))
        self.fetch = fetch or (lambda: http_json(API, 30, 10_000_000))
        self.memory = Memory(persist)
        self.models = None
        self.poller = Poller(self._fetch, self._every(), retry=300)
        self.view, self.sel, self.touched, self.shown_at, self.page = "chart", 0, -1e9, now(), -1
        self.read_at = 0.0

    def _every(self):
        return 3600 * (self.opts["every"] if self.opts["every"] in (1, 6, 24) else 6)

    def _fetch(self):
        if self.persist:
            self.opts = load_options(OPTION_DEFAULTS)
            self.poller.every = self._every()
        models = parse(self.fetch())
        self.memory.note(pick(models, self.opts["models"]))
        return models

    def start(self):
        if self.persist:
            self.opts = load_options(OPTION_DEFAULTS)
            self.poller.every = self._every()
        self.poller.start()

    def stop(self):
        pass

    def rows(self):
        models = self.poller.get()[0]
        if models is None:
            return None
        if self.persist and self.now() - self.read_at >= 5:
            self.read_at, self.opts = self.now(), load_options(OPTION_DEFAULTS)
        return pick(models, self.opts["models"])

    def chosen(self, n, now):
        return self.sel % n if now - self.touched < MANUAL_S else int(now / STEP_S) % n

    def on_key(self, key):
        now = self.now()
        if key == "F16":
            self.poller.poke()
            return
        rows = self.rows()
        if not rows:
            return
        cur = self.chosen(len(rows), now)
        if key == "F15":
            self.view = "tag" if self.view == "chart" else "chart"
            self.sel = cur
        else:
            self.sel = (cur + (1 if key == "F13" else -1)) % len(rows)
        self.touched = now
        self.shown_at = now

    def snapshot(self):
        now = self.now()
        rows = self.rows()
        at, err = self.poller.get()[1:3]
        if not rows:
            state = "wait" if rows is None and not err else "error" if rows is None else "none"
            return {"state": state, "err": plain(err), "t": int(now) if state == "wait" else 0}
        sel = self.chosen(len(rows), now)
        page = sel // PER_PAGE
        if page != self.page:
            self.page, self.shown_at = page, now
        lo, hi = span(rows)
        show = [{"name": r["name"], "in": r["in"], "out": r["out"], "why": r.get("why") or "NOT LISTED", "ctx": r["ctx"],
                 "was": self.memory.was(r)}
                for r in rows[page * PER_PAGE:(page + 1) * PER_PAGE]]
        return {"state": "ok", "view": self.view, "rows": show, "sel": sel % PER_PAGE, "page": page,
                "pages": (len(rows) + PER_PAGE - 1) // PER_PAGE, "no": sel + 1, "of": len(rows), "lo": lo, "hi": hi,
                "grow": min(3, int((now - self.shown_at) * 2)), "old": bool(err) or now - at > self._every() * 2 + 600,
                "stamp": time.strftime("%H:%M", time.localtime(at)), "t": int(now)}

# ---------------------------------------------------------------- drawing
AX0, AX1 = 27, 133              # the log scale of the chart

def scale_x(v, lo, hi):
    """Where a price sits on the chart; a free model sits at the left end."""
    if not v:
        return AX0
    return AX0 + (AX1 - AX0) * max(0.0, min(1.0, (math.log10(v) - lo) / float(hi - lo)))

def decade_text(e):
    return "%d" % 10 ** e if 0 <= e < 3 else "%dK" % 10 ** (e - 3) if e >= 3 else ".%s1" % ("0" * (-e - 1))

def graph_paper(cv):
    cv.rect(X0, 0, X1 - X0 + 1, H, BG)
    for x in range(X0 + 3, X1, 8):
        cv.rect(x, 0, 1, H, (24, 21, 54))
    for y in range(4, H, 8):
        cv.rect(X0, y, X1 - X0 + 1, 1, (24, 21, 54))

def change_mark(cv, x, y, row):
    """A small triangle beside a name: the price went up or down since it was last seen."""
    if row["was"]:
        up = row["in"] + row["out"] > sum(row["was"])
        draw_smooth(cv, "\u25b2" if up else "\u25bc", x, y, 8, SYS_ORANGE if up else SYS_GREEN, 0.22)

def cut(s, n):
    return s if len(s) <= n else s[:n - 1].rstrip() + "."

def render_chart(cv, s):
    lo, hi, t = s["lo"], s["hi"], s["t"]
    draw_smooth(cv, "$/1M", L, 2, 8, LABEL, 0.19)
    cv.dot(62, 6, 2.6, IN_C)
    draw_smooth(cv, "IN", 67, 3, 6, IN_C, 0.19)
    cv.dot(84, 6, 2.6, OUT_C)
    draw_smooth(cv, "OUT", 89, 3, 6, OUT_C, 0.19)
    rsmooth(cv, "OLD" if s["old"] else "%d/%d" % (s["page"] + 1, s["pages"]), R, 3, 6, SYS_ORANGE if s["old"] else LABEL2, 0.18)
    free_from = X0 + 1                                          # a wide scale has more decades than room for labels
    for e in range(int(math.ceil(lo)), int(math.floor(hi)) + 1):
        x = int(scale_x(10.0 ** e, lo, hi) + 0.5)
        cv.rect(x, 13, 1, 63, GRID)
        label = "$" + decade_text(e)
        wide = smooth_width(label, 6, 0.17)
        left = max(X0 + 1, min(x - wide // 2, X1 - wide))
        if left >= free_from:
            draw_smooth(cv, label, left, 79, 6, LABEL2, 0.17)
            free_from = left + wide + 4
    for i, r in enumerate(s["rows"]):
        y = 13 + i * 32
        if i == s["sel"]:
            cv.rrect(X0 + 1, y - 1, 117, 31, 5, (108, 96, 220), 0.34)
        mid = y + 24
        draw_text(cv, cut(r["name"], 19), L + 1, y + 1, 1, LABEL if i == s["sel"] else (196, 192, 232))
        if r["in"] is None:
            draw_smooth(cv, r["why"], L + 1, y + 13, 8, SYS_ORANGE, 0.19)
            continue
        draw_smooth(cv, money(r["in"]), L + 1, y + 11, 8, IN_C, 0.19)
        rsmooth(cv, money(r["out"]), R - 1, y + 11, 8, OUT_C, 0.19)
        if r["was"]:
            change_mark(cv, CX - 3, y + 11, r)
        a, b = scale_x(r["in"], lo, hi), scale_x(r["out"], lo, hi)
        g = (0.0, 0.45, 0.8, 1.0)[s["grow"]]
        end = a + (b - a) * g
        n = max(1, int(abs(end - a) / 3))
        for k in range(n):                                       # the bar shades from the input to the output colour
            x0, x1 = a + (end - a) * k / n, a + (end - a) * (k + 1) / n
            cv.polyline([(x0, mid + 0.5), (x1, mid + 0.5)], 3.0, mix_colour(IN_C, OUT_C, (k + 0.5) / n * g))
        cv.dot(a, mid + 0.5, 3.3, IN_C)
        cv.dot(end, mid + 0.5, 3.3, mix_colour(IN_C, OUT_C, g))
        if i == s["sel"] and g >= 1 and abs(b - a) > 8:          # a token running from in to out
            f = (t % 4) / 3.0
            cv.dot(a + (b - a) * f, mid + 0.5, 1.6, LABEL)

def mix_colour(a, b, f):
    return tuple(int(x + (y - x) * f) for x, y in zip(a, b))

def tag_shape(cv, dx):
    """A paper price tag hanging on its string, leaning dx pixels."""
    cv.polyline([(80, -1), (80 + dx * 0.4, 8), (37 + dx, 40)], 1.2, (170, 160, 210))
    cv.rrect(44 + dx, 10, 91, 68, 7, TAG)
    cv.rect(44 + dx, 10, 10, 68, TAG)                            # square where the point joins on
    for i in range(16):
        half = 10 + (i + 0.5) * 1.5
        top, edge = int(44 - half), 44 - half - int(44 - half)
        cv.rect(28 + dx + i, top + 1, 1, 2 * (44 - top) - 2, TAG)
        cv.blend(28 + dx + i, top, TAG, 1.0 - edge)              # soft slanted edges
        cv.blend(28 + dx + i, 87 - top, TAG, 1.0 - edge)
    cv.dot(36 + dx, 44, 3.6, BG)
    cv.ring(36 + dx, 44, 3.8, 1.3, TAG_SOFT)

def render_tag(cv, s):
    r = s["rows"][s["sel"]]
    dx = (0, 1, 0, -1)[s["t"] % 4]
    tag_shape(cv, dx)
    left, right = 47 + dx, 131 + dx
    lines = wrap_text(r["name"], 14) or ["?"]
    if len(lines) > 2:
        lines = [lines[0], cut(" ".join(lines[1:]), 14)]
    for i, line in enumerate(lines):
        draw_text(cv, line, left, 14 + i * 9, 1, TAG_INK)
    cv.rect(left, 33, right - left, 1, TAG_SOFT)
    if r["in"] is None:
        csmooth(cv, r["why"], 44, fit_size(r["why"], right - left, (9, 8, 7), 0.2), (176, 66, 20), 0.2, (left + right) // 2)
    else:
        for y, label, value, key in ((37, "IN", r["in"], 0), (52, "OUT", r["out"], 1)):
            draw_smooth(cv, label, left, y + 4, 7, TAG_SOFT, 0.19)
            text = money(value)
            rsmooth(cv, text, right, y, fit_size(text, right - left - 22, (12, 10, 9), 0.19), TAG_INK, 0.19)
            was = r["was"][key] if r["was"] else None
            if was is not None and round(value, 6) != was:
                draw_smooth(cv, "\u25b2" if value > was else "\u25bc", left + 23, y + 4, 8,
                            (200, 70, 20) if value > was else (20, 120, 60), 0.22)
        foot = "WAS %s - %s" % tuple(money(v) for v in r["was"]) if r["was"] and s["t"] % 6 < 3 else \
            context_text(r["ctx"]) + " CONTEXT" if r["ctx"] else "PER 1M TOKENS"
        size = fit_size(foot, right - left, (7, 6), 0.17)
        draw_smooth(cv, foot, left, 68, size, TAG_SOFT, 0.17)
    draw_smooth(cv, "PER 1M TOKENS", L, 80, 6, LABEL2, 0.17)
    rsmooth(cv, "%d/%d" % (s["no"], s["of"]), R, 80, 6, LABEL2, 0.17)

def render(s):
    cv = Canvas()
    graph_paper(cv)
    if s["state"] != "ok":
        title, sub = {"wait": ("LOADING", "FETCHING PRICES"), "error": ("NO DATA", s.get("err") or "NO ANSWER"),
                      "none": ("NO MODELS", "CHECK THE SETTINGS")}[s["state"]]
        cv.rrect(30, 18, 101, 46, 8, TAG)
        cv.dot(39, 41, 3.4, BG)
        csmooth(cv, title, 27, 11 if len(title) < 8 else 9, TAG_INK, 0.2, 86)
        while sub and smooth_width(sub, 6, 0.18) > 82:
            sub = sub[:-1]
        csmooth(cv, sub, 48, 6, TAG_SOFT, 0.18, 86)
        if s["state"] == "wait":
            for i in range(3):
                cv.dot(68 + i * 12, 75, 3, IN_C if s["t"] % 3 == i else GRID)
        return cv
    if s["view"] == "tag":
        render_tag(cv, s)
    else:
        render_chart(cv, s)
    return cv

# ---------------------------------------------------------------- samples, previews, demo, checks
def model(mid, name, pin, pout, ctx=128000, created=1, **more):
    return dict({"id": mid, "name": name, "context_length": ctx, "created": created,
                 "pricing": {"prompt": "%.10f" % (pin / 1e6), "completion": "%.10f" % (pout / 1e6)}}, **more)

def sample_list(change=1.0):
    """Invented models and prices."""
    return {"data": [model("anthropic/sample-large", "Anthropic: Sample Large", 3, 15, 200000),
                     model("deepseek/sample-chat", "DeepSeek: Sample Chat", 0.27, 1.1),
                     model("google/sample-flash", "Google: Sample Flash", 0.075, 0.3, 1048576),
                     model("meta/sample-70b", "Meta: Sample 70B", 0.6 * change, 0.8 * change),
                    model("meta-llama/sample-guard", "Meta: Sample Guard", 0.2, 0.2, created=0),
                     model("mistralai/sample-small", "Mistral: Sample Small", 0.1, 0.3, 32000),
                     model("openai/sample-pro", "OpenAI: Sample Pro", 15, 60, 400000),
                     model("openai/sample-old", "OpenAI: Sample Old", 1, 2, created=0),
                     model("lab/open-mini:free", "Lab: Open Mini (free)", 0, 0, 8000)]}

def sample_app(t=1_800_000_000.0, **options):
    clock, price = [t - t % (STEP_S * 6)], [1.0]
    a = App(now=lambda: clock[0], fetch=lambda: sample_list(price[0]), options=options, persist=False)

    def refresh():
        with a.poller.lock:
            try:
                a.poller.data, a.poller.at, a.poller.err = a._fetch(), clock[0], ""
            except Exception as e:
                a.poller.err = type(e).__name__
    return a, clock, refresh, price

def previews():
    a, clock, refresh, price = sample_app()
    refresh()
    a.snapshot()
    clock[0] += 3
    one = a.snapshot()
    clock[0] += STEP_S * 2                                       # the second page
    a.snapshot()
    clock[0] += 2
    price[0] = 0.8
    refresh()
    two = a.snapshot()
    a.sel, a.touched, a.view = 0, clock[0], "tag"
    tag = a.snapshot()
    return [("1_chart.png", one), ("2_more.png", two), ("3_tag.png", tag)]

def demo():
    a, clock, refresh, price = sample_app()
    frames = [a.snapshot()]
    clock[0] += 1
    frames.append(a.snapshot())
    refresh()
    for i in range(26):
        clock[0] += 0.5 if i < 4 else 1.0
        if i == 10:
            price[0] = 0.8
            refresh()
        if i in (12, 22):                                        # the price tag, then back to the chart
            a.on_key("F15")
        if i in (15, 18, 20):
            a.on_key("F13")
        frames.append(a.snapshot())
    return frames

def sim():
    ok = [True]
    def check(name, got, want):
        if got != want:
            ok[0] = False
            print("modelprice sim FAIL %s: got %r want %r" % (name, got, want))
    check("per million", [per_million(v) for v in ("0.000003", "0", "-1", "x", None)], [3.0, 0.0, None, None, None])
    check("money", [money(v) for v in (0, 0.075, 0.27, 15, 600, None)],
          ["FREE", "$0.075", "$0.27", "$15.00", "$600", "?"])
    check("money from per-token text", [money(per_million(v)) for v in
          ("0.0000001", "0.000000125", "0.0000000375", "0.0000000002", "0.0000011")],
          ["$0.10", "$0.125", "$0.0375", "<$0.001", "$1.10"])
    check("absurd price", per_million(10 ** 400), None)
    check("context", [context_text(v) for v in (8000, 200000, 1048576, 2000000)], ["8K", "200K", "1M", "2M"])
    models = parse(sample_list())
    check("vendor prefix dropped", models[0]["name"], "SAMPLE LARGE")
    check("defaults", [r["id"].split("/")[0] for r in pick(models, [])],
          ["anthropic", "deepseek", "google", "meta", "mistralai", "openai"])
    old_only = [m for m in models if not m["id"].startswith("meta/")]
    check("either Meta prefix", pick(old_only, [])[3]["id"], "meta-llama/sample-guard")
    check("newest wins", pick(models, [])[-1]["id"], "openai/sample-pro")
    got = pick(models, ["openai/sample-old", "sample", "nothing-here", "open-mini"])
    check("own list", [(r["id"], r["in"]) for r in got],
          [("openai/sample-old", 1.0), ("anthropic/sample-large", 3.0), ("nothing-here", None), ("lab/open-mini:free", 0.0)])
    for bad in ({}, {"data": []}, [1], {"data": [{"id": "x"}]}):
        try:
            parse(bad)
            check("rejects %r" % (bad,), "accepted", "ValueError")
        except ValueError:
            pass
    # the shape of the live answer (checked 2026-12-25), trimmed, with invented models
    tiers = [{"min_prompt_tokens": 272000, "prompt": "0.000008", "completion": "0.00003"}]
    live = {"data": [{"id": "lab/sample-pro", "name": "Lab: Sample Pro", "created": 1797000000, "context_length": 1050000,
                      "architecture": {"modality": "text->text", "output_modalities": ["text"]},
                      "pricing": {"prompt": "0.000004", "completion": "0.00002", "web_search": "0.01",
                                  "input_cache_read": "0.0000002", "overrides": tiers}, "expiration_date": None},
                     {"id": "~lab/sample-latest", "name": "Lab: Sample Latest", "created": 1777000000,
                      "pricing": {"prompt": "0.000004", "completion": "0.00002"}},
                     {"id": "openrouter/auto", "name": "Auto Router", "created": 1,
                      "pricing": {"prompt": "-1", "completion": "-1"}}], "total_count": 3, "links": {"next": None}}
    got = parse(live)
    check("base price of a tiered model", [(m["id"], m["in"], m["out"]) for m in got],
          [("lab/sample-pro", 4.0, 20.0), ("~lab/sample-latest", 4.0, 20.0), ("openrouter/auto", None, None)])
    check("an older moving alias loses to the newer model", pick(got, ["sample"])[0]["id"], "lab/sample-pro")
    odd = parse({"data": [{"id": "lab/song", "pricing": {"prompt": "0", "completion": "0", "request": "0.1"}},
                          {"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}},
                          {"id": "lab/gift:free", "pricing": {"prompt": "0", "completion": "0"}}]})
    check("no price per token is not free", [(r["in"], r.get("why")) for r in pick(odd, ["song", "auto", "gift"])],
          [(None, "PER REQUEST"), (None, "PRICE VARIES"), (0.0, "")])
    check("and is no default", pick(odd, []), [])
    check("scale", [span(pick(models, [])), span([{"in": 1.0, "out": 1.0}]), span([])],
          [(-1.225, 1.878), (-0.75, 0.75), (-1.0, 2.0)])
    check("positions", (scale_x(0, -1, 2), scale_x(100, -1, 2), decade_text(-2), decade_text(1), decade_text(3)),
          (AX0, AX1, ".01", "10", "1K"))

    a, clock, refresh, price = sample_app()
    check("waiting", a.snapshot()["state"], "wait")
    refresh()
    s = a.snapshot()
    check("first page", (s["state"], s["pages"], s["sel"], s["rows"][0]["was"]), ("ok", 3, 0, None))
    a.on_key("F14")
    s = a.snapshot()
    check("wraps to the end", (s["page"], s["sel"]), (2, 1))
    a.on_key("F13")
    a.on_key("F15")
    check("tag view", (a.snapshot()["view"], a.snapshot()["no"]), ("tag", 1))
    price[0] = 0.5
    refresh()
    a.sel = 3
    s = a.snapshot()
    check("change noticed", s["rows"][s["sel"]]["was"], [0.6, 0.8])
    refresh()
    s = a.snapshot()
    check("still noticed", s["rows"][s["sel"]]["was"], [0.6, 0.8])
    clock[0] += MANUAL_S + STEP_S
    check("moves by itself", a.snapshot()["no"], int(clock[0] / STEP_S) % 6 + 1)
    a.fetch = lambda: {"oops": 1}
    refresh()
    check("keeps the old list", (a.snapshot()["state"], a.snapshot()["old"]), ("ok", True))
    b, _, again, _ = sample_app()
    b.fetch = lambda: {"oops": 1}
    again()
    check("error", b.snapshot()["state"], "error")
    check("keys are chords only", (all(0x7C <= k <= 0x7F for k in KEYS), QUIT_KEY), (True, False))
    w, _, again, _ = sample_app(models=["open-mini", "missing-model-with-a-very-long-name", "sample-pro"])
    again()
    y, _, again, _ = sample_app(models=["song", "auto"])
    y.fetch = lambda: {"data": [{"id": "lab/song", "pricing": {"prompt": "0", "completion": "0", "request": "0.1"}},
                                {"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}}]}
    again()
    snaps = [b.snapshot(), w.snapshot(), y.snapshot()] + [p[1] for p in previews()] + demo()
    y.view = "tag"
    snaps.append(y.snapshot())
    w.view = "tag"
    for i in range(3):
        w.sel, w.touched = i, w.now()
        snaps.append(w.snapshot())
    for snap in snaps:
        cv = render(snap)
        for x in (0, X0 - 1, X1 + 1, W - 1):
            if any(cv.px[(y * W + x) * 3 + k] for y in range(H) for k in range(3)):
                check("safe area column %d" % x, "drawn", "black")
                break
    print("modelprice sim: %s" % ("ok" if ok[0] else "FAIL"))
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
