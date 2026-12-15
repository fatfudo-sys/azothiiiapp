"""ROG AZOTH II Omni Moods -- OMNI's helmet, big, with a face that follows how you type.

The whole screen is OMNI's round head (like the real mascot: a metal sphere, a bezel ring round a black round screen,
tilted red ear pods, a tab on top, dark cups at the sides), his face screen shows one of 32 named
expressions (READY TO ROCK, CHILLED OUT, IN LOVE ...) and the name is written small at the bottom. His ear pods flash
red for a moment whenever the face changes. In AUTO mode the face reacts to your typing speed, to pauses, to
Backspace storms, to the time of day and to the top of the hour; in MANUAL mode you choose.
Your typing is only counted (how many presses, how many Backspaces): which keys, and what you write, is never
looked at, kept or saved. Nothing you type is swallowed.
Keys (only INS chords and F keys are taken, normal typing is untouched):
  INS or INS+RIGHT next face   INS+LEFT previous   INS+UP / INS+DOWN next / previous group   INS+SPACE random face
  INS+ENTER AUTO <-> MANUAL (also lets go of a pinned face)   INS+BACKSPACE gallery of 6 faces at a time
  gallery: INS+LEFT / RIGHT / UP / DOWN choose, INS pin the chosen face (AUTO pauses), INS+BACKSPACE leave,
  INS+ENTER unpin and leave   INS+ESC or F12 quit
  spare keys: F9 = INS   F8 = INS+RIGHT   F10 = INS+ENTER   F11 = INS+BACKSPACE
Settings (store page, options): mode, sensitivity, random fun faces and how often, a pinned face.
ROG and OMNI belong to ASUS; this is a fan-made tool.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, collections, datetime, json, math, os, queue, random, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "omnimood"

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
# ---------------------------------------------------------------- faces (24x16 screen on OMNI's helmet)
PAL = {"r": (255, 70, 50), "y": (255, 225, 70), "k": (255, 120, 180), "p": (130, 90, 210), "g": (150, 150, 165),
       "w": (255, 255, 255), "+": (80, 220, 255), "G": (80, 255, 120), "o": (255, 150, 40)}
MAINC = {"W": (255, 255, 255), "P": (255, 120, 180), "G": (80, 255, 120), "Y": (255, 225, 70), "R": (255, 70, 60),
         "C": (80, 220, 255), "O": (255, 150, 40), "V": (170, 110, 255), "B": (90, 150, 255)}
EYES = {
    "serious": [".....", "##...", ".###.", "..###", "....."],
    "angry": ["##...", "###..", ".###.", "..###", "....."],
    "sad": [".....", "..###", ".###.", "##...", "....."],
    "line": [".....", ".....", "#####", ".....", "....."],
    "dot": [".....", ".###.", ".###.", ".###.", "....."],
    "big": [".###.", "#####", "#####", "#####", ".###."],
    "happy": [".....", ".###.", "#...#", ".....", "....."],
    "smile": [".....", "#...#", ".###.", ".....", "....."],
    "heart": [".#.#.", "#####", "#####", ".###.", "..#.."],
    "star": ["#.#.#", ".###.", "#####", ".###.", "#.#.#"],
    "dollar": [".###.", "#.#..", ".###.", "..#.#", ".###."],
    "dead": ["#...#", ".#.#.", "..#..", ".#.#.", "#...#"],
    "dizzy": [".###.", "#...#", "#.#.#", "#.###", ".###."],
    "cry": [".....", ".....", "#####", "..+..", "..+.."],
    "shock": ["#####", "#...#", "#.#.#", "#...#", "#####"],
    "sleepy": [".....", ".....", "#####", "#####", "....."],
    "tired": [".....", ".###.", ".###.", ".....", "ppppp"],
    "shades": ["ggggg", "gwggg", "ggggg", ".ggg.", "....."],
}
MOUTHS = {
    "flat": ["#####"], "tiny": ["###"],
    "smile": ["#...#", ".###."],
    "grin": ["#######", ".#####.", "..###.."],
    "teeth": ["#######", "#.#.#.#", "#######"],
    "sad": [".###.", "#...#"],
    "o": [".##.", "#..#", "#..#", ".##."],
    "oh": [".##.", "#..#", ".##."],
    "tongue": ["#######", "..kkk.."],
    "smirk": ["...###", "###..."],
    "wavy": ["#.#.#.#", ".#.#.#."],
    "cat": ["#.#.#", ".#.#."],
    "kiss": [".k.k.", "kkkkk", ".kkk.", "..k.."],
    "drool": ["#...#", ".###.", "..+..", "..+.."],
    "yawn": [".###.", "#...#", "#...#", "#...#", ".###."],
    "scream": ["#######", "#.....#", "#.....#", "#######"],
}
PINK2 = (255, 110, 150)
G3 = {"?": "111001010000010", "!": "010010010000010", "$": "011110010011110"}

def _g3(p, ch, x, y, c):
    for i, b in enumerate(G3[ch]):
        if b == "1":
            p(x + i % 3, y + i // 3, c)

def _plus(p, x, y, c):
    for dx, dy in ((1, 0), (0, 1), (1, 1), (2, 1), (1, 2)):
        p(x + dx, y + dy, c)

def _pts(color, pts):
    return lambda p: [p(x, y, color) for x, y in pts]

EXTRAS = {
    "blush": lambda p: [p(x, y, PINK2) for x in (1, 2, 3, 20, 21, 22) for y in (8, 9)],
    "sweat": _pts((80, 220, 255), [(1, 0), (1, 1), (0, 2), (1, 2), (2, 2), (0, 3), (1, 3), (2, 3), (1, 4)]),
    "vein": _pts((255, 70, 60), [(21, 0), (23, 0), (22, 1), (21, 2), (23, 2)]),
    "zzz": _pts((200, 200, 255), [(21, 0), (22, 0), (23, 0), (22, 1), (21, 2), (22, 2), (23, 2)]),
    "hearts": lambda p: [p(x + ox, y, (255, 120, 180)) for ox in (0, 21)
                         for x, y in ((0, 0), (2, 0), (0, 1), (1, 1), (2, 1), (1, 2))],
    "note": _pts((255, 225, 70), [(23, 0), (23, 1), (23, 2), (23, 3), (22, 3), (22, 4), (21, 4), (21, 3)]),
    "ques": lambda p: _g3(p, "?", 21, 0, (255, 225, 70)),
    "excl": lambda p: _g3(p, "!", 21, 0, (255, 80, 60)),
    "tears": _pts((80, 220, 255), [(3, 8), (3, 9), (3, 10), (3, 11), (20, 8), (20, 9), (20, 10), (20, 11)]),
    "bridge": lambda p: [p(x, 4, (150, 150, 165)) for x in range(8, 16)],
    "flame": lambda p: [p(10 + x, y, (255, 225, 70) if ch == "y" else (255, 80, 40))
                        for y, row in enumerate(("..r..", ".rrr.", "rryrr", ".rrr.")) for x, ch in enumerate(row)
                        if ch != "."],
    "gloom": _pts((90, 90, 220), [(9, 0), (9, 1), (9, 2), (12, 0), (12, 1), (12, 2), (12, 3), (15, 0), (15, 1), (15, 2)]),
    "dollars": lambda p: (_g3(p, "$", 21, 0, (80, 255, 120)), _g3(p, "$", 0, 0, (80, 255, 120))),
    "stars": lambda p: [_plus(p, x, 0, (255, 225, 70)) for x in (0, 10, 21)],
    "spark": lambda p: [_plus(p, x, 0, (255, 225, 70)) for x in (0, 21)],
    "snow": _pts((230, 240, 255), [(1, 1), (22, 2), (3, 13), (20, 12), (11, 0), (8, 14), (15, 14)]),
}

# name | eyes (left,right) | mouth | extras | colour | mood category | words that show it
EXPR_SRC = """
normal|serious|flat||W|calm|
happy|happy|smile|blush|W|joy|HAPPY,JOY,SMILE,FUN,YAY
laugh|happy|grin||W|joy|LOL,HAHA,LMAO,ROFL
love|heart|smile|hearts|P|love|LOVE,LUV,ILU
hate|angry|teeth|vein|R|anger|HATE,GRR,DISLIKE
money|dollar|grin|dollars|G|money|MONEY,CASH,RICH,COIN
sleep|sleepy|flat|zzz|W|sleep|SLEEP,ZZZ,NAP,BED
cry|cry|sad|tears|W|sad|CRY,TEAR,SOB
wow|shock|o|excl|W|surprise|WOW,OMG,WHOA
dizzy|dizzy|wavy|stars|Y|tired|DIZZY,SPIN
dead|dead|flat||W|tired|DEAD,RIP,DIE
cool|shades|smirk|bridge|W|cool|COOL,SWAG,BOSS
angry|angry|scream|vein,flame|R|anger|ANGRY,RAGE,MAD
think|dot|flat|ques|W|brain|THINK,HMM,WHY
wink|dot,happy|tongue||W|joy|WINK,TEASE
kiss|smile|kiss|hearts|P|love|KISS,MUA,XOXO
shy|smile|tiny|blush|P|love|SHY,BLUSH,CUTE
nervous|dot|wavy|sweat|W|stress|NERVOUS,PANIC,SWEAT
starry|star|grin|spark|Y|joy|STAR,SHINE
gg|happy|grin|spark|Y|gamer|GG,WP,GLHF
win|star|grin|stars|Y|gamer|WIN,VICTORY,CHAMP
lose|cry|sad|gloom|C|sad|LOSE,LOSS,DEFEAT
noob|dot|flat|ques|W|stress|NOOB,NEWBIE
carry|shades|grin|flame|Y|gamer|CARRY,MVP
headshot|serious|smirk|spark|R|gamer|HEADSHOT,AIM,SNIPE
ace|star|teeth|flame|Y|gamer|ACE,PENTA
clutch|serious|flat|flame|O|gamer|CLUTCH,FOCUS
lag|dizzy|wavy|sweat|C|stress|LAG,PING,DISCONNECT
pro|shades|smile|spark|W|gamer|PRO,ELITE
faker|serious|smirk|flame|R|gamer|FAKER,UNKILLABLE
rog|serious|grin|flame|R|gamer|ROG,REPUBLIC,OMNI
razer|angry|teeth|vein|G|anger|RAZER,SNAKE
logi|angry|flat|vein|C|anger|LOGI,LOGITECH
steel|serious|flat||C|calm|STEELSERIES,STEEL
corsair|serious|smirk||Y|calm|CORSAIR,PIRATE
hyperx|angry|smirk|vein|R|anger|HYPERX
buff|big|grin|flame|O|gamer|BUFF,POWER,STRONG
nerf|sad|wavy|gloom|C|sad|NERF,WEAK
tilt|angry|wavy|vein,sweat|R|anger|TILT,TOXIC
afk|sleepy|flat|zzz|W|sleep|AFK,IDLE
rush|serious|grin|flame|O|gamer|RUSH,GANK,FIGHT
hungry|dot|drool||W|hungry|HUNGRY,FOOD,EAT
pizza|heart|drool|hearts|O|hungry|PIZZA,BURGER,FRIES
boba|happy|smile|hearts|P|hungry|BOBA,TEA,MILK
ramen|happy|grin|spark|O|hungry|RAMEN,NOODLE,SUSHI
cake|star|smile|hearts|P|joy|CAKE,SWEET,CANDY
coffee|big|flat|spark|O|brain|COFFEE,CAFE
beer|smile|smirk|blush|Y|joy|BEER,CHEERS
full|smile|flat||W|calm|FULL,BURP
sick|dizzy|sad|sweat|G|tired|SICK,FLU,ILL
cold|dot|wavy|snow|C|tired|COLD,FREEZE,SNOW
hot|dizzy|o|sweat,flame|R|tired|HOT,FIRE,BURN
rain|sad|flat|gloom|C|sad|RAIN,STORM,CLOUD
sunny|shades|smile|spark|Y|joy|SUN,SUNNY,BEACH
tired|tired|flat||W|tired|TIRED,EXHAUSTED
yawn|sleepy|yawn|zzz|W|sleep|YAWN,SLEEPY
lazy|sleepy|smirk||W|sleep|LAZY,CHILL
bored|line|flat||W|calm|BORED,MEH,BLAH
busy|serious|flat|sweat|W|brain|BUSY,WORK,JOB
study|dot|flat|ques|W|brain|STUDY,LEARN,BOOK
genius|star|smirk|spark|Y|brain|GENIUS,SMART,BRAIN
idea|big|smile|excl|Y|brain|IDEA,LIGHT,EUREKA
sorry|cry|tiny|tears|W|sad|SORRY,FORGIVE
thanks|smile|smile|hearts|P|love|THANKS,THX
hello|happy|smile||W|joy|HELLO,HEY,YOYO
bye|smile|smile||W|calm|BYE,SEEYA,CYA
yes|happy|grin||G|joy|YES,YEP,SURE
nope|line|flat||R|calm|NOPE,NAH,NEVER
oops|shock|wavy|sweat|W|stress|OOPS,WHOOPS,MISTAKE
what|shock|o|ques|W|surprise|WHAT,HUH
wtf|shock|scream|excl|R|anger|WTF,WTH
please|cry|smile|tears|W|sad|PLEASE,PLS,BEG
nice|happy|smile|spark|G|joy|NICE,GOOD,GREAT
bad|angry|sad||R|sad|BAD,AWFUL,TERRIBLE
evil|angry|grin|flame|V|dark|EVIL,DARK,VILLAIN
devil|angry|grin|flame|R|dark|DEVIL,IMP,DEMON
angel|smile|smile|spark|Y|love|ANGEL,HEAVEN,HALO
ghost|dot|o|gloom|V|tired|GHOST,BOO,SPOOK
alien|big|flat|stars|G|calm|ALIEN,UFO,SPACE
robot|serious|flat||C|calm|ROBOT,BEEP,CYBORG
cat|dot|cat||W|joy|CAT,MEOW,KITTY
dog|happy|tongue||W|joy|DOG,WOOF,PUPPY
duck|dot|tiny||Y|joy|DUCK,QUACK
panda|dot|cat||W|joy|PANDA,BEAR
fish|dot|oh||C|calm|FISH,SEA
pig|dot|tiny|blush|P|joy|PIG,OINK
bunny|dot|cat|blush|P|joy|BUNNY,RABBIT
fox|serious|smirk||O|cool|FOX,TRICK
shark|angry|teeth||C|anger|SHARK,BITE
dragon|angry|teeth|flame|G|gamer|DRAGON,DINO
jump|happy|grin||W|joy|JUMP,HOP,DANCE
run|serious|oh|sweat|W|train|RUN,SPRINT,JOG
gym|angry|teeth|sweat|O|train|GYM,LIFT,TRAIN
punch|angry|scream|vein|R|anger|PUNCH,KICK,HIT
music|happy|smile|note|P|joy|MUSIC,SONG,SING
dj|shades|grin|note|P|cool|DJ,BEAT,DISCO
movie|big|oh|spark|W|joy|MOVIE,FILM,TV
shop|dollar|smile|dollars|G|money|SHOP,BUY,SALE
broke|cry|sad|dollars|G|sad|BROKE,POOR,DEBT
bank|dollar|smile|spark|G|money|BANK,SAVE,PRIZE
vip|shades|grin|dollars|Y|money|VIP,LUXURY,GOLD
gift|star|smile|hearts|P|joy|GIFT,PRESENT
lucky|star|grin|stars|Y|joy|LUCKY,LUCK,CLOVER
sad|sad|sad||W|sad|SAD,BLUE,LONELY
miss|sad|tiny|hearts|P|love|MISS,MISSU
hug|smile|smile|hearts|P|love|HUG,CUDDLE
date|heart|smile|blush|P|love|DATE,CRUSH,ROMANCE
jealous|angry|sad|vein|G|anger|JEALOUS,ENVY
proud|star|smirk|spark|Y|joy|PROUD,HERO
brave|serious|smirk|flame|O|gamer|BRAVE,COURAGE
scared|shock|wavy|sweat|C|stress|SCARED,FEAR,HORROR
stress|dizzy|teeth|sweat,vein|R|stress|STRESS,DEADLINE,EXAM
relax|smile|smile||W|calm|SPA,ZEN,PEACE,RELAX
pray|smile|tiny|spark|Y|calm|PRAY,WISH,HOPE
cheer|happy|grin|stars|Y|joy|CHEER,HOORAY,PARTY
smug|serious|smirk||W|cool|SMUG,EZ,EASY
salty|angry|flat|sweat|C|anger|SALTY,BM
error|dead|wavy||R|tired|ERROR,BUG,CRASH
loading|dizzy|flat||W|calm|LOADING,WAIT
virus|dizzy|scream|gloom|G|tired|VIRUS
hack|serious|grin|flame|G|dark|HACKER,CHEAT
queen|shades|smile|hearts,spark|P|love|QUEEN,KING,CROWN
ending|smile|tiny|stars|Y|calm|ENDING,FINISH
"""

def parse_expr(src):
    """The table above -> ({face name: face}, {word: face name})."""
    expr, kw = {}, {}
    for line in src.strip().splitlines():
        n, eyes, mouth, ex, col, cat, kws = line.split("|")
        left, _, right = eyes.partition(",")
        expr[n] = dict(eyes=(left, right or left), mouth=mouth, extras=[x for x in ex.split(",") if x], col=col, cat=cat)
        for k in [k for k in kws.split(",") if k]:
            kw.setdefault(k, n)
    return expr, kw

EXPR, KW = parse_expr(EXPR_SRC)
MAXKW = max(len(k) for k in KW)

# ---- more looks for Omni Moods. They live only in EXPR_ALL: EXPR, KW and the rows above are what the game uses.
PAL.update({"d": (34, 38, 56), "e": (130, 145, 190), "z": (200, 200, 255)})
EYES.update({
    # Ready to Rock: a stern brow over a small bar on each side; the right brow is raised one step higher.
    "rock_l": [".......", "##.....", ".###...", "...###.", ".......", ".#####.", ".#####."],
    "rock_r": ["##.....", ".###...", "...###.", ".......", ".......", ".#####.", ".#####."],
    # sunglasses: a frame, a dark lens and a glint (the bridge and the arms are the "shades2" extra)
    "lens": ["########", "#dddewd#", "#ddewdd#", "#dewddd#", "#dddddd#", ".######."],
    "heart2": [".##.##.", "#######", "#######", ".#####.", "..###..", "...#..."],
    "dot2": [".###.", "#w###", "#####", "#####", ".###."],
    "gt": ["#....", ".##..", "..###", ".##..", "#...."],
    "brow_dot": ["#####", ".....", ".###.", ".###.", "....."],
    "sq": ["#####", "#w###", "#####", "#####", "....."],
    "closed": [".....", ".....", ".....", ".....", "#####", "#####"],
    "specs": [".#####.", "#.....#", "#.###.#", "#.###.#", "#.###.#", "#.....#", ".#####."],
    "oval": [".##.", "####", "####", "####", ".##."],
    "almond": [".......", "###....", ".#####.", "..#####", "...###."],
})
MOUTHS.update({
    "rock": ["........#", "#......#.", ".######.."],
    "mini": ["#.#", ".#."],
    "grill": ["#.#.#.#.#"],
    "bar": ["#########", "#.###...#", "#########"],
})
MOUTH_Y = {"rock": 10, "mini": 11, "bar": 10}

def _rows(p, rows, x, y, col=None):
    """A little picture for EXTRAS: letters from PAL (or `col` for '#'), '.' is empty."""
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch != ".":
                p(x + i, y + j, col if (ch == "#" and col) else PAL.get(ch, col))

EXTRAS.update({
    "shades2": lambda p: [p(x, y, (255, 255, 255)) for x, y in ((11, 3), (12, 3), (1, 3), (2, 3), (21, 3), (22, 3))],
    "heart1": lambda p: _rows(p, ["k.k", "kkk", ".k."], 21, 0),
    "confetti": lambda p: [p(x, y, PAL[c]) for x, y, c in (
        (1, 1, "r"), (5, 0, "y"), (9, 1, "+"), (12, 0, "k"), (15, 1, "G"), (19, 0, "o"), (22, 1, "+"), (0, 6, "y"),
        (23, 7, "k"), (1, 11, "G"), (22, 12, "r"), (3, 14, "+"), (8, 15, "y"), (14, 14, "k"), (20, 15, "G"))],
    "leds": lambda p: [p(x, 0, PAL[c]) for x, c in ((9, "r"), (11, "y"), (13, "G"), (15, "+"))],
    "matrix": lambda p: [p(x, y, (40 + 30 * ((x + y) % 3), 255 - 70 * ((x + y) % 3), 90)) for x in (0, 1, 22, 23)
                         for y in range(0, 16) if (y + x * 2) % 3],
    "spin": lambda p: [p(x, y, c) for x, y, c in ((9, 0, (90, 90, 90)), (12, 0, (160, 160, 160)), (15, 0, (255, 255, 255)))],
    "zzz2": lambda p: (_rows(p, ["#####", "...#.", "..#..", ".#...", "#####"], 19, 0, PAL["z"]),
                       _rows(p, ["###", "..#", "###"], 14, 0, PAL["z"])),
    "drop": lambda p: _rows(p, [".+.", "+++", "+++", ".+."], 0, 0),
    "specs2": lambda p: [p(x, 5, (255, 255, 255)) for x in (10, 11, 12, 13)],
    "whisk": lambda p: [p(x, y, (200, 200, 210)) for x, y in ((0, 9), (1, 9), (0, 11), (1, 11), (22, 9), (23, 9),
                                                              (22, 11), (23, 11))],
    "ears": lambda p: (_rows(p, ["#..", "##.", "###"], 0, 0, (200, 200, 210)),
                       _rows(p, ["..#", ".##", "###"], 21, 0, (200, 200, 210))),
    "wisp": lambda p: [p(x, y, PAL["p"]) for x, y in ((1, 9), (2, 10), (1, 11), (2, 12), (22, 9), (21, 10), (22, 11),
                                                      (21, 12), (11, 15), (12, 14), (13, 15))],
})

MOOD_SRC = """
ready_to_rock|rock_l,rock_r|rock||W|cool|
chilled_out|lens|tiny|shades2|W|cool|
brave2|rock_l|smile|spark|O|cool|
in_love|heart2|mini||W|love|
thanks2|happy|smile|blush,spark|P|love|
hug2|smile|smile|blush,hearts|P|love|
crush|dot2|mini|blush,heart1|P|love|
party_time|happy|grin|confetti|Y|joy|
giggles|gt|grin|blush|W|joy|
focused|brow_dot|flat||C|calm|
study2|specs|mini|specs2,ques|W|brain|
hacking|serious|smirk|matrix|G|dark|
loading2|dot|bar|spin|W|calm|
sleepy2|closed|flat|zzz2|W|sleep|
yawn2|closed|yawn||W|sleep|
stressed2|dizzy|teeth|drop,vein|R|stress|
oops2|dot|wavy|drop|W|stress|
salty2|angry|flat|drop|C|anger|
scared2|shock|wavy|drop|C|stress|
ghost2|oval|o|wisp|V|tired|
alien2|almond|tiny||G|calm|
robot2|sq|grill|leds|C|calm|
cat2|dot2|cat|whisk,ears|W|joy|
"""
EXPR_ALL = dict(EXPR)
EXPR_ALL.update(parse_expr(MOOD_SRC)[0])

def bitmap(cv, rows, x, y, main, mirror=False):
    """Rows of characters as pixels: '#' in the main colour, other letters from PAL, '.' transparent."""
    for r, row in enumerate(rows):
        if mirror:
            row = row[::-1]
        for k, ch in enumerate(row):
            if ch != ".":
                cv.pset(x + k, y + r, main if ch == "#" else PAL.get(ch, main))

def ellipse(cv, cx, cy, rx, ry, colorfn):
    for y in range(int(cy - ry), int(cy + ry) + 1):
        dy = (y - cy) / ry
        if abs(dy) > 1:
            continue
        hw = rx * math.sqrt(1 - dy * dy)
        for x in range(int(round(cx - hw)), int(round(cx + hw)) + 1):
            cv.pset(x, y, colorfn(x, y))

def draw_face(cv, fx, fy, name):
    e = EXPR_ALL.get(name, EXPR["normal"])
    main = MAINC[e["col"]]
    cv.rect(fx, fy, 24, 16, SCREEN_BG)
    right = EYES[e["eyes"][1]]
    bitmap(cv, EYES[e["eyes"][0]], fx + 3, fy + 2, main)
    bitmap(cv, right, fx + 21 - len(right[0]), fy + 2, main, mirror=True)       # (16 for the 5 wide eyes of the game)
    m = MOUTHS.get(e["mouth"])
    if m:
        bitmap(cv, m, fx + (24 - len(m[0])) // 2, fy + MOUTH_Y.get(e["mouth"], 10), main)
    for x in e["extras"]:
        EXTRAS[x](lambda px, py, c: cv.pset(fx + px, fy + py, c))

# ---------------------------------------------------------------- OMNI and his rivals (pixel sprites)
HELM, HELM_HI, HELM_SH, HELM_DK = (205, 205, 215), (240, 240, 248), (150, 150, 165), (95, 75, 120)
HOOD, HOOD_SH, HOOD_HI = (205, 35, 40), (140, 20, 30), (235, 70, 70)
GLOVE, LEG, BOOT, BOOT_SH = (55, 55, 65), (70, 70, 85), (190, 190, 200), (110, 110, 125)
SCREEN_BG, ROGRED = (8, 8, 12), (220, 50, 50)

def draw_omni(cv, ox, oy, face):
    """OMNI, 44 x 57 pixels, top-left at (ox, oy)."""
    cx = ox + 22
    for sx in (0, 35):                                     # ear pods
        cv.rect(ox + sx, oy + 3, 9, 6, HELM)
        cv.rect(ox + sx + 2, oy + 5, 5, 2, ROGRED)
        cv.rect(ox + sx, oy + 8, 9, 1, HELM_DK)

    def hc(x, y):
        if x >= cx + 15 or (x >= cx + 11 and y > oy + 24):
            return HELM_DK
        if x >= cx + 11 or y >= oy + 29:
            return HELM_SH
        if y < oy + 8 and x < cx - 4:
            return HELM_HI
        return HELM
    ellipse(cv, cx, oy + 17, 21, 16, hc)
    cv.rect(cx - 6, oy + 3, 3, 1, ROGRED)
    cv.rect(cx + 3, oy + 3, 3, 1, ROGRED)
    cv.rect(ox + 9, oy + 8, 26, 20, SCREEN_BG)             # face screen
    cv.rect(ox + 8, oy + 9, 28, 18, SCREEN_BG)
    draw_face(cv, ox + 10, oy + 10, face)
    ellipse(cv, cx, oy + 33, 17, 3, lambda x, y: HOOD_SH)  # hood collar
    for y in range(oy + 32, oy + 48):                      # hoodie
        hw = 12 + int((y - (oy + 32)) * 0.35)
        for x in range(cx - hw, cx + hw + 1):
            cv.pset(x, y, HOOD_SH if (x > cx + hw - 4 or y > oy + 45) else HOOD)
    for sx in (-18, 14):                                   # sleeves + gloves
        cv.rect(cx + sx, oy + 35, 5, 12, HOOD)
        cv.rect(cx + sx + (4 if sx > 0 else 0), oy + 35, 1, 12, HOOD_SH)
        cv.rect(cx + sx, oy + 47, 5, 4, GLOVE)
    cv.rect(cx - 7, oy + 41, 14, 4, HOOD_SH)               # pocket
    cv.rect(cx - 6, oy + 41, 12, 1, HOOD_HI)
    cv.rect(cx - 5, oy + 36, 10, 1, WHITE)                 # logo
    cv.rect(cx - 4, oy + 38, 8, 1, WHITE)
    cv.rect(cx - 3, oy + 39, 3, 1, WHITE)
    for sx in (-3, 3):                                     # hood strings
        cv.rect(cx + sx, oy + 33, 1, 2, WHITE)
    for sx in (-9, 3):                                     # legs + boots
        cv.rect(cx + sx, oy + 48, 7, 5, LEG)
        cv.rect(cx + sx - 1, oy + 53, 9, 4, BOOT)
        cv.rect(cx + sx - 1, oy + 55, 9, 2, BOOT_SH)
        cv.rect(cx + sx, oy + 53, 7, 1, ROGRED)
    for dx, dy in ((19, 50), (20, 49), (21, 48), (21, 47), (20, 46)):   # cable tail
        cv.pset(cx + dx, oy + dy, (100, 100, 112))

# ---------------------------------------------------------------- OMNI's head, big (Omni Moods)
class _Zoom:
    """Looks like a Canvas to draw_face, but every pixel becomes sc x sc pixels at (ox, oy) on the real one."""
    def __init__(self, cv, ox, oy, sc):
        self.cv, self.ox, self.oy, self.sc = cv, ox, oy, sc
    def pset(self, x, y, c):
        self.cv.rect(self.ox + x * self.sc, self.oy + y * self.sc, self.sc, self.sc, c)
    def rect(self, x, y, w, h, c):
        self.cv.rect(self.ox + x * self.sc, self.oy + y * self.sc, w * self.sc, h * self.sc, c)

def draw_face_big(cv, x, y, name, scale=3):
    """The 24 x 16 face with its top-left corner at (x, y), every pixel scale x scale (so 72 x 48 at scale 3)."""
    draw_face(_Zoom(cv, x, y, max(1, int(scale))), 0, 0, name)

BIG_RED, BIG_RED_DK, BIG_RED_HI = (214, 38, 44), (110, 16, 26), (255, 150, 140)
BIG_FLASH, BIG_FLASH_HI = (255, 40, 52), (255, 235, 225)
BEZEL = (30, 30, 38)
CUP, CUP_HI, TAB = (52, 54, 64), (104, 106, 120), (40, 40, 50)
METAL_LO, METAL_HI = (96, 96, 110), (228, 228, 238)

def _geo(scale):
    """Sizes of the round head for a scale: R head radius, Rs screen radius, b/a ear half width / half length,
    W, H of the box and (cx, cy) the head centre inside it. Scale 1 is the gallery thumbnail, 2 the big head."""
    sc = max(1, int(scale))
    R = 14.0 if sc == 1 else 17.0 * sc
    g = dict(sc=sc, R=R, Rs=10.5 if sc == 1 else 0.74 * R, b=0.24 * R, a=0.07 * R, d=1.18 * R)
    ext = g["d"] * 0.7071 + g["b"] + g["a"] * 0.7071                  # how far the ear pods reach up and out
    cx = int(math.ceil(max(ext, R + 2.5)))
    cy = int(math.ceil(ext))
    g.update(cx=cx, cy=cy, W=2 * cx, H=cy + int(math.ceil(R)) + (0 if sc == 1 else 2))
    return g

def omni_big_size(scale=2):
    """(width, height) of draw_omni_big: 82 x 76 for the big head (scale 2), 34 x 31 for a gallery thumbnail (scale 1)."""
    g = _geo(scale)
    return g["W"], g["H"]

def _mix(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return (c1[0] + (c2[0] - c1[0]) * t, c1[1] + (c2[1] - c1[1]) * t, c1[2] + (c2[2] - c1[2]) * t)

def _helmet(cv, cx, cy, g):
    """The round metal head: light upper left, dark lower right, edge line, grey band, light bezel ring, black screen."""
    R, Rs, th = g["R"], g["Rs"], g["sc"] > 1
    rt, bt = (1.4, 2.0) if th else (1.0, 1.0)                    # bezel ring and grey band thickness
    for yy in range(int(cy - R - 2), int(cy + R + 3)):
        for xx in range(int(cx - R - 2), int(cx + R + 3)):
            dx, dy = xx + 0.5 - cx, yy + 0.5 - cy
            d = (dx * dx + dy * dy) ** 0.5
            a = _cov(R - d)
            if a <= 0:
                continue
            u = (0.5 - 0.5 * (0.6 * dx + 0.8 * dy) / R) if d > 0 else 0.5
            t = 1.0 - max(0.0, min(1.0, u))                      # 1 on the upper left, 0 on the lower right
            body = _mix(METAL_LO, METAL_HI, t ** 1.2)
            col = _mix(body, _mix(METAL_LO, body, 0.55), _cov(d - (R - 1.1)))          # darker edge line
            col = _mix(col, _mix((52, 52, 66), body, 0.4), _cov(Rs + rt + bt - d))     # the grey band
            col = _mix(col, _mix((120, 120, 138), (246, 246, 252), t), _cov(Rs + rt - d))   # the bezel ring
            col = _mix(col, SCREEN_BG, _cov(Rs - d))
            cv.blend(xx, yy, (int(col[0]), int(col[1]), int(col[2])), a)

def _ear(cv, px, py, ux, uy, g, flash):
    """One ear pod: a capsule at (px, py) pointing along (ux, uy), grey housing, light rim, glossy red dome."""
    b, a, big = g["b"], g["a"], g["sc"] > 1
    p0, p1 = (px - ux * a, py - uy * a), (px + ux * a, py + uy * a)
    red, red_dk, hi = (BIG_FLASH, (140, 14, 24), BIG_FLASH_HI) if flash else (BIG_RED, BIG_RED_DK, BIG_RED_HI)
    cv.polyline([p0, p1], 2 * b + (1.4 if big else 1.0), (214, 214, 224))                       # light rim
    cv.polyline([p0, p1], 2 * b - (0.2 if big else 0.0), (128, 128, 144))                       # housing
    cv.polyline([(p0[0] - ux * 0.5, p0[1] - uy * 0.5), p1], 2 * b - (2.6 if big else 2.0), red_dk)   # dark seat
    o = 1.0 if big else 0.6                                                                    # dome, pushed outward
    cv.polyline([(p0[0] + ux * o, p0[1] + uy * o), (p1[0] + ux * o, p1[1] + uy * o)], 2 * b - (4.6 if big else 3.2), red)
    cv.dot(px + ux * o - 0.35 * b, py + uy * o - 0.45 * b, max(0.8, 0.24 * b), hi, 0.85)       # gloss

def _fits(pts, limit):
    return all(max(abs(x - 12), abs(x + 1 - 12)) ** 2 + max(abs(y - 8), abs(y + 1 - 8)) ** 2 <= limit * limit
               for x, y, _ in pts)

def _clusters(pts):
    """Group the pixels of an extra into pieces that touch (within 2 pixels)."""
    out = []
    for p in pts:
        near = [c for c in out if any(abs(p[0] - q[0]) <= 2 and abs(p[1] - q[1]) <= 2 for q in c)]
        for c in near:
            out.remove(c)
        out.append(sum(near, []) + [p])
    return out

def _inward(pts, limit, busy=()):
    """Move each piece of an extra the smallest step towards the middle so it fits the round screen (else clip it)."""
    res = []
    for c in _clusters(pts):
        best = None
        for sx in range(-3, 4):
            for sy in range(-3, 4):
                m = [(x + sx, y + sy, k) for x, y, k in c]
                cost = sx * sx + sy * sy + 30 * sum(1 for x, y, _ in m if (x, y) in busy)
                if _fits(m, limit) and (best is None or cost < best[0]):
                    best = (cost, m)
        res += best[1] if best else [q for q in c if _fits([q], limit)]
    return res

def draw_face_round(cv, fx, fy, name, sc, limit):
    """draw_face for a round screen: the 24 x 16 face at (fx, fy), every pixel sc x sc, extras moved inside the circle
    of radius `limit` (in face pixels) around the face's middle."""
    e = EXPR_ALL.get(name, EXPR["normal"])
    main = MAINC[e["col"]]
    px = lambda x, y, c: cv.rect(fx + x * sc, fy + y * sc, sc, sc, c)
    z = type("Z", (), dict(pset=staticmethod(px), rect=staticmethod(lambda *a: None)))
    busy = set()
    z2 = type("Z2", (), dict(pset=staticmethod(lambda x, y, c: (busy.add((x, y)), px(x, y, c))),
                             rect=staticmethod(lambda *a: None)))
    z = z2
    right = EYES[e["eyes"][1]]
    bitmap(z, EYES[e["eyes"][0]], 3, 2, main)
    bitmap(z, right, 21 - len(right[0]), 2, main, mirror=True)
    m = MOUTHS.get(e["mouth"])
    if m:
        bitmap(z, m, (24 - len(m[0])) // 2, MOUTH_Y.get(e["mouth"], 10), main)
    for k in e["extras"]:
        pts = []
        EXTRAS[k](lambda x, y, c: pts.append((x, y, c)))
        for x, y, c in _inward(pts, limit, busy):
            px(x, y, c)

def draw_omni_big(cv, x, y, face_name, scale=2, flash=False):
    """OMNI's round head like the real mascot: metal sphere, light bezel ring round a black circular screen, two red
    ear pods tilted 45 degrees at the top corners, a dark tab on top and dark cups at the sides. (x, y) is the
    top-left of the box omni_big_size(scale) gives. flash=True lights the ear pods up in ROG red with a halo.
    scale 2 is the big head (the face at 2x), scale 1 a small thumbnail with the face at 1x."""
    g = _geo(scale)
    sc, R, b = g["sc"], g["R"], g["b"]
    cx, cy = x + g["cx"], y + g["cy"]
    big = sc > 1
    ears = [(s * g["d"] * 0.7071, -g["d"] * 0.7071, s * 0.7071, -0.7071) for s in (-1, 1)]
    if flash:
        for ex, ey, _, _ in ears:
            cv.dot(cx + ex, cy + ey, b + (3.5 if big else 2.0), BIG_FLASH, 0.35)
    if big:                                                         # a hint of the red hoodie collar
        cv.rrect(cx - int(0.62 * R), cy + int(R) - 5, int(1.24 * R), 7, 3, (190, 34, 40))
        cv.rrect(cx - int(0.62 * R) + 2, cy + int(R) - 5, int(1.24 * R) - 4, 1, 1, BIG_RED_HI, 0.5)
    _helmet(cv, cx, cy, g)
    tw, th = (int(0.3 * R), 3) if big else (5, 2)                   # tab on top, cups at the sides
    cv.rrect(cx - tw // 2, cy - int(R) - th + 1, tw, th + 1, 1.2, TAB)
    cw, ch = (6, int(0.8 * R)) if big else (3, 11)
    for s in (-1, 1):
        px = cx + s * (R - 0.5) - cw / 2.0 + s * (cw / 2.0 - 0.5)
        cv.rrect(int(round(px)), int(round(cy - ch / 2.0 - 1)), cw, ch, cw / 2.0 if not big else 2.6, CUP)
        cv.rrect(int(round(px + (0 if s < 0 else cw - 1))), int(round(cy - ch / 2.0 + 2)), 1, ch - 6, 0.5, CUP_HI, 0.8)
    for ex, ey, ux, uy in ears:
        _ear(cv, cx + ex, cy + ey, ux, uy, g, flash)
    fx, fy = cx - 12 * sc, cy - 8 * sc
    draw_face_round(cv, fx, fy, face_name, sc, g["Rs"] / sc + 0.15)

# ---------------------------------------------------------------- the app
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN",
        0x20: "SPACE", 0x08: "BACK", 0x0D: "ENTER"}              # the plain keys are only ever used as INS chords
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "RIGHT", "INS+LEFT": "LEFT", "INS+UP": "UP", "INS+DOWN": "DOWN",
            "INS+SPACE": "SPACE", "INS+BACKSPACE": "BACK", "INS+ENTER": "ENTER", "INS+1": None, "INS+2": None,
            "INS+3": None}
