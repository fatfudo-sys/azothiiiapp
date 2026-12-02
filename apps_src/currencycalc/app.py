"""ROG AZOTH II Currency Calculator -- convert an amount between two currencies.

Shows the amount in one currency, what it is worth in another (big), and the rate with its date. Type the amount
on the keyboard after a tap of INS. The rates are kept in the app's data folder, so it still works offline; rates older
than three days are marked OLD.
Keys: outside typing only INS chords and F8-F12 are swallowed (normal typing is untouched):
  INS type an amount   INS+LEFT next "from" currency   INS+RIGHT next "to" currency   INS+UP / INS+DOWN swap the two
  INS+ESC quit   Spare keys: F8 type an amount   F9 "from"   F10 "to"   F11 swap   F12 quit
  While typing (after INS): 0-9 and . on the number row and the number pad, Backspace; Enter keeps the amount,
  Esc keeps the old one. Typing also ends by itself after a minute without a key.
Rates: European Central Bank reference rates via frankfurter.dev (free, no key), published once per working day
around 16:00 CET -- not a live trading feed. If that cannot be reached, open.er-api.com (Rates By Exchange Rate API).
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, datetime, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, urllib.request, zlib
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
APP = "currencycalc"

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
KEYS = {0x30 + i: str(i) for i in range(10)}
KEYS.update({0x60 + i: str(i) for i in range(10)})                  # number pad
KEYS.update({0xBE: ".", 0x6E: ".", 0x08: "BACK", 0x0D: "ENTER", 0x1B: "ESC",
             0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"})
REPEAT = (0x08,)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F8", "INS+LEFT": "F9", "INS+RIGHT": "F10", "INS+UP": "F11", "INS+DOWN": "F11",
            "INS+ENTER": "ENTER", "INS+BACKSPACE": "BACK", "INS+1": None, "INS+2": None, "INS+3": None}
CURRENCIES = ("USD", "EUR", "JPY", "GBP", "CNY", "HKD", "KRW", "SGD", "AUD", "CAD", "CHF", "NZD", "SEK", "INR",
              "THB", "MXN", "BRL")
POLL_S, OLD_DAYS, IDLE_S, MAX_LEN = 3 * 3600, 3, 60, 12
MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

def parse_ecb(j):
    """frankfurter.dev latest with base EUR -> (date, {currency: units per euro}) including EUR itself."""
    if j.get("base") != "EUR" or not j.get("rates"):
        raise ValueError("no rates")
    rates = {q: float(v) for q, v in j["rates"].items() if float(v) > 0}
    rates["EUR"] = 1.0
    datetime.date.fromisoformat(j["date"])                  # a bad date raises
    return j["date"], rates

def parse_er(j):
    """open.er-api.com latest with base EUR -> the same shape."""
    if j.get("result") != "success":
        raise ValueError("no rates")
    date = datetime.datetime.fromtimestamp(j["time_last_update_unix"], datetime.timezone.utc).strftime("%Y-%m-%d")
    rates = {q: float(v) for q, v in j["rates"].items() if float(v) > 0}
    rates["EUR"] = 1.0
    return date, rates

def convert(amount, rates, frm, to):
    """Cross rate through the euro; None when a currency is not in the data."""
    if frm not in rates or to not in rates:
        return None
    return amount / rates[frm] * rates[to]

def age_days(date, today):
    try:
        return (today - datetime.date.fromisoformat(date)).days
    except (TypeError, ValueError):
        return 999

def fmt_money(v):
    if v is None:
        return "--"
    a = abs(v)
    if a >= 1e15:
        return "%.3E" % v
    if a >= 1e6:
        return "{:,.0f}".format(v)
    if a >= 0.995 or a == 0:
        return "{:,.2f}".format(v)
    if a >= 0.01:
        return "%.4f" % v
    return "%.6f" % v

def fmt_rate(v):
    if v >= 1000: return "{:,.0f}".format(v)
    if v >= 100: return "%.2f" % v
    if v >= 10: return "%.3f" % v
    if v >= 0.1: return "%.4f" % v
    return "%.6f" % v

def group(t):
    """An amount as typed, with thousands commas: '12345.' -> '12,345.'"""
    whole, dot, frac = t.partition(".")
    return "{:,}".format(int(whole or "0")) + dot + frac

class App:
    def __init__(self, persist=True, today=datetime.date.today, clock=time.monotonic, cache=None):
        self.persist, self.today, self.clock = persist, today, clock
        self.cache = cache or os.path.join(os.path.dirname(SAVE), "azoth_%s_rates.json" % APP)
        d = {"from": "USD", "to": "JPY", "amount": "100"}
        self.s = load_settings(d) if persist else d
        if self.s["from"] not in CURRENCIES: self.s["from"] = "USD"
        if self.s["to"] not in CURRENCIES or self.s["to"] == self.s["from"]:
            self.s["to"] = next(c for c in CURRENCIES if c != self.s["from"])
        if not self._valid(self.s["amount"]): self.s["amount"] = "100"
        self.data = self._read_cache() if persist else None      # {"date", "rates", "src"}
        self.typing, self.buf, self.last_key, self.seen = False, "", 0.0, 0
        self.poller = Poller(self._fetch, POLL_S)
        self.hint_until = self.clock() + 8
    @staticmethod
    def _valid(t):
        try:
            return 0 < len(t) <= MAX_LEN and t.count(".") <= 1 and float(t) >= 0 and t.replace(".", "").isdigit()
        except ValueError:
            return False
    def start(self):
        self._sync()
        self.poller.start()
    def stop(self):
        typing_paused.clear()
    def _sync(self):
        (typing_paused.clear if self.typing else typing_paused.set)()
    def _fetch(self):
        try:
            date, rates = parse_ecb(http_json("https://api.frankfurter.dev/v1/latest?base=EUR"))
            src = "ECB"
        except Exception:
            date, rates = parse_er(http_json("https://open.er-api.com/v6/latest/EUR"))
            src = "ER-API"
        return dict(date=date, rates=rates, src=src)
    def _read_cache(self):
        try:
            with open(self.cache, encoding="utf-8") as f:
                d = json.load(f)
            rates = {k: float(v) for k, v in d["rates"].items() if float(v) > 0}
            datetime.date.fromisoformat(d["date"])
            return dict(date=d["date"], rates=rates, src=str(d.get("src", "ECB"))[:8])
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None
    def _write_cache(self):
        if not self.persist:
            return
        try:
            with open(self.cache + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.data, f)
            os.replace(self.cache + ".tmp", self.cache)
        except OSError:
            pass
    def take(self, data):
        """New rates from the network: use them unless the cache already holds newer ones."""
        if data and (not self.data or data["date"] >= self.data["date"]):
            self.data = data
            self._write_cache()
    def _cycle(self, key, skip):
        i = CURRENCIES.index(self.s[key])
        for n in range(1, len(CURRENCIES) + 1):
            c = CURRENCIES[(i + n) % len(CURRENCIES)]
            if c != skip:
                self.s[key] = c
                return
    def on_key(self, key):
        now = self.clock()
        self.last_key, self.hint_until = now, now + 4
        if key == "F8":
            if self.typing:
                key = "ENTER"                                # F8 again works like Enter
            else:
                self.typing, self.buf = True, ""
                self._sync()
                return
        if key == "F9":
            self._cycle("from", self.s["to"])
        elif key == "F10":
            self._cycle("to", self.s["from"])
        elif key == "F11":
            self.s["from"], self.s["to"] = self.s["to"], self.s["from"]
        elif not self.typing:
            return
        elif key == "ENTER":
            if self._valid(self.buf):
                self.s["amount"] = self.buf.rstrip(".") or "0"
            self.typing, self.buf = False, ""
            self._sync()
        elif key == "ESC":
            self.typing, self.buf = False, ""
            self._sync()
        elif key == "BACK":
            self.buf = self.buf[:-1]
        elif key == "." and "." not in self.buf and len(self.buf) < MAX_LEN:
            self.buf = (self.buf or "0") + "."
        elif key.isdigit() and len(self.buf) < MAX_LEN and len(self.buf.partition(".")[2]) < 4:
            self.buf = key if self.buf == "0" else self.buf + key
        if self.persist and key in ("F9", "F10", "F11", "ENTER"):
            save_settings(self.s)
    def view(self, err=""):
        now = self.clock()
        if self.typing and now - self.last_key > IDLE_S:    # forgotten: give the keyboard back
            self.typing, self.buf = False, ""
            self._sync()
        frm, to = self.s["from"], self.s["to"]
        amount = float(self.s["amount"])
        base = dict(frm=frm, to=to, typing=self.typing, buf=group(self.buf) if self.buf else "",
                    amount=group(self.s["amount"]), hint=now < self.hint_until, err=err)
        if not self.data:
            return dict(base, wait=True)
        d = self.data
        one = convert(1.0, d["rates"], frm, to)
        y, m, dd = d["date"].split("-")
        return dict(base, wait=False, value=fmt_money(convert(amount, d["rates"], frm, to)),
                    rate="--" if one is None else "1 %s = %s %s" % (frm, fmt_rate(one), to),
                    date="%s %s" % (dd, MON[int(m) - 1]), old=age_days(d["date"], self.today()) > OLD_DAYS, src=d["src"])
    def snapshot(self):
        data, _, err, ver = self.poller.get()
        if ver != self.seen:
            self.seen = ver
            self.take(data)
        return self.view(err)

ACCENT = SYS_MINT

def waiting(cv, err):
    if err:
        csmooth(cv, "NO RATES", 40, 10, SYS_ORANGE, 0.17)
        t = "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                    for i, c in enumerate(err)).upper()[:18]          # "URLError" -> "URL ERROR"
        csmooth(cv, t, 55, fit_size(t, R - L, (7,)), LABEL2)
    else:
        csmooth(cv, "LOADING", 42, 10, LABEL2, 0.17)

def render(s):
    cv = Canvas()
    if s["typing"]:
        right, rc = "TYPING", ACCENT
    elif s["hint"] or s["wait"]:
        right, rc = "", LABEL2
    else:
        right, rc = ("OLD", SYS_ORANGE) if s["old"] else (s["date"], LABEL2)
    header(cv, s["frm"] + " > " + s["to"], ACCENT, right, rc)
    cv.rrect(X0 + 1, 14, X1 - X0 - 1, 16, 5, GRAY6)          # the amount, on its own card
    if s["typing"]:
        cv.rframe(X0 + 1, 14, X1 - X0 - 1, 16, 5, ACCENT, 1.2)
    room = R - L - 10 - smooth_width(s["frm"], 8, 0.16)
    shown = (s["buf"] or "0") if s["typing"] else s["amount"]
    if smooth_width(shown, 7, 0.16) <= room - 3:            # a very long amount takes the code's place
        draw_smooth(cv, s["frm"], L + 3, 18, 8, LABEL2, 0.16)
    else:
        room = R - L - 6
    if s["typing"]:
        t = s["buf"]
        size = fit_size(t or "0", room - 3, (10, 9, 8, 7), 0.16)
        x = R - 7
        if t:
            rsmooth(cv, t, x, 27 - size, size, LABEL, 0.16)
        else:
            rsmooth(cv, "0", x, 17, 10, GRAY3, 0.16)
        cv.rect(x + 3, 17, 1, 11, ACCENT)                   # the text cursor
    else:
        size = fit_size(s["amount"], room, (10, 9, 8, 7), 0.16)
        rsmooth(cv, s["amount"], R - 3, 27 - size, size, LABEL, 0.16)
    if s["wait"]:
        waiting(cv, s["err"])
    else:
        code_w = smooth_width(s["to"], 8, 0.16)
        room = R - L - code_w - 8
        if smooth_width(s["value"], 9, 0.17) <= room:
            draw_smooth(cv, s["to"], L + 3, 56 - 8, 8, LABEL2, 0.16)
        else:                                               # very long: the code is still on the rate line
            room = R - L - 4
        size = fit_size(s["value"], room, range(22, 6, -1), 0.17)
        rsmooth(cv, s["value"], R - 3, 56 - size, size, LABEL, 0.17)
        t = s["rate"]
        csmooth(cv, t, 63, fit_size(t, R - L, (8, 7)), LABEL2)
    if s["typing"]:
        footer(cv, "ENTER OK  ESC CANCEL")
    elif s["hint"]:
        footer(cv, "INS+< > CUR  INS+\u25b2 SWAP")
    else:
        if s["wait"]:
            draw_smooth(cv, "ECB RATES", L, 77, 7, GRAY2)
        else:                                               # where the rates come from, and their date
            draw_smooth(cv, s["src"] + " " + s["date"], L, 77, 7, SYS_ORANGE if s["old"] else GRAY2)
        rsmooth(cv, "INS AMOUNT", R, 77, 7, GRAY2)
    return cv

SAMPLE = {"amount": 1.0, "base": "EUR", "date": "2026-12-01",
          "rates": {"AUD": 1.6403, "BRL": 6.0612, "CAD": 1.5551, "CHF": 0.9193, "CNY": 7.2693, "GBP": 0.83547,
                    "HKD": 8.5487, "INR": 100.89, "JPY": 174.38, "KRW": 1447.9, "MXN": 21.359, "NZD": 2.0038,
                    "SEK": 11.196, "SGD": 1.4086, "THB": 35.72, "USD": 1.0907}}

def _app(day=2, **kw):
    t = [0.0]
    a = App(persist=False, today=lambda: datetime.date(2026, 12, day), clock=lambda: t[0])
    date, rates = parse_ecb(SAMPLE)
    a.data = dict(date=date, rates=rates, src="ECB")
    a.s.update(kw)
    a.hint_until = -1
    return a, t

def previews():
    one, _ = _app(amount="250")
    two, _ = _app(**{"from": "EUR", "to": "KRW", "amount": "1200"})
    two.on_key("F8")
    for k in "35.5":
        two.on_key(k)
    two.hint_until = -1
    three, _ = _app(day=9, **{"from": "GBP", "to": "USD", "amount": "49.99"})
    return [("1_convert.png", one.view()), ("2_typing.png", two.view()), ("3_old.png", three.view())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    date, rates = parse_ecb(SAMPLE)
    check("ECB answer", (date, rates["EUR"], rates["JPY"]), ("2026-12-01", 1.0, 174.38))
    d2 = parse_er({"result": "success", "time_last_update_unix": 1796169752,
                   "rates": {"EUR": 1, "USD": 1.09, "TWD": 35.1}})
    check("fallback answer", (d2[0], d2[1]["TWD"]), ("2026-12-02", 35.1))
    for bad in ({"base": "USD", "rates": {"EUR": 1}}, {"base": "EUR", "rates": {}},
                {"base": "EUR", "date": "x", "rates": {"A": 1}}):
        try:
            parse_ecb(bad); check("bad answer raises", bad, "an error")
        except (ValueError, KeyError):
            pass
    check("USD to JPY through the euro", round(convert(100, rates, "USD", "JPY"), 2), round(100 / 1.0907 * 174.38, 2))
    check("EUR to USD", convert(2, rates, "EUR", "USD"), 2 * 1.0907)
    check("same currency", convert(5, rates, "GBP", "GBP"), 5.0)
    check("round trip", round(convert(convert(80, rates, "CHF", "KRW"), rates, "KRW", "CHF"), 9), 80.0)
    check("missing currency", convert(1, rates, "USD", "TWD"), None)
    check("money formats", [fmt_money(v) for v in (15987.23, 0.5, 2e7, 0.004567, 0, None, 3e15)],
          ["15,987.23", "0.5000", "20,000,000", "0.004567", "0.00", "--", "3.000E+15"])
    check("group", [group("12345."), group("1234567.25"), group(".5"), group("0")], ["12,345.", "1,234,567.25", "0.5", "0"])
    today = datetime.date(2026, 12, 7)
    check("staleness", [age_days("2026-12-04", today) > OLD_DAYS, age_days("2026-12-03", today) > OLD_DAYS,
                        age_days("junk", today) > OLD_DAYS], [False, True, True])
    a, t = _app()
    v = a.view()
    check("view", (v["value"], v["rate"], v["date"], v["old"], v["amount"]),
          (fmt_money(100 / 1.0907 * 174.38), "1 USD = 159.88 JPY", "01 DEC", False, "100"))
    a.on_key("1")
    check("digits ignored outside typing", a.s["amount"], "100")
    a.on_key("F8")
    check("F8 starts typing and takes the keys", (a.typing, typing_paused.is_set()), (True, False))
    for k in ["0", "0", "1", "2", "5", "0", ".", ".", "7", "5", "9", "9", "9"]:
        a.on_key(k)
    check("typing rules: no leading zeros, one dot, 4 decimals", a.buf, "1250.7599")
    a.on_key("BACK"); a.on_key("ENTER")
    check("Enter keeps the amount and frees the keys", (a.s["amount"], a.typing, typing_paused.is_set()),
          ("1250.759", False, True))
    a.on_key("F8"); a.on_key("5"); a.on_key("ESC")
    check("Esc keeps the old amount", a.s["amount"], "1250.759")
    a.on_key("F8"); a.on_key("."); a.on_key("5"); a.on_key("F8")
    check("F8 again works like Enter; '.5' is 0.5", (a.s["amount"], a.typing), ("0.5", False))
    a.on_key("F8"); a.on_key("ENTER")
    check("an empty entry keeps the amount", a.s["amount"], "0.5")
    a.s.update({"from": "BRL", "to": "USD"})
    a.on_key("F9")
    check("from wraps and skips the 'to' currency", a.s["from"], "EUR")
    a.on_key("F10")
    check("to skips the 'from' currency", a.s["to"], "JPY")
    a.on_key("F11")
    check("swap", (a.s["from"], a.s["to"]), ("JPY", "EUR"))
    a.on_key("F8"); t[0] = IDLE_S + 1
    check("typing ends by itself", (a.view()["typing"], typing_paused.is_set()), (False, True))
    old, _ = _app(day=9)
    check("old rates flagged", old.view()["old"], True)
    old.take(dict(date="2026-11-20", rates={"EUR": 1.0}, src="ECB"))
    check("older network data does not replace newer cached data", old.data["date"], "2026-12-01")
    old.take(dict(date="2026-12-08", rates=dict(rates), src="ER-API"))
    check("newer data is taken", (old.data["date"], old.view()["old"], old.view()["src"]), ("2026-12-08", False, "ER-API"))
    folder = tempfile.mkdtemp(prefix="azoth_cc_sim_")
    path = os.path.join(folder, "rates.json")
    c = App(persist=False, cache=path, today=lambda: datetime.date(2026, 12, 2))
    c.persist = True                                        # only for the cache: settings are not touched here
    c.take(dict(date=date, rates=rates, src="ECB"))
    c2 = App(persist=False, cache=path)
    check("cache round trip", (c2._read_cache() or {}).get("rates", {}).get("JPY"), 174.38)
    with open(path, "w") as f:
        f.write("{broken")
    check("a broken cache is ignored", c2._read_cache(), None)
    try:
        os.remove(path); os.rmdir(folder)
    except OSError:
        pass
    w = App(persist=False)
    check("no data yet: waiting", (w.view()["wait"], w.view("URLError")["err"]), (True, "URLError"))
    nd, _ = _app(**{"from": "USD", "to": "THB"})
    nd.data["rates"].pop("THB")
    check("currency missing from the data", (nd.view()["value"], nd.view()["rate"]), ("--", "--"))
    for _, sn in previews():
        render(sn)
    for sn in (w.view(), w.view("URLError"), nd.view(), dict(v, hint=True), dict(v, value="1,234,567,890,123"),
               dict(v, typing=True, buf=""), dict(v, typing=True, buf="999,999,999.9999")):
        render(sn)
    a.stop()
    print("currencycalc sim:", "ok" if ok else "FAILED")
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
