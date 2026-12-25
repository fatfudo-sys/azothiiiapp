"""ROG AZOTH II Boss Simulator.

A cartoon boss who never stops pushing work at you, in Traditional Chinese, using your name, your job title and the
title of your boss: urgent tasks with countdowns, meetings about meetings, "give it to me before you leave", revisions
of revisions, a word when your typing stops, praise that comes with more work, a hand in your face at off-work time and
messages at the weekend. A task pile and a stress meter only go up. It is a comedy toy; nothing is sent anywhere.
Keys: typing is not swallowed, the app only counts that a key went down (never which one). The exception is INS, which
the app takes: the Insert key itself (so it no longer toggles overwrite mode), and letters, digits, arrows, ENTER, ESC,
SPACE, BACKSPACE, DEL and TAB pressed while it is held. Shift+Insert and Ctrl+Insert still reach other programs.
  INS say "yes, boss"   INS+DOWN boss key (a serious spreadsheet)   INS+UP ask to go home   INS+ESC quit
(Ctrl+Alt+Q quits too; F12 is not taken.)
Your words come from the store page (config.json on this PC); they are also in the picture of the screen that goes to the
local ROG service through a temporary file. The save file holds only the date and three numbers.
No network. Chinese text is drawn with a Windows font (GDI); where that is not possible the lines are in English.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, datetime, json, math, os, queue, random, struct, subprocess, sys, tempfile, threading, time, unicodedata
import zlib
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
APP = "boss"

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

# ---------------------------------------------------------------- the app
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}      # chord-only names: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                    # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+DOWN": "F14", "INS+UP": "F15", "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None, "INS+LEFT": None, "INS+RIGHT": None}

COUNT = [0]                      # key presses since the start: a number only, only the hook writes it

def watch_key(vk):
    """Runs inside the keyboard hook for every key press (never auto-repeat): counts it and forgets which it was.
    The chord-only codes are how the kit reports INS chords, which on_key handles itself."""
    if not 0x7C <= vk <= 0x7F:
        COUNT[0] += 1

# ---------------------------------------------------------------- what he says
def _lines(block):
    return tuple(x.strip() for x in block.strip().split("\n"))

# {n} your name, {j} your job title, {b} the boss's title, {v} the next version number, {t} off-work time
LINES = {
"greet": _lines("""
    {n}！我幫你排了一些事。
    {n}，{b}等你很久了。
    歡迎上班！先看這十件事。
    {n}，你來得正好，超急。
    今天很輕鬆，只有三個專案。
    {j}{n}，今天全靠你了。
    咖啡喝完沒？我們開始吧。
    昨天半夜的信，你回了嗎？
    {n}，我昨晚想到一個點子。
    坐下前，先幫{b}一個小忙。
"""),
"urgent": _lines("""
    {n}，這個超急，倒數開始！
    客戶在線上等，快！
    {n}，這份簡報馬上要用。
    上面要看，現在就要。
    先放下手邊的，做這個。
    這個比剛剛那個更急。
    剛剛最急的那件，改排第二。
    {n}，我等一下進會議就要。
    急件！但要做得很細。
    很簡單，一下就好，現在要。
    你先做，需求我晚點再想。
    {j}{n}，火燒起來了！
    這個昨天就該給了，快。
    不用完美，但不能有錯。
    幫我查一下，十秒鐘的事。
    {n}，信看到沒？急！
    {b}我答應客戶了，快做。
    手邊的也不能停喔。
"""),
"today": _lines("""
    今天下班前給我。
    {n}，下班前給我三個版本。
    不急，今天下班前就好。
    下班前寄給{b}，副本全公司。
    順便把下週的也做一做。
    週報不夠看，改成日報好了。
    下班前整理一份清單給我。
    {n}，今天的事今天扛。
    下班前給我，我明天才看。
    下班前做完，就能做下一個。
"""),
"meeting": _lines("""
    開個會，討論要開什麼會。
    {n}，三點開會，兩點先預開。
    先開個會前會的會前會。
    這個會很短，只要兩小時。
    會議紀錄交給{n}，謝謝。
    上次會議結論：再開一次。
    開個短會，{b}有很多話想說。
    站著開會，所以能開久一點。
    午餐會議，邊吃便當邊報告。
    {n}，十分鐘後換你報告。
    來開檢討會的檢討會。
    不用準備，隨便講三十頁就好。
    會議改到下班後，比較安靜。
    行事曆有空檔？我幫你填滿。
    這封信太長了，我們開會講。
    這場會很重要，誰講都一樣。
    {b}還沒到，我們先開暖身會。
    要不要再開一次？開會決定。
    散會前，我再補充十二點。
"""),
"revise": _lines("""
    很好，那我們改第{v}版。
    想了想，改回第一版好了。
    第{v}版不錯，再試五版。
    整體再大氣一點。
    感覺對了，但不是這個感覺。
    我要簡單、豐富又低調的。
    {n}，字放大，也要放得下。
    整體很好，只要改全部。
    照我說的改。我剛說了什麼？
    檔名叫最終版，就代表還沒完。
    {b}我改了一個逗號，全部重跑。
    客戶喜歡，但客戶的客戶不喜歡。
    這版交太快，看起來沒用心。
    最後一次修改。第一次的最後。
    再有質感一點，怎麼做你想。
    {n}，再改一版就好，大概。
"""),
"slack": _lines("""
    {n}，鍵盤好安靜喔？
    我怎麼沒聽到打字聲？
    在思考嗎？可以邊打邊想。
    {n}，你是不是在摸魚？
    發呆也要有產出喔。
    {b}就站在你後面。
    滑鼠有在動嗎？我看看。
    太安靜了，我再給你一件。
    休息夠了吧？都快一分鐘了。
    {j}的手不能停。
    你的螢幕快睡著了，你呢？
    你的狀態顯示「離開」喔。
    我不是催你，我是在看你。
    有空發呆，代表還能接案。
"""),
"busy": _lines("""
    打這麼快，看來還有餘力。
    聽到鍵盤聲，我就安心了。
    很好！順手再多打一份。
    手速不錯，{n}，加派兩件。
    這麼認真，不是在打履歷吧？
    {n}，打字聲可以再大聲點。
    效率很高，所以期限提前。
    既然在忙，順便做這個。
"""),
"praise": _lines("""
    {n}做得很好！再給你一個。
    能者多勞，你就是那個能者。
    {b}很看好你，這包給你。
    你太厲害了，別人的也給你。
    表現優異！獎勵是新專案。
    公司少不了你，所以別請假。
    {n}是我最信任的{j}。
    升遷的事，下下季再聊。
    做得好，下次要求會更高。
    這麼好用的{j}哪裡找？
    年終我會記得你的名字。
    加薪？先加工作看看。
    你讓團隊很有面子，多做點。
    拍拍你的肩，順便放一疊。
"""),
"ok": _lines("""
    很好，那這個也一起。
    爽快！我喜歡。再一件。
    {n}答應得真快，再來一個。
    既然你說好，那就多兩件。
    好，記下來了，全部是你的。
    太好了，週末版也交給你。
    有你這句話，{b}放心開會了。
    收到很好，做到更好。
    那順便幫我訂個便當。
    你人真好。所以還有一件。
    嗯，剛剛那件改成急件。
    「好的」之後，還有好多的。
    很有精神！精神可抵加班費。
    太棒了，客戶那邊也你去講。
    {n}沒問題就好，問題在後面。
    這種態度，值得更多工作。
"""),
"submit": _lines("""
    交了？很好，接著改第{v}版。
    收到！我晚點看，你先改。
    交這麼快，我很難不挑毛病。
    不錯，現在做成簡報版。
    再做一份一模一樣但不同的。
    趕上了！下次期限可以更短。
    收到。格式不對，重來一次。
    很快嘛，下一件也很快吧。
    {n}，封面不錯，內容換掉。
    交了就好，現在寫說明文件。
    好，我拿給{b}的{b}挑毛病。
    不錯，再做一份英文版。
"""),
"late": _lines("""
    時間到！東西呢，{n}？
    超過期限了，我很驚訝。
    我跟客戶說你快好了。快！
    來不及沒關係，現在來得及。
    {n}，我的信任正在倒數。
    期限是拿來守的，再給你一次。
    逾時了，加開一場檢討會。
    沒交？那下班前補兩份。
    {b}我很少生氣，除了現在。
    時鐘走得比你的游標快。
"""),
"offsoon": _lines("""
    快下班了，剛好來件小事。
    {n}，下班前五分鐘開個會。
    包包先放下，還沒{t}呢。
    {t}前還能做三件，加油。
    我剛剛想到一件急事。
    想下班？先對一下進度。
    {n}，下班前是黃金時段。
    先別收桌面，我有個想法。
    {t}下班？那還早得很。
    臨走前回個信，大概三十封。
    外套放下，我們聊兩分鐘。
    {b}剛進辦公室，精神很好。
"""),
"offwork": _lines("""
    {n}，你要走了？這麼早？
    等等！只要五分鐘，大概。
    {t}到了？{b}的一天才開始。
    電腦先別關，有個急件。
    燈還亮著，就不算下班。
    走之前開個檢討會。
    捷運很擠，晚點走比較舒服。
    {n}，準時下班要先申請。
    下班可以，這些帶回去做。
    {j}的夜晚，現在才開始。
    別走，我幫你訂了加班便當。
    先打卡，再回來。懂我意思。
    你一站起來，我就心慌。
    明天一早要，今晚辛苦一下。
    門口我先幫你擋住了。
"""),
"night": _lines("""
    {n}，還在啊？順便做這個。
    夜深了，靈感正好。
    半夜的訊息不用馬上回。快回。
    加班吃泡麵，{b}請你半包。
    現在很安靜，適合改三版。
    你不睡，我就不客氣了。
    半夜的檔案，看起來特別美。
    {n}，睡前看一下這份就好。
    夢裡有靈感的話，記得回報。
    月亮都加班了，你也可以。
    現在改完，早上就能再改。
    {b}失眠了，所以你有事做。