ALIAS = {"F9": "INS", "F8": "RIGHT", "F10": "ENTER", "F11": "BACK"}   # spare keys act as the chords

# ---------------------------------------------------------------- what the hook may tell us
MARKS = queue.SimpleQueue()                    # 1 = a key was pressed, 2 = Backspace was pressed. Never which key.
COUNTED = set(range(0x30, 0x3A)) | set(range(0x41, 0x5B)) | set(range(0x60, 0x70)) | {0x20, 0x0D, 0x09} \
    | set(range(0xBA, 0xC1)) | set(range(0xDB, 0xE0))

def watch_key(vk):
    """Called by the hook for every key press: keep only 'a key' or 'a Backspace', then forget the key code."""
    if vk == 0x08:
        MARKS.put(2)
    elif vk in COUNTED:
        MARKS.put(1)

# ---------------------------------------------------------------- the expressions
GROUPS = ("COOL", "LOVE", "HAPPY", "FOCUS", "TIRED", "SHOCK", "OTHER")
GCOL = (SYS_CYAN, SYS_PINK, SYS_YELLOW, SYS_GREEN, SYS_INDIGO, SYS_ORANGE, SYS_TEAL)
# id | name on the screen | face in omniface | group | short name for the gallery
MOODS_TXT = """
ready_to_rock|READY TO ROCK|ready_to_rock|0|ROCK
chilled_out|CHILLED OUT|chilled_out|0|CHILL
smug|SMUG|smug|0|SMUG
brave|BRAVE|brave2|0|BRAVE
in_love|IN LOVE|in_love|1|LOVE
thank_you|THANK YOU|thanks2|1|THANKS
hug|HUG|hug2|1|HUG
crush|CRUSH|crush|1|CRUSH
party_time|PARTY TIME|party_time|2|PARTY
lucky|LUCKY|lucky|2|LUCKY
genius|GENIUS|genius|2|GENIUS
cheer|CHEER|cheer|2|CHEER
giggles|GIGGLES|giggles|2|GIGGLE
hello|HELLO|hello|2|HELLO
focused|FOCUSED|focused|3|FOCUS
studying|STUDYING|study2|3|STUDY
hacking|HACKING|hacking|3|HACK
loading|LOADING|loading2|3|LOAD
sleepy|SLEEPY|sleepy2|4|SLEEPY
yawn|YAWN|yawn2|4|YAWN
bored|BORED|bored|4|BORED
stressed|STRESSED|stressed2|4|STRESS
tired|TIRED|tired|4|TIRED
shocked|SHOCKED|wow|5|SHOCK
oops|OOPS|oops2|5|OOPS
salty|SALTY|salty2|5|SALTY
rage|RAGE|angry|5|RAGE
scared|SCARED|scared2|5|SCARED
ghost|GHOST|ghost2|6|GHOST
alien|ALIEN|alien2|6|ALIEN
robot|ROBOT|robot2|6|ROBOT
cat|CAT|cat2|6|CAT
"""
MOODS = [tuple(int(v) if k == 3 else v for k, v in enumerate(ln.split("|"))) for ln in MOODS_TXT.strip().splitlines()]
IDX = {m[0]: i for i, m in enumerate(MOODS)}
N = len(MOODS)
GSTART = [next(i for i, m in enumerate(MOODS) if m[3] == g) for g in range(len(GROUPS))]
FUN = [i for i, m in enumerate(MOODS) if m[3] in (2, 6) and m[0] != "hello"]       # the random fun faces

