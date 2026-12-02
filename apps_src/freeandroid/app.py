"""ROG AZOTH II free games -- games and DLC that are free for a limited time on Steam, iPhone or Android.

How many giveaways are live, then one at a time: its name, what it normally costs, whether it is a game, DLC or
in-game loot, how long it stays free and where to get it. Giveaways that appeared since the last run carry a NEW
badge (with a short beep); the ones marked as seen are skipped and only counted. Which store the app follows comes
from its id: freesteam = Steam, freeios = iPhone / iPad, freeandroid = Android (one body serves all three apps).
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS or INS+RIGHT next   INS+LEFT previous   INS+ENTER mark as seen (when all are seen: show them again)
  INS+ESC quit   Spare keys: F9 next   F10 previous   F11 mark as seen   F12 quit
Data: the GamerPower giveaway API (www.gamerpower.com/api/giveaways?platform=...), free and without a key, read
every 30 minutes. It lists free GAMES, DLC and loot, not every free app. The keyboard cannot open links: the
screen names the store's domain so the giveaway can be found on the PC. Data by GamerPower.com.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, calendar, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, urllib.parse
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
APP = "freeandroid"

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
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
# app id -> (GamerPower platform, title on screen, accent, the store's domain)
STORES = {"freesteam": ("steam", "STEAM", SYS_BLUE, "STEAMPOWERED.COM"),
          "freeios": ("ios", "IPHONE", SYS_TEAL, "APPS.APPLE.COM"),
          "freeandroid": ("android", "ANDROID", SYS_GREEN, "PLAY.GOOGLE.COM")}
PLATFORM, STORE_NAME, ACCENT, STORE_DOMAIN = STORES.get(APP, STORES["freesteam"])
API = "https://www.gamerpower.com/api/giveaways?platform=%s"
POLL_S, RETRY_S = 1800, 300
MAX_ITEMS, MAX_IDS = 60, 400                   # giveaways kept from one answer; ids remembered in the save file
HINT_S = 6
# where a giveaway can be had, by a word in its "platforms" text (first match wins)
DOMAINS = (("EPIC", "EPICGAMES.COM"), ("GOG", "GOG.COM"), ("ITCH", "ITCH.IO"), ("STEAM", "STEAMPOWERED.COM"),
           ("IOS", "APPS.APPLE.COM"), ("ANDROID", "PLAY.GOOGLE.COM"), ("UBISOFT", "UBISOFT.COM"),
           ("XBOX", "XBOX.COM"), ("PLAYSTATION", "PLAYSTATION.COM"), ("BATTLE.NET", "BATTLE.NET"))
TYPES = {"GAME": ("GAME", SYS_GREEN), "DLC": ("DLC", SYS_PURPLE), "LOOT": ("LOOT", SYS_ORANGE),
         "EARLY ACCESS": ("EARLY ACCESS", SYS_YELLOW), "BETA": ("BETA", SYS_YELLOW)}

SWAP = {chr(0x2013): "-", chr(0x2014): "-", chr(0x2018): "'", chr(0x2019): "'", chr(0x201C): "'", chr(0x201D): "'",
        '"': "'", chr(0xA0): " ", chr(0x2026): "...", ";": ",", "[": "(", "]": ")", chr(0xAE): "", chr(0x2122): "",
        "\n": " ", "\t": " ", "|": "/", "@": " AT ", chr(0xA3): "GBP ", chr(0x20AC): "EUR "}
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def clean(s, limit=200):
    """Any text -> upper case in the characters this screen can draw: accents folded away, the rest dropped."""
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", "".join(SWAP.get(ch, ch) for ch in s[:limit * 2])).upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())[:limit]

def short_title(s):
    """'Rogue Legacy (Steam) Giveaway' -> 'ROGUE LEGACY': the word GIVEAWAY and a store in brackets at the end go."""
    t = clean(s)
    for tail in (" KEY GIVEAWAY", " GIVEAWAY", " GIVEAWAYS"):
        if t.endswith(tail):
            t = t[:-len(tail)].rstrip(" -:")
    while t.endswith(")") and "(" in t and len(t) - t.rfind("(") <= 24 and t.rfind("(") > 0:
        t = t[:t.rfind("(")].rstrip(" -:")
    return t or clean(s) or "?"

def utc_time(s):
    """'2026-12-04 23:59:00' (GamerPower's form, taken as UTC) -> seconds since 1970; None for 'N/A' and junk."""
    try:
        return float(calendar.timegm(time.strptime(str(s).strip()[:19], "%Y-%m-%d %H:%M:%S")))
    except (ValueError, OverflowError):
        return None

def price(worth):
    """'$19.99' -> '$19.99'; 'N/A', '$0.00', empty and junk -> '' (nothing to strike through)."""
    w = clean(worth, 12)
    return w if any(c in "123456789" for c in w) else ""

def domain_of(platforms, url):
    """The domain to name on screen: the store from the platforms text, else the host of the giveaway's link."""
    p = clean(platforms, 120)
    for word, dom in DOMAINS:
        if word in p:
            return dom
    try:
        host = urllib.parse.urlsplit(url if isinstance(url, str) else "").hostname or ""
    except ValueError:
        host = ""
    host = clean(host[4:] if host.startswith("www.") else host, 30)
    return host or "GAMERPOWER.COM"

def parse(j):
    """GamerPower's answer -> [dict(id, title, worth, kind, ends, pub, domain)], newest first.
    A list of giveaways, or {"status": 0, ...} when there are none (that is an empty list, not an error)."""
    if isinstance(j, dict) and j.get("status") in (0, "0"):
        return []
    if not isinstance(j, list):
        raise ValueError("not a giveaway list")
    out, ids = [], set()
    for g in j:
        if not isinstance(g, dict):
            continue
        gid = g.get("id")
        if isinstance(gid, str) and gid.isdigit():
            gid = int(gid)
        if not isinstance(gid, int) or isinstance(gid, bool) or gid in ids:
            continue
        status = g.get("status")
        if isinstance(status, str) and status.strip().lower() not in ("active", ""):
            continue
        kind = clean(g.get("type"), 20)
        out.append(dict(id=gid, title=short_title(g.get("title")), worth=price(g.get("worth")),
                        kind=kind if kind in TYPES else (kind or "GAME"), ends=utc_time(g.get("end_date")),
                        pub=utc_time(g.get("published_date")) or 0.0,
                        domain=domain_of(g.get("platforms"), g.get("open_giveaway_url"))))
        ids.add(gid)
    out.sort(key=lambda d: -d["pub"])
    return out[:MAX_ITEMS]

def time_left(ends, now):
    """'ENDS IN 2D 4H', 'ENDS IN 5H 12M', 'ENDS IN 9M'; 'NO END DATE' when none is known; 'ENDED' after it."""
    if ends is None:
        return "NO END DATE"
    left = int(ends - now)
    if left <= 0:
        return "ENDED"
    d, h, m = left // 86400, left % 86400 // 3600, left % 3600 // 60
    if d:
        return "ENDS IN %dD %dH" % (d, h)
    if h:
        return "ENDS IN %dH %dM" % (h, m)
    return "ENDS IN %dM" % max(1, m)

def ids_of(v):
    """A saved list of ids, keeping only whole numbers (newest last), at most MAX_IDS."""
    return [x for x in v if isinstance(x, int) and not isinstance(x, bool)][-MAX_IDS:] if isinstance(v, list) else []

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None, sound=beep):
        self.persist, self.now, self.mono, self.sound = persist, now, mono, sound
        d = {"seen": [], "known": [], "fresh": [], "primed": False, "cur": 0}
        self.s = load_settings(d) if persist else d
        for k in ("seen", "known", "fresh"):
            self.s[k] = ids_of(self.s[k])
        self.poller = Poller(fetch or (lambda: parse(http_json(API % PLATFORM))), POLL_S, RETRY_S)
        self.ver, self.items, self.shown = -1, [], []
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def save(self):
        if self.persist:
            save_settings(self.s)
    def take(self, items):
        """A new answer: note the giveaways that appeared since the last one (NEW, with one beep for all of them)."""
        known = set(self.s["known"])
        ids = [g["id"] for g in items]
        new = [i for i in ids if i not in known] if self.s["primed"] else []      # the first answer ever sets the base
        self.s["fresh"] = [i for i in self.s["fresh"] if i in ids] + [i for i in new if i not in self.s["fresh"]]
        self.s["known"] = ids_of(ids)
        self.s["seen"] = [i for i in self.s["seen"] if i in ids]                   # ended ones are forgotten
        self.s["primed"] = True
        self.items = items
        self.save()
        if new:
            self.sound((880, 90), (1320, 140))
        return new
    def live(self, now):
        """(giveaways still running and not seen, how many are hidden as seen)."""
        run = [g for g in self.items if g["ends"] is None or g["ends"] > now]
        seen = set(self.s["seen"])
        return [g for g in run if g["id"] not in seen], sum(1 for g in run if g["id"] in seen)
    def pos(self):
        """Index of the giveaway on screen in the last list shown (the first one if it is gone)."""
        ids = [g["id"] for g in self.shown]
        return ids.index(self.s["cur"]) if self.s["cur"] in ids else 0
    def on_key(self, key):
        self.hint_until = self.mono() + HINT_S
        if key not in ("F9", "F10", "F11"):
            return
        if not self.shown:
            if key == "F11" and self.s["seen"]:                                   # all seen: bring them back
                self.s["seen"] = []
                self.save()
            return
        i = self.pos()
        here = self.shown[i]["id"]
        if here in self.s["fresh"]:                                               # looked at: no longer NEW
            self.s["fresh"].remove(here)
        if key == "F11":
            self.s["seen"] = ids_of(self.s["seen"] + [here])
            rest = self.shown[:i] + self.shown[i + 1:]
            self.s["cur"] = rest[i % len(rest)]["id"] if rest else 0
        else:
            self.s["cur"] = self.shown[(i + (1 if key == "F9" else -1)) % len(self.shown)]["id"]
        self.save()
    def view(self, data, at, err, ver, now, mono):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        if data is not None and ver != self.ver:
            self.ver = ver
            self.take(data)
        hint = mono < self.hint_until
        base = dict(hint=hint, hint2=hint and int(self.hint_until - mono) < HINT_S // 2)
        if data is None and not self.items:
            return dict(base, state="wait", err=err)
        self.shown, hidden = self.live(now)
        if not self.shown:
            return dict(base, state="none", hidden=hidden, old=now - at > 3 * POLL_S if at else False)
        i = self.pos()
        g = self.shown[i]
        self.s["cur"] = g["id"]
        return dict(base, state="card", i=i + 1, n=len(self.shown), hidden=hidden, title=g["title"], worth=g["worth"],
                    kind=g["kind"], left=time_left(g["ends"], now // 60 * 60), domain=g["domain"],
                    new=g["id"] in self.s["fresh"], soon=g["ends"] is not None and g["ends"] - now < 86400,
                    fresh=sum(1 for x in self.shown if x["id"] in self.s["fresh"]),
                    old=bool(at) and now - at > 3 * POLL_S, err=bool(err))
    def snapshot(self):
        data, at, err, ver = self.poller.get()
        return self.view(data, at, err, ver, self.now(), self.mono())

# ---------------------------------------------------------------- drawing
TYPE = (11, 10, 9, 8, 7)
BOX_TOP, BOX_H, BOX_W = 26, 25, R - L + 1

def wrap_px(text, width, size, weight=0.15, cut=False):
    """Words wrapped into lines of at most `width` pixels. A word wider than a line: None, or cut in pieces if `cut`."""
    lines, cur = [], ""
    for word in text.split():
        while smooth_width(word, size, weight) > width:
            if not cut:
                return None
            n = len(word) - 1
            while n > 1 and smooth_width(word[:n], size, weight) > width:
                n -= 1
            if cur:
                lines.append(cur); cur = ""
            lines.append(word[:n]); word = word[n:]
        if cur and smooth_width(cur + " " + word, size, weight) > width:
            lines.append(cur); cur = word
        else:
            cur = cur + " " + word if cur else word
    return lines + [cur] if cur else lines

def pitch_of(size):
    return size + max(2, int(size * 0.3 + 0.5))

def fit_block(text, width, height, sizes, weight=0.15):
    """(size, lines): the largest size at which the wrapped text fits the box, else the smallest size cut with '...'."""
    for size in sizes:
        lines = wrap_px(text, width, size, weight)
        if lines is not None and len(lines) * pitch_of(size) - (pitch_of(size) - size) <= height:
            return size, lines
    size = sizes[-1]
    lines = wrap_px(text, width, size, weight, cut=True) or [""]
    rows = max(1, (height + pitch_of(size) - size) // pitch_of(size))
    if len(lines) > rows:
        lines = lines[:rows]
        last = lines[-1]
        while last and smooth_width(last + "...", size, weight) > width:
            last = last[:-1]
        lines[-1] = last.rstrip(" ,.:-") + "..."
    return size, lines

def clip(s, width, size, weight=0.15):
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def tag(cv, text, x, y, color):
    """A small capsule with black text; returns its width."""
    w = smooth_width(text, 7) + 8
    cv.rrect(x, y, w, 11, 5.5, color)
    draw_smooth(cv, text, x + 4, y + 2, 7, BLACK, 0.16)
    return w

def hint_text(second):
    if second:
        return "%s MARK SEEN" % ins_label("F11", INS_KEYS)
    return "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

def err_words(err):
    """'URLError' -> 'URL ERROR'; a long name loses its 'Error' ('ConnectionRefusedError' -> 'CONNECTION REFUSED')."""
    if len(err) > 14 and err.endswith("Error"):
        err = err[:-5]
    return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                   for i, c in enumerate(err)).upper()

def render(s):
    cv = Canvas()
    title = STORE_NAME + " FREE"
    if s["state"] == "wait":
        header(cv, title, ACCENT)
        csmooth(cv, "NO DATA" if s["err"] else "LOADING", 26, 12, SYS_ORANGE if s["err"] else LABEL2, 0.17)
        if s["err"]:
            csmooth(cv, clip(err_words(s["err"]), R - L + 1, 7), 46, 7, LABEL2)
            csmooth(cv, "RETRYING", 57, 7, GRAY2)
        else:
            csmooth(cv, "GAMERPOWER.COM", 46, 7, GRAY2)
        footer(cv, hint_text(s["hint2"]) if s["hint"] else "FREE GAMES AND DLC", GRAY1)
        return cv
    if s["state"] == "none":
        header(cv, title, ACCENT, "OLD" if s["old"] else "0 LIVE", SYS_ORANGE if s["old"] else LABEL2)
        if s["hidden"]:
            csmooth(cv, "ALL SEEN", 22, 14, LABEL, 0.17)
            csmooth(cv, "%d HIDDEN AS SEEN" % s["hidden"], 44, 7, LABEL2)
            csmooth(cv, clip("%s SHOWS THEM" % ins_label("F11", INS_KEYS), R - L + 1, 7), 55, 7, ACCENT)
        else:
            csmooth(cv, "NOTHING FREE", 22, 12, LABEL, 0.17)
            csmooth(cv, "NO LIVE GIVEAWAYS", 44, 7, LABEL2)
            csmooth(cv, "CHECKED EVERY 30 MIN", 55, 7, GRAY2)
        footer(cv, hint_text(s["hint2"]) if s["hint"] else "GAMERPOWER.COM", GRAY1)
        return cv
    warn = s["old"] or s["err"]
    right = "OLD" if s["old"] else "%d/%d LIVE" % (s["i"], s["n"])
    if smooth_width(title, 8, 0.17) + smooth_width(right, 8, 0.14) + 6 > R - L + 1:
        right = right.replace(" LIVE", "")
    header(cv, title, ACCENT, right, SYS_ORANGE if warn else LABEL2)
    name, col = TYPES.get(s["kind"], (s["kind"][:12], LABEL2))
    x = L + tag(cv, name, L, 13, col) + 3
    if s["new"]:
        x += tag(cv, "NEW", x, 13, SYS_RED) + 3
    if s["hidden"]:
        rsmooth(cv, clip("%d SEEN" % s["hidden"], R - x - 2, 7), R, 15, 7, GRAY2)
    size, lines = fit_block(s["title"], BOX_W, BOX_H, TYPE, 0.16)
    pitch = pitch_of(size)
    y = BOX_TOP + (BOX_H - (len(lines) * pitch - (pitch - size))) // 2
    for ln in lines:
        draw_smooth(cv, ln, L, y, size, LABEL, 0.16)
        y += pitch
    # was $19.99 (struck through), now FREE; then how long it stays free
    x = L
    if s["worth"]:
        w = smooth_width(s["worth"], 9)
        draw_smooth(cv, s["worth"], x, 54, 9, GRAY1)
        cv.polyline([(x - 1, 59), (x + w + 1, 58)], 1.4, SYS_RED)
        x += w + 6
    draw_smooth(cv, "FREE", x, 53, 11, ACCENT, 0.19)
    draw_smooth(cv, s["left"], L, 67, 8, SYS_ORANGE if s["soon"] else GRAY2 if s["left"] == "NO END DATE" else LABEL2)
    footer(cv, hint_text(s["hint2"]) if s["hint"] else clip(s["domain"], R - L + 1, 7))
    return cv

# ---------------------------------------------------------------- samples and checks
T0 = 1796198400.0                              # 2026-12-02 08:00 UTC

def _when(secs):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(T0 + secs))

def _g(gid, title, worth="$19.99", kind="Game", ends=2 * 86400 + 4 * 3600 + 600, pub=-3600, platforms="PC, Steam",
       url="https://www.gamerpower.com/open/x", status="Active"):
    """One giveaway in GamerPower's documented shape (fields the app does not read are left out)."""
    return {"id": gid, "title": title, "worth": worth, "type": kind, "platforms": platforms, "status": status,
            "end_date": _when(ends) if isinstance(ends, (int, float)) else ends, "published_date": _when(pub),
            "open_giveaway_url": url, "instructions": "1. Click the button. 2. Log in."}

SAMPLES = {
    "steam": [_g(3101, "Hollow Station: Director's Cut (Steam) Giveaway", "$24.99"),
              _g(3099, "Starlight Racer DLC Pack Giveaway", "$4.99", "DLC", "N/A", -7200, "PC, Steam"),
              _g(3090, "Fortress Siege Starter Bundle Key Giveaway", "N/A", "Loot", 5 * 3600, -86400)],
    "ios": [_g(5101, "Pocket Dungeon Crawler (iOS) Giveaway", "$2.99", platforms="iOS"),
            _g(5099, "Tiny Tower Tactics Giveaway", "$0.99", "Game", "N/A", -7200, "iOS"),
            _g(5090, "Puzzle Palace Gem Pack Giveaway", "N/A", "Loot", 5 * 3600, -86400, "iOS")],
    "android": [_g(6101, "Pocket Dungeon Crawler (Android) Giveaway", "$2.49", platforms="Android"),
                _g(6099, "Tiny Tower Tactics Giveaway", "$1.99", "Game", "N/A", -7200, "Android"),
                _g(6090, "Puzzle Palace Gem Pack Giveaway", "N/A", "Loot", 5 * 3600, -86400, "Android")],
}
SAMPLE = SAMPLES.get(PLATFORM, SAMPLES["steam"])

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(**kw):
    f, beeps = FakeTime(), []
    a = App(persist=False, now=f.now, mono=f.mono, fetch=lambda: [], sound=lambda *t: beeps.append(t))
    a.s.update(kw)
    a.hint_until = 0
    return a, f, beeps

def _feed(a, f, items, ver=[0]):
    """Hand an answer to the app as the poller would, and return the snapshot."""
    ver[0] += 1
    return a.view(items, f.now(), "", ver[0], f.now(), f.mono())

def previews():
    items = parse(SAMPLE)
    a, f, _ = _app(primed=True, known=[g["id"] for g in items[1:]])
    one = _feed(a, f, items)
    b, f, _ = _app(primed=True, known=[g["id"] for g in items], seen=[items[0]["id"]], cur=items[1]["id"])
    two = _feed(b, f, items)
    c, f, _ = _app(primed=True, known=[g["id"] for g in items], seen=[g["id"] for g in items])
    three = _feed(c, f, items)
    return [("1_new.png", one), ("2_no_end.png", two), ("3_all_seen.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("store from the app id", (PLATFORM, STORE_NAME) in [(v[0], v[1]) for v in STORES.values()], True)
    check("url", API % PLATFORM, "https://www.gamerpower.com/api/giveaways?platform=" + PLATFORM)
    st = parse(SAMPLES["steam"])
    check("parse", [(g["id"], g["title"], g["worth"], g["kind"], g["domain"]) for g in st],
          [(3101, "HOLLOW STATION: DIRECTOR'S CUT", "$24.99", "GAME", "STEAMPOWERED.COM"),
           (3099, "STARLIGHT RACER DLC PACK", "$4.99", "DLC", "STEAMPOWERED.COM"),
           (3090, "FORTRESS SIEGE STARTER BUNDLE", "", "LOOT", "STEAMPOWERED.COM")])
    check("dates", (st[0]["ends"], st[1]["ends"], st[0]["pub"]), (T0 + 2 * 86400 + 4 * 3600 + 600, None, T0 - 3600))
    check("no giveaways is an empty list", (parse({"status": 0, "status_message": "No active giveaways"}), parse([])),
          ([], []))
    for bad in ({"status": 1}, None, "x", 5):
        try:
            parse(bad); check("junk raises", bad, "ValueError")
        except ValueError:
            pass
    odd = parse([{"id": "77", "title": None}, {"id": True}, {"title": "no id"}, "x", {"id": 77, "title": "dup"},
                 {"id": 78, "title": "Ended (Steam) Giveaway", "status": "Expired"},
                 {"id": 79, "title": "Épique – “Race” ™ \U0001F3AE Giveaway", "worth": 5,
                  "type": "Early Access", "end_date": "soon", "published_date": None, "platforms": ["x"],
                  "open_giveaway_url": "https://www.indiegala.com/giveaways/x"}])
    check("odd and missing fields", [(g["id"], g["title"], g["worth"], g["kind"], g["ends"], g["domain"]) for g in odd],
          [(77, "?", "", "GAME", None, "GAMERPOWER.COM"), (79, "EPIQUE - 'RACE'", "", "EARLY ACCESS", None, "INDIEGALA.COM")])
    check("prices", [price(w) for w in ("$19.99", "N/A", "$0.00", "", None, "19.99 EUR", "free")],
          ["$19.99", "", "", "", "", "19.99 EUR", ""])
    check("domains", [domain_of(p, "") for p in ("PC, Epic Games Store", "PC, GOG", "iOS", "Android", "PC, Steam",
                                                    "PC, Itch.io", "PC")],
          ["EPICGAMES.COM", "GOG.COM", "APPS.APPLE.COM", "PLAY.GOOGLE.COM", "STEAMPOWERED.COM", "ITCH.IO",
           "GAMERPOWER.COM"])
    check("domain from a bad link", domain_of("", "http://[bad"), "GAMERPOWER.COM")
    check("time left", [time_left(e, 0) for e in (None, -5, 0, 30, 9 * 60, 5 * 3600 + 12 * 60, 2 * 86400 + 4 * 3600 + 59)],
          ["NO END DATE", "ENDED", "ENDED", "ENDS IN 1M", "ENDS IN 9M", "ENDS IN 5H 12M", "ENDS IN 2D 4H"])
    check("short titles", [short_title(t) for t in ("A (Steam) Giveaway", "B Key Giveaway", "(Steam) Giveaway",
                                                    "C (Epic Games) (Steam)", "D - Giveaway", "")],
          ["A", "B", "(STEAM)", "C", "D", "?"])
    # NEW only for giveaways that came after the first answer ever; one beep per answer that brings any
    a, f, beeps = _app()
    s = _feed(a, f, st[1:])
    check("first answer: nothing is new", (s["state"], s["n"], s["new"], s["fresh"], beeps), ("card", 2, False, 0, []))
    s = _feed(a, f, st)
    check("a new one", (s["title"], s["new"], s["fresh"], s["i"], len(beeps)), ("STARLIGHT RACER DLC PACK", False, 1, 2, 1))
    s = _feed(a, f, st)
    check("same answer again: no beep", len(beeps), 1)
    a.on_key("F10"); s = a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    check("previous shows the new one", (s["i"], s["new"], s["left"], s["worth"]), (1, True, "ENDS IN 2D 4H", "$24.99"))
    a.on_key("F9"); s = a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    check("looked at: no longer new", (s["i"], s["fresh"], a.s["fresh"]), (2, 0, []))
    check("hint after a key", (s["hint"], s["hint2"]), (True, False))
    f.go(4); check("second hint line", a.view(st, f.now(), "", a.ver, f.now(), f.mono())["hint2"], True)
    f.go(3); check("hint gone", a.view(st, f.now(), "", a.ver, f.now(), f.mono())["hint"], False)
    # seen: skipped and counted; when all are seen INS+ENTER brings them back
    a.on_key("F11"); s = a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    check("marked seen", (s["n"], s["hidden"], s["title"], a.s["seen"]), (2, 1, "FORTRESS SIEGE STARTER BUNDLE", [3099]))
    a.on_key("F9"); a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    a.on_key("F11"); a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    a.on_key("F11"); s = a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    check("all seen", (s["state"], s["hidden"]), ("none", 3))
    a.on_key("F9"); check("next does nothing then", a.view(st, f.now(), "", a.ver, f.now(), f.mono())["state"], "none")
    a.on_key("F11"); s = a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    check("shown again", (s["state"], s["n"], s["hidden"]), ("card", 3, 0))
    # ended giveaways drop out by themselves; seen ids of ended giveaways are forgotten at the next answer
    a.on_key("F11"); a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    f.go(6 * 3600); s = a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    check("ended one dropped", s["n"] + s["hidden"], 2)
    s = _feed(a, f, st[:2])
    check("seen list trimmed", all(i in (3101, 3099) for i in a.s["seen"]), True)
    # waiting, offline, empty, old
    w, f, _ = _app()
    check("loading", w.view(None, 0, "", 0, f.now(), f.mono())["state"], "wait")
    check("offline", w.view(None, 0, "URLError", 1, f.now(), f.mono())["err"], "URLError")
    s = _feed(w, f, [])
    check("nothing free", (s["state"], s["hidden"]), ("none", 0))
    w.on_key("F11"); w.on_key("F9"); check("keys on an empty list", w.s["seen"], [])
    s = _feed(w, f, st)
    f.go(4 * POLL_S); o = w.view(st, f.now() - 4 * POLL_S, "URLError", w.ver, f.now(), f.mono())
    check("old data stays", (o["state"], o["old"], o["err"]), ("card", True, True))
    check("saved ids are checked", ids_of([1, "2", True, 3.0, 4]), [1, 4])
    check("save list bounded", len(ids_of(list(range(1000)))), MAX_IDS)
    lng = parse([_g(1, "The Extraordinarily Long Name Of A Game With Many Words In It: Remastered Edition Giveaway")])
    a2, f, _ = _app(); sl = _feed(a2, f, lng)
    for sn in [x[1] for x in previews()] + [s, o, sl, dict(sl, hint=True), dict(sl, hint=True, hint2=True),
                                           dict(sl, kind="SOMETHING ELSE", new=True, hidden=12, soon=True),
                                           w.view(None, 0, "", 0, 0, 0), w.view(None, 0, "ConnectionResetError", 1, 0, 0),
                                           dict(s, state="none", hidden=0, old=True)]:
        render(sn)
    print(APP, "sim:", "ok" if ok else "FAILED")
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