"""),
"weekend": _lines("""
    {n}，週末打擾一下，很快。
    假日愉快！順便看一下信。
    週末不用進公司，線上就好。
    你在休假？那一定很有空。
    週一要的東西，週日給我。
    {n}，群組顯示你已讀了喔。
    {b}在打球，突然想到你。
    這不是工作，是幫個忙。
    週末愉快！附件三十個。
    已讀不回，我就打電話囉。
    出去玩？景點能開視訊嗎？
    週末最適合做不急的急件。
"""),
"stress": _lines("""
    壓力大？深呼吸，然後繼續。
    壓力是成長的養分，多吃點。
    別緊張，只是全部都很急。
    累了嗎？先做簡單的那十件。
    {n}，公司有按摩椅的照片。
    爆炸之前記得先存檔。
    壓力條紅了？代表很充實。
    喝口水，然後一口氣做完。
    {n}，崩潰請排在午休時間。
    撐住，做完這件還有下一件。
    肩膀很硬？正好扛得更多。
    我也有壓力，所以分給你。
    情緒先存草稿，晚點再發。
    眼神放空沒關係，手有動就好。
"""),
"kpi": _lines("""
    {n}，KPI要調整了，往上調。
    達標了？那目標改一下。
    本季目標：上季的兩倍。
    KPI很簡單，全部第一就好。
    {b}的KPI，就是{n}的KPI。
    目標要有挑戰性，像不可能。
    寫一份提升效率的報告。
    先填工時表，填表不算工時。
    目標你自己訂，我再加碼。
    績效面談前，先多做一點。
"""),
"leave": _lines("""
    請假可以，代理人填你自己。
    下班？進度表上沒這一項。
    假單收到了，壓在最下面。
    {n}，我懂你，但專案不懂。
    你走了，誰來回我訊息？
    駁回！理由：我需要你。
    可以走，走去影印室。
    {j}請假？那工作誰顧？
    特休很棒，記得帶筆電。
    想走可以，先把明天做完。
    理由寫得很好，拿去寫企劃。
    下週再說，下週說下下週。
"""),
}

# extra lines chosen by words in your job title
JOB_LINES = {
"generic": _lines("""
    {j}不就是要能扛事嗎？
    {j}的本分，就是把事做完。
    身為{j}，這點小事難不倒你。
    {n}，{j}也要會做簡報。
    {j}順便修一下印表機。
    聽說{j}很會做表格，來一份。
    {j}職掌：以及其他交辦事項。
    {n}，尾牙節目你也準備一下。
    這不算{j}的事？現在算了。
    {n}，{j}要有老闆思維。
    {j}嘛，多做一點是應該的。
    聽說{j}都很閒？我幫你改善。
    {n}，身為{j}，要會通靈。
    別的{j}做得到，你一定行。
"""),
"eng": _lines("""
    {n}，線上掛了，現在修！
    這功能很簡單，加個按鈕而已。
    不用寫測試，上線就知道了。
    做一個跟大廠一樣的，下週要。
    週五晚上，我們來部署吧。
    你電腦能跑？那把電腦寄過去。
    這個bug改叫功能就好。
    需求全改了，架構不用動吧？
    有AI了，你應該快十倍吧？
    {j}，順便幫我裝印表機。
    需求文件？你用通靈的就好。
    {n}，客戶說按鈕怪怪的。
    只改一行，十分鐘夠了吧？
    舊系統沒人敢動，就你了。
    上線前一天，加個新功能。
"""),
"design": _lines("""
    {n}，Logo放大，再放大。
    我要五彩繽紛的黑白。
    做出很有設計感的那種感覺。
    就照這張模糊的截圖做。
    留白這麼多，好浪費。
    字型要可愛又穩重的那種。
    圖層別合併，天空我要改。
    {j}，順便幫我親戚做喜帖。
    這個藍，能再不藍一點嗎？
    先做十版，我再說都不要。
    參考這張，但不要像這張。
    這個紅，不夠喜氣又太喜氣。
    版面要簡約，資訊全放上去。
    {n}，文案還沒給，先排版。
    我用簡報畫了草稿，照做。
"""),
"sales": _lines("""
    {n}，業績只差一點：九成。
    客戶說考慮考慮，就是快簽了。
    拜訪十家不夠，跑一百家。
    週末的飯局，當作福利。
    折扣不能給，訂單要拿到。
    {n}，那位難搞客戶只有你行。
    業績達標？下季目標加倍。
    先答應客戶，做不做得到再說。
    客戶半夜要報價，你醒著吧？
    {n}，這個月剩三天，衝！
    名片發完沒？再印五盒。
    大單飛了？再生一張出來。
    拜訪完順路，再拜訪十家。
    尾款沒收到，你去關心一下。
"""),
"acct": _lines("""
    差一塊錢？今晚找出來。
    {n}，沒收據的那張收據呢？
    月底結帳，今天就當月底。
    報表要好看，數字不能改。
    這筆算哪個科目？算你的。
    {j}，我的下午茶能報帳嗎？
    預算表再拆三十種版本。
    發票整理完，順便幫我對獎。
    帳平了？那再給你一疊單。
    {n}，稽核明天來，今晚準備。
    上一季的帳，我們再看一次。
    報帳截止了？我這疊例外。
    小數點對一下，每一個都對。
    年度預算，下班前抓一下。
"""),
"mkt": _lines("""
    {n}，做一支會爆紅的影片。
    預算零元，聲量要百萬。
    {j}，今天的熱門話題蹭一下。
    貼文要有梗，但不能冒險。
    觸及掉了，是不是熱情不夠？
    企劃今天要，成效昨天要。
    標題要聳動，又要很正經。
    直播缺人，{n}你上。
    按讚數不夠，發動親友團。
    明天辦活動，你現在知道了。
    {n}，對手發文了，我們也要。
    文案要短，重點全部都要講。
    聖誕節的檔期，現在就做。
    主打高級感，預算走平價。
"""),
"teach": _lines("""
    {n}老師，聯絡簿寫完了嗎？
    家長群組有三百則未讀喔。
    週末研習自由參加，會點名。
    段考考卷明天要，出三份。
    校慶節目，你們班跳一段。
    備課之外，再兼個行政吧。
    下課十分鐘，剛好開個會。
    成績今天輸入，系統剛好維修。
    家長半夜傳訊，記得回喔。
    教學觀摩抽到你，恭喜。
    公開課下週，教案三十頁。
    {n}老師，幫忙代三堂課。
    運動會報名表，今天收齊。
    研習心得兩千字，週一交。
"""),
"nurse": _lines("""
    {n}，大夜班缺人，就你了。
    交班紀錄要詳細，但要快。
    休假取消，我們缺一位英雄。
    評鑑資料今晚整理一下。
    水杯放著，就當喝過了。
    {j}，順便看一下我的肩頸。
    病歷和報表都要，現在。
    三床找你，五床也找你。
    呼叫鈴響了，順便接兩個。
    {n}，新人交給你帶，加油。
    交班前十分鐘，來三個新的。
    上課時數不夠，下班補一下。
    班表改了，你應該沒差吧？
    便當熱三次了？等等再熱。
"""),
"service": _lines("""
    {n}，這位客人指名找你。
    第一百封抱怨信，笑著回。
    通話要縮短，服務要更久。
    客人生氣了，換你去道歉。
    滿意度要滿分，含奧客。
    {j}，下線前再接一通。
    系統當機，客人由你安撫。
    話術背熟了嗎？再背新版。
    {n}，留言爆了，全部要回。
    排隊排到門口，笑容不能少。
    客人要找主管，你先當主管。
    促銷規則改了，自己看公告。
"""),
"hr": _lines("""
    {n}，徵三個人，預算一人份。
    辦個紓壓活動，週末辦。
    離職率太高，寫報告留人。
    寫篇「我們就像一家人」。
    尾牙預算減半，熱鬧加倍。
    加班調查表，記得加班時填。
    面試排一下，中午那場你來。
    {n}，員工旅遊要省錢又好玩。
    問卷說大家很累？再做一份。
    打卡異常一百筆，逐筆確認。
    教育訓練辦在週六，熱鬧。
    職缺掛半年了，今天找到人。
"""),
"admin": _lines("""
    {n}，訂會議室，順便訂晚餐。
    行程你排，撞期你去道歉。
    影印五十份，裝訂要漂亮。
    我那個東西呢？就那個啊。
    幫我回信，像我但比我客氣。
    團購收一下錢，零錢你先墊。
    高鐵票訂了沒？時間我沒定。
    {n}，飲水機沒水了，很急。
    會議室被借走？你去喬。
    格式不對，簽呈重打一次。
    上週那個檔案呢？檔名忘了。
    禮盒五十份，今天要寄出。
"""),
}
# (group, pieces of Chinese, whole English words); the keyword furthest to the right wins: it names the job itself
JOB_KEYS = (
    ("design", ("設計", "美術", "美編", "插畫"), ("designer", "design", "ui", "ux", "artist")),
    ("eng", ("工程", "程式", "軟體", "開發", "資訊", "網管"), ("engineer", "developer", "rd", "it", "dev", "programmer", "sre")),
    ("sales", ("業務", "銷售", "房仲"), ("sales", "bd", "ae")),
    ("acct", ("會計", "財務", "出納", "審計", "記帳"), ("accountant", "accounting", "finance")),
    ("mkt", ("行銷", "企劃", "小編", "公關"), ("marketing", "pm", "planner")),
    ("teach", ("老師", "教師", "講師", "助教", "教授"), ("teacher", "tutor", "lecturer")),
    ("nurse", ("護理", "護士", "護佐"), ("nurse",)),
    ("service", ("客服", "櫃台", "門市", "店員"), ("cs", "service")),
    ("hr", ("人資", "人事", "招募"), ("hr", "recruiter")),
    ("admin", ("助理", "祕書", "秘書", "行政", "總務"), ("assistant", "secretary", "admin")),
)

# extra lines by the boss's personality
STYLE_LINES = {
"fire": _lines("""
    快快快！沒時間解釋了！
    {n}！我要結果，不要過程！
    現在！立刻！馬上！
    怎麼還沒好？我剛講完耶！
    跑起來！走路是浪費時間。
    先做再想，想好再重做。
    寄了沒？寄了就打電話追！
    不要問為什麼，先跑起來！
    三分鐘！我只給三分鐘！
    計畫趕不上變化，快變！