# ---------------------------------------------------------------- timing (seconds; the sensitivity option scales them)
HINT_S, MSG_S, FLASH_S, DWELL_S = 6.0, 1.6, 1.2, 2.0       # key hint, mode message, ear pod flash, least time per face
RATE_WIN, RATE_KEYS = 3.0, 18                              # 18 presses in 3 s = 6 keys a second: READY TO ROCK
ROCK_HOLD = 3.0
BS_WIN, BS_KEYS, BS_HOLD = 10.0, 8, 6.0                    # 8 Backspaces in 10 s: STRESSED, twice that: SALTY
CHILL_S, SLEEP_S, EVENING = 45.0, 180.0, 19                # quiet this long: CHILLED OUT (TIRED in the evening), SLEEPY
SHOCK_S, HELLO_S, PARTY_S, FUN_S, PEEK_S = 2.0, 4.0, 20.0, 10.0, 8.0
GAL_IDLE_S, OPTS_S = 30.0, 4.0
SENS = {"slow": 1.5, "normal": 1.0, "fast": 0.67}
OPTS = {"mode": "auto", "sensitivity": "normal", "fun": True, "fun_every": 5, "pinned": "none"}

def clean_opts(o):
    """Options from the store page, forced into range (a wrong value keeps its default)."""
    out = dict(OPTS)
    if isinstance(o, dict):
        for k, ok in (("mode", ("auto", "manual")), ("sensitivity", tuple(SENS)), ("pinned", ("none",) + tuple(IDX))):
            if o.get(k) in ok:
                out[k] = o[k]
        if isinstance(o.get("fun"), bool):
            out["fun"] = o["fun"]
        v = o.get("fun_every")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out["fun_every"] = min((3, 5, 10), key=lambda c: abs(c - v))
    return out

