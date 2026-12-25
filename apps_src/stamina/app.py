"""ROG AZOTH II Game Stamina.

Stamina timers for games where energy refills over time, kept by hand and fully offline: the current value, the time
until it is full and the clock time when that is. The bar turns amber near full and flashes when full. Values are
saved with the time they were set, so they keep refilling while the app is closed. Presets for Genshin Impact, Honkai:
Star Rail, Zenless Zone Zero and Wuthering Waves, or your own "name=max,minutes" lines. Nothing is read from a game.
Keys: hold INS (only INS chords are used, no ordinary key is ever taken):
  INS next timer   INS+DOWN take off the set amount   INS+UP add 10   INS+RIGHT / LEFT add / take 1
  INS+ENTER set to full, or to zero when full   INS+BACKSPACE undo   INS+ESC quit
  F8-F12 are not used and stay with other programs. Ctrl+Alt+Q or the store's stop button also quit.
No network. The preset numbers can change with game patches.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, calendar, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, zlib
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
APP = "stamina"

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
# The first four names sit on codes no keyboard has. The last three have no key code at all (their dictionary key is
# only a word, which the hook can never match), so only an INS chord produces them: no real key is ever taken.
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16", "undo": "UNDO", "plus": "PLUS1", "minus": "MINUS1"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+DOWN": "F14", "INS+UP": "F15", "INS+ENTER": "F16", "INS+BACKSPACE": "UNDO",
            "INS+RIGHT": "PLUS1", "INS+LEFT": "MINUS1", "INS+1": None, "INS+2": None, "INS+3": None}
# id: (name on screen, what the game calls it, maximum, minutes per point, amount INS+DOWN takes off, colour)
PRESETS = {"genshin": ("GENSHIN", "RESIN", 200, 8, 20, SYS_CYAN),
           "starrail": ("STAR RAIL", "POWER", 300, 6, 40, SYS_PURPLE),
           "zzz": ("ZZZ", "BATTERY", 240, 6, 60, SYS_GREEN),
           "wuwa": ("WUWA", "WAVEPLATE", 240, 6, 40, SYS_TEAL)}
ALIASES = {"genshin": "genshin", "genshinimpact": "genshin", "原神": "genshin",
           "starrail": "starrail", "hsr": "starrail", "honkaistarrail": "starrail", "星鐵": "starrail",
           "崩鐵": "starrail", "星穹鐵道": "starrail", "崩壞星穹鐵道": "starrail", "星铁": "starrail",
           "zzz": "zzz", "zenlesszonezero": "zzz", "絕區零": "zzz", "绝区零": "zzz",
           "wuwa": "wuwa", "wutheringwaves": "wuwa", "鳴潮": "wuwa", "鸣潮": "wuwa"}
OPTIONS = {"timers": ["genshin", "starrail", "zzz", "wuwa"], "use": 0, "warn": 90, "beep": False}
USE_CHOICES = (0, 10, 20, 30, 40, 60, 80)
WARN_CHOICES = (80, 90, 95)
MAX_TIMERS, MAX_CAP, MAX_UNDO, OPT_EVERY = 12, 100000, 20, 3.0
NOTE_S, HINT_S = 3, 12                                 # the longest a note or a key hint stays
AHEAD_S, SETTLE_S = 60, 600                            # a saved time this far ahead of the clock; how long until it is moved
AMBER_FULL, CUSTOM_COLOR, CUSTOM_USE = (255, 191, 0), SYS_PINK, 10
WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

# ---------------------------------------------------------------- the store page's lines
def number(s, lo, hi, kind=int):
    try:
        v = kind(s.strip())
    except (ValueError, AttributeError):
        return None
    return v if lo <= v <= hi else None

def alias_of(name):
    return ALIASES.get("".join(c for c in name.casefold() if c.isalnum()))

def parse_line(line, use_opt=0):
    """'genshin', 'genshin,40', 'name=max,minutes' or 'name=max,minutes,amount' -> a timer, or None when unusable."""
    s = unicodedata.normalize("NFKC", line).strip() if isinstance(line, str) else ""
    name, eq, rest = s.partition("=")
    name = " ".join(name.split())
    fields = (rest if eq else name).split(",")
    if not eq:
        name, fields = fields[0].strip(), fields[1:]
    pid = alias_of(name)
    if pid:
        title, what, cap, minutes, use, colour = PRESETS[pid]
    elif eq and name:                                          # only what is shown is cut: the key is the whole name
        title, what, colour, use = name[:24].rstrip(), "STAMINA", CUSTOM_COLOR, CUSTOM_USE
        cap = minutes = None
    else:
        return None
    use = use_opt or use
    if eq:                                                     # max,minutes[,amount]
        if len(fields) not in (2, 3):
            return None
        cap, minutes = number(fields[0], 1, MAX_CAP), number(fields[1], 0.1, 10080, float)
        fields = fields[2:]
    if len(fields) > 1 or cap is None or minutes is None:
        return None
    if fields:
        use = number(fields[0], 1, MAX_CAP)
        if use is None:
            return None
    return dict(key=pid or "c:" + name.casefold(), name=title, what=what, max=cap, step=minutes * 60.0,
                use=min(use, cap), color=colour)

def parse_timers(lines, use_opt=0):
    """-> (timers, number of lines that could not be read). Blank lines, # comments and repeats are skipped."""
    out, bad, seen = [], 0, set()
    for ln in lines if isinstance(lines, list) else []:
        if not isinstance(ln, str) or not ln.strip() or ln.strip().startswith("#"):
            continue
        t = parse_line(ln, use_opt)
        if t is None:
            bad += 1
        elif t["key"] not in seen and len(out) < MAX_TIMERS:
            seen.add(t["key"]); out.append(t)
    return out, bad

