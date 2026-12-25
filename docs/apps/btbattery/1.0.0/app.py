"""ROG AZOTH II Bluetooth Battery.

The battery level of the Bluetooth devices paired with this PC, as liquid in little glass vials: green when full,
yellow below half, red when low. Only what Windows itself reports is shown; a device that reports nothing gets an empty
vial with a question mark, never a guess.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next device   INS+LEFT previous device   INS+ENTER read again now   INS+ESC quit   (F12 is not taken)
Data: one hidden PowerShell helper reads Windows' own device properties (Get-PnpDevice, Get-PnpDeviceProperty). It only
reads: nothing is connected, paired or changed, no network is used and nothing is sent anywhere.
Needs Windows 10 or later + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, unicodedata, zlib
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
APP = "btbattery"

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
PER_PAGE = 3
CYCLE_S = 5                     # the highlighted device moves on by itself ...
MANUAL_S = 30                   # ... unless a key was used this recently
BG = (5, 12, 20)
GLASS, GLASS_SEL = (52, 74, 94), (224, 240, 255)
FULL, HALF, LOW, STALE = (40, 214, 170), (240, 196, 44), (255, 74, 70), (104, 122, 142)
# "no container" and the PC's own container: neither says that two nodes are the same device
NO_BOX = ("00000000-0000-0000-0000-000000000000", "00000000-0000-0000-ffff-ffffffffffff")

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

# ---------------------------------------------------------------- the PowerShell helper (Windows PowerShell 5.1)
# Prints one JSON line with every Bluetooth device node, then sleeps. Non-ASCII is escaped as \uXXXX so the console's
# code page cannot spoil Chinese names. No double quotes anywhere: the whole script travels as one -Command argument.
PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
function Emit($o) {
  $j = $o | ConvertTo-Json -Compress -Depth 4
  $j = [regex]::Replace($j, '[^\x00-\x7f]', { param($m) '\u{0:x4}' -f [int][char]$m.Value })
  try { [Console]::Out.WriteLine($j); [Console]::Out.Flush() } catch { exit 0 }
}
$batt = '{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2'
$conn = '{83DA6326-97A6-4088-9453-A1923F573B29} 15'
while ($true) {
  try {
    $items = New-Object System.Collections.ArrayList
    $devs = Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'BTH*' -and $_.InstanceId -notlike 'BTH\MS_*' }
    foreach ($d in @($devs)) {
      if ($null -eq $d) { continue }
      $b = $null; $c = $null; $g = ''
      $keys = @($batt, $conn, 'DEVPKEY_Device_ContainerId')
      foreach ($p in @(Get-PnpDeviceProperty -InstanceId $d.InstanceId -KeyName $keys -ErrorAction SilentlyContinue)) {
        if ($null -eq $p.Data) { continue }
        if ($p.KeyName -like '*104EA319*') { $b = [int]$p.Data }
        elseif ($p.KeyName -like '*83DA6326*') { $c = [bool]$p.Data }
        else { $g = [string]$p.Data }
      }
      [void]$items.Add(@{ id = $d.InstanceId; name = $d.FriendlyName; batt = $b; conn = $c; box = $g })
    }
    Emit @{ items = @($items.ToArray()) }
  } catch { Emit @{ err = $_.Exception.Message } }
  Start-Sleep -Seconds __EVERY__
}
"""