class App:
    def __init__(self, clock=time.monotonic, local=None, rng=None, persist=True, opts=None):
        self.clock, self.rng, self.persist = clock, rng or random.Random(), persist
        self.local = local or datetime.datetime.now
        self.fixed_opts = opts
        self.opts = clean_opts(opts if opts is not None else load_options(OPTS) if persist else OPTS)
        self.seen = dict(self.opts)                                # option values as last read from the store page
        now = clock()
        self.opts_at = now
        self.mode = self.opts["mode"]
        self.pin = IDX.get(self.opts["pinned"])
        self.cur = 0                                               # the face of MANUAL mode
        self.face, self.since, self.flash_until, self.urgent = IDX["smug"], now, 0.0, False
        self.gallery, self.sel, self.gal_at = False, 0, now
        self.peek, self.peek_until = None, 0.0
        self.k_times, self.bs_times = collections.deque(), collections.deque()    # only when, never what
        self.last_key = now                                        # quiet is counted from the start
        self.shock_until = self.hello_until = self.rock_until = self.storm_until = self.fun_until = 0.0
        self.storm_face, self.fun_face = IDX["stressed"], IDX["party_time"]
        self.fun_next = now + self.opts["fun_every"] * 60.0
        self.msg, self.msg_until, self.hint_until = "", 0.0, now + HINT_S
        self.last_hello = load_settings({"hello": ""})["hello"] if persist else ""
        if self.pin is not None:
            self.face = self.pin

    def start(self):
        typing_paused.set()                                        # only function keys are swallowed; INS chords still work

    def stop(self):
        typing_paused.clear()

    def _save(self):
        if self.persist:
            save_settings({"hello": self.last_hello})              # a date: so the first typing of a day says hello once

    def f(self):
        return SENS[self.opts["sensitivity"]]

    # ---------------------------------------------------------- typing counts
    def drain(self, now, drop=0):
        """Take what the hook counted. `drop` (1 or 2): an INS chord of Backspace, Space or Enter was just counted
        as typing by the hook; forget that one mark."""
        got = []
        while True:
            try:
                got.append(MARKS.get_nowait())
            except queue.Empty:
                break
        if drop:
            for j in (len(got) - 1, len(got) - 2):
                if 0 <= j < len(got) and got[j] == drop:
                    del got[j]
                    break
        for kind in got:
            self.press(kind, now)

    def press(self, kind, now):
        """One press counted (kind 2 = Backspace). Wakes the first-of-the-day and the waking-up faces."""
        long_quiet = now - self.last_key >= SLEEP_S * self.f()
        self.last_key = now
        self.k_times.append(now)
        if kind == 2:
            self.bs_times.append(now)
        self._prune(now)
        today = self.local().date().isoformat()
        if self.last_hello != today:
            self.last_hello = today
            self.hello_until = now + HELLO_S
            self._save()
        elif long_quiet:
            self.shock_until = now + SHOCK_S

    def _prune(self, now):
        for q, win in ((self.k_times, BS_WIN), (self.bs_times, BS_WIN)):
            while q and now - q[0] > win:
                q.popleft()

    # ---------------------------------------------------------- options
    def reload_opts(self, now):
        if self.fixed_opts is not None or not self.persist or now - self.opts_at < OPTS_S:
            return
        self.opts_at = now
        self.set_opts(clean_opts(load_options(OPTS)), now)

    def set_opts(self, o, now):
        """New options: mode and pinned apply when the store page changed them, the rest is used as it is."""
        o = clean_opts(o)
        if o["mode"] != self.seen["mode"]:
            self._set_mode(o["mode"], now, say=False)
        if o["pinned"] != self.seen["pinned"]:
            self.pin = IDX.get(o["pinned"])
        if o["fun_every"] != self.seen["fun_every"]:
            self.fun_next = min(self.fun_next, now + o["fun_every"] * 60.0)
        self.seen, self.opts = dict(o), o

    # ---------------------------------------------------------- keys
    def say(self, text, now):
        self.msg, self.msg_until = text, now + MSG_S

    def _set_mode(self, mode, now, say=True):
        self.mode = mode
        self.peek = None
        if mode == "manual":
            self.cur = self.face
        if say:
            self.say(mode.upper(), now)

    def on_key(self, key):
        now = self.clock()
        self.drain(now, {"BACK": 2, "SPACE": 1, "ENTER": 1}.get(key, 0))
        key = ALIAS.get(key, key)
        self.gal_at = now
        if self.gallery:
            self._gallery_key(key, now)
        elif key == "ENTER":
            if self.pin is not None:
                self.pin = None
                self.say("UNPINNED", now)
            else:
                self._set_mode("manual" if self.mode == "auto" else "auto", now)
        elif key == "BACK":
            self.gallery, self.sel = True, self.pin if self.pin is not None else self.face
        else:
            self._step(key, now)
        self.tick(now)

    def _shown(self):
        """The face that stepping starts from: the pinned one, a peek, the manual one or what AUTO shows."""
        if self.pin is not None:
            return self.pin
        if self.peek is not None:
            return self.peek
        return self.cur if self.mode == "manual" else self.face

    def _step(self, key, now):
        base = self._shown()
        if key in ("INS", "RIGHT"):
            new = (base + 1) % N
        elif key == "LEFT":
            new = (base - 1) % N
        elif key in ("UP", "DOWN"):
            g = (MOODS[base][3] + (1 if key == "UP" else -1)) % len(GROUPS)
            new = GSTART[g]
        else:                                                      # SPACE: any other face
            new = self.rng.choice([i for i in range(N) if i != base])
        if self.pin is not None:
            self.pin = new
        elif self.mode == "manual":
            self.cur = new
        else:
            self.peek, self.peek_until = new, now + PEEK_S         # AUTO: look at it for a while, then back to AUTO

    def _gallery_key(self, key, now):
        if key == "RIGHT":
            self.sel = (self.sel + 1) % N
        elif key == "LEFT":
            self.sel = (self.sel - 1) % N
        elif key == "DOWN":
            self.sel = (self.sel + 3) % N
        elif key == "UP":
            self.sel = (self.sel - 3) % N
        elif key == "SPACE":
            self.sel = self.rng.choice([i for i in range(N) if i != self.sel])
        elif key == "INS":
            if self.pin == self.sel:
                self.pin = None                                    # the pinned face again: let go, stay in the gallery
            else:
                self.pin, self.gallery = self.sel, False
        elif key == "ENTER":
            self.pin, self.gallery = None, False
        elif key == "BACK":
            self.gallery = False

    # ---------------------------------------------------------- what to show
    def _auto(self, now, dt):
        """(face, urgent) for AUTO mode, strongest reason first. Urgent faces skip the 2 s rule."""
        f = self.f()
        self._prune(now)
        rate = sum(1 for t in self.k_times if now - t <= RATE_WIN)
        bs_thr = max(3, int(round(BS_KEYS * f)))
        if len(self.bs_times) >= bs_thr:
            self.storm_until = now + BS_HOLD
            self.storm_face = IDX["salty" if len(self.bs_times) >= 2 * bs_thr else "stressed"]
        if rate >= max(4, int(round(RATE_KEYS * f))):
            self.rock_until = now + ROCK_HOLD
        if self.opts["fun"] and now >= self.fun_next:
            self.fun_face = self.rng.choice([i for i in FUN if i != self.face] or FUN)
            self.fun_until, self.fun_next = now + FUN_S, now + self.opts["fun_every"] * 60.0
        quiet = now - self.last_key
        if now < self.hello_until:
            return IDX["hello"], True
        if now < self.shock_until:
            return IDX["shocked"], True
        if dt.minute * 60 + dt.second < PARTY_S:
            return IDX["party_time"], True                         # the top of the hour
        if now < self.storm_until:
            return self.storm_face, True
        if now < self.rock_until:
            return IDX["ready_to_rock"], True
        if self.opts["fun"] and now < self.fun_until:
            return self.fun_face, False
        if quiet >= SLEEP_S * f:
            return IDX["sleepy"], False
        if quiet >= CHILL_S * f:
            return IDX["tired" if dt.hour >= EVENING else "chilled_out"], False
        return IDX["focused" if quiet < 10.0 else "smug"], False

    def tick(self, now):
        self.reload_opts(now)
        if self.gallery and now - self.gal_at > GAL_IDLE_S:
            self.gallery = False
        if self.peek is not None and now >= self.peek_until:
            self.peek = None
        if self.pin is not None:
            want, urgent = self.pin, True
        elif self.peek is not None:
            want, urgent = self.peek, True
        elif self.mode == "manual":
            want, urgent = self.cur, True
        else:
            want, urgent = self._auto(now, self.local())
        if want != self.face and (urgent or now - self.since >= DWELL_S):
            self.face, self.since, self.flash_until, self.urgent = want, now, now + FLASH_S, urgent

    def snapshot(self):
        now = self.clock()
        self.drain(now)
        self.tick(now)
        s = dict(view="gallery" if self.gallery else "face", face=self.face, flash=now < self.flash_until,
                 pinned=self.pin is not None, mode=self.mode, hint=now < self.hint_until,
                 msg=self.msg if now < self.msg_until else "")
        if self.gallery:
            s.update(sel=self.sel, pin=-1 if self.pin is None else self.pin)
        return s