"""),
"smile": _lines("""
    {n}～不勉強喔，但很重要。
    我們像一家人，家人不談加班費。
    你方便的話，現在就好～
    我很尊重下班時間，我的。
    辛苦了～再辛苦一下下。
    沒關係～我記在本子上了。
    這是個成長的機會喔～
    你最棒了～所以都給你。
    不急不急，中午前就好～
    {n}～可以打擾八小時嗎？
"""),
"meet": _lines("""
    有事就開會。沒事也開。
    下週十二場會議，我訂好了。
    {n}，我們對齊一下再對齊。
    這議題很好，另外開一場。
    會議沒結論，代表很熱烈。
    簡報好了沒？我想在會上改。
    這件事值得開系列會議。
    我們先拉個群組，再開會。
    會議室空著，不開會很可惜。
    會後留五分鐘，再開一小時。
"""),
"micro": _lines("""
    {n}，回信前先給{b}看過。
    每十分鐘回報一次進度。
    剛剛停了三秒，怎麼了？
    框線要零點五，不是一。
    離開座位請填申請單。
    我教你，滑鼠要這樣握。
    游標為什麼停在那裡？
    檔名的底線改成橫線。
    寄出前唸給我聽一次。
    你剛剛是不是嘆氣了？
"""),
}

# Windows cannot draw the font: a short English shout per kind
EN = {"greet": "MORNING! I HAVE A FEW THINGS.", "urgent": "URGENT! DO IT NOW!", "today": "BEFORE YOU LEAVE TODAY.",
      "meeting": "LET'S MEET ABOUT THE MEETING.", "revise": "ONE MORE REVISION.", "slack": "I DON'T HEAR TYPING...",
      "busy": "YOU LOOK FREE. TAKE MORE.", "praise": "GREAT WORK! HERE IS MORE.", "ok": "GOOD. AND THIS ONE TOO.",
      "submit": "GOT IT. NOW REDO IT.", "late": "TIME IS UP! WHERE IS IT?", "offsoon": "ALMOST HOME? ONE THING.",
      "offwork": "LEAVING ALREADY?", "night": "STILL HERE? GOOD.", "weekend": "QUICK ONE FOR THE WEEKEND.",
      "stress": "STRESSED? KEEP GOING.", "kpi": "THE TARGET JUST MOVED.", "leave": "REQUEST DENIED.",
      "job": "THIS IS YOUR JOB, RIGHT?", "style": "COME ON, NOW!"}
FACE = {"greet": "talk", "urgent": "shout", "today": "talk", "meeting": "smug", "revise": "sus", "slack": "sus",
        "busy": "smile", "praise": "smile", "ok": "smile", "submit": "sus", "late": "angry", "offsoon": "talk",
        "offwork": "stop", "night": "smug", "weekend": "phone", "stress": "smile", "kpi": "talk", "leave": "stop",
        "job": "talk", "style": "talk"}
STYLE_FACE = {"fire": "shout", "smile": "smile", "meet": "smug", "micro": "sus"}
# what each kind of line does to the pile of tasks and to the stress meter
LOAD = {"urgent": (1, 6), "today": (1, 4), "meeting": (1, 4), "revise": (1, 5), "praise": (1, 3), "ok": (1, 3),
        "submit": (1, 3), "late": (1, 12), "busy": (1, 3), "offsoon": (1, 4), "offwork": (1, 7), "night": (1, 5),
        "weekend": (1, 6), "kpi": (1, 5), "slack": (1, 5), "job": (1, 4), "style": (1, 4), "leave": (1, 5)}

# ---------------------------------------------------------------- the player's words
DEFAULTS = {"name": "小明", "job": "專員", "boss": "老闆", "off": "18:00", "style": "random"}
STYLES = ("fire", "smile", "meet", "micro")
NAME_UNITS = 12                          # six Chinese characters or twelve letters
JOB_UNITS = 16                           # job titles run longer: "資深軟體工程師"
BLANK = "\u115f\u1160\u3164\uffa0"       # "letters" that show nothing
OFF_HOURS = 8                            # how long after off-work time he still calls it leaving, past midnight too
PILE_MAX, REV_MAX, YES_MAX = 9999, 999, 999999

def clean_word(s, default, units=NAME_UNITS):
    """One typed word made safe to draw: no control or invisible characters, no stacks of accents, single spaces, cut
    with an ellipsis when long."""
    out, used, marked = "", 0, True
    for c in str(s)[:200]:
        kind = unicodedata.category(c)
        if kind == "Cc" or c.isspace():
            c, kind = " ", "Zs"
        elif kind[0] == "C" or c in BLANK or "\ufe00" <= c <= "\ufe0f":
            continue
        mark = kind[0] == "M"
        if mark and marked:                              # an accent with no letter under it, or a second one
            continue
        marked = mark or c == " "
        if c == " " and (not out or out[-1] == " "):
            continue
        used += 0 if mark else 2 if unicodedata.east_asian_width(c) in "WF" else 1
        if used > units:
            return out.rstrip() + "…"
        out += c
    return out.rstrip() or default

def parse_off(s):
    """ "18:00", "18：30", "1830", "18" or "18點30" -> minutes after midnight ("24:00" is midnight); else 18:00."""
    t = unicodedata.normalize("NFKC", str(s)[:20]).strip()
    for c in ".點時":
        t = t.replace(c, ":")
    t = t.rstrip("分")
    t = t + "00" if t.endswith(":") else t
    t = "0:00" if t in ("24:00", "2400", "24") else t
    if ":" not in t:
        t = t[:-2] + ":" + t[-2:] if len(t) > 2 else t + ":00"
    h, _, m = t.partition(":")
    if h.isdecimal() and m.isdecimal() and len(h) <= 2 and len(m) <= 2 and int(h) < 24 and int(m) < 60:
        return int(h) * 60 + int(m)
    return 18 * 60

def job_group(job):
    low = unicodedata.normalize("NFKC", job).lower()
    latin = " " + "".join(c if "a" <= c <= "z" else " " for c in low) + " "      # as long as `low`: places compare
    best, place = "generic", -1
    for group, zh, en in JOB_KEYS:
        at = max([low.rfind(k) for k in zh] + [latin.rfind(" %s " % w) for w in en])
        if at >= 0 and group == "admin":
            at = 0                                       # "業務助理", "會計助理": the other word says more
        if at > place:
            best, place = group, at
    return best

# ---------------------------------------------------------------- fitting text
OPENING = "「（《(“"
CLOSING = "，。！？、：；）」》…～!?,.:;)”"
PAUSES = "，。！？、：；…～!?,.;"           # the nicest places to start a new line after
PARTICLES = "的了嗎呢喔啊吧耶"             # they stay with the word before them
BREAK_COST = 1500
KEEP = tuple((
    "一些 很久 超急 很急 專案 靠你 我們 開始 半夜 想到 點子 客戶 簡報 馬上 現在 更急 第二 一下 很細 需求 晚點 起來 昨天 不能 有錯 看到 答應 手邊 三個 版本 副本 公司 順便 週報 日報 清單 開會 "
    "會議 預開 小時 紀錄 謝謝 結論 一次 很多 所以 午餐 便當 報告 分鐘 檢討 隨便 比較 安靜 空檔 填滿 大氣 感覺 簡單 豐富 低調 放大 全部 什麼 檔名 喜歡 太快 用心 修改 質感 怎麼 鍵盤 聽到 打字 "
    "思考 摸魚 產出 後面 滑鼠 一件 休息 螢幕 狀態 離開 發呆 接案 餘力 安心 手速 加派 履歷 大聲 效率 期限 提前 既然 很好 能者 看好 厲害 別人 獎勵 請假 信任 升遷 要求 更高 哪裡 名字 加薪 工作 "
    "團隊 面子 一起 爽快 兩件 放心 收到 更好 急件 之後 精神 問題 態度 值得 接著 毛病 不同 趕上 可以 東西 超過 驚訝 來得及 沒關係 倒數 逾時 加開 下班 生氣 除了 游標 小事 包包 進度 這麼 大概 "
    "電腦 捷運 舒服 準時 申請 回去 夜晚 打卡 意思 心慌 一早 今晚 辛苦 門口 靈感 訊息 泡麵 適合 客氣 打擾 假日 線上 休假 有空 群組 已讀 打球 突然 幫忙 附件 電話 景點 視訊 呼吸 繼續 養分 緊張 "
    "按摩 照片 爆炸 存檔 調整 達標 本季 上季 兩倍 第一 挑戰 可能 工時 自己 加碼 績效 面談 代理 假單 下面 理由 特休 筆電 扛事 本分 做完 印表機 表格 交辦 事項 尾牙 節目 準備 老闆 思維 功能 按鈕 "
    "測試 上線 知道 大廠 週五 部署 架構 應該 十倍 繽紛 黑白 模糊 截圖 留白 浪費 字型 可愛 穩重 圖層 合併 天空 親戚 喜帖 業績 考慮 拜訪 飯局 福利 折扣 訂單 拿到 難搞 目標 加倍 得到 收據 月底 "
    "結帳 報表 數字 科目 下午茶 報帳 發票 對獎 影片 爆紅 預算 聲量 百萬 熱門 話題 貼文 冒險 觸及 熱情 企劃 成效 標題 聳動 正經 直播 缺人 家長 未讀 研習 參加 點名 段考 考卷 校慶 備課 行政 下課 "
    "成績 輸入 系統 維修 交班 詳細 取消 英雄 評鑑 資料 整理 水杯 喝過 顯示 設計感 "
    "挑戰性 一模一樣 看好 肩頸 病歷 客人 指名 抱怨 通話 服務 道歉 滿意 滿分 紓壓 活動 離職 熱鬧 加班 調查 晚餐 撞期 裝訂 漂亮 團購 零錢 解釋 結果 "
    "過程 立刻 走路 重做 勉強 重要 方便 尊重 本子 沒事 對齊 議題 另外 熱烈 看過 回報 框線 座位 這樣 今天 週末 一個 需要 明天 已經 目前 壓力 剛剛 那個 這個 沒有 不是 就是 還有 老師 幫我 給我 "
    "下次 那就 最後 大家 事情 再來 出去 別走 還在 那種 的話 打算 一定 第一版 一家人 辦個 寫篇 一份 一段 一通 十件 兩點 三點 "
    "會前會 檢討會 那件 睡著 最信任 真快 一版 三秒 請填 三百則 看一下 抱怨信 零點五 下班後 快好了 聯絡簿 出三份 剛好 就像 我很 你們 我們 "
    "自己 通靈 草稿 版面 資訊 文案 排版 半夜 報價 名片 大單 拜訪 順路 尾款 稽核 一疊 截止 例外 小數點 年度 按讚 親友團 對手 重點 檔期 高級感 平價 "
    "教學 觀摩 恭喜 教案 代三堂 報名表 收齊 心得 呼叫鈴 新人 時數 班表 沒差 當機 安撫 話術 新版 留言 笑容 主管 促銷 公告 面試 旅遊 問卷 逐筆 "
    "職缺 高鐵票 飲水機 簽呈 重打 檔名 禮盒 寄出 為什麼 計畫 變化 機會 打擾 系列 群組 可惜 游標 底線 橫線 嘆氣 暖身會 決定 補充 格式 內容 說明 "
    "一樣 成長 還沒 記得 這件 交給 抽到 請排 只差 唸給 是不是 就該 "
    "黃金 時段 想法 兩分鐘 辦公室 特別 睡前 回報 月亮 早上 失眠 充實 一口氣 崩潰 午休 撐住 肩膀 分給 情緒 眼神 放空 企劃 下下週 應該 出來 一行"
).split())                   # words a line break should not cut in two

def units_of(s, keep=()):
    """The pieces a line may be broken between: each Chinese character on its own; a Latin word, a common word or
    one of `keep` (the player's name and titles) as one; marks stuck to their neighbour so that none starts or ends a
    line on the wrong side."""
    out, glue, i = [], False, 0
    words = sorted((w for w in tuple(keep) + KEEP if len(w) > 1), key=len, reverse=True)
    while i < len(s):
        c = next((w for w in words if s.startswith(w, i)), s[i])
        i += len(c)
        latin = c.isascii() and c.isalnum()
        stuck = c in CLOSING or c in PARTICLES or glue or unicodedata.category(c[0])[0] == "M"
        if out and (stuck or (latin and out[-1][-1].isascii() and out[-1][-1].isalnum())):
            out[-1] += c
        else:
            out.append(c)
        glue = c in OPENING
    return out

def wrap_px(s, width_of, max_w, keep=()):
    """cjk_wrap by measured pixels instead of a character count (names and English mix narrow and wide characters):
    as few lines as possible, and among those the breaks fall after punctuation and leave the lines even."""
    def width(text):
        return sum(width_of(c) for c in text.strip())
    units = []
    for u in units_of(s, keep):
        if width(u) <= max_w:
            units.append(u)
            continue
        for c in u:                                      # one word wider than the whole line: cut it anywhere,
            if c in CLOSING and units:                   # but its comma still may not start the next line
                units[-1] += c
            else:
                units.append(c)
    n = len(units)
    best = [None] * n + [(0, 0, n)]                     # from each unit on: (lines, cost, where the next line starts)
    for i in range(n - 1, -1, -1):
        for j in range(i + 1, n + 1):
            w = width("".join(units[i:j]))
            if w > max_w and j > i + 1:
                break
            cost = (max_w - w) ** 2                     # the last line too, so that it is not a lonely character
            if j < n:                                   # better uneven lines than a phrase cut in the middle
                cost = cost // 4 if units[j - 1].rstrip()[-1:] in PAUSES else cost + BREAK_COST
            option = (best[j][0] + 1, best[j][1] + cost, j)
            if best[i] is None or option < best[i]:
                best[i] = option
    lines, i = [], 0
    while i < n:
        lines.append("".join(units[i:best[i][2]]).strip())
        i = best[i][2]
    return [x for x in lines if x]

# ---------------------------------------------------------------- the app
class TailWords(Words):
    """The kit cuts a line of text just under a Chinese character; Latin tails (g, p, y) reach a little lower."""
    def _box(self, px):
        if px not in self.boxes:
            top, bottom = Words._box(self, px)
            ink = [i for i, r in enumerate(self.text.raster("gjpqy", px)[1]) if r.strip("0")]
            self.boxes[px] = (top, max(bottom, ink[-1] + 1) if ink else bottom)
        return self.boxes[px]

TEXT_W = 108                             # nine Chinese characters of 12 px
ROWS = 3
HUD_W = 72
INTRO_S, PAGE_S, LINE_S = 6, 5, 9
SLACK_S, SLACK_AGAIN = 45, 75            # no typing this long is noticed, and not more often than this
BUSY_KEYS, BUSY_S = 60, 20
DIM_AFTER = 600
SAVE_EVERY, OPT_EVERY = 10, 3

class App:
    def __init__(self, persist=True, count=lambda: COUNT[0], mono=time.monotonic, clock=datetime.datetime.now,
                 rng=None, options=None, load=None, save=None, text=None):
        """count() -> presses since the start; clock() -> the local date and time; options(defaults) -> the store
        page's settings; load/save: the numbers kept between runs; text: a GdiText-like object."""
        self.count, self.mono, self.clock = count, mono, clock
        self.rng = rng or random.Random()
        self.get_options = options or (load_options if persist else dict)
        self.load = load or (load_settings if persist else dict)
        self.save = save or (save_settings if persist else lambda d: None)
        self.words = TailWords(text)
        self.widths, self.bags, self.recent = {}, {}, {}
        now = int(mono())
        blank = {"day": "", "pile": 3, "yes": 0, "rev": 0}
        try:
            d = self.load(dict(blank))
        except Exception:                                 # e.g. a file nested too deeply for the JSON reader
            d = blank
        self.day = self.clock().date().isoformat()
        same = d.get("day") == self.day
        self.pile = min(PILE_MAX, max(0, d.get("pile", 3))) if same else 3
        self.yes = min(YES_MAX, max(0, d.get("yes", 0))) if same else 0
        self.rev = min(REV_MAX, max(0, d.get("rev", 0))) if same else 0
        self.stress, self.dirty, self.saved_at = 20, False, now
        self.seen, self.typed, self.last_key, self.last_slack = count(), [], now, now - SLACK_AGAIN
        self.line, self.reply, self.pending, self.reply_until = None, None, None, 0
        self.intro_until, self.deadline, self.paused_at, self.off_day = now + INTRO_S, None, None, None
        self.opts, self.style, self.next_opt = None, "fire", now
        self.ticked, self.when = None, self.clock()
        self.read_options(now)
    def start(self):
        pass
    def stop(self):
        self.write()

    # ---- settings
    def read_options(self, now):
        self.next_opt = now + OPT_EVERY
        try:
            raw = self.get_options(DEFAULTS)
        except Exception:                                 # keep what we had
            if self.opts is not None:
                return
            raw = {}
        o = {k: clean_word(raw.get(k, DEFAULTS[k]), DEFAULTS[k], JOB_UNITS if k == "job" else NAME_UNITS)
             for k in ("name", "job", "boss")}
        o["group"] = job_group(clean_word(raw.get("job", ""), DEFAULTS["job"], 200))     # from the title before it is cut
        o["off"] = parse_off(raw.get("off", DEFAULTS["off"]))
        o["style"] = raw.get("style") if raw.get("style") in STYLES else "random"
        if o == self.opts:
            return
        old, self.opts = self.opts, o
        if old is None or old["style"] != o["style"]:
            self.style = o["style"] if o["style"] != "random" else self.rng.choice(STYLES)
        if old is not None and old["off"] != o["off"]:
            self.off_day = None

    # ---- what he says next
    def pool(self, cat):
        if cat == "job":
            return JOB_LINES[self.opts["group"]]
        return STYLE_LINES[self.style] if cat == "style" else LINES[cat]
    def pick(self, cat):
        """An index from a shuffled bag: nothing repeats until the whole kind has been said, and the last third of one
        bag does not come back at the start of the next."""
        size = len(self.pool(cat))
        key = (cat, size, self.opts["group"] if cat == "job" else self.style)
        bag, recent = self.bags.get(key), self.recent.setdefault(key, [])
        if not bag:
            bag = self.bags[key] = list(range(size))
            self.rng.shuffle(bag)
            bag.sort(key=lambda i: i not in recent)       # pop() takes from the end: the recent ones go to the front
        i = bag.pop()
        recent.append(i)
        del recent[:-(size // 3)]
        return i
    def fill(self, template):
        o = self.opts
        n, j = o["name"], o["job"]
        if j[-1].isascii() and j[-1].isalnum() and n[0].isascii() and n[0].isalnum():
            template = template.replace("{j}{n}", "{j} {n}")                  # "DevAmy" reads as one word
        if j in n:
            template = template.replace("{j}{n}", "{n}")                      # "老師" + "王老師"
        said = template.format(n=n, j=j, b=o["boss"], v=self.rev + 1, t="%d:%02d" % divmod(o["off"], 60))
        return said.replace("老師老師", "老師")            # a name that already ends with the title
    def since_off(self, when):
        """Minutes since the last off-work time, 0..1439."""
        return (when.hour * 60 + when.minute - self.opts["off"]) % 1440
    def leaving(self, when):
        return when.weekday() < 5 and self.since_off(when) < OFF_HOURS * 60
    def shift(self, when):
        """The date of the off-work time last passed: after midnight it is still the same evening."""
        return (when - datetime.timedelta(minutes=self.opts["off"])).date().isoformat()
    def say(self, cat, index=None, now=None):
        now = int(self.mono()) if now is None else now
        if cat in ("revise", "submit"):
            self.rev = min(REV_MAX, self.rev + 1)
        zh = self.fill(self.pool(cat)[self.pick(cat) if index is None else index])
        add, stress = LOAD.get(cat, (0, 0))
        self.pile, self.stress = min(PILE_MAX, self.pile + add), min(100, self.stress + stress)
        face = STYLE_FACE[self.style] if cat == "style" else FACE[cat]
        self.line = {"cat": cat, "zh": zh, "en": EN[cat], "face": face, "at": now}
        self.reply, self.intro_until, self.dirty = None, 0, True
        if cat == "urgent" and self.deadline is None:
            self.deadline = now + self.rng.randint(45, 150)
    def weights(self, when):
        """How likely each kind of line is at this moment."""
        w = {"urgent": 3.0, "today": 2.0, "meeting": 2.0, "revise": 2.0, "praise": 1.5, "kpi": 1.0, "job": 3.5, "style": 2.0}
        mins = when.hour * 60 + when.minute
        if when.weekday() >= 5:
            w["weekend"] = 8.0
        elif self.leaving(when):
            w["offwork"] = 8.0
            del w["today"]                                # "before you leave today" is over
        elif self.since_off(when) >= 1440 - 30:
            w["offsoon"] = 6.0
        if mins >= 22 * 60 or mins < 6 * 60:
            w["night"] = 6.0
        if sum(n for _, n in self.typed) >= BUSY_KEYS:
            w["busy"] = 5.0
        bias = {"fire": "urgent", "meet": "meeting", "smile": "praise", "micro": "revise"}[self.style]
        w[bias] += 2.5
        if self.line:
            w.pop(self.line["cat"], None)
        return w
    def next_kind(self):
        w = self.weights(self.clock())
        r = self.rng.random() * sum(w.values())
        for cat, share in w.items():
            r -= share
            if r <= 0:
                break
        return cat

    # ---- time
    def tick(self):
        """Once per new second, so that the picture changes at most once a second by itself."""
        now = int(self.mono())
        if now == self.ticked:
            return
        self.ticked, self.when = now, self.clock()
        n = self.count() - self.seen
        self.seen += n
        if n > 0:
            self.last_key = now
            self.typed.append((now, n))
        self.typed = [x for x in self.typed if now - x[0] < BUSY_S]
        if now >= self.next_opt:
            self.read_options(now)
        when = self.when
        day = when.date().isoformat()
        if day != self.day:
            self.day, self.pile, self.yes, self.rev, self.dirty = day, 3, 0, 0, True
        if self.dirty and now - self.saved_at >= SAVE_EVERY:
            self.write()
        if self.paused_at is not None:                  # behind the spreadsheet: the boss waits
            return
        if self.line is None and self.reply is None:
            if now >= self.intro_until:
                self.say(self.hello(), now=now)
            return
        if self.reply is not None:
            if now >= self.reply_until:
                self.say(self.pending, now=now)
            return
        age = now - self.line["at"]
        read = age >= PAGE_S * len(self.pages())        # only a deadline cuts in before the line could be read
        off_now, shift = self.leaving(when), self.shift(when)
        if self.deadline is not None and now >= self.deadline:
            self.deadline = None
            self.say("late", now=now)
        elif off_now and self.off_day != shift and read:
            self.off_day = shift
            self.say("offwork", now=now)
        elif self.stress >= 100 and read:
            self.stress = 30
            self.say("stress", now=now)
        elif now - self.last_key >= SLACK_S and now - self.last_slack >= SLACK_AGAIN and read:
            self.last_slack = now
            self.say("slack", now=now)
        elif age >= max(LINE_S, PAGE_S * len(self.pages())):
            self.say(self.next_kind(), now=now)
    def hello(self):
        if self.when.weekday() >= 5:
            return "weekend"
        if self.when.hour >= 22 or self.when.hour < 6:
            return "night"
        return "offwork" if self.leaving(self.when) else "greet"           # no "welcome to work" in the evening
    def write(self):
        if self.dirty:
            self.saved_at = int(self.mono())
            self.save({"day": self.day, "pile": self.pile, "yes": self.yes, "rev": self.rev})
            self.dirty = False

    # ---- keys
    def resume(self, now):
        """Back from the spreadsheet: every clock of the boss moves on by the time spent there."""
        gone, self.paused_at = now - self.paused_at, None
        if self.deadline is not None:
            self.deadline += gone
        if self.line:
            self.line["at"] += gone
        self.intro_until += gone if self.intro_until else 0
        self.reply_until += gone
        self.last_key = now
    def on_key(self, key):
        self.tick()
        now = int(self.mono())
        if key == "F14":
            if self.paused_at is None:
                self.paused_at = now
            else:
                self.resume(now)
            return
        if key not in ("F13", "F15"):
            return
        if self.paused_at is not None:
            self.resume(now)
            return
        self.last_key = now
        if self.line is None and self.reply is None:      # the title card: get to work at once
            self.say(self.hello(), now=now)
        elif self.reply is not None:                      # tapped again: no need to wait for him
            self.say(self.pending, now=now)
        else:
            if key == "F13":
                self.yes = min(YES_MAX, self.yes + 1)
                self.reply, self.pending = (self.fill("好的，{b}！"), "YES, BOSS!"), "submit" if self.deadline is not None else "ok"
                self.deadline = None
            else:
                self.reply, self.pending = (self.fill("{b}，我想下班了……"), "CAN I GO HOME?"), "leave"
            self.reply_until, self.dirty = now + 2, True

    # ---- text to draw
    def width_of(self, ch, px=12):
        key = (ch, px)
        if key not in self.widths:
            item = self.words(ch, ch, px)
            self.widths[key] = item[1] if item[0] == "R" else px
        return self.widths[key]
    def chinese(self):
        return self.words("功", "X", 12)[0] == "R"
    def rows(self, zh, en):
        """A sentence as drawable rows no wider than the speech bubble."""
        if self.chinese():
            o = self.opts
            return [self.words(s, en, 12) for s in wrap_px(zh, self.width_of, TEXT_W, (o["name"], o["job"], o["boss"]))]
        return [("S", s, 12) for s in wrap_text(en, 14)]
    def pages(self):
        if "pages" not in self.line:                    # wrapped once per line
            r = self.rows(self.line["zh"], self.line["en"])
            per = -(-len(r) // -(-len(r) // ROWS)) if r else ROWS        # four rows are 2 + 2, not 3 + 1
            self.line["pages"] = [r[i:i + per] for i in range(0, len(r), per)] or [[]]
        return self.line["pages"]
    def label(self, zh, en, px, max_w=HUD_W):
        """One line cut to max_w pixels."""
        if self.chinese() and sum(self.width_of(c, px) for c in zh) > max_w:
            used, cut = self.width_of("…", px), ""
            for c in zh:
                used += self.width_of(c, px)
                if used > max_w:
                    break
                cut += c
            zh = cut + "…"
        return self.words(zh, en, px)

    def snapshot(self):
        self.tick()
        now = int(self.mono())
        when, o = self.when, self.opts
        if self.paused_at is not None:
            w = self.words
            head = [w(s, e, 11) for s, e in (("項目", "ITEM"), ("預算", "PLAN"), ("實際", "REAL"))]
            names = [w(s, e, 11) for s, e in (("人事", "STAFF"), ("設備", "GEAR"), ("行銷", "ADS"),
                                             ("雜支", "MISC"), ("合計", "TOTAL"))]
            gone = now - self.paused_at
            return dict(view="sheet", title=w("Q4預算表_v7.xlsx", "Q4 BUDGET V7", 11), head=head, names=names,
                        cursor=gone // 2 % 5 if gone < DIM_AFTER // 2 else 0, dim=gone >= DIM_AFTER // 2)
        left = None if self.deadline is None else max(0, self.deadline - now)
        s = dict(view="talk", style=self.style, stress=int(self.stress), press=self.label("壓力", "LOAD", 11, 24),
                 pile=self.label(("待辦%d" if self.pile < 1000 else "%d件") % self.pile, "#%d" % self.pile,
                                 12 if self.pile < 100 else 11, 48),
                 timer="" if left is None else "%d:%02d" % divmod(left, 60), hurry=left is not None and left <= 15,
                 clock="%02d:%02d" % (when.hour, when.minute), boss=self.label(o["boss"], "THE BOSS", 12),
                 more=False, dim=now - self.last_key >= DIM_AFTER)
        if self.line is None and self.reply is None:
            s.update(view="intro", face="talk", open=now % 2 == 0, boss=self.label("老闆模擬器", "BOSS SIM", 12),
                     lines=[self.words(a, b, 12) for a, b in (("INS 回「好的」", "INS  SAY YES"),
                            ("INS+↓ 老闆鍵", "INS+DN  BOSS KEY"), ("INS+↑ 想下班", "INS+UP  GO HOME"))])
        elif self.reply is not None:
            face = "smug" if now < self.reply_until - 1 else "smile"     # he lights up as he thinks of the next thing
            s.update(view="reply", face=face, open=False, lines=self.rows(*self.reply)[:ROWS])
        else:
            pages, age = self.pages(), now - self.line["at"]
            page = max(0, age // PAGE_S) % len(pages)
            s.update(face=self.line["face"], open=0 <= age < 4 and age % 2 == 0, lines=pages[page],
                     more=len(pages) > 1)
        return s

# ---------------------------------------------------------------- drawing the boss
SKIN, SKIN_DK, HAIR = (238, 190, 150), (196, 140, 108), (52, 40, 38)
SUIT, SUIT_HI, SHIRT = (52, 62, 96), (86, 100, 146), (236, 240, 246)
INK, MOUTH = (40, 24, 24), (110, 26, 34)
TIES = {"fire": (226, 52, 48), "smile": (244, 182, 40), "meet": (40, 150, 240), "micro": (48, 180, 110)}
TINT = {"shout": (84, 18, 20), "angry": (100, 14, 14), "smile": (66, 48, 8), "smug": (28, 50, 44),
        "sus": (44, 30, 70), "stop": (84, 42, 4), "phone": (10, 52, 68), "talk": (24, 36, 62)}

def ellipse(cv, cx, cy, rx, ry, c, bottom=H):
    """Smooth filled ellipse, not drawn below row `bottom`."""
    k = min(rx, ry)
    for yy in range(int(cy - ry - 1), min(bottom, int(cy + ry + 2))):
        for xx in range(int(cx - rx - 1), int(cx + rx + 2)):
            cv.blend(xx, yy, c, _cov((1.0 - math.hypot((xx + 0.5 - cx) / rx, (yy + 0.5 - cy) / ry)) * k))

def draw_boss(cv, face, style, mouth_open):
    """A middle-aged manager in a suit, head and shoulders, in the box x 21..62, y 0..41."""
    cv.rrect(21, 0, 42, 42, 7, TINT[face])
    ellipse(cv, 42, 43, 19, 12, SUIT, 42)
    cv.rect(38, 28, 9, 5, SKIN_DK)                                        # neck
    for i in range(9):                                                    # shirt front
        half = max(1, 7 - i * 3 // 4)
        cv.rect(42 - half, 32 + i, half * 2 + 1, 1, SHIRT)
    cv.polyline([(35, 32), (39.5, 41)], 2.0, SUIT_HI)                     # lapels
    cv.polyline([(50, 32), (45.5, 41)], 2.0, SUIT_HI)
    cv.dot(42.5, 34, 2.2, TIES[style])
    cv.polyline([(42.5, 35), (42.5, 41)], 3.4, TIES[style])
    skin = (240, 142, 120) if face == "angry" else SKIN
    ellipse(cv, 42.5, 13, 13.5, 11.5, HAIR)
    cv.dot(30.5, 19.5, 2.8, SKIN_DK)                                      # ears
    cv.dot(54.5, 19.5, 2.8, SKIN_DK)
    ellipse(cv, 42.5, 19, 11.5, 12.5, skin)
    cv.polyline([(32, 13), (36, 9.5), (43, 9), (52, 12.5)], 4.6, HAIR)    # side parting
    cv.polyline([(38, 5.5), (40, 9)], 1.2, (130, 112, 104))
    lx, rx, ey = 37.5, 47.5, 18.5
    thick = 2.4 if style == "fire" else 1.7
    brows = {"shout": (-2.5, 1.0), "angry": (-2.0, 1.5), "sus": (0.0, 0.0), "stop": (-1.0, -0.5),
             "smile": (-0.8, -1.6), "smug": (-0.5, -0.5), "phone": (-0.5, -0.5), "talk": (0.0, 0.0)}
    outer, inner = brows[face]
    for side, x in ((-1, lx), (1, rx)):
        lift = -2.0 if face == "sus" and side == 1 else 0.0               # one brow up
        cv.polyline([(x + side * 3.5, 14.5 + outer + lift), (x - side * 2.5, 14.5 + inner + lift)], thick, HAIR)
    for x in (lx, rx):
        if face == "smile":
            cv.polyline(_arc(x, ey + 1, 2.6, 2.4, 200, 340, 6), 1.5, INK)
        elif face == "smug":
            cv.polyline([(x - 2.4, ey), (x + 2.4, ey)], 1.6, INK)
        elif face == "sus":
            cv.rect(int(x) - 2, int(ey) - 1, 6, 3, SHIRT)
            cv.dot(x + 2.0, ey + 0.5, 1.5, INK)
            cv.polyline([(x - 2.8, ey - 1.5), (x + 3.2, ey - 1.5)], 1.2, INK)
        else:
            cv.dot(x, ey, 1.7, INK)
            if face in ("talk", "stop", "phone"):
                cv.dot(x - 0.6, ey - 0.6, 0.6, SHIRT)
    cv.polyline([(42.5, 20), (43.2, 22.8), (41.8, 23)], 1.1, SKIN_DK)     # nose
    if face == "shout":
        ry = 4.2 if mouth_open else 3.0
        ellipse(cv, 42.5, 27, 5.0, ry, MOUTH)
        cv.rect(39, int(27.5 - ry), 7, 2, SHIRT)
    elif face == "angry":
        cv.polyline(_arc(42.5, 29.5, 4.8, 3.4, 205, 335, 8), 1.8, INK)
    elif face in ("smile", "stop"):
        for i in range(4):                                                # a wide toothy grin
            half = (5, 5, 4, 2)[i]
            cv.rect(42 - half, 25 + i, half * 2 + 1, 1, SHIRT if i < 2 else MOUTH)
        cv.polyline([(36.5, 24.8), (48.5, 24.8)], 1.0, INK)
    elif face == "sus":
        cv.polyline([(39, 27.5), (46.5, 26)], 1.5, INK)
    elif face == "smug":
        cv.polyline([(39, 26.5), (43, 27.3), (47, 25)], 1.5, INK)
    elif mouth_open:
        ellipse(cv, 42.5, 26.5, 3.4, 2.6, MOUTH)
    else:
        cv.polyline([(39, 26.5), (46, 26.5)], 1.5, INK)
    if style == "micro":                                                  # glasses
        cv.rframe(33, 16, 9, 7, 2, (210, 220, 235), 1.0)                # below the brows: they carry the mood
        cv.rframe(43, 16, 9, 7, 2, (210, 220, 235), 1.0)
        cv.rect(42, 18, 1, 1, (210, 220, 235))
    if face in ("shout", "angry"):                                        # the comic "vein"
        for a, b in (((55, 4), (57.5, 6.5)), ((60, 4), (57.5, 6.5)), ((55, 10), (57.5, 7.5)), ((60, 10), (57.5, 7.5))):
            cv.polyline([a, b], 1.5, (255, 96, 80))
    elif face == "smile":                                                 # a sparkle
        cv.polyline([(57, 5), (57, 11)], 1.2, (255, 236, 150))
        cv.polyline([(54, 8), (60, 8)], 1.2, (255, 236, 150))
    elif face == "stop":                                                  # a palm in your way
        cv.rrect(50, 29, 11, 11, 4, SKIN)
        for i, top in enumerate((23, 21, 22, 24)):
            cv.rrect(50 + i * 3, top, 2, 10, 1, SKIN)
        cv.polyline([(50.5, 34), (48, 30)], 2.2, SKIN)
        cv.rrect(50, 39, 11, 3, 1, SHIRT)
    elif face == "smug":                                                  # coffee
        cv.rrect(50, 31, 9, 10, 2, (240, 240, 244))
        cv.ring(59.5, 35.5, 2.4, 1.4, (240, 240, 244))
        cv.rect(51, 32, 7, 2, (120, 74, 44))
        for x in (52.5, 56.0):
            cv.polyline([(x, 28.5), (x + 1.2, 26.5), (x, 24.5)], 1.0, (180, 200, 200))
    elif face == "phone":
        cv.rrect(53, 14, 7, 15, 2, (24, 26, 32))
        cv.rframe(53, 14, 7, 15, 2, (140, 200, 230), 1.0)
        cv.rrect(52, 26, 9, 7, 3, SKIN)

# ---------------------------------------------------------------- drawing the screens
BUBBLE, ME = (30, 31, 38), (16, 66, 36)

def put(cv, item, x, y, color, align="c"):
    """cjk_draw, with the English stand-in moved down to sit where the Chinese would."""
    cjk_draw(cv, item, x, y + (2 if item[0] == "S" else 0), color, align)

def draw_sheet(cv, s):
    """The boss key: a budget sheet nobody wants to look at twice."""
    paper, grid, green = (206, 212, 208), (148, 158, 154), (28, 104, 62)
    cv.rect(X0, 0, X1 - X0 + 1, H, paper)
    cv.rect(X0, 0, X1 - X0 + 1, 13, green)
    put(cv, s["title"], L, 0, (255, 255, 255), "l")
    cv.rect(X0, 14, X1 - X0 + 1, 12, (182, 192, 188))
    for y in (13, 25, 37, 49, 61, 73, 85):
        cv.rect(X0, y, X1 - X0 + 1, 1, grid)
    for x in (30, 66, 102):
        cv.rect(x, 13, 1, H - 13, grid)
    for i in range(6):
        draw_text(cv, str(i + 1), 23, 16 + 12 * i, 1, (84, 96, 92))
    ink = (24, 30, 28)
    for item, x in zip(s["head"], (48, 84, 121)):
        put(cv, item, x, 14, ink)
    figures = (("1,204", "1,198"), ("380", "402"), ("512", "509"), ("96", "88"), ("2,192", "2,197"))
    for i, (item, (plan, real)) in enumerate(zip(s["names"], figures)):
        y = 26 + 12 * i
        put(cv, item, 33, y, ink, "l")
        rtext(cv, plan, 99, y + 3, 1, ink)
        rtext(cv, real, 136, y + 3, 1, (170, 30, 30) if i in (1, 4) else ink)
    y = 25 + 12 * s["cursor"]                                              # someone is "checking" the figures
    cv.frame(102, y, 38, 13, green)
    cv.rect(137, y + 11, 3, 3, green)

def render(s):
    cv = Canvas()
    if s["view"] == "sheet":
        draw_sheet(cv, s)
    else:
        draw_boss(cv, s["face"], s["style"], s["open"])
        accent = TIES[s["style"]]
        x = 66
        put(cv, s["boss"], x, 1, SYS_YELLOW, "l")
        put(cv, s["pile"], x, 15, LABEL, "l")
        if s["timer"]:
            rsmooth(cv, s["timer"], R, 17, 9, SYS_RED if s["hurry"] else SYS_ORANGE, 0.19)
        else:
            rsmooth(cv, s["clock"], R, 18, 7, LABEL2, 0.15)
        put(cv, s["press"], x, 29, LABEL2, "l")
        level = s["stress"] / 100.0
        col = SYS_RED if level >= 0.75 else SYS_ORANGE if level >= 0.45 else SYS_GREEN
        bar(cv, 91, 32, R - 91 + 1, 7, level, col)
        me = s["view"] == "reply"
        fill = ME if me else BUBBLE
        for i in range(4):                                                # the bubble's tail: to him, or from you
            cv.rect((126 if me else 40) - i, 38 + i, i * 2 + 1, 1, fill)
        cv.rrect(X0, 42, X1 - X0 + 1, 44, 8, fill)
        cv.rframe(X0, 42, X1 - X0 + 1, 44, 8, SYS_GREEN if me else accent, 1.0, 0.7)
        lines = s["lines"][:ROWS]
        tall = len(lines[0][2]) if lines and lines[0][0] == "R" else 13     # Windows' font may stand a row or two taller
        top = min(44 + (ROWS - len(lines)) * 7, H - tall - 14 * (len(lines) - 1))
        for i, item in enumerate(lines):
            put(cv, item, CX, top + i * 14, LABEL)
        if s["more"]:
            cv.dot(136.5, 81, 1.6, SYS_YELLOW)
    if s["dim"]:
        cv.px = bytearray(v * 2 // 5 for v in cv.px)
    return cv

# ---------------------------------------------------------------- sample screens
# glyphs of the sample screens' Chinese, so that previews can show it without Windows (tools/appkit/glyphs.py)
CJK_GLYPHS = (
    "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"
)

class Fake:
    """A fake timer, wall clock and key counter."""
    def __init__(self, when=(2026, 10, 7, 14, 26)):
        self.t, self.n, self.when = 1000.0, 0, datetime.datetime(*when)
    def mono(self):
        return self.t
    def count(self):
        return self.n
    def now(self):
        return self.when
    def pass_time(self, seconds):
        self.t += seconds
        self.when += datetime.timedelta(seconds=seconds)

SAMPLE = {"name": "小明", "job": "工程師", "boss": "王總監", "off": "18:00", "style": "fire"}

def sample_app(f, text=None, options=None, saved=None, writes=None, seed=7):
    opts = dict(SAMPLE) if options is None else options
    return App(persist=False, count=f.count, mono=f.mono, clock=f.now, rng=random.Random(seed),
               options=lambda d: dict(d, **opts), load=lambda d: dict(d, **(saved or {})),
               save=(writes.append if writes is not None else None), text=text)

def index_of(app, cat, start):
    """The number of the line of a kind that starts with `start` (the samples name their lines this way)."""
    return next(i for i, s in enumerate(app.pool(cat)) if s.startswith(start))

def preview_snapshots(text):
    def at(when, pile, stress, cat, start, seconds=1):
        f = Fake(when)
        a = sample_app(f, text)
        a.pile, a.stress, a.off_day = pile, stress, f.when.date().isoformat()
        a.say(cat, index_of(a, cat, start))
        f.pass_time(seconds)
        a.last_key = int(f.t)
        return f, a
    f, a = at((2026, 10, 7, 14, 26), 13, 62, "urgent", "{n}，這個超急")
    a.deadline = int(f.t) + 87
    one = a.snapshot()
    f, a = at((2026, 10, 7, 18, 0), 22, 84, "offwork", "{n}，你要走了")
    two = a.snapshot()
    a.on_key("F14")
    three = a.snapshot()
    return [("1_urgent.png", one), ("2_off_work.png", two), ("3_boss_key.png", three)]

def demo_snapshots(text):
    """One afternoon: hello, an urgent job, yes boss, another version, caught idle, the boss key, going home."""
    f = Fake((2026, 10, 7, 17, 35))
    a = sample_app(f, text)
    a.off_day = f.when.date().isoformat()               # the samples choose the off-work line themselves
    out = []
    def show(n):
        for _ in range(n):
            out.append(a.snapshot())
            f.pass_time(1)
            a.last_key = int(f.t)
    def line(cat, start, n=3):
        a.say(cat, index_of(a, cat, start))
        show(n)
    show(2)
    line("greet", "{n}！")
    line("job", "{n}，線上掛了", 1)
    a.deadline = int(f.t) + 12                          # a short fuse, so the count turns red on screen
    a.line["cat"], a.line["face"] = "urgent", "shout"
    show(3)
    a.on_key("F13"); show(2)
    line("submit", "交了")
    line("slack", "{n}，鍵盤")
    a.on_key("F14"); show(1)
    f.pass_time(1)
    show(1)
    a.on_key("F14")
    line("meeting", "開個會")
    f.when = f.when.replace(hour=18, minute=0, second=0)
    line("offwork", "等等")
    a.on_key("F15"); show(2)
    line("leave", "駁回")
    return out

def previews():
    return preview_snapshots(cjk_table(CJK_GLYPHS))

def demo():
    return demo_snapshots(cjk_table(CJK_GLYPHS))

class Spy:
    """Notes every string that is drawn; every character is as wide as the font size (the widest it can be)."""
    def __init__(self):
        self.need = set()
    def raster(self, s, px):
        self.need.add((px, s))
        return px * len(s), tuple("f" * (px * len(s)) for _ in range(px + 1))

def glyph_texts():
    spy = Spy()
    preview_snapshots(spy)
    demo_snapshots(spy)
    return sorted(spy.need) + [(11, "0123456789"), (12, "0123456789…")]

# ---------------------------------------------------------------- checks
def all_lines():
    for table in (LINES, JOB_LINES, STYLE_LINES):
        for group, pool in table.items():
            for i, s in enumerate(pool):
                yield table, group, i, s

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("keys are chord-only", sorted(KEYS), [0x7C, 0x7D, 0x7E])
    check("F12 is not the quit key", QUIT_KEY, False)
    check("INS table", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+DOWN": "F14", "INS+UP": "F15", "INS+ESC": "QUIT"})
    before = COUNT[0]
    for vk in (0x41, 0x20, 0x0D, 0x7C, 0x7D, 0x7E):
        watch_key(vk)
    check("presses are only counted", COUNT[0] - before, 3)

    # the lines
    texts = [s for _, _, _, s in all_lines()]
    check("at least 150 lines", len(texts) >= 150, True)
    check("no line twice", len(texts), len(set(texts)))
    check("every kind has a face, a load or none, and English", sorted(set(LINES) - set(EN) | set(LINES) - set(FACE)), [])
    check("every job group has lines", sorted(g for g, _, _ in JOB_KEYS if g not in JOB_LINES), [])
    check("off-work time", [parse_off(s) for s in ("18:00", "17：30", "1830", "9", "25:00", "soon", "")],
          [1080, 1050, 1110, 540, 1080, 1080, 1080])
    check("job groups", [job_group(j) for j in ("軟體工程師", "UI設計師", "業務代表", "會計", "行銷企劃", "國小老師",
                                                "護理師", "Senior Developer", "editor", "農夫")],
          ["eng", "design", "sales", "acct", "mkt", "teach", "nurse", "eng", "generic", "generic"])
    check("words are cleaned", [clean_word(s, "X") for s in ("  阿\n明  ", "", "\x00\u200b", "一二三四五六七八", "A" * 30)],
          ["阿 明", "X", "X", "一二三四五六…", "A" * 12 + "…"])
    check("nothing invisible or stacked", [clean_word(s, "X") for s in ("阿\u200b明", "\u3164", "\ud800", "a\u0301\u0301b")],
          ["阿明", "X", "X", "a\u0301b"])
    check("the last word of a title is the job", [job_group(j) for j in ("IC設計工程師", "軟體業務", "UI Engineer", "業務助理",
                                                                        "行政助理", "資深前端網頁工程師")],
          ["eng", "sales", "eng", "sales", "admin", "eng"])
    check("more ways to write a time", [parse_off(s) for s in ("17點30分", "19時", "24:00", "00:00")], [1050, 1140, 0, 0])
    check("no comma at the start of a line after a very wide name",
          [r for r in wrap_px("WWWWWW，好", lambda c: 12, 36, ("WWWWWW",)) if r[0] in CLOSING], [])
    check("marks stay with their word", wrap_px("一二三，四「五」KPI好", lambda c: 12, 36), ["一二", "三，四", "「五」", "KPI", "好"])
    check("breaks after a pause and keeps a name whole", wrap_px("甲乙，丙丁戊己阿華", lambda c: 12, 84, ("阿華",)),
          ["甲乙，", "丙丁戊己阿華"])

    # every line, with the longest and widest words, stays in the bubble (every character as wide as the font)
    wide = {"name": "龘" * 20, "job": "W" * 40, "boss": "龘" * 20, "off": "23:59", "style": "micro"}
    def outside(cv):
        return any(any(cv.px[y * W * 3:(y * W + X0) * 3]) or any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3])
                   for y in range(H))
    f = Fake()
    spy = Spy()
    a = sample_app(f, spy, options=wide)
    a.rev = 98
    check("long words are cut", (a.opts["name"], a.opts["job"]), ("龘" * 6 + "…", "W" * 16 + "…"))
    bad, most = [], 0
    for table, group, i, s in all_lines():
        if table is JOB_LINES:
            zh = a.fill(s)
        else:
            zh = a.fill(table[group][i])
        rows = wrap_px(zh, a.width_of, TEXT_W, (a.opts["name"], a.opts["job"], a.opts["boss"]))
        most = max(most, len(rows))
        if "".join(rows).replace(" ", "") != zh.replace(" ", "") or "{" in zh:
            bad.append(("lost text", zh))
        if any(sum(a.width_of(c) for c in r) > TEXT_W for r in rows):
            bad.append(("too wide", zh))
    check("all lines wrap", bad[:3], [])
    check("three pages at most", most <= 3 * ROWS, True)
    check("a row of text fits under the last line", 44 + 2 * 14 + len(TailWords(cjk_table(CJK_GLYPHS))("功", "X", 12)[2]) <= H, True)
    a.say("kpi", index_of(a, "kpi", "{b}的"))
    a.stress, a.off_day = 100, f.when.date().isoformat()          # even boiling over waits for the last page
    seen = []
    for _ in range(2 * PAGE_S):
        s = a.snapshot()
        seen.append(tuple(s["lines"]))
        if outside(render(s)):
            bad.append("outside")
        f.pass_time(1)
        a.last_key = int(f.t)
    check("a long line has a second page", (len(set(seen)), a.line["cat"], bad[:1]), (2, "kpi", []))
    check("the name in the header is cut to fit", a.label("龘" * 9, "B", 12)[1] <= HUD_W, True)

    # the player's words are used
    f = Fake()
    a = sample_app(f, Spy(), options={"name": "阿華", "job": "護理師", "boss": "護理長", "off": "17:00", "style": "smile"})
    a.say("praise", index_of(a, "praise", "{n}是我"))
    check("name and job", a.line["zh"], "阿華是我最信任的護理師。")
    a.say("kpi", index_of(a, "kpi", "{b}的"))
    check("boss title", a.line["zh"], "護理長的KPI，就是阿華的KPI。")
    b = sample_app(Fake(), Spy(), options={"name": "王老師", "job": "老師"})
    c = sample_app(Fake(), Spy(), options={"name": "Amy", "job": "Dev"})
    check("title and name read well together", (b.fill("{j}{n}，"), c.fill("{j}{n}，")), ("王老師，", "Dev Amy，"))
    class Narrow(Spy):                                    # digits as narrow as they really are
        def raster(self, s, px):
            w = sum(px // 2 if c.isascii() else px for c in s)
            return w, tuple("f" * w for _ in range(px + 1))
    c = sample_app(Fake(), Narrow())
    c.pile = 9999
    check("a huge pile is not cut", c.snapshot()["pile"][1], 4 * 5 + 11)
    check("job lines follow the job", a.pool("job"), JOB_LINES["nurse"])
    check("chosen personality", (a.style, a.pool("style") is STYLE_LINES["smile"]), ("smile", True))

    # a session: title card, yes boss, deadlines, slacking, stress
    f, writes = Fake(), []
    a = sample_app(f, Spy(), writes=writes)
    s = a.snapshot()
    check("title card first", (s["view"], len(s["lines"])), ("intro", 3))
    f.pass_time(INTRO_S); s = a.snapshot()
    check("then hello", (s["view"], a.line["cat"]), ("talk", "greet"))
    pile = a.pile
    a.on_key("F13"); s = a.snapshot()
    check("yes boss", (s["view"], a.yes, a.pile), ("reply", 1, pile))
    f.pass_time(2); a.snapshot()
    check("and he has more", (a.line["cat"], a.pile), ("ok", pile + 1))
    a.say("urgent"); a.deadline = int(f.t) + 3
    check("a countdown", a.snapshot()["timer"], "0:03")
    f.pass_time(3); s = a.snapshot()
    check("time is up", (a.line["cat"], s["timer"], s["face"]), ("late", "", "angry"))
    a.say("urgent"); a.on_key("F13"); a.on_key("F13")
    check("handed in, then revised; a second tap does not wait", (a.line["cat"], a.deadline, a.rev), ("submit", None, 1))
    a.on_key("F15"); f.pass_time(2); a.snapshot()
    check("asking to leave", a.line["cat"], "leave")
    a.say("urgent"); a.deadline = int(f.t) + 30
    a.on_key("F14")
    f.pass_time(100); s = a.snapshot()
    check("boss key shows the sheet and stops the clock", (s["view"], a.line["cat"]), ("sheet", "urgent"))
    a.on_key("F14")
    check("back where we were", (a.snapshot()["timer"], a.line["cat"]), ("0:30", "urgent"))
    a.on_key("F14"); a.on_key("F13")
    check("INS leaves the sheet without a reply", (a.paused_at, a.reply), (None, None))
    a.deadline, a.stress = None, 30
    f.pass_time(SLACK_S); a.snapshot()
    check("caught doing nothing", a.line["cat"], "slack")
    a.line["at"] = int(f.t); f.n += 80; f.pass_time(1); a.snapshot()
    check("typing is noticed", ("busy" in a.weights(f.now()), a.last_key), (True, int(f.t)))
    a.stress = 100; f.pass_time(5); a.line["at"] = int(f.t) - PAGE_S; a.snapshot()
    check("stress boils over and falls back", (a.line["cat"], a.stress), ("stress", 30))
    check("only numbers are saved", sorted(writes[-1]), ["day", "pile", "rev", "yes"])
    a.stop()
    check("saved on exit", (writes[-1]["yes"], a.dirty), (a.yes, False))
    b = sample_app(Fake(), Spy(), saved=writes[-1])
    check("the pile survives a restart", (b.pile, b.yes), (a.pile, a.yes))
    b = sample_app(Fake((2026, 10, 8, 9, 0)), Spy(), saved=writes[-1])
    check("a new day starts small", (b.pile, b.yes, b.rev), (3, 0, 0))
    a = App(persist=False, rng=random.Random(1))
    a.on_key("F13"); a.stop()
    check("persist=False reads no settings", (a.opts["name"], a.opts["boss"]), (DEFAULTS["name"], DEFAULTS["boss"]))

    # the clock: off-work, weekend, late night
    a = sample_app(Fake((2026, 10, 10, 9, 0)), Spy())
    a.on_key("F13")
    check("a weekend starts with a weekend message", a.line["cat"], "weekend")
    f = Fake((2026, 10, 7, 17, 59))
    a = sample_app(f, Spy())
    f.pass_time(INTRO_S); a.snapshot()
    check("not yet", a.line["cat"], "greet")
    check("nearly", "offsoon" in a.weights(f.now()), True)
    f.pass_time(60); a.snapshot()
    check("stopped at the door", (a.line["cat"], a.snapshot()["face"]), ("offwork", "stop"))
    a.say("today"); f.pass_time(4); a.last_key = int(f.t); a.snapshot()
    check("only once a day by itself", a.line["cat"], "today")
    check("saturday", "weekend" in a.weights(datetime.datetime(2026, 10, 10, 19, 0)), True)
    check("no off-work at weekends", "offwork" in a.weights(datetime.datetime(2026, 10, 10, 19, 0)), False)
    check("late", "night" in a.weights(datetime.datetime(2026, 10, 7, 23, 0)), True)
    opts = dict(SAMPLE)
    a = sample_app(f, Spy(), options=opts)
    opts.update(name="阿美", style="meet")
    f.pass_time(OPT_EVERY); a.snapshot()
    check("a change on the store page applies", (a.opts["name"], a.style), ("阿美", "meet"))

    # an hour untouched and an hour busy: never stuck, and at most one new picture a second
    f = Fake()
    a = sample_app(f, Spy())
    last, changes, kinds, fast = None, {}, set(), []
    for step in range(12000):
        f.pass_time(0.25)
        if step % 4 == 0 and step > 6000:
            f.n += 5
        s = a.snapshot()
        if s != last:
            changes[int(f.t)] = changes.get(int(f.t), 0) + 1
            last = s
        kinds.add(a.line["cat"] if a.line else "intro")
    fast = [t for t, n in changes.items() if n > 1]
    check("at most once a second", fast[:3], [])
    check("he keeps talking", (len(changes) > 300, sorted({"urgent", "slack", "busy", "stress", "late"} - kinds)), (True, []))
    check("the pile only grows", a.pile > 100, True)

    # midnight, the evening, repeats, hostile files
    f = Fake((2026, 10, 7, 23, 58))
    a = sample_app(f, Spy())
    a.on_key("F13")
    check("opening late at night", a.line["cat"], "night")
    f.when = f.when.replace(hour=12)
    check("noon is not after work", a.leaving(f.when), False)
    opts = dict(SAMPLE, off="00:00")
    b = sample_app(Fake((2026, 10, 7, 12, 0)), Spy(), options=opts)
    check("midnight off-work: noon is work, 00:30 is not",
          (b.leaving(b.clock()), b.leaving(datetime.datetime(2026, 10, 8, 0, 30))), (False, True))
    f = Fake((2026, 10, 7, 23, 59))
    a = sample_app(f, Spy())
    a.off_day = a.shift(f.when)
    f.pass_time(120)
    check("the same evening after midnight", (a.shift(f.when) == a.off_day, a.leaving(f.when)), (True, True))
    a = sample_app(Fake(), Spy())
    for cat in ("stress", "offsoon", "style", "job"):
        said = [a.pick(cat) for _ in range(20 * len(a.pool(cat)))]
        near = min(i - said.index(x, i - len(a.pool(cat))) for i, x in enumerate(said) if x in said[max(0, i - 40):i] and
                   x in said[max(0, i - len(a.pool(cat))):i])
        check("no quick repeat of " + cat, near > len(a.pool(cat)) // 3, True)
    def broken(defaults):
        raise RecursionError("nested file")
    a = App(persist=False, rng=random.Random(1), options=broken, load=broken, text=Spy())
    check("a broken file starts from the defaults", (a.opts["name"], a.pile), (DEFAULTS["name"], 3))
    a = sample_app(Fake(), Spy(), saved={"day": "2026-10-07", "pile": 10 ** 40, "yes": -4, "rev": 10 ** 40})
    check("silly numbers are clamped", (a.pile, a.yes, a.rev), (PILE_MAX, 0, REV_MAX))

    # every face and screen draws inside the safe area, also without the Chinese font
    for text in (cjk_table(CJK_GLYPHS), None):
        f = Fake()
        a = sample_app(f, text)
        a.words.ready = True
        snaps = [a.snapshot()]
        a.say("greet"); snaps.append(a.snapshot())
        a.on_key("F13"); snaps.append(a.snapshot())
        a.on_key("F14"); snaps.append(a.snapshot())
        for face in TINT:
            for style in STYLES:
                snaps.append(dict(snaps[1], face=face, style=style, open=True, timer="2:30", stress=100, dim=style == "micro"))
        check("inside the safe area", sum(outside(render(s)) for s in snaps), 0)
    check("previews", [n for n, _ in previews()], ["1_urgent.png", "2_off_work.png", "3_boss_key.png"])
    frames = demo()
    check("demo length", 16 <= len(frames) <= 32, True)
    check("every demo frame differs from the one before", [i for i in range(1, len(frames)) if frames[i] == frames[i - 1]], [])
    table = cjk_table(CJK_GLYPHS).t
    check("every character of the samples has a glyph",
          sorted({(px, c) for px, s in glyph_texts() for c in s if c not in table.get(str(px), {})})[:5], [])
    print("boss sim:", "ok" if ok else "FAILED")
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
