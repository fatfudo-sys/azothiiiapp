"""ROG AZOTH II Spin to Win Slots -- a retro arcade slot machine with a progressive JACKPOT, played with virtual coins.

The screen is laid out like a little arcade cabinet: a green SPIN TO WIN banner, a teal-framed window with three
reels, a pull lever with a red ball on the right, and a CREDIT bar with the bet and a coin pile at the bottom. Every
bet puts 5% into the jackpot pool shown under the banner; three sevens on the middle line pay the whole pool, and
it starts again from 200. The other wins come from the pay table (three of a kind, or cherries anywhere on the
line). The machine returns about 94-96 coins of every 100 bet in the long run, jackpot included (a little more
at small bets, a little less at the biggest). Coins and the pool are virtual and saved; when the coins run out a
free 100 comes after a one-minute break (or at once with INS+BACKSPACE twice). For fun only: no real money.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS SPIN (pulls the lever)   INS+RIGHT / INS+1 BET ONE: next bet 1, 2, 5, 10, back to 1   INS+DOWN lower bet
  INS+UP / INS+2 MAX BET: the largest bet the coins cover, and spin   INS+ENTER auto-spin 10 (again: stop)
  INS+LEFT pay table / stats   INS+BACKSPACE twice: free coins when broke   INS+ESC quit
  Spare keys: F9 SPIN   F10 BET ONE   F11 MAX BET   F12 quit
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
APP = "slots"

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
# F13-F16: keys the keyboard does not have, so they are reached only with INS chords
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}
REPEAT = ()
# F9 spin, F10 bet one, F11 max bet, F13 lower bet, F14 auto-spin, F15 pay table / stats, F16 free coins
INS_KEYS = {"INS": "F9", "INS+SPACE": "F9", "INS+RIGHT": "F10", "INS+1": "F10", "INS+UP": "F11", "INS+2": "F11",
            "INS+3": None, "INS+DOWN": "F13", "INS+ENTER": "F14", "INS+LEFT": "F15", "INS+BACKSPACE": "F16"}
BETS = (1, 2, 5, 10)
START, REFILL, COOLDOWN = 100, 100, 60
AUTO_SPINS = 10
JP_BASE = 200                      # the pool starts here again after a jackpot, in coins
JP_PCT = 5                         # share of every bet that goes into the pool, in percent
JP_CAP = 999999 * 100              # the pool is kept in hundredths of a coin so that 5% of 1 coin is exact
STEP = 0.55                        # one frame on the keyboard screen
STOPS = (2, 3, 4)                  # the step at which each reel stops
FLASH = 4                          # steps a win flashes after the last reel stops
CELEB = 8                          # steps of jackpot celebration
AUTO_GAP = 2                       # steps between the last reel stopping and the next auto-spin
BIG = 20                           # a win of at least this many bets is a big win (auto-spin stops)
LEVER = (2, 2, 1)                  # lever position by step after a spin starts (2 down, 1 half way), then 0
PILE_MAX = 8                       # coins in the coin pile at the most

# symbols: id -> name on the pay table
NAMES = {"CH": "CHERRY", "LE": "LEMON", "BE": "BELL", "CL": "CLOVER", "BA": "BAR", "ST": "STAR", "SE": "SEVEN"}
# each reel strip as a weighted list (symbol, how many stops of the strip show it); the third reel has one seven less
_W = (("CH", 6), ("LE", 7), ("BE", 6), ("CL", 6), ("BA", 4), ("ST", 3))
WEIGHTS = (_W + (("SE", 2),), _W + (("SE", 2),), _W + (("SE", 1),))
PAY3 = {"ST": 50, "BA": 20, "BE": 12, "CL": 10, "CH": 8, "LE": 6}                 # three of a kind, times the bet
CHERRY_PAY = {1: 1, 2: 3}                                                         # cherries anywhere on the line

def build_strip(weights, shift):
    """The weighted list laid out as a reel: each symbol spread evenly round the strip, so neighbours vary.
    `shift` turns the reels differently so they do not all look alike."""
    n = sum(w for _, w in weights)
    marks = []
    for k, (sym, w) in enumerate(weights):
        for j in range(w):
            marks.append((((j + 0.5) / w + k * 0.071 + shift) % 1.0, k, sym))
    marks.sort()
    strip = [m[2] for m in marks]
    return strip if len(strip) == n else []

STRIPS = tuple(tuple(build_strip(w, sh)) for w, sh in zip(WEIGHTS, (0.0, 0.33, 0.61)))

def payout(line):
    """(times the bet, kind) for the three symbols on the pay line. Three sevens pay the pool, not a multiple."""
    a, b, c = line
    if a == b == c:
        return (0, "JACKPOT") if a == "SE" else (PAY3[a], "THREE")
    n = sum(1 for x in line if x == "CH")
    return CHERRY_PAY.get(n, 0), ("CHERRY" if n else "")

def resolve(line, bet, jp):
    """One bet on one line: (coins won, kind, the pool afterwards, the pool the spin saw). The pool is in hundredths."""
    jp = min(jp + bet * JP_PCT, JP_CAP)
    mult, kind = payout(line)
    if kind == "JACKPOT":
        return jp // 100, kind, JP_BASE * 100, jp
    return mult * bet, ("BIG" if mult >= BIG else kind), jp, jp

def exact_stats():
    """Over every stop of every reel: (return of the pays without the jackpot per coin bet, chance of three sevens,
    chance of any win). The whole machine returns this + JP_PCT/100 + chance * JP_BASE / bet per coin bet."""
    total = jp = hit = 0
    sizes = [len(s) for s in STRIPS]
    for a in STRIPS[0]:
        for b in STRIPS[1]:
            for c in STRIPS[2]:
                m, kind = payout((a, b, c))
                total += m
                jp += kind == "JACKPOT"
                hit += m > 0 or kind == "JACKPOT"
    n = float(sizes[0] * sizes[1] * sizes[2])
    return total / n, jp / n, hit / n

def exact_return(bet):
    k, p, _ = exact_stats()
    return k + JP_PCT / 100.0 + p * JP_BASE / float(bet)

def window(stops):
    """For each reel: (above, centre, below) symbols around its stop."""
    out = []
    for strip, i in zip(STRIPS, stops):
        n = len(strip)
        out.append((strip[(i - 1) % n], strip[i % n], strip[(i + 1) % n]))
    return out

def mmss(sec):
    sec = max(0, int(sec + 0.999))
    return "%d:%02d" % (sec // 60, sec % 60)

class App:
    def __init__(self, now=time.time, rng=None, persist=True, load=None, save=None):
        self.now, self.rng, self.persist = now, rng or random.Random(), persist
        self._load, self._save = load or load_settings, save or save_settings
        d = {"bank": START, "bet": BETS[0], "spins": 0, "best": 0, "jackpots": 0, "bet_total": 0, "won_total": 0,
             "refills": 0, "broke_at": 0.0, "jp": JP_BASE * 100}
        self.s = self._load(d) if persist else dict(d)
        for k, v in d.items():
            if isinstance(v, float) and isinstance(self.s[k], int):
                self.s[k] = float(self.s[k])
            if not self.s[k] >= 0:                         # negative or NaN from a damaged file
                self.s[k] = v
        if self.s["bet"] not in BETS:
            self.s["bet"] = BETS[0]
        self.s["jp"] = max(JP_BASE * 100, min(JP_CAP, self.s["jp"]))     # a save from before the pool has none
        t = self.now()
        self.stops = [self.rng.randrange(len(s)) for s in STRIPS]
        self.cur = None                                    # the spin on show: t0, win, bet, kind, shown bank and pool
        self.auto, self.page, self.force = 0, 0, None
        self.pile, self.pile_prev, self.drought = 0, 0, 0  # the coin pile grows with wins, shrinks in a dry spell
        self.arm_until, self.msg, self.msg_until = 0.0, "", 0.0
        self.hint_until = t + 6
        if self.s["bank"] < 1 and self.s["broke_at"] <= 0:
            self.s["broke_at"] = t

    def start(self): pass
    def stop(self):
        self.store()
    def store(self):
        if self.persist:
            self._save(self.s)

    # ---- the spin
    def step(self):
        """Steps since the spin on show started (large when there is none)."""
        return 999 if self.cur is None else max(0, int((self.now() - self.cur["t0"]) / STEP + 1e-6))
    def busy(self):
        return self.step() < STOPS[-1]
    def affordable(self):
        """The bets the coins cover (always at least the smallest, so there is something to show)."""
        return [b for b in BETS if b <= self.s["bank"]] or [BETS[0]]
    def bet_now(self):
        """The bet the next spin takes: the chosen one, or the largest that the coins still cover."""
        fit = [b for b in BETS if b <= self.s["bank"]]
        return min(self.s["bet"], fit[-1]) if fit else 0
    def spin(self):
        bet = self.bet_now()
        if self.busy() or bet <= 0:
            return False
        t = self.now()
        stops = self.force or [self.rng.randrange(len(s)) for s in STRIPS]
        self.force = None
        win, kind, jp, jp_roll = resolve([w[1] for w in window(stops)], bet, self.s["jp"])
        shown = self.s["bank"] - bet                       # the coins on show until the last reel stops
        self.s["jp"] = jp
        self.s["bet"] = bet                                # a bet the coins no longer cover is lowered for good
        self.s["bank"] += win - bet
        self.s["spins"] += 1
        self.s["bet_total"] += bet
        self.s["won_total"] += win
        self.s["best"] = max(self.s["best"], win)
        self.s["jackpots"] += kind == "JACKPOT"
        if self.s["bank"] < 1:
            self.s["broke_at"] = t + STOPS[-1] * STEP      # the break starts once the reels have stopped
        self.pile_prev = self.pile
        if win > 0:
            self.drought = 0
            self.pile = PILE_MAX if kind == "JACKPOT" else min(PILE_MAX, self.pile + (2 if kind == "BIG" else 1))
        else:
            self.drought += 1
            if self.drought >= 5:
                self.drought, self.pile = 0, max(0, self.pile - 1)
        self.stops = list(stops)
        self.cur = dict(t0=t, win=win, bet=bet, kind=kind, shown=shown, jp_roll=jp_roll)
        if kind in ("BIG", "JACKPOT"):
            self.auto = 0                                  # a big win ends auto-spin (it shows once the reels stop)
        self.store()
        beep((660, 40))
        return True

    def refill(self):
        self.s["bank"] += REFILL
        self.s["refills"] += 1
        self.s["broke_at"] = 0.0
        self.arm_until = 0.0
        self.pile = self.pile_prev = self.drought = 0
        self.say("+%d FREE COINS" % REFILL)
        self.store()

    def say(self, text, secs=4):
        self.msg, self.msg_until = text, self.now() + secs

    def broke(self):
        return self.s["bank"] < 1 and not self.busy()

    def tick(self):
        """Time-driven things: auto-spin, the free coins after the break, the win sound."""
        t, st = self.now(), self.step()
        cur = self.cur
        if cur is not None and st >= STOPS[-1] and not cur.get("told"):
            cur["told"] = True
            if cur["kind"] == "JACKPOT":
                beep((784, 120), (988, 120), (1175, 120), (1568, 300))
            elif cur["win"] > 0:
                beep((880, 60), (1175, 90))
        if self.s["bank"] < 1:
            self.auto = 0
            if not self.busy():
                if self.s["broke_at"] <= 0 or self.s["broke_at"] > t + COOLDOWN + 60:   # unset, or a clock jump
                    self.s["broke_at"] = t
                if t >= self.s["broke_at"] + COOLDOWN:
                    self.refill()
        elif self.auto > 0 and st >= STOPS[-1] + AUTO_GAP:
            self.auto -= 1
            if not self.spin():
                self.auto = 0

    def step_bet(self, direction):
        """BET ONE (direction 1) or lower bet (-1): the next bet the coins cover, wrapping round."""
        aff = self.affordable()
        i = aff.index(self.bet_now()) if self.bet_now() in aff else 0
        j = i + direction
        if direction > 0 and j >= len(aff) and len(aff) < len(BETS):
            self.say("TOP BET NEEDS %d" % BETS[len(aff)])      # the next bet up costs more than the coins
        self.s["bet"] = aff[j % len(aff)]
        self.store()

    def on_key(self, key):
        self.tick()
        t = self.now()
        self.hint_until = t + 6
        if key == "F9":                                    # SPIN
            if self.page:
                self.page = 0
            elif self.broke():
                self.say("FREE COINS IN " + mmss(self.s["broke_at"] + COOLDOWN - t))
            elif not self.busy():
                self.auto = 0
                self.spin()
        elif key == "F10" or key == "F13":                 # BET ONE / lower bet
            self.page = 0
            if self.s["bank"] >= 1:
                self.step_bet(1 if key == "F10" else -1)
        elif key == "F11":                                 # MAX BET: the largest affordable bet, and spin
            if self.page:
                self.page = 0
            elif self.broke():
                self.say("FREE COINS IN " + mmss(self.s["broke_at"] + COOLDOWN - t))
            elif not self.busy():
                self.auto = 0
                self.s["bet"] = self.affordable()[-1]
                self.spin()
        elif key == "F14":                                 # auto-spin
            self.page = 0
            if self.auto:
                self.auto = 0
                self.say("AUTO OFF")
            elif not self.broke() and not self.busy():
                self.auto = AUTO_SPINS - 1
                self.spin()
        elif key == "F15":                                 # game -> pay table -> stats -> game
            self.page = (self.page + 1) % 3
        elif key == "F16":                                 # free coins when broke, asked twice
            if not self.broke():
                self.say("ONLY WHEN BROKE")
            elif t < self.arm_until:
                self.refill()
            else:
                self.arm_until = t + 4
                self.say("AGAIN FOR %d COINS" % REFILL)

    def snapshot(self):
        self.tick()
        t, st = self.now(), self.step()
        cur = self.cur
        msg = self.msg if t < self.msg_until else ""
        hint = int((6 - (self.hint_until - t)) // 2) if t < self.hint_until else -1       # which key hint, 0..2
        base = dict(bank=self.s["bank"], bet=self.s["bet"], hint=max(-1, min(2, hint)), msg=msg)
        if self.page == 1:
            return dict(base, mode="pay", jp=self.s["jp"] // 100)
        if self.page == 2:
            s = self.s
            ret = int(round(100.0 * s["won_total"] / s["bet_total"])) if s["bet_total"] else 0
            return dict(base, mode="stats", spins=s["spins"], best=s["best"], jackpots=s["jackpots"], ret=ret,
                        refills=s["refills"])
        if self.broke():
            left = self.s["broke_at"] + COOLDOWN - t
            return dict(base, mode="broke", left=mmss(left), frac=round(max(0.0, min(1.0, left / COOLDOWN)), 2))
        reels, spinning = [], []
        for i in range(3):
            if cur is not None and st < STOPS[i]:
                # rolling towards its stop: the strip a few places before it, a different place every step
                lead = (STOPS[i] - st) * 5 + i
                reels.append(tuple(window([0] * i + [self.stops[i] - lead])[i]))
                spinning.append(STOPS[i] - st)
            else:
                reels.append(tuple(window(self.stops)[i]))
                spinning.append(0)
        win = kind = ""
        flash, celeb = -1, -1
        rolling = cur is not None and st < STOPS[-1]
        if cur is not None and st >= STOPS[-1]:
            after = st - STOPS[-1]
            if cur["win"] > 0:
                win, kind = cur["win"], cur["kind"]
                flash = after % 2 if after < FLASH else 2
                if kind == "JACKPOT" and after < CELEB:
                    celeb = after
        shown = cur["shown"] if rolling else self.s["bank"]
        jp = (cur["jp_roll"] if rolling else self.s["jp"]) // 100
        lever = LEVER[st] if cur is not None and st < len(LEVER) else 0
        lights = st % 2 if rolling or 0 <= flash < 2 or celeb >= 0 else 0
        return dict(base, mode="play", reels=tuple(reels), spinning=tuple(spinning), win=win, kind=kind,
                    flash=flash, celeb=celeb, shown=shown, auto=self.auto, rolling=rolling,
                    bet_now=self.bet_now(), jp=jp, pile=self.pile_prev if rolling else self.pile, lever=lever,
                    lights=lights)

# ---------------------------------------------------------------- drawing
BG, PANEL, CELL, BAND = (6, 12, 38), (12, 24, 58), (16, 30, 66), (32, 58, 104)
TEAL, TEAL_D = SYS_TEAL, (26, 90, 122)
TGREEN, TGREEN_D = (100, 244, 124), (10, 92, 48)
GOLD, COIN2 = (255, 196, 40), (215, 150, 20)
CELL_W, CELL_H, GAP = 28, 36, 3
FR_X, FR_Y, FR_W, FR_H = 22, 19, 100, 43           # the teal frame round the reel window
REEL_X, CELL_Y = FR_X + 5, FR_Y + 3                # 27, 22
MID = CELL_Y + CELL_H // 2                         # the pay line
SPACE = 13                                         # distance between the symbols on a reel
LX, LY = 131.5, 56                                 # the lever's pivot
BAR_Y = 63
ROW2 = 76                                          # the bar's second line: the bet and what is going on
TXR = 119                                          # right edge of the numbers and captions in the bar

def poly(cv, pts, c, a=1.0):
    """A filled polygon with smooth edges (3x3 samples per pixel)."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    for yy in range(int(min(ys)), int(max(ys)) + 1):
        for xx in range(int(min(xs)), int(max(xs)) + 1):
            hit = 0
            for sy in (0.17, 0.5, 0.83):
                for sx in (0.17, 0.5, 0.83):
                    px, py, inside = xx + sx, yy + sy, False
                    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
                        if (y0 > py) != (y1 > py) and px < x0 + (py - y0) * (x1 - x0) / (y1 - y0):
                            inside = not inside
                    hit += inside
            if hit:
                cv.blend(xx, yy, c, a * hit / 9.0)