# ---------------------------------------------------------------- drawing
ACCENT = SYS_RED                                  # ROG red

def pin_icon(cv, x, y, col):
    """A little push pin, 6 x 8 pixels."""
    cv.dot(x + 3, y + 2.5, 2.6, col)
    cv.rect(x, y + 4, 6, 1, col)
    cv.rect(x + 3, y + 5, 1, 3, col)

def name_line(cv, s, text, col):
    """The bottom line: the name, a pin when pinned, A or M for the mode; a message or the first key hint takes over."""
    if s["msg"]:
        csmooth(cv, s["msg"], 77, 7, SYS_YELLOW, 0.17)
        return
    if s["hint"]:
        t = "INS NEXT  INS+ENTER MODE"
        csmooth(cv, t, 77, fit_size(t, R - L, (7,), 0.15), GRAY1, 0.15)
        return
    csmooth(cv, text, 77, 7, col, 0.17)
    if s["pinned"]:
        pin_icon(cv, L, 76, SYS_RED)
    else:
        rsmooth(cv, "A" if s["mode"] == "auto" else "M", R, 77, 7, GRAY3, 0.17)

def render_face(cv, s):
    w, _ = omni_big_size(2)
    draw_omni_big(cv, CX - w // 2, 0, MOODS[s["face"]][2], 2, s["flash"])
    name_line(cv, s, MOODS[s["face"]][1], GCOL[MOODS[s["face"]][3]])

CELL_W, CELL_H = 38, 31

def render_gallery(cv, s):
    sel, pin = s["sel"], s["pin"]
    page = sel // 6
    header(cv, "MOODS", ACCENT, "%d/%d" % (page + 1, (N + 5) // 6))
    for k in range(6):
        i = page * 6 + k
        if i >= N:
            break
        x, y = X0 + (k % 3) * 40, 12 + (k // 3) * 32
        _, name, face, g, short = MOODS[i]
        cv.rrect(x, y, CELL_W, CELL_H, 6, GRAY5 if i == sel else GRAY6)
        if i == sel:
            cv.rframe(x, y, CELL_W, CELL_H, 6, GCOL[g], 1.0)
        hw, hh = omni_big_size(1)                             # the round head fills the cell; the name is on the bottom line
        draw_omni_big(cv, x + (CELL_W - hw) // 2, y + (CELL_H - hh) // 2, face, 1)
        if i == pin:
            pin_icon(cv, x + CELL_W - 7, y + CELL_H - 9, SYS_RED)
    name = MOODS[sel][1]
    draw_smooth(cv, name, L, 77, 7, GCOL[MOODS[sel][3]], 0.17)
    if sel == pin:
        rsmooth(cv, "PINNED", R, 77, 7, SYS_RED, 0.16)
    else:
        rsmooth(cv, "INS PIN", R, 77, 7, GRAY1, 0.15)

def render(s):
    cv = Canvas()
    (render_gallery if s["view"] == "gallery" else render_face)(cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks
def _snap(name, **kw):
    return dict(dict(view="face", face=IDX[name], flash=False, pinned=False, mode="auto", hint=False, msg=""), **kw)

def previews():
    return [("1_ready_to_rock.png", _snap("ready_to_rock")), ("2_chilled_out.png", _snap("chilled_out")),
            ("3_in_love.png", _snap("in_love"))]

class SimTime:
    """A clock for the checks: seconds since the start, and the matching local date and time."""
    def __init__(self, hour=10, minute=30, second=30, day=3):
        self.t, self.base = 1000.0, datetime.datetime(2026, 3, day, hour, minute, second)
    def __call__(self):
        return self.t
    def local(self):
        return self.base + datetime.timedelta(seconds=self.t - 1000.0)

def _app(hour=10, minute=30, second=30, seed=1, **opts):
    tm = SimTime(hour, minute, second)
    a = App(clock=tm, local=tm.local, rng=random.Random(seed), persist=False, opts=dict(OPTS, **dict(dict(fun=False), **opts)))
    a.last_hello = tm.local().date().isoformat()               # not the first typing of the day, unless a check wants it
    return a, tm

def _type(a, tm, n, per_s, bs=0):
    """n presses at per_s a second, the first `bs` of them Backspaces; the app is asked for a picture after each."""
    for i in range(n):
        tm.t += 1.0 / per_s
        a.press(2 if i < bs else 1, tm())
        a.snapshot()

def _wait(a, tm, secs, step=0.5):
    for _ in range(int(secs / step + 0.5)):
        tm.t += step
        a.snapshot()

def face(a):
    return MOODS[a.face][0]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    shots = []

    # every expression exists, is drawn without error in every size and fits its places
    check("32 expressions in 7 groups", (N, len(GROUPS), GSTART), (32, 7, [0, 4, 8, 14, 18, 23, 28]))
    check("ids and names are unique", (len(IDX), len({m[1] for m in MOODS}), len({m[4] for m in MOODS})), (N, N, N))
    check("faces exist", all(m[2] in EXPR_ALL for m in MOODS), True)
    check("names fit the line", max(smooth_width(m[1], 7, 0.17) for m in MOODS) <= R - L - 36, True)
    check("short names fit a cell", max(smooth_width(m[4], 7, 0.16) for m in MOODS) <= CELL_W - 2, True)
    check("the gallery heads fit a cell", omni_big_size(1)[0] <= CELL_W and omni_big_size(1)[1] <= CELL_H, True)
    seen, outside = {}, []
    for i, (mid, name, fc, g, short) in enumerate(MOODS):
        for sc in (1, 2, 3):
            for fl in (False, True):
                cv = Canvas()
                draw_omni_big(cv, 5, 2, fc, sc, fl)
                draw_face_big(cv, 60, 10, fc, sc)
        cv = Canvas()
        draw_face(cv, 10, 10, fc)
        small = bytes(cv.px)
        cv = render(_snap(mid))
        shots.append(_snap(mid, flash=True))
        px = bytes(cv.px)
        seen.setdefault(px, []).append(mid)
        if any(px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(0, X0)) + list(range(X1 + 1, W))
               for c in range(3)):
            outside.append(mid)
        fl = bytes(render(_snap(mid, flash=True, pinned=True, mode="manual")).px)
        if any(fl[(y * W + x) * 3 + c] for y in range(H) for x in range(W) if x < X0 or x > X1 for c in range(3)):
            outside.append(mid + " (flash)")
        render(_snap(mid, hint=True)); render(_snap(mid, msg="UNPINNED"))
        check("small face is drawn: " + mid, any(small), True)
    check("every face looks different", sorted(len(v) for v in seen.values()), [1] * N)
    check("big faces stay in the safe area", outside, [])
    w2, h2 = omni_big_size(2)
    check("the big head size", (w2, h2, omni_big_size(1)[0] < w2 < omni_big_size(3)[0], h2 <= 77), (78, 75, True, True))
    for sel in range(0, N, 5):
        for pin in (-1, sel, 3):
            cv = render(dict(view="gallery", face=0, flash=False, pinned=False, mode="auto", hint=False, msg="", sel=sel,
                             pin=pin))
            if any(cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(0, X0)) + list(range(X1 + 1, W))
                   for c in range(3)):
                check("gallery in the safe area, selection %d" % sel, "outside", "inside")
    shots.append(dict(view="gallery", face=0, flash=False, pinned=False, mode="auto", hint=False, msg="", sel=31, pin=31))
    check("INS chords name app keys", all(v is None or v in KEYS.values() for v in INS_KEYS.values()), True)

    # privacy: the hook keeps 'a key' or 'a Backspace', nothing else
    while not MARKS.empty():
        MARKS.get_nowait()
    for vk in (0x41, 0x42, 0x31, 0x20, 0x0D, 0xBC, 0x08, 0x08, 0x70, 0x25, 0x10, 0x11, 0x5B, 0x7A, 0x2D, 0x1B):
        watch_key(vk)
    got = []
    while not MARKS.empty():
        got.append(MARKS.get_nowait())
    check("watch_key keeps only counts: letters, digit, space, enter, comma, 2 Backspaces", got, [1, 1, 1, 1, 1, 1, 2, 2])
    a, tm = _app()
    for vk in (0x51, 0x57, 0x08, 0x45):
        watch_key(vk)
    a.snapshot()
    check("the app holds only times", all(isinstance(t, float) for q in (a.k_times, a.bs_times) for t in q), True)
    check("counted: 4 presses, 1 Backspace", (len(a.k_times), len(a.bs_times)), (4, 1))

    # AUTO: the base face and each trigger
    a, tm = _app()
    check("AUTO starts calm", (face(a), a.mode), ("smug", "auto"))
    _type(a, tm, 8, 3.0)
    check("some typing: focused", face(a), "focused")
    _wait(a, tm, 12)
    check("typing stopped: smug again", face(a), "smug")
    a, tm = _app()
    _type(a, tm, 30, 8.0)
    check("fast typing (8 a second): READY TO ROCK", face(a), "ready_to_rock")
    shots.append(a.snapshot())
    _wait(a, tm, 8)
    check("and back to normal after a while", face(a) in ("focused", "smug"), True)
    a, tm = _app()
    _type(a, tm, 40, 3.0)
    check("3 keys a second is not fast", face(a), "focused")
    a, tm = _app()
    _wait(a, tm, 44)
    check("44 s quiet: not yet", face(a), "smug")
    _wait(a, tm, 2)
    check("45 s quiet: CHILLED OUT", face(a), "chilled_out")
    _wait(a, tm, 132)
    check("178 s quiet: still chilled", face(a), "chilled_out")
    _wait(a, tm, 2)
    check("3 minutes quiet: SLEEPY", face(a), "sleepy")
    a, tm = _app(hour=20, minute=10)
    _wait(a, tm, 46)
    check("evening and quiet: TIRED", face(a), "tired")
    _wait(a, tm, 140)
    check("evening and very quiet: SLEEPY", face(a), "sleepy")
    a, tm = _app(hour=18, minute=59, second=0)
    _wait(a, tm, 50)
    check("before 19:00: CHILLED OUT, not tired", face(a), "chilled_out")
    a, tm = _app()
    _type(a, tm, 8, 1.0, bs=8)
    check("8 Backspaces in 10 s: STRESSED", face(a), "stressed")
    a, tm = _app()
    _type(a, tm, 8, 1.0, bs=4)
    check("4 Backspaces: nothing special", face(a) in ("focused", "smug", "ready_to_rock"), True)
    a, tm = _app()
    _type(a, tm, 20, 3.0, bs=17)
    check("a long Backspace storm: SALTY", face(a), "salty")
    shots.append(a.snapshot())
    _wait(a, tm, 20)
    check("the storm passes", face(a) not in ("salty", "stressed"), True)
    a, tm = _app()
    _wait(a, tm, 200)
    _type(a, tm, 1, 2.0)
    check("first key after a long quiet: SHOCKED", face(a), "shocked")
    shots.append(a.snapshot())
    _wait(a, tm, 1.0)
    check("still shocked after 1 s", face(a), "shocked")
    _wait(a, tm, 1.5)
    check("back after about 2 s", face(a), "focused")
    a, tm = _app()
    _wait(a, tm, 100)
    _type(a, tm, 1, 2.0)
    check("a shorter quiet does not shock", face(a), "focused")
    a, tm = _app()
    a.last_hello = ""
    _type(a, tm, 1, 2.0)
    check("first typing of the day: HELLO", face(a), "hello")
    shots.append(a.snapshot())
    _type(a, tm, 4, 2.0)
    _wait(a, tm, 3)
    check("HELLO lasts a few seconds only", face(a) in ("focused", "smug"), True)
    tm.t += 100; a.snapshot()
    _type(a, tm, 3, 2.0)
    check("no second hello the same day", face(a) != "hello", True)
    tm.t += 86400; a.snapshot()
    _type(a, tm, 1, 2.0)
    check("hello again the next day", face(a), "hello")
    a, tm = _app(hour=10, minute=59, second=50)
    _wait(a, tm, 5)
    check("not yet the top of the hour", face(a) != "party_time", True)
    _wait(a, tm, 7)
    check("top of the hour: PARTY TIME", face(a), "party_time")
    _wait(a, tm, 19)
    check("party over after 20 s", face(a) != "party_time", True)
    a, tm = _app(fun=True, fun_every=3)
    _wait(a, tm, 170)
    check("no fun face yet", face(a) in ("smug", "chilled_out"), True)
    _wait(a, tm, 15)
    check("fun face after 3 minutes", MOODS[a.face][3] in (2, 6) and a.face in FUN, True)
    _wait(a, tm, 12)
    check("fun face gone after 10 s", a.face not in FUN, True)
    a, tm = _app(fun=False, fun_every=3)
    _wait(a, tm, 400)
    check("fun switched off: no fun faces", a.face not in FUN, True)

    # priorities
    a, tm = _app(hour=10, minute=59, second=55)
    _type(a, tm, 8, 1.0, bs=8)
    check("party beats a Backspace storm", face(a), "party_time")
    a, tm = _app()
    a.last_hello = ""
    _wait(a, tm, 200)
    _type(a, tm, 1, 2.0)
    check("hello beats shocked", face(a), "hello")
    a, tm = _app()
    _type(a, tm, 40, 8.0, bs=12)
    check("a Backspace storm beats fast typing", face(a) in ("stressed", "salty"), True)
    a, tm = _app(fun=True, fun_every=3)
    _wait(a, tm, 175)
    _type(a, tm, 30, 8.0)
    check("fast typing beats a fun face", face(a), "ready_to_rock")
    a, tm = _app()
    _wait(a, tm, 50)
    _type(a, tm, 30, 8.0)
    check("typing beats being quiet", face(a), "ready_to_rock")

    # sensitivity
    for sens, per_s, want in (("slow", 6.0, False), ("slow", 10.0, True), ("normal", 5.0, False), ("fast", 4.5, True)):
        a, tm = _app(sensitivity=sens)
        _type(a, tm, int(per_s * 4), per_s)
        check("sensitivity %s at %s keys/s" % (sens, per_s), face(a) == "ready_to_rock", want)
    a, tm = _app(sensitivity="slow")
    _wait(a, tm, 50)
    check("slow: 50 s quiet is not enough", face(a), "smug")
    _wait(a, tm, 30)
    check("slow: 80 s quiet", face(a), "chilled_out")
    a, tm = _app(sensitivity="fast")
    _wait(a, tm, 32)
    check("fast: 32 s quiet already chilled", face(a), "chilled_out")

    # faces change at most every 2 s unless the reason is urgent
    a, tm = _app()
    a.last_hello = ""
    changes, last = [], (face(a), tm())
    rng = random.Random(9)
    for step in range(2400):                                   # 20 minutes in half seconds of random typing habits
        tm.t += 0.5
        if step % 240 == 0:
            mood = rng.choice(("fast", "slow", "bs", "none", "none"))
        if mood == "fast" and rng.random() < 0.9:
            a.press(1, tm())
        elif mood == "slow" and rng.random() < 0.3:
            a.press(1, tm())
        elif mood == "bs" and rng.random() < 0.7:
            a.press(2 if rng.random() < 0.6 else 1, tm())
        a.snapshot()
        if face(a) != last[0]:
            changes.append((tm() - last[1], a.urgent))
            last = (face(a), tm())
    check("no rapid flicker: only urgent faces change within 2 s", [c for c in changes if c[0] < DWELL_S and not c[1]], [])
    check("faces do change in a long session", len(changes) >= 6, True)
    check("not more than one change in 2 s on average", len(changes) <= 600, True)
    a, tm = _app()
    _type(a, tm, 8, 1.0, bs=8)                                 # urgent STRESSED at once
    check("storm face is shown at once", face(a), "stressed")
    a, tm = _app()
    a.face, a.since, a.last_key = IDX["hello"], tm(), tm() - 50
    tm.t += 0.5; a.snapshot()
    check("a calmer face waits for the 2 s rule", face(a), "hello")
    tm.t += 1.6; a.snapshot()
    check("and arrives after it", face(a), "chilled_out")
    check("a change lights the ear pods", a.snapshot()["flash"], True)
    tm.t += FLASH_S + 0.1
    check("and they go dark again", a.snapshot()["flash"], False)

    # MANUAL
    a, tm = _app(mode="manual")
    a.on_key("F9")
    check("MANUAL: INS goes to the next face", (a.cur, face(a)), (1, "chilled_out"))
    a.on_key("RIGHT"); a.on_key("LEFT"); a.on_key("LEFT")
    check("MANUAL: INS+RIGHT, INS+LEFT, INS+LEFT", face(a), "ready_to_rock")
    a.on_key("LEFT")
    check("MANUAL: previous wraps round", face(a), "cat")
    for _ in range(N):
        a.on_key("F9")
    check("MANUAL: a full circle comes back", face(a), "cat")
    a.cur = IDX["lucky"]; a.snapshot()
    a.on_key("UP")
    check("MANUAL: INS+UP is the next group", face(a), "focused")
    a.on_key("DOWN"); a.on_key("DOWN")
    check("MANUAL: INS+DOWN is the previous group, first face", face(a), "in_love")
    a.on_key("DOWN"); a.on_key("DOWN")
    a.cur = 0
    for _ in range(len(GROUPS)):
        a.on_key("UP")
    check("MANUAL: 7 groups on is the same group", MOODS[a.cur][3], 0)
    seq1, seq2 = [], []
    for seq in (seq1, seq2):
        b, _ = _app(mode="manual", seed=77)
        for _ in range(12):
            before = b.cur
            b.on_key("SPACE")
            seq.append(b.cur)
            check("random is never the same face", b.cur != before, True)
    check("random is repeatable with a seed and varies", (seq1 == seq2, len(set(seq1)) > 4), (True, True))
    a, tm = _app(mode="manual")
    _type(a, tm, 40, 8.0, bs=12)
    _wait(a, tm, 300)
    check("MANUAL ignores typing and quiet", face(a), "ready_to_rock")
    a.on_key("ENTER")
    check("INS+ENTER: back to AUTO", (a.mode, a.snapshot()["msg"]), ("auto", "AUTO"))
    a.on_key("ENTER")
    check("INS+ENTER: MANUAL again, from the face on screen", (a.mode, a.cur == a.face), ("manual", True))
    a, tm = _app()
    a.on_key("F9")
    check("AUTO: INS looks at the next face for a while", (face(a), a.mode), ("brave", "auto"))
    _wait(a, tm, PEEK_S + 4)
    check("and AUTO takes over again", face(a), "smug")
    a, tm = _app()
    a.on_key("F10")
    check("spare F10 is INS+ENTER", a.mode, "manual")
    a.on_key("F8")
    check("spare F8 is INS+RIGHT", a.cur, 3)

    # the gallery
    a, tm = _app(mode="manual")
    a.cur = IDX["alien"]; a.snapshot()
    a.on_key("BACK")
    s = a.snapshot()
    check("INS+BACKSPACE opens the gallery at the current face", (s["view"], s["sel"], s["pin"]), ("gallery", 29, -1))
    shots.append(s)
    a.on_key("RIGHT"); a.on_key("RIGHT")
    check("gallery: INS+RIGHT selects", a.sel, 31)
    a.on_key("RIGHT")
    check("gallery: selection wraps and pages (6 per page)", (a.sel, a.sel // 6, (N + 5) // 6), (0, 0, 6))
    a.on_key("LEFT")
    check("gallery: INS+LEFT", a.sel, 31)
    a.sel = 7
    a.on_key("F9")
    s = a.snapshot()
    check("gallery: INS pins the chosen face and shows it", (s["view"], s["pinned"], s["face"], MOODS[s["face"]][0]),
          ("face", True, 7, "crush"))
    shots.append(s)
    _type(a, tm, 40, 8.0)
    _wait(a, tm, 300)
    check("pinned: typing and quiet change nothing", face(a), "crush")
    a.on_key("BACK")
    check("gallery opens on the pinned face", (a.gallery, a.sel), (True, 7))
    shots.append(a.snapshot())
    a.on_key("BACK")
    check("INS+BACKSPACE again leaves, the pin stays", (a.gallery, a.pin), (False, 7))
    a.on_key("BACK"); a.on_key("RIGHT"); a.on_key("F9")
    check("pinning another one moves the pin", (a.pin, face(a)), (8, "party_time"))
    a.on_key("BACK"); a.on_key("F9")
    check("INS on the pinned face unpins it (stays in the gallery)", (a.pin, a.gallery), (None, True))
    a.on_key("F9")
    a.on_key("BACK"); a.on_key("ENTER")
    check("INS+ENTER in the gallery unpins and leaves", (a.pin, a.gallery), (None, False))
    a, tm = _app()
    a.on_key("BACK"); a.sel = IDX["ghost"]; a.on_key("F9")
    check("pin in AUTO", (face(a), a.pin, a.mode), ("ghost", IDX["ghost"], "auto"))
    _type(a, tm, 40, 8.0)
    check("AUTO is paused while pinned", face(a), "ghost")
    a.on_key("RIGHT")
    check("stepping moves the pin", (face(a), a.pin), ("alien", IDX["alien"]))
    a.on_key("ENTER")
    check("INS+ENTER unpins first (mode stays AUTO)", (a.pin, a.mode), (None, "auto"))
    _type(a, tm, 40, 8.0)
    check("AUTO again", face(a), "ready_to_rock")
    a, tm = _app()
    a.on_key("BACK")
    tm.t += GAL_IDLE_S + 1
    check("an forgotten gallery closes", a.snapshot()["view"], "face")
    a, tm = _app()
    n0 = len(a.bs_times)
    watch_key(0x08); a.on_key("BACK")
    watch_key(0x20); a.on_key("SPACE")
    check("INS+BACKSPACE and INS+SPACE are not counted as typing", (len(a.bs_times), len(a.k_times)), (n0, 0))
    a, tm = _app()
    watch_key(0x41); watch_key(0x0D); a.on_key("ENTER")
    check("INS+ENTER drops its own mark only", len(a.k_times), 1)

    # options
    check("clean_opts keeps good values", clean_opts(dict(OPTS, mode="manual", sensitivity="fast", fun=False, fun_every=10,
                                                         pinned="cat")),
          dict(mode="manual", sensitivity="fast", fun=False, fun_every=10, pinned="cat"))
    check("clean_opts fixes bad values", clean_opts({"mode": 3, "sensitivity": "x", "fun": 1, "fun_every": 1000,
                                                     "pinned": "nobody"}), dict(OPTS, fun_every=10))
    check("clean_opts: odd minutes snap to a choice", [clean_opts({"fun_every": v})["fun_every"] for v in (-5, 0, 4, 7, 8.2)],
          [3, 3, 3, 5, 10])
    check("clean_opts on rubbish", (clean_opts(None), clean_opts([1]), clean_opts({"fun": None})), (OPTS,) * 3)
    a, tm = _app(pinned="hug")
    check("option pinned starts pinned", (a.pin, face(a)), (IDX["hug"], "hug"))
    a.set_opts(dict(OPTS, fun=False, pinned="none"), tm())
    check("option pinned back to none releases it", a.pin, None)
    a.set_opts(dict(OPTS, fun=False, mode="manual"), tm())
    check("option mode applies when it changes", a.mode, "manual")
    a.on_key("ENTER")
    a.set_opts(dict(OPTS, fun=False, mode="manual"), tm())
    check("a toggled mode stays until the option changes again", a.mode, "auto")
    a.set_opts(dict(OPTS, fun=False, mode="auto", sensitivity="slow"), tm())
    check("sensitivity applies live", a.f(), 1.5)
    a.opts["fun"] = True
    a.set_opts(dict(OPTS, fun_every=3), tm())
    check("fun_every reschedules", a.fun_next <= tm() + 180.5, True)

    # saving: only a date
    folder = tempfile.mkdtemp(prefix="azoth_omnimood_sim_")
    check("persist=False never reads the save", App(persist=False, opts=OPTS).last_hello, "")

    # whole snapshots render
    for sn in previews() + [(None, x) for x in shots]:
        render(sn[1])
    base = previews()[0][1]
    for sn in (dict(base, hint=True), dict(base, msg="MANUAL"), dict(base, pinned=True, mode="manual", flash=True)):
        render(sn)
    try:
        os.rmdir(folder)
    except OSError:
        pass
    typing_paused.clear()
    print("omnimood sim:", "ok" if ok else "FAILED")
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