# ---------------------------------------------------------------- the arithmetic: a value and the time it was true
def current(st, spec, now):
    """The value now, from the saved [value, time]; None when the timer was never set."""
    if st is None:
        return None
    v, t = st
    if v >= spec["max"]:
        return spec["max"]
    return min(spec["max"], v + int(max(0.0, now - t) // spec["step"]))

def full_at(st, spec):
    v, t = st
    return t if v >= spec["max"] else t + (spec["max"] - v) * spec["step"]

def changed(st, spec, new, now):
    """The [value, time] after setting the value to `new`: progress towards the next point is kept, except when the
    timer was full (then refilling starts now)."""
    new = max(0, min(spec["max"], int(new)))
    cur = current(st, spec, now)
    if new >= spec["max"] or cur is None or cur >= spec["max"]:
        return [new, float(now)]
    return [new, now - max(0.0, now - st[1]) % spec["step"]]   # a clock behind the saved time earns no progress

def good_state(v):
    return isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                       for x in v) and 0 <= v[0] <= MAX_CAP and 0 <= v[1] < 1e11

def duration(secs):
    """'45M', '2H 05M', '3D 4H', '99D+'."""
    m = max(1, int(-(-secs // 60)))
    if m >= 100 * 1440:
        return "99D+"
    if m < 60:
        return "%dM" % m
    return "%dH %02dM" % divmod(m, 60) if m < 1440 else "%dD %dH" % (m // 1440, m % 1440 // 60)

def clock_text(t, now, localtime):
    """'22:15', 'TMR 07:30', 'SUN 07:30' or '1/9 07:30' as seen from `now`; '' when months away."""
    if abs(t - now) >= 100 * 86400:
        return ""
    a, n = localtime(t), localtime(now)
    hm = "%02d:%02d" % (a[3], a[4])
    day = tuple(a[:3])
    if day == tuple(n[:3]):
        return hm
    noon = now - n[3] * 3600 - n[4] * 60 + 43200           # from about noon a day either way is right across a DST change
    if day == tuple(localtime(noon + 86400)[:3]):
        return "TMR " + hm
    if day == tuple(localtime(noon - 86400)[:3]):
        return "YDAY " + hm
    return "%s %s" % (WEEKDAYS[a[6]], hm) if abs(t - now) < 6 * 86400 else "%d/%d %s" % (a[1], a[2], hm)

# ---------------------------------------------------------------- names: Latin in the kit typeface, others through GDI
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper()
    return " ".join("".join(c for c in s if c in DRAWABLE).split())

def needs_font(s):
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) into a bitmap in memory, read back as rows of coverage
    digits 0-f. No window is opened. Built only for a name the kit typeface cannot show."""
    WB, HB = 256, 24
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")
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
    def raster(self, s, px, width):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        units = lambda t: len(t.encode("utf-16-le", "surrogatepass")) // 2   # GDI counts UTF-16 units, not characters
        while True:
            self.g.GetTextExtentPoint32W(self.dc, s, units(s), ctypes.byref(sz))
            if sz.cx <= width or len(s) <= 1:
                break
            s = s[:-1]
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, units(s))
        self.g.GdiFlush()                                      # before the bitmap is read directly
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: the kit typeface
        return None

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, now=time.time, localtime=time.localtime, options=None, text=None, sound=None):
        self.persist, self.now, self.localtime = persist, now, localtime
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        self.sound = sound or (lambda: beep((880, 140), (1175, 260)))
        d = {"timers": {}, "undo": [], "sel": ""}
        self.s = load_settings(d) if persist else d
        self.s["timers"] = {k: v for k, v in self.s["timers"].items() if good_state(v)}
        self.s["undo"] = [u for u in self.s["undo"] if isinstance(u, list) and len(u) == 2 and isinstance(u[0], str)
                          and (u[1] is None or good_state(u[1]))][-MAX_UNDO:]
        self.text, self.text_ready, self.names = text, text is not None, {}
        self.specs, self.bad, self.warn, self.beep_on = [], 0, 90, False
        self.was_full = {}                                     # to beep only at the moment a timer fills up
        self.ahead = {}                                        # key -> since when its saved time has been in the future
        self.note, self.note_until = "", 0.0
        self.opt_at, self.hint_from, self.hint_until = -1e12, now(), now() + 12
        self.reload(now())
    def reload(self, now):
        """The store page's settings. A value that is not on offer falls back to the default."""
        self.opt_at = now
        o = self.options()
        o = o if isinstance(o, dict) else {}
        pick = lambda k, ok: int(o[k]) if type(o.get(k)) in (int, float) and o.get(k) in ok else OPTIONS[k]
        lines = o.get("timers") if isinstance(o.get("timers"), list) else OPTIONS["timers"]
        self.specs, self.bad = parse_timers(lines, pick("use", USE_CHOICES))
        self.warn = pick("warn", WARN_CHOICES)
        self.beep_on = o.get("beep") is True
    def start(self): pass
    def stop(self): pass
    def save(self):
        if self.persist:
            save_settings(self.s)
    def selected(self):
        """(index, timer) of the chosen one; (0, None) without timers."""
        for i, t in enumerate(self.specs):
            if t["key"] == self.s["sel"]:
                return i, t
        return 0, self.specs[0] if self.specs else None
    def state(self, key, now):
        """The saved [value, time] as it counts now. A time in the future means the clock went back: refilling goes on
        from when that was noticed. The saved time is only moved after a while, so a clock that is soon put right again
        (two systems sharing a PC, a late time sync) changes nothing."""
        st = self.s["timers"].get(key)
        if st is None or st[1] <= now + AHEAD_S:
            self.ahead.pop(key, None)
            return st
        since = self.ahead.get(key)
        if since is None or now < since:
            since = self.ahead[key] = float(now)
        if now - since < SETTLE_S:
            return [st[0], since]
        self.s["timers"][key] = st = [st[0], since]
        del self.ahead[key]
        self.save()
        return st
    def say(self, text, now):
        self.note, self.note_until = text, now + NOTE_S
    def apply(self, spec, new, now, note):
        key = spec["key"]
        old = self.state(key, now)
        self.s["undo"] = (self.s["undo"] + [[key, old]])[-MAX_UNDO:]
        self.s["timers"][key] = changed(old, spec, new, now)
        self.was_full[key] = self.s["timers"][key][0] >= spec["max"]       # set by hand: no beep
        self.s["sel"] = key
        self.say(note, now)
        self.save()
    def undo(self, now):
        by_key = {t["key"]: t for t in self.specs}
        while self.s["undo"]:
            key, old = self.s["undo"].pop()
            if key not in by_key:
                continue
            if old is None:
                self.s["timers"].pop(key, None)
            else:
                self.s["timers"][key] = old
            v = current(old, by_key[key], now)
            self.was_full[key] = v is not None and v >= by_key[key]["max"]
            self.s["sel"] = key
            self.say("UNDONE", now)
            self.save()
            return
        self.say("NOTHING TO UNDO", now)
    def on_key(self, key):
        now = self.now()
        if now >= self.hint_until:
            self.hint_from = now                               # a new round of hints starts with the first
        self.hint_until = now + 6
        i, spec = self.selected()
        if spec is None:
            return
        cur = current(self.state(spec["key"], now), spec, now)
        full = cur is not None and cur >= spec["max"]
        if key == "F13":
            self.s["sel"] = self.specs[(i + 1) % len(self.specs)]["key"]
            self.note_until = 0.0
            self.save()
        elif key == "F14":
            if cur is None:
                self.say("SET A VALUE FIRST", now)
            elif cur < spec["use"]:
                self.say("LESS THAN %d" % spec["use"], now)
            else:
                self.apply(spec, cur - spec["use"], now, "TOOK OFF %d" % spec["use"])
        elif key in ("F15", "PLUS1"):
            step = 10 if key == "F15" else 1
            if full:
                self.say("ALREADY FULL", now)
            else:
                self.apply(spec, (cur or 0) + step, now, "ADDED %d" % step)
        elif key == "MINUS1":
            if not cur:
                self.say("SET A VALUE FIRST" if cur is None else "ALREADY 0", now)
            else:
                self.apply(spec, cur - 1, now, "TOOK OFF 1")
        elif key == "F16":
            self.apply(spec, 0 if full else spec["max"], now, "SET TO 0" if full else "SET TO FULL")
        elif key == "UNDO":
            self.undo(now)
    def name_item(self, name, width):
        """The timer's name for the top line, at most `width` pixels: ("S", text) in the kit typeface or ("R", width, rows)
        from Windows."""
        if needs_font(name):
            if not self.text_ready:
                self.text, self.text_ready = windows_text(), True
            if self.text is not None:
                try:
                    if (name, width) not in self.names:
                        self.names[name, width] = ("R",) + self.text.raster(name, 11, width)
                    return self.names[name, width]
                except Exception:
                    self.text = None                           # GDI failed: the kit typeface from now on
        a = ascii_only(name) or "CUSTOM"
        while len(a) > 1 and smooth_width(a, 8, 0.17) > width:
            a = a[:-1].rstrip()
        return ("S", a)
    def watch_full(self, now):
        """Beep once when a timer reaches full while the app is running; how many are full now."""
        count, ring = 0, False
        for t in self.specs:
            v = current(self.state(t["key"], now), t, now)
            full = v is not None and v >= t["max"]
            ring = ring or (full and self.was_full.get(t["key"]) is False)
            self.was_full[t["key"]] = full
            count += full
        if ring and self.beep_on:
            self.sound()
        return count
    def snapshot(self):
        now = self.now()
        if now - self.opt_at >= OPT_EVERY or now < self.opt_at:
            self.reload(now)
        if self.note_until - now > NOTE_S:                     # set before the clock went back: it would stay for long
            self.note_until = 0.0
        if self.hint_until - now > HINT_S:
            self.hint_until = 0.0
        full_count = self.watch_full(now)
        note = self.note if now < self.note_until else ""
        hint = now < self.hint_until
        i, spec = self.selected()
        if spec is None:
            return dict(mode="none", bad=self.bad)
        st = self.state(spec["key"], now)
        cur = current(st, spec, now)
        full = cur is not None and cur >= spec["max"]
        room = R - L - smooth_width("%d/%d" % (i + 1, len(self.specs)), 8, 0.14) - 4          # left of the counter
        s = dict(mode="unset" if cur is None else "full" if full else "run", name=self.name_item(spec["name"], room),
                 what=spec["what"], color=spec["color"], cur=cur, max=spec["max"], use=spec["use"], pos=i + 1,
                 n=len(self.specs), others=full_count - full, bad=self.bad, note=note, hint=hint,
                 phase=int(now - self.hint_from) // 3 % 4 if hint else 0, near=False, frac=0.0, left="", at="", blink=0)
        if cur is None:
            return s
        s["frac"] = round(cur / spec["max"], 3)
        s["near"] = not full and cur * 100 >= spec["max"] * self.warn
        s["at"] = clock_text(full_at(st, spec), now, self.localtime)
        if full:
            s["blink"] = int(now) % 2
        else:
            s["left"] = duration(full_at(st, spec) - now)
        return s

# ---------------------------------------------------------------- drawing
def draw_name(cv, it, color):
    if it[0] == "S":
        draw_smooth(cv, it[1], L, 2, 8, color, 0.17)
        return
    for dy, row in enumerate(it[2]):
        for dx, ch in enumerate(row):
            if ch != "0" and L + dx <= X1:
                cv.blend(L + dx, dy - 1, color, int(ch, 16) / 15.0)

def hint_text(phase, use):
    """The key hints take turns, each short enough for one line."""
    if phase == 0:
        take = "%s -%d" % (ins_label("F14", INS_KEYS), use)
        both = "%s NEXT  %s" % (ins_label("F13", INS_KEYS), take)
        return both if smooth_width(both, 7) <= R - L + 1 else take      # a long custom amount needs the whole line
    if phase == 1:
        return "%s +10  %s +1" % (ins_label("F15", INS_KEYS), ins_label("PLUS1", INS_KEYS))
    if phase == 2:
        return "%s FULL / 0" % ins_label("F16", INS_KEYS)
    return "%s UNDO" % ins_label("UNDO", INS_KEYS)

def others_text(what, others):
    """The count of other full timers, shortened when it would run into what this game calls its stamina."""
    long = "%d OTHER FULL" % others
    fits = smooth_width(what, 7) + smooth_width(long, 7, 0.16) + 4 <= R - L + 1
    return long if fits else "%d FULL" % others

def footer_fit(cv, s, color):
    while s and smooth_width(s, 7) > R - L + 1:
        s = s[:-1].rstrip()
    footer(cv, s, color)

def render(s):
    cv = Canvas()
    if s["mode"] == "none":
        header(cv, "STAMINA", SYS_TEAL)
        csmooth(cv, "NO TIMERS", 24, 12, LABEL, 0.17)
        csmooth(cv, "ADD SOME ON THE", 45, 8, LABEL2)
        csmooth(cv, "STORE PAGE", 57, 8, LABEL2)
        footer_fit(cv, "%d LINES NOT READ" % s["bad"] if s["bad"] else "NAME=MAX,MINUTES", SYS_ORANGE if s["bad"] else GRAY2)
        return cv
    draw_name(cv, s["name"], s["color"])
    rsmooth(cv, "%d/%d" % (s["pos"], s["n"]), R, 2, 8, LABEL2, 0.14)
    draw_smooth(cv, s["what"], L, 14, 7, GRAY1)
    if s["others"]:
        rsmooth(cv, others_text(s["what"], s["others"]), R, 14, 7, AMBER_FULL, 0.16)
    hot = s["near"] or s["mode"] == "full"
    value = "--" if s["cur"] is None else str(s["cur"])
    cap = "/%d" % s["max"]
    cw = smooth_width(cap, 10, 0.16)
    size = fit_size(value, R - L - cw - 3, (26, 22, 18, 14, 12), 0.17)
    vw = smooth_width(value, size, 0.17)
    x = CX - (vw + 3 + cw) / 2.0
    y = 23 + (26 - size) // 2
    draw_smooth(cv, value, x, y, size, AMBER_FULL if hot else GRAY1 if s["cur"] is None else LABEL, 0.17)
    draw_smooth(cv, cap, x + vw + 3, y + size - 10, 10, LABEL2, 0.16)
    if s["mode"] == "full":                                    # flashes: bright and faint in turn, once a second
        cv.rrect(L, 52, R - L + 1, 7, 3.5, (90, 68, 0) if s["blink"] else AMBER_FULL)
    else:
        bar(cv, L, 52, R - L + 1, 7, s["frac"], AMBER_FULL if s["near"] else s["color"])
    if s["mode"] == "unset":
        csmooth(cv, "NOT SET YET", 64, 8, LABEL2, 0.16)
    elif s["mode"] == "full":
        text = "FULL SINCE " + s["at"]
        csmooth(cv, text, 64, fit_size(text, R - L + 1, (8, 7), 0.17), AMBER_FULL, 0.17)
    else:
        left, at = "IN " + s["left"], s["at"]
        size = 8 if smooth_width(left, 8, 0.16) + smooth_width(at, 8) + 6 <= R - L + 1 else 7
        draw_smooth(cv, left, L, 64, size, LABEL, 0.16)
        if smooth_width(left, size, 0.16) + smooth_width(at, size) + 3 <= R - L + 1:
            rsmooth(cv, at, R, 64, size, LABEL2)
    if s["note"]:
        footer_fit(cv, s["note"], LABEL)
    elif s["hint"]:
        footer_fit(cv, "%s SET FULL" % ins_label("F16", INS_KEYS) if s["mode"] == "unset" and s["phase"] == 0 else
                   hint_text(s["phase"], s["use"]), GRAY1)
    elif s["bad"]:
        footer_fit(cv, "%d LINES NOT READ" % s["bad"], SYS_ORANGE)
    elif s["mode"] == "run":
        footer_fit(cv, "TIME UNTIL FULL", GRAY2)
    return cv

# ---------------------------------------------------------------- sample screens and checks
T0 = 1798200000                                 # a fixed Friday, 2026-12-25 12:00 UTC, for samples and checks

def sample_app(opts=None, values=None, at=T0, text=None):
    """An app with a fake clock and no save file; values = {timer key: [value, time]}."""
    clock = [float(at)]
    o = dict(OPTIONS, **(opts or {}))
    rang = []
    a = App(persist=False, now=lambda: clock[0], localtime=time.gmtime, options=lambda: o, text=text,
            sound=lambda: rang.append(clock[0]))
    a.s["timers"] = dict(values or {})
    a.hint_until = 0.0
    return a, clock, rang

def previews():
    values = {"genshin": [87, T0 - 200], "starrail": [300, T0 - 3 * 3600], "zzz": [221, T0 - 60]}
    a, _, _ = sample_app(values=values)
    one = a.snapshot()
    b, c, _ = sample_app(values=values)
    b.s["sel"] = "zzz"
    b.hint_until = T0 + 5
    two = b.snapshot()
    d, _, _ = sample_app(values=values)
    d.s["sel"] = "starrail"
    three = d.snapshot()
    return [("1_running.png", one), ("2_near_full.png", two), ("3_full.png", three)]

class BoxText:
    """For the checks: every character a full box, 11 px wide."""
    def raster(self, s, px, width):
        w = min(width, px * len(s))
        return w, tuple("f" * w for _ in range(px + 4))

def outside(cv):
    """Pixels painted outside the safe area."""
    return sum(1 for y in range(H) for x in range(W) if (x < X0 or x > X1) and any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3]))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # never in the way of typing
    check("only chord-only codes", [k for k in KEYS if isinstance(k, int) and not 0x7C <= k <= 0x7F], [])
    check("names without a code", sorted(k for k in KEYS if not isinstance(k, int)), ["minus", "plus", "undo"])
    check("F12 left alone", QUIT_KEY, False)
    check("chords point at keys", [v for v in INS_KEYS.values() if v and v not in KEYS.values()], [])
    check("key table", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+DOWN": "F14", "INS+UP": "F15", "INS+ENTER": "F16",
                                                   "INS+BACKSPACE": "UNDO", "INS+RIGHT": "PLUS1", "INS+LEFT": "MINUS1",
                                                   "INS+ESC": "QUIT"})
    layer = InsLayer(ins_table(KEYS, INS_KEYS))
    check("typing passes", [layer.key_down(vk)[0] for vk in (0x25, 0x26, 0x0D, 0x08, 0x7B, 0x78)], [False] * 6)
    # the lines
    specs, bad = parse_timers(OPTIONS["timers"])
    check("presets", [(t["key"], t["max"], t["step"] / 60, t["use"]) for t in specs],
          [("genshin", 200, 8, 20), ("starrail", 300, 6, 40), ("zzz", 240, 6, 60), ("wuwa", 240, 6, 40)])
    check("presets read", bad, 0)
    specs, bad = parse_timers(["原神,40", "Genshin=160,8", "絕區零", "Daily＝120，5，30", "my game=10,0.5", "", "# x",
                               "nothing", "a=0,6", "b=10,x", "c=10", "d=10,5,0", "zzz,2,3", "=5,5", 7])
    check("lines", [(t["key"], t["name"], t["max"], t["use"]) for t in specs],
          [("genshin", "GENSHIN", 200, 40), ("zzz", "ZZZ", 240, 60), ("c:daily", "Daily", 120, 30),
           ("c:my game", "my game", 10, 10)])
    check("unreadable lines counted", bad, 7)
    check("own cap for a preset", parse_timers(["genshin=160,8"])[0][0]["max"], 160)
    check("store page amount, a line wins", [t["use"] for t in parse_timers(["genshin", "zzz,20", "x=30,1"], 80)[0]],
          [80, 20, 30])
    check("12 at most", len(parse_timers(["t%d=10,1" % i for i in range(20)])[0]), 12)
    # the arithmetic
    spec = parse_line("genshin")
    check("never set", current(None, spec, T0), None)
    check("refills by the minute", [current([100, T0], spec, T0 + s) for s in (-50, 0, 479, 480, 960, 10 ** 8)],
          [100, 100, 100, 101, 102, 200])
    check("full time", full_at([190, T0], spec), T0 + 4800)
    check("spending keeps the progress", changed([100, T0], spec, 80, T0 + 500), [80, T0 + 480])
    check("from full it starts now", changed([200, T0], spec, 180, T0 + 500), [180, T0 + 500])
    check("refilled while closed, then spent", changed([190, T0], spec, 180, T0 + 10 ** 6), [180, T0 + 10 ** 6])
    check("limits", [changed(None, spec, v, T0)[0] for v in (-5, 999)], [0, 200])
    check("durations", [duration(s) for s in (1, 3540, 3600, 27840, 93600, 10 ** 9)],
          ["1M", "59M", "1H 00M", "7H 44M", "1D 2H", "99D+"])
    check("hints fit a line", [h for h in (hint_text(p, 100000) for p in range(4)) if smooth_width(h, 7) > R - L + 1], [])
    check("clock words", [clock_text(T0 + s, T0, time.gmtime) for s in (3600, 86400, -86400, 3 * 86400, 20 * 86400)],
          ["13:00", "TMR 12:00", "YDAY 12:00", "MON 12:00", "1/14 12:00"])
    # days across a DST change (US Eastern, 2027: ahead from 14 March 07:00 UTC to 7 November 06:00 UTC)
    utc = lambda *t: calendar.timegm(t + (0,) * (6 - len(t)))
    def eastern(t):
        return time.gmtime(t - (4 if utc(2027, 3, 14, 7) <= t < utc(2027, 11, 7, 6) else 5) * 3600)
    check("day words around DST", [clock_text(t, now, eastern) for now, t in (
              (utc(2027, 3, 14, 4, 30), utc(2027, 3, 15, 4, 15)), (utc(2027, 3, 14, 4, 30), utc(2027, 3, 14, 11, 30)),
              (utc(2027, 11, 7, 4, 30), utc(2027, 11, 8, 12, 30)), (utc(2027, 11, 8, 4, 30), utc(2027, 11, 6, 16)))],
          ["MON 00:15", "TMR 07:30", "TMR 07:30", "YDAY 12:00"])
    # the clock going back
    check("no free progress from a clock behind", changed([100, 1000000], spec, 101, 999990), [101, 999990])
    a, clock, _ = sample_app(values={"genshin": [100, T0]})
    clock[0] = T0 - 86400                                      # the PC was a day ahead and has been put right
    check("clock back: not full, not lower", a.snapshot()["cur"], 100)
    clock[0] += 4800
    check("and refilling goes on", (a.snapshot()["cur"], a.s["timers"]["genshin"]), (110, [100, T0 - 86400]))
    clock[0] = T0 + 60
    check("nothing is lost when the old time comes round", a.snapshot()["cur"], 200)    # not back to 100
    a, clock, _ = sample_app(values={"genshin": [100, T0]})
    clock[0] = T0 - 8 * 3600                                   # wrong for a moment only
    a.snapshot()
    clock[0] = T0 + 480
    check("put right again: nothing extra", (a.snapshot()["cur"], a.s["timers"]["genshin"]), (101, [100, T0]))
    a, clock, _ = sample_app()
    a.on_key("F16")
    clock[0] -= 3600
    s = a.snapshot()
    check("note and hint do not outlast a clock step", (s["note"], s["hint"]), ("", False))
    # keys
    a, clock, rang = sample_app()
    s = a.snapshot()
    check("starts unset", (s["mode"], s["cur"], s["pos"], s["n"]), ("unset", None, 1, 4))
    a.on_key("F14"); check("nothing to take off yet", (a.snapshot()["note"], a.s["timers"]), ("SET A VALUE FIRST", {}))
    a.on_key("F16"); s = a.snapshot()
    check("full", (s["mode"], s["cur"], s["at"]), ("full", 200, "12:00"))
    a.on_key("F14"); s = a.snapshot()
    check("take off", (s["cur"], s["left"], s["at"], s["note"]), (180, "2H 40M", "14:40", "TOOK OFF 20"))
    a.on_key("F15"); a.on_key("PLUS1"); a.on_key("MINUS1"); a.on_key("MINUS1")
    check("add 10, +1, -1, -1", a.snapshot()["cur"], 189)
    a.on_key("F15"); a.on_key("F15"); a.on_key("F15")
    check("adding stops at full", (a.snapshot()["cur"], a.snapshot()["note"]), (200, "ALREADY FULL"))
    a.on_key("F16"); check("full -> zero", a.snapshot()["cur"], 0)
    a.on_key("F14"); check("not below zero", (a.snapshot()["cur"], a.snapshot()["note"]), (0, "LESS THAN 20"))
    a.on_key("MINUS1"); check("already empty", a.snapshot()["note"], "ALREADY 0")
    a.on_key("F16"); check("not full -> full", a.snapshot()["cur"], 200)
    a.on_key("UNDO"); check("undo", (a.snapshot()["cur"], a.snapshot()["note"]), (0, "UNDONE"))
    a.on_key("UNDO"); check("undo again", a.snapshot()["cur"], 200)
    a.on_key("F13"); check("next timer", (a.snapshot()["pos"], a.snapshot()["cur"], a.snapshot()["others"]), (2, None, 1))
    a.on_key("UNDO"); check("undo goes to the timer it changed", a.snapshot()["pos"], 1)
    for _ in range(30):
        a.on_key("UNDO")
    check("undo runs out at never set", (a.snapshot()["mode"], a.snapshot()["note"]), ("unset", "NOTHING TO UNDO"))
    for _ in range(40):
        a.on_key("PLUS1")
    check("undo list is bounded", len(a.s["undo"]), MAX_UNDO)
    for _ in range(4):
        a.on_key("F13")
    check("round again", a.snapshot()["pos"], 1)
    check("no beep by default, nor for setting by hand", rang, [])
    # near full, full, the beep
    a, clock, rang = sample_app({"beep": True}, {"genshin": [179, T0]})
    check("below the warning", a.snapshot()["near"], False)
    clock[0] += 480
    check("amber from 90%", (a.snapshot()["cur"], a.snapshot()["near"], rang), (180, True, []))
    clock[0] = T0 + 21 * 480
    s = a.snapshot()
    a.snapshot()
    check("one beep when it fills", (s["mode"], len(rang)), ("full", 1))
    clock[0] += 1
    check("flashes", a.snapshot()["blink"] != s["blink"], True)
    a.on_key("F16"); a.on_key("F16"); a.snapshot()
    check("set by hand: no more beeps", len(rang), 1)
    a, clock, rang = sample_app({"beep": True}, {"genshin": [200, T0 - 9000]})
    a.snapshot()
    check("already full at start: quiet", rang, [])
    check("closed for a day: full", sample_app(values={"genshin": [0, T0 - 2 * 86400]})[0].snapshot()["mode"], "full")
    # options and saved values that make no sense
    a, _, _ = sample_app({"use": 7, "warn": "x", "beep": "yes", "timers": "genshin"})
    check("clamped", (a.warn, a.beep_on, [t["use"] for t in a.specs]), (90, False, [20, 40, 60, 40]))
    check("broken saved values", [good_state(v) for v in (None, [1], [1, "x"], [-1, 0], [True, 1], [5, T0])],
          [False] * 5 + [True])
    a, _, _ = sample_app({"timers": []})
    a.on_key("F14")
    check("no timers", a.snapshot()["mode"], "none")
    # names
    a, _, _ = sample_app({"timers": ["體力=100,5"]})
    check("no Windows font: a Latin stand-in", a.snapshot()["name"], ("S", "CUSTOM"))
    b, _, _ = sample_app({"timers": ["體力=100,5"]}, text=BoxText())
    check("CJK through the font", b.snapshot()["name"][0], "R")
    # two long names that differ only at the end are two timers
    specs, bad = parse_timers(["Honkai Star Rail account 1=300,6", "Honkai Star Rail account 2=300,6"])
    check("long names stay apart", (len(specs), bad, [t["name"] for t in specs]), (2, 0, ["Honkai Star Rail account"] * 2))
    check("short names keep their saved key", parse_line("My Game=10,1")["key"], "c:my game")
    # nothing on the top two lines runs into its neighbour
    def patch(cv, x0, x1, y0, y1):
        return b"".join(bytes(cv.px[(y * W + x0) * 3:(y * W + x1 + 1) * 3]) for y in range(y0, y1 + 1))
    hit = []
    for pid, preset in PRESETS.items():
        s = sample_app({"timers": [pid]}, {pid: [1, T0]})[0].snapshot()
        end = L + smooth_width(preset[1], 7) + 2
        for n in (1, 11):
            if patch(render(s), L, end, 13, 23) != patch(render(dict(s, others=n)), L, end, 13, 23):
                hit.append((pid, n))
    check("others-full text clear of the label", hit, [])
    for lines in (["Honkai account number %d=10,1" % i for i in range(12)], ["帳號很長很長很長的體力 %d=10,1" % i for i in range(12)]):
        a, _, _ = sample_app({"timers": lines}, text=BoxText())
        hit = []
        for t in a.specs:
            a.s["sel"] = t["key"]
            s = a.snapshot()
            start = R - smooth_width("%d/%d" % (s["pos"], s["n"]), 8, 0.14) - 2
            bare = dict(s, name=("S", ""))
            if patch(render(s), start, X1, 0, 12) != patch(render(bare), start, X1, 0, 12):
                hit.append(s["pos"])
        check("name clear of the counter (%s)" % s["name"][0], hit, [])
    # every state draws inside the safe area
    states = [p for _, p in previews()] + [a.snapshot(), b.snapshot(), sample_app({"timers": []})[0].snapshot(),
                                           sample_app({"timers": ["?"]})[0].snapshot()]
    big = "A VERY LONG NAME FOR A TIMER=100000,10080,100000"
    key = parse_line(big)["key"]
    for values in ({}, {key: [99999, T0]}, {key: [100000, T0]}, {key: [0, T0]}):
        a, clock, _ = sample_app({"timers": [big, "genshin"]}, dict(values, genshin=[200, T0]))
        a.hint_until = T0 + HINT_S
        for _ in range(3):
            states.append(a.snapshot())
            clock[0] += 3
        a.hint_until = 0
        a.bad = 3
        states.append(a.snapshot())
    check("nothing outside the safe area", [(i, st["mode"]) for i, st in enumerate(states) if outside(render(st))], [])
    print("stamina sim: ok" if ok else "stamina sim: FAILED")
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
