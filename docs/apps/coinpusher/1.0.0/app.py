"""ROG AZOTH II Coin Pusher -- an arcade coin pusher seen from above, played with virtual coins.

Drop coins (tap INS) through a chute that sweeps along the back. They land in front of a pusher that slides in and
out, pile up, and get shoved towards the front edge: coins pushed over the front come back to you, coins that slide
off the sides are lost. Now and then a bonus drops in: a big gold coin (10), a gem (25) or a wall that stops side
losses for 30 seconds. The board is saved, so the pile stays; a free coin comes every 2 minutes while you have
fewer than 20 (also while the app is closed). For fun only: virtual coins, no real money, nothing to buy.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS drop a coin   INS+LEFT / INS+RIGHT aim the chute (it waits there a few seconds)   INS+ENTER stats
  INS+ESC quit   (INS+1/2/3 work too)
  Spare keys: F9 drop   F10 aim left   F11 aim right   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, random, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "coinpusher"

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
# F13: a key the keyboard does not have, reached only with INS+ENTER
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13"}
REPEAT = (0x79, 0x7A)
INS_KEYS = {"INS": "F9", "INS+SPACE": "F9", "INS+LEFT": "F10", "INS+RIGHT": "F11", "INS+ENTER": "F13",
            "INS+BACKSPACE": None}
COLS, ROWS, MAXH = 9, 7, 3         # the board: columns across, rows from the back (0) to the front edge (ROWS - 1)
STEP = 0.55                        # one frame on the keyboard screen; the physics moves one step per frame
PUSH = (0, 1, 2, 1)                # how far the pusher reaches into the board, changing every second step
FLIGHT, ITEM_FLIGHT = 2, 3         # steps a coin (an item) takes from the chute to the board
MAX_FLIGHT = 4                     # coins in the air at once
SCATTER = (0.25, 0.5, 0.25)        # a coin lands one column left / straight / one column right of the chute
SLIDE = 0.9                        # chance that a coin landing on other coins slides off sideways
TUMBLE = 0.4                       # chance that a pushed stack sheds its top coin sideways
OUTWARD = 0.7                      # coins slide away from the middle more often than towards it
GUTTER = 0.3                       # chance that a coin pushed off a front corner drops into the side gutter
BONUS = (("g", 1 / 120.0), ("j", 1 / 500.0), ("w", 1 / 300.0))     # items that drop in with a coin, and how often
VALUE = {"c": 1, "g": 10, "j": 25, "w": 0}
WALL_STEPS = int(30 / STEP)        # the wall bonus lasts 30 seconds
HOLD_STEPS = int(6 / STEP)         # the chute waits where you aimed it this long, then sweeps again
START = 50
FREE_EVERY, FREE_CAP = 120, 20     # a free coin every 2 minutes while you have fewer than 20
CASCADE = 6                        # a push that wins this much is called a cascade

def mmss(sec):
    sec = max(0, int(sec + 0.999))
    return "%d:%02d" % (sec // 60, sec % 60)

def new_state(rng=None):
    """A fresh machine: coins in hand and a board that already holds one layer of coins at the front."""
    board = ["" if r < 3 else "c" for r in range(ROWS) for _ in range(COLS)]
    if rng is not None:                                    # a few small stacks so the first pushes pay something
        for _ in range(6):
            i = (rng.randrange(3, ROWS)) * COLS + rng.randrange(COLS)
            board[i] += "c"
    seeded = sum(len(x) for x in board)
    return dict(hand=START, board=board, k=0, flights=[], wall=0, aim=COLS // 2, dir=1, hold=0, dropped=0, won=0,
                bonus=0, lost=0, lost_items=0, golds=0, gems=0, walls=0, granted=START, seeded=seeded, best=0,
                free_ts=0.0, ts=0.0)

def free_coins(hand, free_ts, now):
    """(coins to add, new free_ts): one coin per FREE_EVERY seconds while the hand is below FREE_CAP, never past it.
    The timer restarts when the hand is full or the clock went backwards."""
    if free_ts <= 0 or free_ts > now or hand >= FREE_CAP:
        return 0, now
    n = int((now - free_ts) // FREE_EVERY)
    add = min(n, FREE_CAP - hand)
    if hand + add >= FREE_CAP:
        return add, now
    return add, free_ts + n * FREE_EVERY

class Game:
    """The machine without keys or clock: drop() and step() change it, everything else only reads it."""
    def __init__(self, rng, state=None):
        self.rng = rng
        st = new_state(rng)
        if state:
            st.update(state)
        self.s = st
        b = st["board"]
        self.grid = [[list(b[r * COLS + c]) for c in range(COLS)] for r in range(ROWS)]
        self.falls = []                                    # this step: (column, tokens, lost?) gone over an edge
        self.spills = []                                   # this step: (row, side) where a coin slid off a side
        self.step_won = 0

    # ---- reading
    def p(self):
        return PUSH[(self.s["k"] // 2) % len(PUSH)]
    def board_coins(self):
        return sum(cell.count("c") for row in self.grid for cell in row)
    def flight_coins(self):
        return sum(1 for f in self.s["flights"] if f[2] == "c")
    def total(self):
        """Every coin that ever came into the game: given, already on the board at the start, or paid by a bonus."""
        return self.s["granted"] + self.s["seeded"] + self.s["bonus"]
    def save_board(self):
        self.s["board"] = ["".join(self.grid[r][c]) for r in range(ROWS) for c in range(COLS)]
        return self.s

    # ---- actions
    def drop(self):
        s = self.s
        if s["hand"] < 1 or len(s["flights"]) >= MAX_FLIGHT:
            return False
        s["hand"] -= 1
        s["dropped"] += 1
        u, acc, off = self.rng.random(), 0.0, 0
        for i, w in enumerate(SCATTER):
            acc += w
            if u < acc:
                off = i - len(SCATTER) // 2
                break
        s["flights"].append([max(0, min(COLS - 1, s["aim"] + off)), FLIGHT, "c"])
        u, acc = self.rng.random(), 0.0
        for tok, chance in BONUS:
            acc += chance
            if u < acc:
                s["flights"].append([self.rng.randrange(COLS), ITEM_FLIGHT, tok])
                break
        return True
    def aim(self, d):
        s = self.s
        s["aim"] = max(0, min(COLS - 1, s["aim"] + d))
        s["dir"], s["hold"] = d, HOLD_STEPS

    # ---- physics
    def _out(self, c):
        """Which way a coin slides from column c: away from the middle with chance OUTWARD."""
        mid = (COLS - 1) / 2.0
        d = 1 if c > mid else -1 if c < mid else self.rng.choice((-1, 1))
        return d if self.rng.random() < OUTWARD else -d
    def _win(self, col, toks):
        s, gain, lost = self.s, 0, []
        for t in toks:
            if (col in (0, COLS - 1)) and not s["wall"] and self.rng.random() < GUTTER:
                lost.append(t)                             # into the gutter at a front corner
                if t == "c":
                    s["lost"] += 1
                else:
                    s["lost_items"] += 1
                continue
            if t == "c":
                s["won"] += 1
            else:
                s["bonus"] += VALUE[t]
                s["hand"] += VALUE[t]
                s[{"g": "golds", "j": "gems", "w": "walls"}[t]] += 1
                if t == "w":
                    s["wall"] = max(s["wall"], WALL_STEPS)
            if t == "c":
                s["hand"] += 1
            gain += VALUE[t]
        won = [t for t in toks]
        for t in lost:
            won.remove(t)
        if won:
            self.falls.append((col, "".join(won), False))
        if lost:
            self.falls.append((col, "".join(lost), True))
        self.step_won += gain
    def _lose_side(self, row, side, t):
        if t == "c":
            self.s["lost"] += 1
        else:
            self.s["lost_items"] += 1
        self.spills.append((row, side))
    def _place(self, r, c, t):
        """A token lands on cell (r, c): it stays, or slides sideways over other coins until it finds room or goes
        off a side (lost, unless the wall is up)."""
        for _ in range(COLS * 2):
            if r >= ROWS:
                self._win(c, t)
                return
            cell = self.grid[r][c]
            if not cell or (len(cell) < MAXH and self.rng.random() >= SLIDE):
                cell.append(t)
                return
            nc = c + self._out(c)
            if not 0 <= nc < COLS:
                if not self.s["wall"]:
                    self._lose_side(r, -1 if nc < 0 else 1, t)
                    return
                if len(cell) < MAXH:                       # the wall stops it: it stays on its stack
                    cell.append(t)
                    return
                r += 1                                     # a full stack against the wall: it slides forward
                continue
            c = nc
        r = min(r, ROWS - 1)
        self.grid[r][c].append(t)                         # (never reached in practice) keep the coin, do not lose it
    def _push(self, r):
        """The pusher reaches into row r: in every column the coins touching it move one row forward, the whole
        closed line of them; the one at the front edge falls."""
        for c in range(COLS):
            if not self.grid[r][c]:
                continue
            j = r
            while j + 1 < ROWS and self.grid[j + 1][c]:
                j += 1
            if j == ROWS - 1:
                self._win(c, self.grid[j][c])
                self.grid[j][c] = []
                j -= 1
            for rr in range(j, r - 1, -1):
                self.grid[rr + 1][c], self.grid[rr][c] = self.grid[rr][c], []
            for rr in range(r + 1, min(j + 2, ROWS)):
                cell = self.grid[rr][c]
                if len(cell) >= 2 and self.rng.random() < TUMBLE:
                    t = cell.pop()
                    nc = c + self._out(c)
                    if not 0 <= nc < COLS:
                        if self.s["wall"]:
                            cell.append(t)
                        else:
                            self._lose_side(rr, -1 if nc < 0 else 1, t)
                    elif len(self.grid[rr][nc]) < MAXH:
                        self.grid[rr][nc].append(t)
                    else:
                        cell.append(t)
    def step(self):
        s = self.s
        self.falls, self.spills, self.step_won = [], [], 0
        s["k"] += 1
        if s["wall"] > 0:
            s["wall"] -= 1
        if s["hold"] > 0:
            s["hold"] -= 1
        else:                                              # the chute sweeps along the back by itself
            if not 0 <= s["aim"] + s["dir"] < COLS:
                s["dir"] = -s["dir"]
            s["aim"] += s["dir"]
        p = self.p()
        landing, keep = [], []
        for f in s["flights"]:
            f[1] -= 1
            (landing if f[1] <= 0 else keep).append(f)
        s["flights"] = keep
        for col, _, tok in landing:
            self._place(p, col, tok)
        if s["k"] % 2 == 0:
            old = PUSH[(s["k"] // 2 - 1) % len(PUSH)]
            if p > old:
                for r in range(old, p):
                    self._push(r)
        s["best"] = max(s["best"], self.step_won)
        return self.step_won

class App:
    def __init__(self, now=time.time, rng=None, persist=True, state=None, load=None, save=None):
        self.now, self.persist = now, persist
        self.rng = rng or random.Random()
        self._load, self._save = load or load_settings, save or save_settings
        d = new_state()
        if state is not None:
            raw = dict(d, **state)
        elif persist:
            raw = self._load(dict(d, board=[], flights=[]))
        else:
            raw = None
        self.game = Game(self.rng, clean(raw))
        t = self.now()
        s = self.game.s
        add, s["free_ts"] = free_coins(s["hand"], s["free_ts"] or t, t)
        s["hand"] += add
        s["granted"] += add
        self.t0, self.done = t, 0                          # the physics clock: steps done since t0
        self.page, self.session, self.recent = 0, 0, []
        self.msg, self.msg_until, self.saved = "", 0.0, t
        if add:
            self.say("AWAY: +%d FREE COIN%s" % (add, "" if add == 1 else "S"), 10)
        self.hint_until = t + 6
        self.store()

    def start(self): pass
    def stop(self):
        self.tick()
        self.store()
    def store(self):
        self.game.s["ts"] = self.now()
        self.saved = self.now()
        if self.persist:
            self._save(self.game.save_board())
        else:
            self.game.save_board()

    def say(self, text, secs=4):
        self.msg, self.msg_until = text, self.now() + secs

    def tick(self):
        """Run the steps that are due (at most a few dozen: after a long pause the board simply waits)."""
        t = self.now()
        due = int((t - self.t0) / STEP)
        if due - self.done > 40 or due < self.done:
            self.done = due
        g = self.game
        while self.done < due:
            self.done += 1
            gain = g.step()
            self.session += gain
            self.recent = [(age + 1, f) for age, f in self.recent if age < 1] + [(0, f) for f in g.falls]
            for col, toks, lost in g.falls:
                if not lost and "g" in toks:
                    self.say("GOLD COIN +10")
                elif not lost and "j" in toks:
                    self.say("GEM +25")
                elif not lost and "w" in toks:
                    self.say("WALL! SIDES SAFE 30S")
            if gain >= CASCADE and not self.msg_until > t:
                self.say("CASCADE +%d" % gain, 3)
            if gain >= CASCADE:
                beep((784, 60), (988, 60), (1319, 90))
            elif gain:
                beep((988, 40))
        s = g.s
        add, s["free_ts"] = free_coins(s["hand"], s["free_ts"], t)
        if add:
            s["hand"] += add
            s["granted"] += add
            self.say("FREE COIN +%d" % add)
            self.store()
        elif t - self.saved > 20:
            self.store()

    def on_key(self, key):
        self.tick()
        self.hint_until = self.now() + 6
        g = self.game
        if key == "F13":
            self.page = 1 - self.page
        elif self.page:
            self.page = 0
        elif key == "F9":
            if g.s["hand"] < 1:
                self.say("FREE COIN IN " + mmss(g.s["free_ts"] + FREE_EVERY - self.now()))
            elif not g.drop():
                self.say("WAIT FOR THE COINS")
            else:
                beep((523, 25))
        elif key in ("F10", "F11"):
            g.aim(-1 if key == "F10" else 1)

    def snapshot(self):
        self.tick()
        t, s, g = self.now(), self.game.s, self.game
        msg = self.msg if t < self.msg_until else ""
        free = mmss(s["free_ts"] + FREE_EVERY - t) if s["hand"] < FREE_CAP else ""
        if self.page:
            paid = s["won"] + s["bonus"]
            return dict(mode="stats", hand=s["hand"], dropped=s["dropped"], paid=paid, lost=s["lost"],
                        rate=int(round(100.0 * paid / s["dropped"])) if s["dropped"] else -1, best=s["best"],
                        items=(s["golds"], s["gems"], s["walls"]), free=free, msg=msg)
        return dict(mode="board", hand=s["hand"], board=tuple(g.save_board()["board"]), p=g.p(), aim=s["aim"],
                    held=s["hold"] > 0, flights=tuple((f[0], f[1], f[2]) for f in s["flights"]),
                    recent=tuple(self.recent), wall=int(s["wall"] * STEP + 0.999) if s["wall"] else 0,
                    session=self.session, msg=msg, hint=t < self.hint_until, free=free if s["hand"] < 1 else "")

def clean(raw):
    """A saved state made safe: wrong types, a damaged board or coins inside the pusher are repaired (or a fresh
    machine is started) so that the game never crashes on a bad file."""
    if not isinstance(raw, dict):
        return None
    d = new_state()
    out = {}
    for k, v in d.items():
        got = raw.get(k, v)
        if isinstance(v, float) and isinstance(got, int):
            got = float(got)
        out[k] = got if type(got) is type(v) else v
    for k, v in out.items():
        if isinstance(v, (int, float)) and not v >= 0:
            out[k] = d[k]
    b = out["board"]
    if len(b) != ROWS * COLS or not all(isinstance(x, str) and len(x) <= MAXH and set(x) <= set("cgjw") for x in b):
        return None
    fl = []
    for f in out["flights"]:
        if (isinstance(f, list) and len(f) == 3 and isinstance(f[0], int) and 0 <= f[0] < COLS and isinstance(f[1], int)
                and f[2] in VALUE):
            fl.append([f[0], max(1, min(ITEM_FLIGHT, f[1])), f[2]])
    out["flights"] = fl[:MAX_FLIGHT + 1]
    out["aim"] = min(COLS - 1, out["aim"])
    out["dir"] = 1 if out["dir"] >= 0 else -1
    p = PUSH[(out["k"] // 2) % len(PUSH)]
    b = list(b)
    for r in range(p):                                     # nothing may sit inside the pusher: move it in front
        for c in range(COLS):
            if b[r * COLS + c]:
                b[p * COLS + c] = (b[p * COLS + c] + b[r * COLS + c])[:MAXH]
                b[r * COLS + c] = ""
    out["board"] = b
    # keep the books true after a repair: every coin on the board was dropped or there from the start, and every
    # coin anywhere was given, there from the start or paid by a bonus
    counted = sum(x.count("c") for x in b) + sum(1 for f in fl if f[2] == "c")
    out["lost"] = max(0, out["dropped"] + out["seeded"] - counted - out["won"])
    out["seeded"] += max(0, counted + out["won"] + out["lost"] - out["dropped"] - out["seeded"])
    out["granted"] = out["hand"] + counted + out["lost"] - out["seeded"] - out["bonus"]
    if out["granted"] < 0:
        out["bonus"] -= out["granted"]
        out["granted"] = 0
    return out

# ---------------------------------------------------------------- drawing
ACCENT = SYS_YELLOW
GOLD, RIM, SHINE = (255, 196, 40), (190, 125, 15), (255, 240, 170)
BX, CW, BY, RH = 31, 11, 17, 7     # board left, cell width, board top, row height
BW, BH = COLS * CW, ROWS * RH

def cx_of(c):
    return BX + c * CW + CW / 2.0

def cy_of(r):
    return BY + r * RH + RH / 2.0

def token(cv, t, x, y, a=1.0):
    if t == "c":
        cv.dot(x, y, 4.0, RIM, a)
        cv.dot(x, y - 0.4, 3.0, GOLD, a)
        cv.dot(x - 1.2, y - 1.6, 0.8, SHINE, a * 0.9)
    elif t == "g":                                         # the big gold coin, worth 10
        cv.dot(x, y, 5.0, (150, 95, 0), a)
        cv.dot(x, y - 0.4, 4.2, (255, 225, 80), a)
        cv.ring(x, y - 0.4, 2.6, 1.0, RIM, 1.0, -90, a)
        cv.dot(x - 1.6, y - 2.0, 0.9, LABEL, a)
    elif t == "j":                                         # the gem, worth 25
        pts = [(x - 4, y - 1.5), (x - 2, y - 4), (x + 2, y - 4), (x + 4, y - 1.5), (x, y + 4)]
        cv.polyline(pts + [pts[0]], 1.2, (40, 150, 230), a)
        cv.dot(x, y - 1, 2.6, SYS_CYAN, a)
        cv.dot(x - 1, y - 2.2, 0.9, LABEL, a)
    elif t == "w":                                         # the wall bonus: a little teal brick
        cv.rrect(int(x - 4.5), int(y - 3), 9, 6, 1.5, SYS_TEAL, a)
        cv.rect(int(x - 3), int(y), 7, 1, (20, 90, 100))
        cv.rect(int(x), int(y - 2), 1, 2, (20, 90, 100))

def stack(cv, toks, x, y, a=1.0):
    for i, t in enumerate(toks):                           # each coin of a stack a little higher, so piles show
        if i:
            cv.dot(x, y - 2.4 * i + 1.6, 3.6, (120, 75, 5), a)
        token(cv, t, x, y - 2.4 * i, a)

def render_board(cv, s):
    wall = s["wall"] > 0
    side = SYS_TEAL if wall else (70, 22, 26)
    cv.rrect(BX - 6, BY, 4, BH, 2, side)                   # the side gutters (lost), or the wall
    cv.rrect(BX + BW + 2, BY, 4, BH, 2, side)
    cv.rrect(BX - 1, BY - 1, BW + 2, BH + 2, 3, GRAY6)
    for c in (0, COLS - 1):                                # the front corners lead into the gutters
        cv.rect(BX + c * CW + 1, BY + BH - 1, CW - 2, 2, side)
    cv.rect(BX + CW + 1, BY + BH - 1, BW - 2 * CW - 2, 2, GRAY3)
    board = s["board"]
    for r in range(ROWS):
        for c in range(COLS):
            toks = board[r * COLS + c]
            if toks:
                stack(cv, toks, cx_of(c), cy_of(r) + 0.5)
    py = BY + s["p"] * RH                                  # the pusher: a metal shelf, its face at py
    cv.rect(BX - 1, BY - 4, BW + 2, py - BY + 4, GRAY4)
    cv.rect(BX - 1, py - 1, BW + 2, 1, GRAY1)
    for c in range(1, COLS):
        cv.rect(BX + c * CW, BY - 3, 1, max(1, py - BY + 1), GRAY5)
    ax = cx_of(s["aim"])                                   # the chute
    col = ACCENT if s["held"] else (200, 170, 30)
    cv.polyline([(ax - 4, 11), (ax - 2, 14)], 1.4, col)
    cv.polyline([(ax + 4, 11), (ax + 2, 14)], 1.4, col)
    for c, left, tok in s["flights"]:
        x = cx_of(c)
        if left >= FLIGHT:                                 # still up in the chute area
            token(cv, tok, x, 12.5, 0.85)
        else:                                              # dropping onto the board in front of the pusher
            cv.dot(x + 1.5, py + 4.5, 3.5, BLACK, 0.5)
            token(cv, tok, x, py + 1.5)
    for age, (c, toks, lost) in s["recent"]:               # over the edge in the last two steps
        x, y = cx_of(c), BY + BH + 4 + 3 * age
        if lost:
            cv.dot(x + (-6 if c == 0 else 6), y, 2.5, SYS_RED, 0.8 - 0.4 * age)
        else:
            stack(cv, toks, x, y, 1.0 - 0.45 * age)

def render(s):
    cv = Canvas()
    if s["mode"] == "stats":
        draw_smooth(cv, "STATS", L, 2, 8, ACCENT, 0.17)
        rsmooth(cv, "VIRTUAL COINS", R, 2, 7, LABEL2, 0.14)
        g, j, w = s["items"]
        rows = (("COINS DROPPED", str(s["dropped"])), ("PAID BACK", str(s["paid"])),
                ("RETURN", "%d%%" % s["rate"] if s["rate"] >= 0 else "--"), ("BEST PUSH", "+%d" % s["best"]),
                ("GOLD GEM WALL", "%d %d %d" % (g, j, w)))
        for n, (name, val) in enumerate(rows):
            y = 14 + n * 12
            draw_smooth(cv, name, L, y + 1, 7, LABEL2, 0.15)
            rsmooth(cv, val, R, y, 9, LABEL, 0.17)
        if s["msg"]:
            footer(cv, s["msg"], SYS_ORANGE)
        else:
            footer(cv, "FREE COIN IN " + s["free"] if s["free"] else "INS BACK TO THE BOARD", GRAY1)
        return cv
    render_board(cv, s)
    draw_smooth(cv, "COIN PUSHER", L, 2, 8, ACCENT, 0.17)
    txt = str(s["hand"])
    rsmooth(cv, txt, R, 2, 8, LABEL if s["hand"] else SYS_RED, 0.15)
    x = R - smooth_width(txt, 8, 0.15) - 5
    cv.dot(x, 5.5, 3.2, RIM)
    cv.dot(x, 5.3, 2.3, GOLD)
    if s["msg"]:
        good = s["msg"].startswith(("+", "GOLD", "GEM", "WALL", "CASCADE", "FREE", "AWAY"))
        footer(cv, s["msg"], SYS_GREEN if good else SYS_ORANGE)
    elif s["hand"] < 1:
        footer(cv, "FREE COIN IN " + s["free"], SYS_ORANGE)
    elif s["hint"]:
        footer(cv, "INS DROP  INS+<> AIM")
    elif s["wall"]:
        footer(cv, "WALL UP %dS" % s["wall"], SYS_TEAL)
    else:
        footer(cv, "WON %d THIS TIME" % s["session"], GRAY2)
    return cv

# ---------------------------------------------------------------- previews and checks
class FakeClock:
    def __init__(self, t=1.0e6): self.t = t
    def __call__(self): return self.t

def _app(seed=3, state=None):
    c = FakeClock()
    return App(now=c, rng=random.Random(seed), persist=False, state=state), c

def play(app, clock, steps, every=2, aim=None):
    """Let time pass step by step, dropping a coin every `every` steps (aiming at a column if asked)."""
    for i in range(steps):
        if every and i % every == 0:
            if aim is not None and app.game.s["aim"] != aim:
                app.game.aim(1 if aim > app.game.s["aim"] else -1)
            app.on_key("F9")
        clock.t += STEP
        app.tick()

def long_run(seed, drops, every=2, aim=None, hand=None):
    """A long game straight on Game: (return rate after the board has filled, the game)."""
    g = Game(random.Random(seed))
    g.s["hand"] = hand or drops + 10
    g.s["granted"] = g.s["hand"]
    warm, base = drops // 10, None
    i = 0
    while g.s["dropped"] < drops:
        if i % every == 0:
            if aim is not None:
                g.s["aim"], g.s["hold"] = aim, 5
            g.drop()
        g.step()
        i += 1
        if base is None and g.s["dropped"] >= warm:
            base = (g.s["dropped"], g.s["won"] + g.s["bonus"])
    for _ in range(4):
        g.step()
    return (g.s["won"] + g.s["bonus"] - base[1]) / float(g.s["dropped"] - base[0]), g

def previews():
    one, c1 = _app(seed=4)
    play(one, c1, 18, every=1)
    c1.t += STEP * 0.5
    one.hint_until = 0
    one.msg_until = 0
    two, c2 = _app(seed=7)
    play(two, c2, 90, every=1)
    two.game.s["hand"] = 37
    for _ in range(3):                                     # find a step in which several stacks go over the edge
        two.on_key("F9")
    for _ in range(40):
        c2.t += STEP
        two.tick()
        if sum(1 for age, f in two.recent if age == 0 and not f[2]) >= 3:
            break
    two.hint_until = 0
    three, c3 = _app(seed=9)
    play(three, c3, 160, every=2)
    three.game.s.update(golds=2, gems=1, walls=1)
    three.on_key("F13")
    return [("1_board.png", one.snapshot()), ("2_cascade.png", two.snapshot()), ("3_stats.png", three.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def books(g):
        """Coins are never made or destroyed: hand + board + air + lost = all coins that came in."""
        s = g.s
        return (s["hand"] + g.board_coins() + g.flight_coins() + s["lost"] == g.total(),
                s["dropped"] + s["seeded"] == g.board_coins() + g.flight_coins() + s["won"] + s["lost"])
    def give(g, n):
        g.s["hand"] += n
        g.s["granted"] += n
    def pusher_clear(g):
        return all(not g.grid[r][c] for r in range(g.p()) for c in range(COLS))
    # -- the free coins
    check("free coin every 2 minutes", free_coins(5, 1000.0, 1000.0 + 250), (2, 1240.0))
    check("only up to 20", free_coins(15, 1000.0, 1000.0 + 3600 * 5), (5, 1000.0 + 3600 * 5))
    check("a full hand restarts the timer", free_coins(20, 1000.0, 5000.0), (0, 5000.0))
    check("a clock that went back", free_coins(3, 9000.0, 5000.0), (0, 5000.0))
    # -- physics on a small, known board
    g = Game(random.Random(1))
    check("a new machine", (g.s["hand"], g.board_coins(), g.p(), books(g)), (START, g.s["seeded"], 0, (True, True)))
    g.grid = [[[] for _ in range(COLS)] for _ in range(ROWS)]
    g.s["seeded"] = 6
    g.s["hand"] = g.s["granted"] = 10
    g.grid[0][4] = ["c"]
    for r in range(2, ROWS):
        g.grid[r][4] = ["c"]
    g.s["k"] = 1
    g.step()                                               # k = 2: the pusher reaches row 0
    check("a push moves only the closed line in front of it", (g.grid[0][4], g.grid[1][4], g.grid[2][4]), ([], ["c"], ["c"]))
    g.step(); g.step()                                     # k = 4: it reaches row 1; the line now touches the edge
    check("the coin at the front edge falls and is won", (g.s["won"], g.s["hand"], g.grid[1][4], g.falls),
          (1, 11, [], [(4, "c", False)]))
    check("books after a push", books(g), (True, True))
    # -- long runs: conservation, nothing inside the pusher, bounded board, return rate
    rate_sweep, gs = long_run(11, 40000)
    rate_tap, gt = long_run(12, 40000, every=1)
    rate_mid, gm = long_run(13, 40000, aim=COLS // 2)
    print("coinpusher: return over 40000 drops: chute sweeping %.3f, tapping fast %.3f, parked in the middle %.3f" %
          (rate_sweep, rate_tap, rate_mid))
    check("long-run return 85-95% when the chute sweeps", 0.85 <= rate_sweep <= 0.95, True)
    check("tapping fast is no better", 0.75 <= rate_tap <= rate_sweep + 0.02, True)
    check("aiming at the middle is skill, but still under 100%", rate_mid < 1.0, True)
    for name, gg in (("sweep", gs), ("tap", gt), ("middle", gm)):
        check(name + ": coins conserved", books(gg), (True, True))
        check(name + ": bonus items came and were paid", gg.s["golds"] > 0 and gg.s["bonus"] > 0, True)
    worst, clear, most = (True, True), True, 0
    h = Game(random.Random(21))
    h.s["hand"] = h.s["granted"] = 20000
    for i in range(30000):
        if i % 3:
            h.drop()
        if i % 50 == 0:
            h.aim(1 if (i // 50) % 2 else -1)
        h.step()
        clear = clear and pusher_clear(h)
        if i % 97 == 0:
            b = books(h)
            worst = b if not all(b) else worst
        most = max(most, h.board_coins() + sum(len(x) - x.count("c") for row in h.grid for x in row))
    check("coins conserved at every point", worst, (True, True))
    check("no coin is ever inside the pusher", clear, True)
    check("the board stays bounded", most <= ROWS * COLS * MAXH, True)
    check("stacks never pass the height limit", max(len(x) for row in h.grid for x in row) <= MAXH, True)
    # -- the wall bonus stops side losses
    w = Game(random.Random(5))
    w.s["hand"] = w.s["granted"] = 3000
    w.s["wall"] = 10 ** 6
    for i in range(6000):
        if i % 2 == 0:
            w.drop()
        w.aim(-1)                                          # keep it at the left side
        w.step()
    check("with the wall nothing is lost", (w.s["lost"], books(w)), (0, (True, True)))
    # -- determinism with a seed
    a1, a2 = long_run(99, 3000)[1], long_run(99, 3000)[1]
    check("same seed, same game", (a1.save_board()["board"], a1.s["won"], a1.s["lost"]),
          (a2.save_board()["board"], a2.s["won"], a2.s["lost"]))
    # -- the app: keys, chute, flights, stats page
    app, c = _app()
    s0 = app.snapshot()
    check("start", (s0["hand"], s0["mode"], s0["hint"]), (START, "board", True))
    app.on_key("F9")
    s = app.snapshot()
    check("a coin in the air", (s["hand"], len(s["flights"]), s["flights"][0][1]), (START - 1, 1, FLIGHT))
    for _ in range(MAX_FLIGHT + 2):
        app.on_key("F9")
    check("at most a few coins in the air", (len(app.game.s["flights"]) <= MAX_FLIGHT + 1, app.msg),
          (True, "WAIT FOR THE COINS"))
    app.on_key("F10"); app.on_key("F10")
    check("aim left and wait there", (app.game.s["aim"], app.game.s["hold"]), (COLS // 2 - 2, HOLD_STEPS))
    for _ in range(3):
        c.t += STEP
        app.tick()
    check("the chute holds", app.game.s["aim"], COLS // 2 - 2)
    for _ in range(HOLD_STEPS + 2):
        c.t += STEP
        app.tick()
    check("then sweeps again", app.game.s["aim"] != COLS // 2 - 2, True)
    check("books in the app", books(app.game), (True, True))
    app.on_key("F13")
    check("INS+ENTER: stats", app.snapshot()["mode"], "stats")
    n = app.game.s["dropped"]
    app.on_key("F9")
    check("INS: back to the board without dropping", (app.snapshot()["mode"], app.game.s["dropped"]), ("board", n))
    # -- out of coins: a free one every two minutes
    e, ce = _app(seed=6)
    give(e.game, -START)
    e.game.s["free_ts"] = ce.t
    e.on_key("F9")
    check("no coins", (e.game.s["dropped"], e.msg), (0, "FREE COIN IN 2:00"))
    ce.t += FREE_EVERY + 1
    e.snapshot()
    check("a free coin after two minutes", (e.game.s["hand"], e.game.s["granted"]), (1, 1))
    check("books with free coins", books(e.game), (True, True))
    # -- save, load, offline catch-up
    disk = {}
    ck = FakeClock()
    f = App(now=ck, rng=random.Random(2), load=lambda d: dict(d, **disk), save=lambda d: disk.update(json.loads(json.dumps(d))))
    for _ in range(10):
        f.on_key("F9")
        ck.t += STEP
        f.tick()
    give(f.game, 3 - f.game.s["hand"])
    f.stop()
    before = (list(disk["board"]), disk["won"], disk["dropped"])
    ck.t += 3 * 3600                                       # three hours away: at most 20 coins
    f2 = App(now=ck, rng=random.Random(2), load=lambda d: dict(d, **disk), save=lambda d: disk.update(d))
    check("the board is still there", (f2.game.save_board()["board"], f2.game.s["won"], f2.game.s["dropped"]),
          (before[0], before[1], before[2]))
    check("offline free coins are capped", (f2.game.s["hand"], f2.msg), (FREE_CAP, "AWAY: +17 FREE COINS"))
    check("books after loading", books(f2.game), (True, True))
    ck.t += 50
    f3 = App(now=ck, rng=random.Random(2), load=lambda d: dict(d, **disk), save=lambda d: None)
    check("no free coins with a full hand", f3.game.s["hand"], FREE_CAP)
    for bad in ({"board": ["x"] * 63}, {"board": ["c"] * 5}, {"hand": -3, "k": "no"}, {"flights": [[99, 1, "c"], "z"]},
                {"board": ["cc"] * (ROWS * COLS), "k": 4}):
        b = App(now=FakeClock(), rng=random.Random(1), load=lambda d, x=bad: dict(d, **x), save=lambda d: None)
        check("a damaged save is repaired: %s" % sorted(bad), (books(b.game), pusher_clear(b.game), b.game.s["hand"] >= 0),
              ((True, True), True, True))
        render(b.snapshot())
    check("App() works with persist=False", App(persist=False).snapshot()["mode"], "board")
    # -- text fits; every screen draws
    for t in ("INS DROP  INS+<> AIM", "WALL! SIDES SAFE 30S", "FREE COIN IN 2:00", "AWAY: +20 FREE COINS",
              "INS BACK TO THE BOARD", "WON 1234 THIS TIME"):
        check("fits: " + t, smooth_width(t, 7) <= R - L + 1, True)
    check("the board fits the safe area", (BX - 6 >= X0, BX + BW + 6 <= X1 + 1, BY + BH + 10 <= 77), (True, True, True))
    check("snapshot is stable", app.snapshot() == app.snapshot(), True)
    x, cx = _app(seed=8)
    x.game.s["wall"] = WALL_STEPS
    x.game.s["hand"] = 0
    for _ in range(30):
        x.game.s["hand"] += 1
        x.on_key("F9")
        cx.t += STEP
        render(x.snapshot())
    for _, sn in previews():
        render(sn)
    print("coinpusher sim:", "ok" if ok else "FAILED")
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