def spawn_helper(every):
    """Start the hidden PowerShell helper; its stdout gives one JSON line every `every` seconds. Raises off Windows."""
    if os.name != "nt":
        raise OSError("needs Windows")
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    exe = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    if not os.path.exists(exe):
        exe = "powershell.exe"
    script = PS_SCRIPT.replace("__EVERY__", str(int(every)))
    # RemoteSigned, for this process only: Windows' own PnpDevice module can then load where scripts are switched off
    return subprocess.Popen([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned", "-Command", script],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=0x08000000)              # CREATE_NO_WINDOW

class Backoff:
    """When to (re)start the helper: soon after a long healthy run, later and later after quick failures."""
    def __init__(self):
        self.fails, self.next_at, self.started, self.got = 0, 0.0, 0.0, False
    def due(self, now):
        return now >= self.next_at
    def start(self, now):
        self.started, self.got = now, False
    def data(self):
        self.got, self.fails = True, 0
    def exited(self, now):
        if self.got and now - self.started >= 30:
            self.next_at = now + 2
        else:
            self.fails += 1
            self.next_at = now + min(600, 10 * 2 ** min(8, self.fails - 1))
    def reset(self):
        self.fails, self.next_at = 0, 0.0

# ---------------------------------------------------------------- what the helper said
def clean(v, n=80):
    if not isinstance(v, str):
        return ""
    return " ".join("".join(c if c >= " " and c != "\x7f" else " " for c in v).split())[:n]

def parse_line(line):
    """One line from the helper -> ("items", [device nodes]), ("err", text) or None for anything unusable."""
    if isinstance(line, bytes):
        line = line.decode("utf-8", "replace")
    try:
        d = json.loads(line.strip().lstrip("\ufeff"))
    except (ValueError, AttributeError):
        return None
    if not isinstance(d, dict):
        return None
    if "err" in d:
        return ("err", clean(d.get("err"), 60) or "error")
    items = d.get("items")
    if isinstance(items, dict):                       # PowerShell may write a one-item list as the item itself
        items = [items]
    if not isinstance(items, list):
        return None
    return ("items", [i for i in items[:400] if isinstance(i, dict)])

def level_of(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return int(v) if 0 <= v <= 100 else None

def kind_of(name):
    s = name.upper()
    for kind, words in (("audio", ("HEADSET", "HEADPHONE", "BUDS", "AIRPODS", "EARPHONE", "WH-", "WF-", "耳機", "耳机")),
                        ("pad", ("CONTROLLER", "GAMEPAD", "GAME PAD", "DUALSENSE", "DUALSHOCK", "XBOX", "JOY-CON",
                                 "手把", "手柄")),
                        ("mouse", ("MOUSE", "MX MASTER", "MX ANYWHERE", "TRACKBALL", "HARPE", "KERIS", "GLADIUS",
                                   "滑鼠", "鼠标")),
                        ("keys", ("KEYBOARD", "KEYS", "AZOTH", "FALCHION", "KEYCHRON", "鍵盤", "键盘")),
                        ("speaker", ("SPEAKER", "SOUNDBAR", "喇叭", "音箱")),
                        ("phone", ("PHONE", "PIXEL", "GALAXY S", "手機", "手机"))):
        if any(w in s for w in words):
            return kind
    return "other"

def group(items):
    """Device nodes -> one entry per physical device: {"name", "batt", "conn", "kind"}.
    A headset shows up as several nodes (the device itself and one per service) that share a "container"; the battery
    level may sit on any of them. Nodes without a device node of their own (adapters, enumerators) are left out."""
    boxes = {}
    for it in items:
        iid = clean(it.get("id"), 300).upper()
        if not iid.startswith("BTH") or iid.startswith("BTH\\"):
            continue
        box = clean(it.get("box")).lower().strip("{}")
        if not box or box in NO_BOX:
            found = re.search(r"(?:DEV_|&)([0-9A-F]{12})(?:\\|_|&|$)", iid)
            box = found.group(1) if found else iid
        boxes.setdefault(box, []).append((bool(re.match(r"BTH(ENUM|LE)\\DEV_", iid)), it))
    out = []
    for nodes in boxes.values():
        own = [it for is_dev, it in nodes if is_dev]
        if not own:
            continue
        nodes = own + [it for is_dev, it in nodes if not is_dev]
        name = next((clean(it.get("name")) for it in nodes if clean(it.get("name"))), "")
        batt = next((level_of(it.get("batt")) for it in nodes if level_of(it.get("batt")) is not None), None)
        conns = [it.get("conn") for it in nodes if isinstance(it.get("conn"), bool)]
        out.append({"name": name, "batt": batt, "conn": any(conns) if conns else None, "kind": kind_of(name)})
    out.sort(key=lambda d: (d["conn"] is False, d["batt"] is None, d["name"].upper()))
    return out

# ---------------------------------------------------------------- the app
OPTION_DEFAULTS = {"every": 180, "low": 20, "connected_only": False}
EVERY = (60, 180, 600)

def clamp_options(o):
    out = dict(OPTION_DEFAULTS, **(o or {}))
    out["every"] = out["every"] if out["every"] in EVERY else 180
    low = out["low"]
    out["low"] = int(max(5, min(50, low))) if isinstance(low, (int, float)) and math.isfinite(low) else 20
    return out

class App:
    def __init__(self, now=time.monotonic, options=None, spawn=spawn_helper, text=None, persist=True):
        self.now, self.persist, self.spawn = now, persist, spawn
        self.opts = clamp_options(options)
        self.names = Names(text)
        self.lock, self.quit, self.again = threading.Lock(), threading.Event(), threading.Event()
        self.devs, self.got_at, self.error, self.proc = None, 0.0, "", None
        self.backoff = Backoff()
        self.sel, self.touched = 0, -1e9

    def start(self):
        if self.persist:
            self.opts = clamp_options(load_options(OPTION_DEFAULTS))
        if self.names.gdi is None:
            self.names.gdi = windows_text()
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self.quit.set()
        self._kill()

    def _kill(self):
        p = self.proc
        if p is not None:
            try:
                p.kill()
            except Exception:
                pass

    def feed(self, line):
        got = parse_line(line)
        if not got:
            return
        with self.lock:
            if got[0] == "items":
                self.devs, self.got_at, self.error = group(got[1]), self.now(), ""
                self.backoff.data()
            else:
                self.error = "WINDOWS SAID NO"

    def _run(self):
        while not self.quit.is_set():
            if self.persist:
                self.opts = clamp_options(load_options(OPTION_DEFAULTS))
            if not self.backoff.due(self.now()):
                if self.again.wait(1.0):
                    self.again.clear()
                    self.backoff.reset()
                continue
            self.again.clear()
            self.backoff.start(self.now())
            every = self.opts["every"]
            try:
                self.proc = self.spawn(every)
                threading.Thread(target=self._watch, args=(self.proc, every), daemon=True).start()
                for line in iter(self.proc.stdout.readline, b""):
                    if self.quit.is_set():
                        break
                    self.feed(line)
                self.proc.wait(5)
            except Exception:
                with self.lock:
                    self.error = "NEEDS WINDOWS" if os.name != "nt" else "POWERSHELL FAILED"
            self._kill()
            if self.again.is_set():                               # asked for: start again at once
                self.backoff.reset()
                continue
            self.backoff.exited(self.now())
            with self.lock:
                if self.devs is None and not self.error:
                    self.error = "NO ANSWER"

    def _watch(self, proc, every):
        """Restart a helper whose interval the user changed."""
        while proc.poll() is None and not self.quit.is_set():
            self.quit.wait(5)
            if not self.persist:
                continue
            self.opts = clamp_options(load_options(OPTION_DEFAULTS))      # the other settings apply at once
            if self.opts["every"] != every:
                self.again.set()
                self._kill()
                return

    def shown(self):
        devs = self.devs or []
        return [d for d in devs if d["conn"] is not False] if self.opts["connected_only"] else devs

    def on_key(self, key):
        if key == "F15":
            self.again.set()
            self._kill()
            return
        with self.lock:
            n = len(self.shown())
        if n:
            now = self.now()
            if now - self.touched >= MANUAL_S:
                self.sel = int(now / CYCLE_S) % n                 # start from the one highlighted right now
            self.sel = (self.sel + (1 if key == "F13" else -1)) % n
            self.touched = now

    def snapshot(self):
        now = self.now()
        with self.lock:
            devs, error, got_at, known = list(self.shown()), self.error, self.got_at, self.devs is not None
        state = "ok" if devs else ("off" if self.devs else "none") if known else "error" if error else "wait"
        sel = 0
        if devs:
            sel = self.sel % len(devs) if now - self.touched < MANUAL_S else int(now / CYCLE_S) % len(devs)
        page = sel // PER_PAGE
        items = []
        for i, d in enumerate(devs[page * PER_PAGE:(page + 1) * PER_PAGE]):
            short = self.names.item(d["name"], 36, 10, "DEVICE %d" % (page * PER_PAGE + i + 1))
            items.append({"batt": d["batt"], "conn": d["conn"], "kind": d["kind"], "short": short,
                          "name": self.names.item(d["name"], 114, 11, "DEVICE %d" % (page * PER_PAGE + i + 1))})
        return {"state": state, "error": error, "devs": items, "sel": sel - page * PER_PAGE, "page": page,
                "pages": max(1, (len(devs) + PER_PAGE - 1) // PER_PAGE), "low": self.opts["low"],
                "old": bool(known and (error or now - got_at > 2 * self.opts["every"] + 90)), "t": int(now)}

# ---------------------------------------------------------------- drawing
VW, VTOP, VBOT = 28, 24, 68           # a vial: width, top and bottom of the glass

def liquid_colour(batt, low, conn):
    if conn is False:
        return STALE
    return LOW if batt <= low else HALF if batt < 50 else FULL

def draw_vial(cv, cx, batt, low, conn, selected, t, seed):
    x = cx - VW // 2
    alarm = batt is not None and batt <= low and conn is not False
    rim = GLASS_SEL if selected else GLASS
    if alarm and t % 2 == 0:
        rim = LOW
    cv.rrect(cx - 7, VTOP - 5, 14, 5, 2, rim)                      # the cap
    cv.rrect(x, VTOP, VW, VBOT - VTOP, 11, rim)
    cv.rrect(x + 2, VTOP + 2, VW - 4, VBOT - VTOP - 4, 9, (13, 24, 36))
    if batt is None:
        for y in range(VTOP + 8, VBOT - 8, 6):                     # an empty, dashed column: nothing is known
            cv.rect(cx - 1, y, 2, 3, (40, 58, 76))
        cv.dot(cx, 47, 8.5, (13, 24, 36))
        csmooth(cv, "?", 40 + (t + seed) % 2 * 2, 13, LABEL2, 0.18, cx)
        return
    colour = liquid_colour(batt, low, conn)
    top, bottom, r = VTOP + 4, VBOT - 3, 8.5
    level = bottom - (bottom - top) * batt / 100.0
    lively = conn is not False
    for col in range(x + 3, x + VW - 3):
        px = col + 0.5
        edge = max(x + 3 + r - px, px - (x + VW - 3 - r), 0.0)       # how far into the rounded corner
        floor = bottom - (r - max(0.0, r * r - edge * edge) ** 0.5)
        wave = 1.6 * math.sin(col * 0.42 + t * 2.3 + seed) if lively and 2 < batt < 98 else 0.0
        surface = int(level + wave + 0.5)
        for y in range(max(top - 1, surface), int(floor + 0.5)):
            f = (y - surface) / max(1.0, bottom - surface)
            shade = 1.18 if y == surface else 1.0 - 0.42 * f
            cv.pset(col, y, tuple(min(255, int(v * shade)) for v in colour))
    if lively and batt > 12:
        span = bottom - level - 5
        for k in range(3):                                            # bubbles on their way up
            by = bottom - 3 - (t * 5 + k * 13 + seed * 7) % max(1, int(span))
            cv.dot(x + 8 + (k * 7 + seed * 3) % 13, by, 1.3, LABEL, 0.55)
    cv.rrect(x + 4, VTOP + 6, 2, VBOT - VTOP - 18, 1, LABEL, 0.22)   # a highlight on the glass

def draw_icon(cv, kind, cx, cy, c):
    """About 13 x 11 pixels, centred: what sort of device this is."""
    if kind == "audio":
        cv.polyline(_arc(cx, cy, 5.5, 5.5, 180, 360, 10), 1.6, c)
        cv.rrect(cx - 7, cy - 1, 4, 7, 2, c)
        cv.rrect(cx + 3, cy - 1, 4, 7, 2, c)
    elif kind == "mouse":
        cv.rframe(cx - 4, cy - 6, 9, 13, 4.5, c, 1.5)
        cv.rect(cx, cy - 4, 1, 4, c)
    elif kind == "keys":
        cv.rframe(cx - 8, cy - 4, 16, 10, 2, c, 1.4)
        for i in range(4):
            cv.rect(cx - 5 + i * 3, cy - 1, 1, 1, c)
        cv.rect(cx - 3, cy + 2, 7, 1, c)
    elif kind == "pad":
        cv.rrect(cx - 8, cy - 4, 17, 9, 4, c)
        cv.rect(cx - 6, cy - 1, 5, 1, BG)
        cv.rect(cx - 4, cy - 3, 1, 5, BG)
        cv.dot(cx + 4, cy - 1.5, 1.2, BG)
        cv.dot(cx + 6, cy + 1, 1.2, BG)
    elif kind == "speaker":
        cv.rframe(cx - 5, cy - 6, 11, 13, 2, c, 1.4)
        cv.ring(cx + 0.5, cy + 2, 2.6, 1.3, c)
        cv.dot(cx + 0.5, cy - 3, 1.2, c)
    elif kind == "phone":
        cv.rframe(cx - 4, cy - 7, 9, 14, 2, c, 1.4)
        cv.rect(cx - 1, cy + 3, 3, 1, c)
    else:                                                        # the Bluetooth rune
        cv.polyline([(cx - 3.5, cy - 3), (cx + 3.5, cy + 3), (cx, cy + 6), (cx, cy - 6), (cx + 3.5, cy - 3),
                     (cx - 3.5, cy + 3)], 1.4, c)

def render(s):
    cv = Canvas()
    cv.rect(X0, 0, X1 - X0 + 1, H, BG)
    t = s["t"]
    if s["state"] != "ok":
        draw_vial(cv, CX, None, s["low"], None, False, t, 0)
        title, sub = {"wait": ("READING", "ASKING WINDOWS"), "none": ("NO DEVICES", "PAIR ONE IN WINDOWS"),
                      "off": ("ALL OFF", "NONE IS CONNECTED"),
                      "error": ("CAN'T READ", s["error"] or "NO ANSWER")}[s["state"]]
        csmooth(cv, title, 2, 11, LABEL, 0.17)
        csmooth(cv, sub, 74, 7, LABEL2 if s["state"] != "error" else SYS_ORANGE, 0.16)
        return cv
    devs, sel = s["devs"], s["sel"]
    d = devs[sel]
    draw_item(cv, d["name"], 0, 2, 8, LABEL, 114, CX)
    if s["old"]:
        status, colour = "OLD DATA", SYS_ORANGE
    elif d["batt"] is None:
        status, colour = "REPORTS NO BATTERY", SYS_ORANGE
    elif d["conn"] is False:
        status, colour = "NOT CONNECTED - LAST", STALE
    elif d["batt"] <= s["low"]:
        status, colour = "LOW - CHARGE SOON", LOW
    else:
        status, colour = ("CONNECTED" if d["conn"] else "BATTERY"), FULL
    csmooth(cv, status, 12, 6, colour, 0.18)
    centres = {1: (CX,), 2: (58, 102), 3: (40, 80, 120)}[len(devs)]
    for i, (cx, dev) in enumerate(zip(centres, devs)):
        draw_vial(cv, cx, dev["batt"], s["low"], dev["conn"], i == sel, t, i + 1)
        batt = dev["batt"]
        if batt is not None:                                       # the icon sits on the liquid, on a dark disc
            cv.dot(cx + 0.5, 45.5, 9.5, BG, 0.62)
            draw_icon(cv, dev["kind"], cx, 45, LABEL)
        else:
            draw_icon(cv, dev["kind"], cx, 58, GRAY1)
        text = "%d%%" % batt if batt is not None else "--"
        value = STALE if dev["conn"] is False or batt is None else liquid_colour(batt, s["low"], True)
        csmooth(cv, text, 72, 10, value if i == sel else tuple(v * 2 // 3 for v in value), 0.18, cx)
    if s["pages"] > 1:
        for p in range(s["pages"]):
            cv.dot(CX - (s["pages"] - 1) * 3 + p * 6, 83.8, 1.4, LABEL if p == s["page"] else GRAY3)
    return cv

# ---------------------------------------------------------------- samples, previews, demo, checks
def node(n, name, batt=None, conn=True, service=False, box=None):
    mac = "%012X" % (0xA1B2C3000000 + n)
    iid = "BTHENUM\\{0000111E-0000-1000-8000-00805F9B34FB}_VID&1\\7&1&0&%s_C0" % mac if service else \
          "BTHENUM\\DEV_%s\\7&1&0&BLUETOOTHDEVICE_%s" % (mac, mac)
    return {"id": iid, "name": name, "batt": batt, "conn": conn, "box": box or "{box-%d}" % n}

def sample_line(levels=(82, 46, 14, 63, None, 91), pad_conn=True):
    a, b, c, d, e, f = levels
    return json.dumps({"items": [
        node(1, "Studio Headset", None), node(1, "Studio Headset Hands-Free AG", a, service=True),
        node(2, "Travel Mouse", b), node(3, "Game Pad", c, conn=pad_conn), node(4, "Slim Keyboard", d, conn=False),
        node(5, "Mini Speaker", e), node(6, "Open Earbuds", f),
        {"id": "BTH\\MS_BTHBRB\\7&1&0&1", "name": "Microsoft Bluetooth Enumerator", "batt": None, "conn": None, "box": ""}]})

def sample_app(line, t=0.0, **options):
    clock = [t]
    a = App(now=lambda: clock[0], options=options, persist=False)
    if line:
        a.feed(line)
    return a, clock

def previews():
    b, _ = sample_app(json.dumps({"items": [node(2, "Travel Mouse", 12), node(3, "Game Pad", 6)]}), 1.0)
    low = b.snapshot()
    a, clock = sample_app(sample_line(), 1.0)
    clock[0] = 11.0
    one = a.snapshot()
    clock[0] = 16.0                                              # the second page: a sleeping keyboard and a mute speaker
    two = a.snapshot()
    return [("1_devices.png", one), ("2_low.png", low), ("3_more.png", two)]

def demo():
    a, clock = sample_app(sample_line(), 0.0)
    frames = []
    for i in range(22):
        clock[0] = float(i)
        if i in (6, 12, 18):
            a.feed(sample_line((82 - i // 6, 46 - i // 6, 14 - i // 6, 63, None, 91 - i // 6)))
        frames.append(a.snapshot())
    return frames

def sim():
    ok = [True]
    def check(name, got, want):
        if got != want:
            ok[0] = False
            print("btbattery sim FAIL %s: got %r want %r" % (name, got, want))
    got = parse_line(sample_line())
    devs = group(got[1])
    check("one entry per device", [d["name"] for d in devs],
          ["Game Pad", "Open Earbuds", "Studio Headset", "Travel Mouse", "Mini Speaker", "Slim Keyboard"])
    check("level from the service node", {d["name"]: d["batt"] for d in devs}["Studio Headset"], 82)
    check("kinds", [d["kind"] for d in devs], ["pad", "audio", "audio", "mouse", "speaker", "keys"])
    check("no container id", len(group([dict(node(9, "X"), box=""), dict(node(9, "X HF", 50, service=True), box=NO_BOX[0])])), 1)
    check("service alone is not a device", group([node(9, "svc", 50, service=True)]), [])
    check("bad levels", [level_of(v) for v in (101, -1, "50", True, None, 0, 100)], [None] * 5 + [0, 100])
    check("bad lines", [parse_line(x) for x in (b"", b"oops", b"[1]", b'{"x":1}')], [None] * 4)
    check("error line", parse_line(b'{"err":"Access denied"}'), ("err", "Access denied"))
    check("single item not a list", parse_line(json.dumps({"items": node(1, "A", 5)}))[1][0]["batt"], 5)
    check("chinese kind", kind_of("藍牙耳機"), "audio")
    check("a headset is not a pad", kind_of("Xbox Wireless Headset"), "audio")
    for box in NO_BOX + ("{%s}" % NO_BOX[0],):
        check("shared box %s" % box, len(group([node(1, "A", 1, box=box), node(2, "B", 2, box=box)])), 2)
    check("options clamp", clamp_options({"every": 7, "low": 99}), {"every": 180, "low": 50, "connected_only": False})
    b = Backoff()
    waits = []
    for i in range(9):
        b.start(0)
        b.exited(0)
        waits.append(b.next_at)
    check("back-off grows and is capped", waits[:4] + waits[-1:], [10, 20, 40, 80, 600])
    b.start(0)
    b.data()
    b.exited(100)
    check("healthy run restarts soon", b.next_at, 102)

    a, clock = sample_app(sample_line(), 1.0)
    s = a.snapshot()
    check("first page", (s["state"], len(s["devs"]), s["pages"], s["sel"]), ("ok", 3, 2, 0))
    a.on_key("F13")
    check("next device", a.snapshot()["sel"], 1)
    a.on_key("F14")
    a.on_key("F14")
    s = a.snapshot()
    check("wraps to the last page", (s["page"], s["sel"]), (1, 2))
    clock[0] = 100.0
    check("cycles by itself again", a.snapshot()["sel"], (100 // CYCLE_S) % 6 % 3)
    check("goes old", (s["old"], (clock.__setitem__(0, 1000.0), a.snapshot()["old"])[1]), (False, True))
    a.on_key("F15")
    check("read again is asked", a.again.is_set(), True)
    c, _ = sample_app(sample_line(), 1.0, connected_only=True)
    check("connected only", [d["conn"] for d in c.shown()], [True] * 5)
    off, _ = sample_app(json.dumps({"items": [node(1, "A", 5, conn=False)]}), connected_only=True)
    check("paired but none connected", off.snapshot()["state"], "off")
    empty, _ = sample_app(json.dumps({"items": []}))
    check("none", empty.snapshot()["state"], "none")
    waiting, _ = sample_app(None)
    check("waiting", waiting.snapshot()["state"], "wait")

    def no_windows(every):
        raise OSError("needs Windows")
    broken = App(now=lambda: 0.0, spawn=no_windows, persist=False)
    t = threading.Thread(target=broken._run, daemon=True)
    t.start()
    for _ in range(100):
        if broken.error:
            break
        time.sleep(0.02)
    broken.stop()
    check("helper cannot start", broken.snapshot()["state"], "error")
    check("script has no double quotes", '"' in PS_SCRIPT, False)
    check("keys are chords only", (all(0x7C <= k <= 0x7F for k in KEYS), QUIT_KEY), (True, False))
    zero, _ = sample_app(sample_line((0, 100, 3, 50, None, None), False))
    snaps = [empty.snapshot(), waiting.snapshot(), broken.snapshot(), zero.snapshot(), off.snapshot()]
    snaps += [p[1] for p in previews()] + demo()
    for snap in snaps:
        cv = render(snap)
        for x in (0, X0 - 1, X1 + 1, W - 1):
            if any(cv.px[(y * W + x) * 3 + k] for y in range(H) for k in range(3)):
                check("safe area column %d" % x, "drawn", "black")
                break
    print("btbattery sim: %s" % ("ok" if ok[0] else "FAIL"))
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