def symbol(cv, k, cx, cy, s=1.0, a=1.0):
    """One reel symbol, about 14 * s pixels tall, centred on cx, cy. Original drawings made of simple shapes."""
    if k == "CH":                                          # two cherries on stems
        green = (70, 190, 80)
        cv.polyline([(cx - 3.4 * s, cy + 1 * s), (cx - 1.4 * s, cy - 3.5 * s), (cx + 1.2 * s, cy - 6 * s)], 1.3 * s, green, a)
        cv.polyline([(cx + 3.6 * s, cy + 0.5 * s), (cx + 1.2 * s, cy - 6 * s)], 1.3 * s, green, a)
        cv.dot(cx + 3.4 * s, cy - 5.6 * s, 1.7 * s, green, a)
        cv.dot(cx - 3.4 * s, cy + 3.2 * s, 3.4 * s, (225, 30, 45), a)
        cv.dot(cx + 3.6 * s, cy + 2.6 * s, 3.4 * s, (245, 45, 60), a)
        cv.dot(cx - 4.4 * s, cy + 2.2 * s, 0.9 * s, LABEL, a * 0.8)
        cv.dot(cx + 2.6 * s, cy + 1.6 * s, 0.9 * s, LABEL, a * 0.8)
    elif k == "LE":                                        # a lemon
        y = (250, 220, 40)
        cv.dot(cx - 6.4 * s, cy + 0.4 * s, 1.5 * s, y, a)
        cv.dot(cx + 6.4 * s, cy - 0.4 * s, 1.5 * s, y, a)
        cv.dot(cx - 2.4 * s, cy + 0.2 * s, 4.4 * s, y, a)
        cv.dot(cx + 2.4 * s, cy - 0.2 * s, 4.4 * s, y, a)
        cv.dot(cx, cy, 4.9 * s, y, a)
        cv.dot(cx - 2.2 * s, cy - 2.2 * s, 1.1 * s, (255, 250, 200), a * 0.8)
    elif k == "BE":                                        # a golden bell
        cv.dot(cx, cy - 6.6 * s, 1.3 * s, GOLD, a)
        cv.dot(cx, cy - 2.4 * s, 3.9 * s, GOLD, a)
        poly(cv, [(cx - 3.9 * s, cy - 2.4 * s), (cx + 3.9 * s, cy - 2.4 * s), (cx + 6 * s, cy + 3.8 * s),
                  (cx - 6 * s, cy + 3.8 * s)], GOLD, a)
        cv.dot(cx, cy + 5.4 * s, 1.6 * s, (200, 120, 20), a)
        cv.rrect(int(cx - 6.5 * s + 0.5), int(cy + 3 * s + 0.5), int(13 * s + 0.5), max(1, int(2 * s + 0.5)), s,
                 (230, 150, 20), a)
        cv.polyline([(cx - 1.8 * s, cy - 3.5 * s), (cx - 3 * s, cy + 1.5 * s)], 1.0 * s, (255, 240, 170), a * 0.8)
    elif k == "CL":                                        # a four-leaf clover
        g, dk = (60, 200, 90), (30, 120, 50)
        cv.polyline([(cx + 0.5 * s, cy + 1 * s), (cx + 2 * s, cy + 4.5 * s), (cx + 4.5 * s, cy + 6.5 * s)], 1.3 * s, dk, a)
        for dx, dy in ((-2.6, -2.6), (2.6, -2.6), (-2.6, 2.6), (2.6, 2.6)):
            cv.dot(cx + dx * s - 0.3 * s, cy + dy * s - 1 * s, 2.9 * s, g, a)
        cv.dot(cx - 0.3 * s, cy - 1 * s, 1.2 * s, dk, a)
    elif k == "BA":                                        # a BAR plate
        w, h = int((19 if s >= 0.9 else 14) * s + 0.5), int(10 * s + 0.5)
        x, y = int(cx - w / 2.0 + 0.5), int(cy - h / 2.0 + 0.5)
        cv.rrect(x, y, w, h, 2 * s, (235, 235, 240), a)
        if s >= 0.9:
            csmooth(cv, "BAR", y + 2, 7, (20, 20, 26), 0.2, cx + 0.5)
        else:
            cv.rrect(x + 2, y + h // 2 - 1, w - 4, 2, 1, (20, 20, 26), a)
    elif k == "ST":                                        # a star
        pts = []
        for j in range(10):
            r = (7.2 if j % 2 == 0 else 3.0) * s
            ang = math.radians(-90 + 36 * j)
            pts.append((cx + r * math.cos(ang), cy + 0.6 * s + r * math.sin(ang)))
        poly(cv, pts, (190, 110, 255), a)
        cv.dot(cx - 1.4 * s, cy - 0.8 * s, 1.0 * s, (240, 220, 255), a * 0.8)
    elif k == "SE":                                        # a red seven with a darker shadow
        size = max(7, int(14 * s + 0.5))
        y = int(cy - size / 2.0 + 0.5)
        csmooth(cv, "7", y + 1, size, (110, 10, 20) if a >= 1 else (0, 0, 0), 0.27, cx + 1.5)
        csmooth(cv, "7", y, size, (255, 50, 50) if a >= 1 else tuple(int(v * a) for v in (255, 50, 50)), 0.27, cx)

def coin_icon(cv, cx, cy, r=3.2, dark=False):
    cv.dot(cx, cy, r, (120, 60, 0) if dark else GOLD)
    cv.dot(cx, cy, max(0.5, r - 1.3), (255, 214, 90) if dark else COIN2)

def bold_text(cv, s, cx, y, color, shadow=None):
    """The banner's pixel lettering: the 5x7 font drawn twice, one pixel apart, with an optional shadow."""
    x = cx - (text_width(s, 1) + 1) // 2
    if shadow:
        draw_text(cv, s, x + 1, y + 1, 1, shadow)
        draw_text(cv, s, x + 2, y + 1, 1, shadow)
    draw_text(cv, s, x, y, 1, color)
    draw_text(cv, s, x + 1, y, 1, color)

def bg(cv):
    cv.rrect(X0, 0, X1 - X0 + 1, H, 6, BG)

def banner(cv, s):
    if s["celeb"] >= 0:
        cv.rrect(X0 + 3, 0, 113, 11, 4, GOLD)
        bold_text(cv, "JACKPOT!", CX, 2, BLACK)
    else:
        cv.rrect(X0 + 3, 0, 113, 11, 4, (8, 38, 58))
        bold_text(cv, "SPIN TO WIN", CX, 2, TGREEN, TGREEN_D)

def pool_line(cv, s):
    """The progressive jackpot under the banner: coin, JACKPOT, the pool, coin (WON and the amount while it is paid)."""
    num, name = (str(s["win"]), "WON") if s["celeb"] >= 0 else (str(s["jp"]), "JACKPOT")
    lab = smooth_width(name, 7, 0.15)
    nw = smooth_width(num, 7, 0.17)
    x = CX - (lab + 4 + nw) / 2.0
    draw_smooth(cv, name, x, 12, 7, (235, 170, 40), 0.15)
    draw_smooth(cv, num, x + lab + 4, 12, 7, (255, 240, 140), 0.17)
    coin_icon(cv, x - 5, 15.5, 2.4)
    coin_icon(cv, x + lab + 4 + nw + 5, 15.5, 2.4)

def render_reels(cv, s):
    win = s["flash"] >= 0
    on = s["flash"] in (0, 2)
    col = (GOLD if s["kind"] in ("JACKPOT", "BIG") else SYS_GREEN) if win and on else None
    cv.rrect(FR_X, FR_Y, FR_W, FR_H, 8, PANEL)
    for i, (above, mid, below) in enumerate(s["reels"]):
        x = REEL_X + i * (CELL_W + GAP)
        cx = x + CELL_W / 2.0
        cv.rrect(x, CELL_Y, CELL_W, CELL_H, 4, CELL)
        cv.rrect(x + 1, MID - 8, CELL_W - 2, 17, 3, BAND)
        cv.rframe(x, CELL_Y, CELL_W, CELL_H, 4, TEAL_D, 1.0)
        left = s["spinning"][i]
        if left:                                           # rolling: smeared symbols and speed streaks
            blur = 6 if left > 1 else 3
            for k, sym in ((-1, above), (0, mid), (1, below)):
                y = MID + k * SPACE - blur
                if CELL_Y + 6 <= y <= CELL_Y + CELL_H - 6:
                    symbol(cv, sym, cx, y, 0.9, 0.35)
                if CELL_Y + 6 <= y + blur <= CELL_Y + CELL_H - 6:
                    symbol(cv, sym, cx, y + blur, 0.9, 0.7 if left == 1 else 0.5)
            for sx in (x + 4, x + CELL_W - 5):
                cv.rect(sx, CELL_Y + 4, 1, CELL_H - 8, (44, 70, 112))
        else:
            symbol(cv, above, cx, MID - SPACE, 0.66, 0.35)
            symbol(cv, mid, cx, MID, 1.0)
            symbol(cv, below, cx, MID + SPACE, 0.66, 0.35)
    cv.rframe(FR_X, FR_Y, FR_W, FR_H, 8, col or TEAL, 2.0)
    for i in range(11):                                    # marquee lights on the frame, chasing while it matters
        lit = (i + s["lights"]) % 2 == 0
        c = (col or (255, 226, 90)) if lit else (110, 90, 30)
        cv.dot(FR_X + 6 + i * 9, FR_Y + 1, 1.1, c)
        cv.dot(FR_X + 6 + i * 9, FR_Y + FR_H - 1, 1.1, c)
    mark = col or (255, 70, 60)
    poly(cv, [(FR_X + 2.5, MID - 3), (FR_X + 5.5, MID), (FR_X + 2.5, MID + 3)], mark)       # the pay line markers
    poly(cv, [(FR_X + FR_W - 2.5, MID - 3), (FR_X + FR_W - 5.5, MID), (FR_X + FR_W - 2.5, MID + 3)], mark)
    if col:
        for i in range(3):
            if s["kind"] != "CHERRY" or s["reels"][i][1] == "CH":
                cv.rframe(REEL_X + i * (CELL_W + GAP) + 1, MID - 9, CELL_W - 2, 19, 4, col, 1.5)

def render_lever(cv, s):
    """A rod with a red ball in a slot on the right: it comes down and gets bigger as it is pulled towards you."""
    pos = s["lever"]
    cv.rrect(int(LX) - 1, 25, 4, 32, 2, (3, 6, 20))
    cv.rframe(int(LX) - 1, 25, 4, 32, 2, TEAL_D, 1.0)
    length, r, lean = (31, 3.6, 0), (19, 4.0, 1), (8, 4.6, 2)
    length, r, lean = (length, r, lean)[pos]
    bx, by = LX + lean * 0.8, LY - length
    cv.polyline([(LX, LY), (bx, by)], 2.4, (176, 184, 200))
    cv.polyline([(LX - 0.5, LY), (bx - 0.5, by)], 0.8, (236, 240, 250), 0.7)
    cv.rrect(int(LX) - 6, LY - 2, 13, 7, 3, (118, 126, 146))
    cv.rrect(int(LX) - 4, LY - 1, 9, 2, 1, (200, 206, 220))
    cv.dot(bx, by, r, (235, 38, 48))
    cv.dot(bx - r * 0.3, by - r * 0.3, r * 0.35, (255, 190, 190), 0.9)

def render_pile(cv, level):
    """The coin tray with its pile of coins: two stacks that grow with the wins."""
    cv.rrect(124, 79, 14, 5, 2, (78, 88, 112))
    for x, n in ((126, (level + 1) // 2), (132, level // 2)):
        for i in range(n):
            cv.rrect(x, 76 - 3 * i, 5, 3, 1.5, GOLD if i % 2 == 0 else (230, 168, 30))
            cv.rect(x + 1, 76 - 3 * i, 2, 1, (255, 232, 140))

def hints():
    return ("%s SPIN" % ins_label("F9", INS_KEYS), "%s BET" % ins_label("F10", INS_KEYS),
            "%s MAX" % ins_label("F11", INS_KEYS))

def hints():
    """The three key hints that take turns in the bar after a key press: SPIN, BET ONE, MAX BET."""
    return ("%s SPIN" % ins_label("F9", INS_KEYS), "%s BET" % ins_label("F10", INS_KEYS),
            "%s MAX" % ins_label("F11", INS_KEYS).replace("+UP", "+\u25b2"))

def render_bar(cv, s):
    """CREDIT on the left, the credit on the right, the bet below, and the coin tray."""
    cv.rrect(X0 + 1, BAR_Y, 117, 22, 5, PANEL)
    cv.rframe(X0 + 1, BAR_Y, 117, 22, 5, TEAL_D, 1.0)
    num = str(s["shown"])
    size = fit_size(num, 48, (9, 8, 7), 0.17)
    draw_smooth(cv, "CREDIT", L + 3, 68, 7, SYS_YELLOW, 0.17)
    rsmooth(cv, num, TXR, 75 - size, size, LABEL, 0.17)
    render_pile(cv, s["pile"])
    if s["msg"]:
        draw_smooth(cv, s["msg"], L + 3, ROW2, 7, SYS_GREEN if s["msg"].startswith("+") else SYS_ORANGE, 0.15)
        return
    draw_smooth(cv, "BET", L + 3, ROW2, 7, LABEL2, 0.15)
    bx = L + 3 + smooth_width("BET", 7) + 4
    draw_smooth(cv, str(s["bet_now"]), bx, ROW2, 7, TEAL, 0.17)
    if s["win"]:
        txt = "+%d" % s["win"]
        col = GOLD if s["kind"] in ("BIG", "JACKPOT") else SYS_GREEN
        rsmooth(cv, txt, TXR, ROW2, 7, col, 0.17)
        if len(txt) <= 5:                                  # the word WIN only while there is room for it
            draw_smooth(cv, "WIN", TXR - smooth_width(txt, 7, 0.17) - smooth_width("WIN", 7) - 4, ROW2, 7, LABEL2, 0.15)
    elif s["rolling"]:
        rsmooth(cv, "GOOD LUCK", TXR, ROW2, 7, GRAY1, 0.15)
    elif s["auto"]:
        rsmooth(cv, "AUTO %d" % s["auto"], TXR, ROW2, 7, SYS_CYAN, 0.17)
    elif s["hint"] >= 0:
        rsmooth(cv, hints()[s["hint"]], TXR, ROW2, 7, GRAY1, 0.15)
    else:
        rsmooth(cv, hints()[0], TXR, ROW2, 7, GRAY2, 0.15)

def shower(cv, f, dark=False, top=-9, bottom=H + 9):
    """Coins falling over the screen, a different place every frame; only those between top and bottom are drawn."""
    for k in range(16):
        x = X0 + 5 + (k * 53) % 109
        y = (k * 31 + f * 15) % 96 - 8
        if top <= y <= bottom:
            coin_icon(cv, x, y, 2.4 + (k % 3) * 0.5, dark)

def celebrate_gold(cv, s):
    """The flash frame of the jackpot: the whole screen gold, JACKPOT and the amount in black, coins falling."""
    cv.rrect(X0, 0, X1 - X0 + 1, H, 8, GOLD)
    shower(cv, s["celeb"], True)                           # behind the lettering
    csmooth(cv, "JACKPOT", 7, 16, BLACK, 0.2)
    txt = "+%d" % s["win"]
    size = fit_size(txt, 108, (22, 18, 14, 11), 0.2)
    csmooth(cv, txt, 34 + (22 - size) // 2, size, BLACK, 0.2)
    for k in range(3):
        symbol(cv, "SE", CX - 24 + 24 * k, 68, 0.8)

def render_play(cv, s):
    bg(cv)
    if s["celeb"] >= 0 and s["celeb"] % 2 == 0:
        celebrate_gold(cv, s)
        return
    banner(cv, s)
    pool_line(cv, s)
    render_reels(cv, s)
    render_lever(cv, s)
    render_bar(cv, s)
    if s["celeb"] >= 0:
        shower(cv, s["celeb"], False, FR_Y + 2, BAR_Y - 3)

def head(cv, title="SPIN TO WIN"):
    """The top line of the pages other than the machine itself."""
    bg(cv)
    draw_smooth(cv, title, L, 2, 8, TGREEN, 0.17)

def render_broke(cv, s):
    head(cv)
    rsmooth(cv, "0", R, 2, 8, LABEL, 0.15)
    coin_icon(cv, R - smooth_width("0", 8, 0.15) - 5, 5.5)
    cx, cy, r = L + 22, 41, 19
    cv.ring(cx, cy, r, 4, tuple(v // 5 for v in TEAL))
    cv.ring(cx, cy, r, 4, TEAL, 1.0 - s["frac"])
    csmooth(cv, s["left"], cy - 5, 11, LABEL, 0.17, cx)
    x = L + 50
    draw_smooth(cv, "OUT OF", x, 22, 8, LABEL2, 0.15)
    draw_smooth(cv, "COINS", x, 33, 8, LABEL2, 0.15)
    draw_smooth(cv, "FREE +%d" % REFILL, x, 48, 8, SYS_GREEN, 0.17)
    if s["msg"]:
        footer(cv, s["msg"], SYS_GREEN if s["msg"].startswith("+") else SYS_ORANGE)
    else:
        footer(cv, "%s TWICE: NOW" % ins_label("F16", INS_KEYS), GRAY1 if s["hint"] >= 0 else GRAY2)

def render_pay(cv, s):
    head(cv, "PAY TABLE")
    rsmooth(cv, "X BET", R, 2, 8, LABEL2, 0.14)
    for j in range(3):                                     # three sevens: the whole pool
        symbol(cv, "SE", L + 5 + j * 10, 19, 0.65)
    draw_smooth(cv, "JACKPOT", L + 36, 15, 7, (235, 170, 40), 0.15)
    rsmooth(cv, str(s["jp"]), R, 13, 9, (255, 240, 140), 0.17)
    rows = sorted(PAY3.items(), key=lambda kv: -kv[1])
    for n, (k, mult) in enumerate(rows):
        col, row = n // 4, n % 4
        x, y = L + col * 61, 29 + row * 12
        for j in range(3):
            symbol(cv, k, x + 4 + j * 10, y + 5, 0.6)
        rsmooth(cv, str(mult), x + 52, y + 1, 8, LABEL, 0.17)
    x, y = L + 61, 29 + 2 * 12                             # cherries anywhere on the line, under the second column
    symbol(cv, "CH", x + 4, y + 5, 0.6)
    draw_smooth(cv, "1=1", x + 11, y + 2, 7, LABEL2, 0.15)
    rsmooth(cv, "2=3", x + 52, y + 2, 7, LABEL2, 0.15)
    footer(cv, s["msg"] or "%s STATS  INS BACK" % ins_label("F15", INS_KEYS), SYS_ORANGE if s["msg"] else GRAY1)

def render_stats(cv, s):
    head(cv, "STATS")
    rsmooth(cv, "VIRTUAL COINS", R, 2, 7, LABEL2, 0.14)
    rows = (("SPINS", str(s["spins"])), ("BIGGEST WIN", str(s["best"])), ("JACKPOTS", str(s["jackpots"])),
            ("PAID BACK", "%d%%" % s["ret"] if s["spins"] else "--"), ("FREE REFILLS", str(s["refills"])))
    for n, (name, val) in enumerate(rows):
        y = 14 + n * 12
        draw_smooth(cv, name, L, y + 1, 7, LABEL2, 0.15)
        rsmooth(cv, val, R, y, 9, GOLD if name == "JACKPOTS" and s["jackpots"] else LABEL, 0.17)
    footer(cv, s["msg"] or "%s GAME  INS BACK" % ins_label("F15", INS_KEYS), SYS_ORANGE if s["msg"] else GRAY1)

def render(s):
    cv = Canvas()
    {"play": render_play, "broke": render_broke, "pay": render_pay, "stats": render_stats}[s["mode"]](cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks
class FakeClock:
    def __init__(self, t=1.0e6): self.t = t
    def __call__(self): return self.t

def find_stops(line):
    """Stops that put these three symbols on the pay line."""
    return [strip.index(sym) for strip, sym in zip(STRIPS, line)]

def _app(bank=START, seed=5):
    c = FakeClock()
    a = App(now=c, rng=random.Random(seed), persist=False)
    a.s["bank"] = bank
    return a, c

def previews():
    one, c1 = _app(bank=212)
    one.s["bet"], one.s["jp"] = 5, 168435                  # the pool at 1684: three sevens pay all of it
    one.pile = one.pile_prev = 3
    one.force = find_stops(["SE", "SE", "SE"])
    one.on_key("F9")
    c1.t += (STOPS[-1] + 1) * STEP + 0.01                  # the celebration: a gold flash, then the machine with coins
    two, c2 = _app(bank=137)
    two.s["bet"], two.s["jp"] = 5, 61250
    two.pile = two.pile_prev = 2
    two.force = find_stops(["BE", "BE", "LE"])
    two.on_key("F9")
    c2.t += 0.01                                           # the lever is down, the reels are rolling
    two.hint_until = 0
    three, c3 = _app(bank=300)
    three.s["bet"], three.s["jp"] = 5, 78640
    three.pile = three.pile_prev = 4
    three.stops = find_stops(["BE", "SE", "ST"])
    three.hint_until = 0
    return [("1_jackpot.png", one.snapshot()), ("2_spin.png", two.snapshot()), ("3_idle.png", three.snapshot())]

def outside(cv):
    """True when anything is drawn outside the safe area."""
    for y in range(H):
        row = cv.px[y * W * 3:(y + 1) * W * 3]
        if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
            return True
    return False

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # -- the reels and the pay table
    check("strips are the weighted lists", [sorted(s) == sorted(k for k, w in ws for _ in range(w))
                                            for s, ws in zip(STRIPS, WEIGHTS)], [True] * 3)
    check("strip lengths", [len(s) for s in STRIPS], [34, 34, 33])
    check("no symbol twice in a row on a strip", [any(s[i] == s[i - 1] for i in range(len(s))) for s in STRIPS],
          [False] * 3)
    check("the strips differ", len({s for s in STRIPS}), 3)
    check("pays", [payout(x) for x in (("SE", "SE", "SE"), ("BA", "BA", "BA"), ("CH", "LE", "BE"), ("LE", "CH", "CH"),
                                       ("CH", "CH", "CH"), ("LE", "LE", "BE"), ("SE", "SE", "ST"))],
          [(0, "JACKPOT"), (20, "THREE"), (1, "CHERRY"), (3, "CHERRY"), (8, "THREE"), (0, ""), (0, "")])
    check("resolve: a normal win", resolve(("BE", "BE", "BE"), 5, 20000), (60, "THREE", 20025, 20025))
    check("resolve: a big win", resolve(("ST", "ST", "ST"), 2, 20000), (100, "BIG", 20010, 20010))
    check("resolve: a loss feeds the pool", resolve(("LE", "BE", "ST"), 10, 20000), (0, "", 20050, 20050))
    check("resolve: the jackpot pays the pool with this bet's share and resets it",
          resolve(("SE", "SE", "SE"), 10, 31234), (312, "JACKPOT", JP_BASE * 100, 31284))
    check("resolve: the pool has a ceiling", resolve(("LE", "BE", "ST"), 10, JP_CAP)[2], JP_CAP)
    k, pj, hit = exact_stats()
    print("slots: pays without the jackpot return %.4f, jackpot chance %.6f (1 in %d), hit rate %.3f" %
          (k, pj, round(1 / pj), hit))
    exact = {b: exact_return(b) for b in BETS}
    check("exact long-run return is 94-96% at every bet", all(0.94 <= v <= 0.96 for v in exact.values()), True)
    check("jackpot comes about once in 10000 spins", 5000 <= 1 / pj <= 20000, True)
    # 400 000 spins through the same functions the app uses, with a seed: the same spins at each bet size
    r = random.Random(2026)
    spins = 400000
    lines = [[STRIPS[i][r.randrange(len(STRIPS[i]))] for i in range(3)] for _ in range(spins)]
    measured = {}
    for bet in BETS:
        jp, won, hits, jps, jp_paid = JP_BASE * 100, 0, 0, 0, 0
        for line in lines:
            win, kind, jp, _ = resolve(line, bet, jp)
            won += win
            hits += win > 0
            if kind == "JACKPOT":
                jps += 1
                jp_paid += win
        measured[bet] = (won / float(spins * bet), hits / float(spins), jps, jp_paid / max(1, jps))
        print("slots: bet %2d: return %.4f (exact %.4f), hit rate %.3f, jackpots %d (1 in %d), average jackpot %d" %
              (bet, measured[bet][0], exact[bet], measured[bet][1], jps, spins // max(1, jps), measured[bet][3]))
    check("simulated return stays in 92-99% at every bet", all(0.92 <= v[0] <= 0.99 for v in measured.values()), True)
    check("simulated hit rate near the exact one", all(abs(v[1] - hit) < 0.01 for v in measured.values()), True)
    check("jackpots happen but are rare", all(15 <= v[2] <= 70 for v in measured.values()), True)
    check("the average jackpot is more than the biggest ordinary win", all(v[3] > 500 for v in measured.values()), True)
    # -- a spin through on_key: bet taken, the pool grows, reels stop one after another, the win shows at the end
    a, c = _app()
    a.s["bet"] = 5
    a.force = find_stops(["BE", "BE", "BE"])
    check("the pool starts at the base", a.snapshot()["jp"], JP_BASE)
    a.on_key("F9")
    s = a.snapshot()
    check("spin: bet taken, the old number shows until the reels stop", (s["shown"], a.s["bank"], s["spinning"]),
          (95, 95 + 60, (2, 3, 4)))
    check("5% of the bet goes into the pool", a.s["jp"], JP_BASE * 100 + 25)
    check("busy: a second tap does nothing", (a.spin(), a.s["spins"]), (False, 1))
    c.t += STOPS[0] * STEP + 0.01
    check("reel 1 stops first", (a.snapshot()["spinning"], a.snapshot()["reels"][0][1]), ((0, 1, 2), "BE"))
    c.t += STEP
    check("then reel 2", a.snapshot()["spinning"], (0, 0, 1))
    c.t += STEP
    s = a.snapshot()
    check("then reel 3, and the win", (s["spinning"], s["win"], s["shown"], s["flash"], s["kind"]),
          ((0, 0, 0), 60, 155, 0, "THREE"))
    c.t += STEP
    check("the win flashes", a.snapshot()["flash"], 1)
    c.t += STEP * FLASH
    check("and settles", a.snapshot()["flash"], 2)
    check("stats", (a.s["spins"], a.s["best"], a.s["bet_total"], a.s["won_total"]), (1, 60, 5, 60))
    # -- the lever: down for the first two steps, half way back, then up
    b, cb = _app()
    check("lever up before a spin", b.snapshot()["lever"], 0)
    b.on_key("F9")
    seen = []
    for _ in range(6):
        seen.append(b.snapshot()["lever"])
        cb.t += STEP
    check("lever pulls down and springs back", seen, [2, 2, 1, 0, 0, 0])
    # -- the jackpot: the pool is paid in full, resets, and the celebration runs for CELEB frames
    a.s["jp"] = 123456
    a.s["bank"] = 200
    a.s["bet"] = 10
    a.force = find_stops(["SE", "SE", "SE"])
    a.on_key("F9")
    check("the pool is back at the base", a.s["jp"], JP_BASE * 100)
    s = a.snapshot()
    check("while rolling the old coins and the big pool show", (s["shown"], s["jp"], s["rolling"]), (190, 1235, True))
    c.t += STOPS[-1] * STEP + 0.01
    s = a.snapshot()
    check("jackpot pays the whole pool", (s["kind"], s["win"], s["celeb"], a.s["jackpots"], a.s["bank"]),
          ("JACKPOT", 1235, 0, 1, 190 + 1235))
    check("and the pool starts again", (s["jp"], a.s["jp"]), (JP_BASE, JP_BASE * 100))
    check("pile is full after a jackpot", s["pile"], PILE_MAX)
    frames = []
    for _ in range(CELEB + 1):
        frames.append(a.snapshot()["celeb"])
        c.t += STEP
    check("the celebration runs eight frames", frames, list(range(CELEB)) + [-1])
    check("best win", a.s["best"], 1235)
    # -- bets: BET ONE cycles 1 2 5 10, lower bet goes back, MAX BET sets the largest affordable and spins
    a, c = _app(bank=500)
    a.s["bet"] = 1
    seq = []
    for _ in range(5):
        a.on_key("F10")
        seq.append(a.s["bet"])
    check("BET ONE cycles", seq, [2, 5, 10, 1, 2])
    a.on_key("F13"); a.on_key("F13")
    check("lower bet wraps", a.s["bet"], 10)
    check("changing the bet does not spin", a.s["spins"], 0)
    a.on_key("F13")
    a.on_key("F11")
    check("MAX BET sets the top bet and spins", (a.s["bet"], a.s["spins"], a.s["bet_total"]), (10, 1, 10))
    a.on_key("F10")
    check("a second MAX BET while rolling does nothing", (a.s["spins"], a.on_key("F11"), a.s["spins"]), (1, None, 1))
    d, cd = _app(bank=7)
    d.s["bet"] = 1
    d.on_key("F10"); d.on_key("F10")
    check("BET ONE with 7 coins reaches 5", d.s["bet"], 5)
    d.on_key("F10")
    check("and then asks for more coins instead of betting more", (d.s["bet"], d.msg), (1, "TOP BET NEEDS 10"))
    d.on_key("F13")
    check("lower bet from 1 goes to the largest affordable", d.s["bet"], 5)
    d.force = find_stops(["LE", "BE", "ST"])
    d.on_key("F11")
    check("MAX BET with 7 coins bets 5", (d.s["bet"], d.cur["bet"], d.s["bank"], d.s["spins"]), (5, 5, 2, 1))
    cd.t += STEP * 6
    d.on_key("F11")
    check("MAX BET with 2 coins bets 2", (d.s["bet"], d.cur["bet"], d.s["bank"]), (2, 2, 0))
    d.on_key("F10")
    check("BET ONE with no coins does nothing", d.s["bet"], 2)
    e, ce = _app(bank=6)
    e.s["bet"] = 5
    e.force = find_stops(["LE", "BE", "ST"])
    e.on_key("F9")
    cb2 = e.s["bet"]
    ce.t += STEP * 6
    e.force = find_stops(["LE", "BE", "ST"])
    e.on_key("F9")
    check("a bet the coins no longer cover is lowered", (cb2, e.s["bet"], e.cur["bet"], e.s["bank"]), (5, 1, 1, 0))
    check("losing spin", (d.s["spins"], d.s["jackpots"]), (2, 0))
    # -- the coin pile: grows on wins, shrinks after five losses in a row
    p, cp = _app(bank=1000)
    for line in (["CH", "LE", "BE"], ["BA", "BA", "BA"], ["CH", "LE", "BE"]):
        p.force = find_stops(line)
        p.on_key("F9")
        cp.t += STEP * 6
    check("pile after win, big win, win", p.snapshot()["pile"], 1 + 2 + 1)
    for _ in range(5):
        p.force = find_stops(["LE", "BE", "ST"])
        p.on_key("F9")
        cp.t += STEP * 6
    check("pile shrinks in a dry spell", p.snapshot()["pile"], 3)
    p.force = find_stops(["ST", "ST", "ST"])
    p.on_key("F9")
    s = p.snapshot()
    check("the pile keeps its old size while the reels roll", s["pile"], 3)
    cp.t += STEP * 6
    check("then grows", p.snapshot()["pile"], 5)
    # -- auto-spin: ten spins, stops on a big win or when the coins run out
    d, cd = _app(bank=500)
    d.force = find_stops(["LE", "BE", "ST"])
    d.on_key("F14")
    spins = [d.s["spins"]]
    for _ in range(80):
        cd.t += STEP
        d.snapshot()
        spins.append(d.s["spins"])
    check("auto-spin makes ten spins", (d.s["spins"], d.auto), (AUTO_SPINS, 0))
    check("auto waits for the reels", spins[STOPS[-1] + AUTO_GAP - 1], 1)
    e, ce = _app(bank=500)
    e.on_key("F14")
    ce.t += STEP * 30
    e.snapshot()
    before = e.s["spins"]
    e.force = find_stops(["BA", "BA", "BA"])
    for _ in range(4):
        ce.t += STEP
        e.snapshot()
    while e.cur["kind"] != "BIG" and e.auto:              # the forced big win comes on the next auto-spin
        ce.t += STEP
        e.snapshot()
    ce.t += STEP * 20
    e.snapshot()
    check("a big win ends auto-spin", (e.auto, e.cur["kind"], e.s["spins"] <= before + 2), (0, "BIG", True))
    e.on_key("F14")
    check("auto again", e.auto, AUTO_SPINS - 1)
    e.on_key("F14")
    check("and a second INS+ENTER stops it", e.auto, 0)
    f, cf = _app(bank=3)
    f.s["bet"] = 1
    f.force = find_stops(["LE", "BE", "ST"])
    f.on_key("F14")
    for _ in range(60):
        f.force = find_stops(["LE", "BE", "ST"])
        cf.t += STEP
        f.snapshot()
    check("auto stops when the coins run out", (f.s["bank"], f.auto, f.s["spins"]), (0, 0, 3))
    # -- broke: a minute's break, then 100 free coins; or INS+BACKSPACE twice
    check("broke screen", f.snapshot()["mode"], "broke")
    f.on_key("F9")
    check("no spin while broke", (f.s["spins"], f.msg.startswith("FREE COINS IN")), (3, True))
    f.on_key("F11")
    check("no max bet while broke", (f.s["spins"], f.msg.startswith("FREE COINS IN")), (3, True))
    cf.t = f.s["broke_at"] + 30.5
    s = f.snapshot()
    check("half way", (s["mode"], s["left"], s["frac"]), ("broke", "0:30", 0.49))
    cf.t += 29
    check("still waiting a moment before the minute", (f.snapshot()["mode"], f.s["bank"]), ("broke", 0))
    cf.t += 1
    s = f.snapshot()
    check("free refill after a minute", (s["mode"], f.s["bank"], f.s["refills"], s["msg"]), ("play", 100, 1, "+100 FREE COINS"))
    g, cg = _app(bank=0)
    check("a broke start", g.snapshot()["mode"], "broke")
    g.on_key("F16")
    check("one INS+BACKSPACE only asks", (g.s["bank"], g.msg), (0, "AGAIN FOR 100 COINS"))
    cg.t += 5
    g.on_key("F16")
    check("too slow: asks again", g.s["bank"], 0)
    g.on_key("F16")
    check("twice: coins now", (g.s["bank"], g.s["refills"]), (100, 1))
    g.on_key("F16")
    check("not when there are coins", (g.s["bank"], g.msg), (100, "ONLY WHEN BROKE"))
    # -- pages
    g.on_key("F15")
    check("pay table", (g.snapshot()["mode"], g.snapshot()["jp"]), ("pay", JP_BASE))
    g.on_key("F15")
    check("stats", (g.snapshot()["mode"], g.snapshot()["ret"]), ("stats", 0))
    g.on_key("F9")
    check("INS goes back to the game without spinning", (g.snapshot()["mode"], g.s["spins"]), ("play", 0))
    g.on_key("F15")
    g.on_key("F11")
    check("MAX BET goes back to the game without spinning", (g.snapshot()["mode"], g.s["spins"]), ("play", 0))
    g.on_key("F15")
    g.on_key("F10")
    check("BET ONE on a page shows the game with the new bet", (g.snapshot()["mode"], g.s["bet"]), ("play", 2))
    # -- saving: the pool and the bet survive, an old save without a pool still loads
    disk = {}
    h = App(now=FakeClock(), rng=random.Random(1), load=lambda x: dict(x, **disk), save=lambda x: disk.update(x))
    h.force = find_stops(["CL", "CL", "CL"])
    h.on_key("F9")
    check("saved at once", (disk.get("bank"), disk.get("spins"), disk.get("best"), disk.get("jp")),
          (109, 1, 10, JP_BASE * 100 + 5))
    k2 = App(now=FakeClock(), rng=random.Random(1), load=lambda x: dict(x, **disk), save=lambda x: None)
    check("read back", (k2.s["bank"], k2.s["spins"], k2.s["jp"]), (109, 1, JP_BASE * 100 + 5))
    old = {"bank": 340, "bet": 5, "spins": 80, "best": 100, "jackpots": 1, "bet_total": 400, "won_total": 380,
           "refills": 2, "broke_at": 0.0}
    o = App(now=FakeClock(), load=lambda x: {k: old.get(k, v) for k, v in x.items()}, save=lambda x: None)
    check("an old save loads, the pool starts at the base",
          (o.s["bank"], o.s["bet"], o.s["spins"], o.s["jp"], o.snapshot()["jp"]),
          (340, 5, 80, JP_BASE * 100, JP_BASE))
    low = App(now=FakeClock(), load=lambda x: dict(x, jp=5), save=lambda x: None)
    check("a pool below the base is lifted to it", low.s["jp"], JP_BASE * 100)
    bad = App(now=FakeClock(), load=lambda x: dict(x, bank=-4, bet=3, best=float("nan"), jp=-1), save=lambda x: None)
    check("a damaged save is repaired", (bad.s["bank"], bad.s["bet"], bad.s["best"], bad.s["jp"]),
          (START, 1, 0, JP_BASE * 100))
    check("no file access with persist=False", App(persist=False).s["bank"], START)
    # -- keys and text
    check("every INS value is a key", all(v is None or v in KEYS.values() for v in INS_KEYS.values()), True)
    check("hints", [ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11", "F13", "F14", "F15", "F16")],
          ["INS", "INS+>", "INS+UP", "INS+DN", "INS+ENTER", "INS+<", "INS+BKSP"])
    for t in ("BET 10 NEEDS 10", "FREE COINS IN 0:59", "TOP BET NEEDS 10", "ONLY WHEN BROKE", "AGAIN FOR 100 COINS",
              "+100 FREE COINS", "INS+BKSP TWICE: NOW", "INS+< STATS  INS BACK", "INS+< GAME  INS BACK"):
        check("fits: " + t, smooth_width(t, 7) <= R - L + 1, True)
    bar_room = TXR - (L + 3 + smooth_width("BET 10", 7) + 8)
    for t in hints() + ("GOOD LUCK", "AUTO 9", "WIN +9999", "+999999"):
        check("fits beside the bet: " + t, smooth_width(t, 7, 0.17) <= bar_room, True)
    check("the biggest credit fits", smooth_width("999999", 7, 0.17) <= 48, True)
    check("title fits the banner", text_width("SPIN TO WIN", 1) + 3 <= 113, True)
    # -- every screen draws inside the safe area
    check("snapshot is stable", a.snapshot() == a.snapshot(), True)
    drawn = 0
    for st in range(STOPS[-1] + CELEB + 2):
        m, cm = _app()
        m.force = find_stops(["SE", "SE", "SE"] if st % 2 else ["CH", "LE", "CH"])
        m.on_key("F9" if st % 3 else "F14")
        cm.t += st * STEP + 0.01
        drawn += outside(render(m.snapshot()))
    for line in (["BA", "BA", "BA"], ["CH", "CH", "ST"], ["SE", "BE", "ST"]):
        for st in range(STOPS[-1] + FLASH + 1):
            m, cm = _app(bank=123456)
            m.s["jp"], m.s["bet"], m.pile = 99999900, 10, 8
            m.force = find_stops(line)
            m.on_key("F9")
            cm.t += st * STEP + 0.01
            drawn += outside(render(m.snapshot()))
    for key in ("F10", "F14"):
        m, cm = _app()
        m.on_key(key)
        cm.t += STEP * 7
        drawn += outside(render(m.snapshot()))
    for mode in range(3):
        m, cm = _app(bank=0)
        m.page = mode
        drawn += outside(render(m.snapshot()))
        m.s["bank"], m.page = 5, mode
        drawn += outside(render(m.snapshot()))
    for _, sn in previews():
        drawn += outside(render(sn))
    check("nothing is drawn outside x 21..139", drawn, 0)
    print("slots sim:", "ok" if ok else "FAILED")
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
