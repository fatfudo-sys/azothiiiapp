"""ROG AZOTH II Merit Fish.

The pop-culture "electronic wooden fish": every key typed adds 1 merit, the little fish bounces under its mallet and a
"+1" floats up. Today's and the all-time merit are kept, and a short message appears at round numbers of the day. It
is a toy counter for fun, with no religious meaning.
Keys: typing is not swallowed, the app only counts that a key went down (never which one). The exception is INS, which
the app takes: the Insert key itself (so it no longer toggles overwrite mode), and letters, digits, arrows, ENTER, ESC,
SPACE, BACKSPACE, DEL and TAB pressed while it is held. Shift+Insert and Ctrl+Insert still reach other programs.
  INS tap the fish once by hand   INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
Saved on this PC: the date and two numbers (and a backup copy of them). No network. The soft woodblock sound is an
option, off by default; it is synthesized here and played with winsound from memory on its own thread. Chinese text is
drawn with a Windows font (GDI); where that is not possible the screen is labelled in English.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, datetime, io, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, wave, zlib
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
APP = "merit"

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
KEYS = {0x7C: "F13"}                               # a chord-only name: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                   # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}

COUNT = [0]                      # key presses since the start: a number only, only the hook writes it
TAPPED = threading.Event()       # set on every press or tap, for the sound thread

def watch_key(vk):
    """Runs inside the keyboard hook for every key press (never auto-repeat): counts it and forgets which it was.
    The chord-only codes are how the kit reports an INS tap, which on_key counts itself."""
    if not 0x7C <= vk <= 0x7F:
        COUNT[0] += 1
        TAPPED.set()

BEAT = 0.55                      # about one frame: how long each step of the animation lasts
BANNER_S = 6.0
HINT_S = 6.0
SAVE_EVERY = 5.0                 # the counts are written at most this often (and on exit)
OPT_EVERY = 3.0
DIM_AFTER = 180.0                # nothing typed this long: the picture is dimmed (kind to an OLED panel)
RATE = 22050
DEFAULTS = {"sound": False}
MILESTONES = ((100, "手指熱身完成", "WARMED UP"), (500, "今天很勤快", "BUSY DAY"), (1000, "功德破千", "1000 TODAY"),
              (3000, "打字小高手", "KEY MASTER"), (5000, "鍵盤敲得響", "ON A ROLL"), (10000, "今日破萬", "10000 TODAY"),
              (20000, "讓手休息一下", "REST YOUR HANDS"), (50000, "起來走一走", "TAKE A WALK"))

# ---------------------------------------------------------------- the sound
def knock_wav(level=0.35):
    """A soft hollow "tok" as a 16-bit mono WAV: a tone with two inharmonic partials that die away fast."""
    partials = ((520.0, 1.0, 30.0), (1435.0, 0.30, 55.0), (2810.0, 0.08, 90.0))
    n = int(0.14 * RATE)
    gain = 32767.0 * level / sum(a for _, a, _ in partials)
    frames = bytearray()
    for i in range(n):
        t = i / RATE
        v = sum(a * math.exp(-d * t) * math.sin(2 * math.pi * f * t) for f, a, d in partials)
        v *= min(1.0, t / 0.002) * min(1.0, (n - 1 - i) / (0.006 * RATE))
        frames += struct.pack("<h", int(round(v * gain)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes(bytes(frames))
    return buf.getvalue()

class Knocker:
    """Plays the tok and returns when it is over (winsound cannot play from memory in the background, so this runs
    on the app's sound thread). Silent, and harmless, where winsound is missing; a knock that fails is just skipped."""
    def __init__(self):
        self.data, self.snd = None, None
    def knock(self):
        if self.snd is False:
            return
        try:
            if self.snd is None:
                import winsound
                self.snd, self.data = winsound, knock_wav()
            self.snd.PlaySound(self.data, self.snd.SND_MEMORY | self.snd.SND_NODEFAULT)
        except ImportError:
            self.snd = False
        except Exception:
            pass                                             # e.g. no audio device just now: the next knock tries again

# ---------------------------------------------------------------- the saved counts
def read_counts(path):
    """What `path` holds, or None when it is missing, cannot be read or is damaged."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and type(d.get("total")) is int else None

def load_counts(defaults, path=None):
    """Like load_settings, but falls back to the backup copy, so that a power cut does not reset the all-time total."""
    path = path or SAVE
    d = read_counts(path) or read_counts(path + ".bak") or {}
    return {k: d[k] if type(d.get(k)) is type(v) else v for k, v in defaults.items()}

def save_counts(d, path=None):
    """Write the counts and then the backup copy, each flushed to disk before it replaces the old one. True when the main
    file was written."""
    path = path or SAVE
    for p in (path, path + ".bak"):
        try:
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                json.dump(d, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(p + ".tmp", p)
        except OSError:                                      # e.g. a virus scanner holds the file
            if p == path:
                return False
    return True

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
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows)."""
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
                    if len(self.cache) > 200:                # the numbers change all the time
                        self.cache.clear()
                    top, bottom = self._box(px)
                    w, rows = self.text.raster(zh, px)
                    self.cache[(zh, px)] = ("R", w, rows[top:bottom], px)
                return self.cache[(zh, px)]
            except Exception:
                self.text = None                             # GDI failed: English from now on
        return ("S", en, px)

# ---------------------------------------------------------------- the app
def grouped(n):
    """12,345 -- and from ten million on in units of 萬, so that the line stays short."""
    return "{:,}".format(n) if n < 10 ** 7 else "%d萬" % (n // 10000)

def milestone(before, after):
    """The highest milestone passed when today's count went from before to after, or None."""
    passed = [m for m in MILESTONES if before < m[0] <= after]
    return passed[-1] if passed else None

class App:
    def __init__(self, persist=True, count=lambda: COUNT[0], mono=time.monotonic, today=datetime.date.today,
                 options=None, load=None, save=None, text=None, knocker=None):
        """count() -> presses since the start; load/save: the counts file (save returns False when it could not write);
        options(defaults) -> the store page's settings; text: a GdiText-like object (None: made on Windows when needed)."""
        self.count, self.mono, self.today_date = count, mono, today
        self.load = load or (load_counts if persist else dict)
        self.save = save or (save_counts if persist else lambda d: None)
        self.get_options = options or (load_options if persist else dict)
        self.words = Words(text)
        self.knocker = knocker or Knocker()
        self.halt, self.thread = threading.Event(), None
        d = self.load({"day": "", "today": 0, "total": 0})
        self.day = d.get("day", "")
        self.total = max(0, d.get("total", 0))
        self.done = max(0, d.get("today", 0))
        self.seen = count()
        t = mono()
        self.floats, self.serial, self.banner, self.banner_until = [], 0, None, 0.0
        self.last_hit, self.hint_until, self.dirty, self.saved_at = t, t + HINT_S, False, t
        self.sound, self.next_opt = self.get_options(DEFAULTS).get("sound") is True, t + OPT_EVERY
        self.roll()
    def start(self):
        TAPPED.clear()
        self.halt.clear()
        self.thread = threading.Thread(target=self._sound_loop, daemon=True)
        self.thread.start()
    def stop(self):
        self.halt.set(); TAPPED.set()
        if self.thread:
            self.thread.join(1.0)
        self.tick()                                          # whatever was typed since the last frame
        for _ in range(3):                                   # there is no later chance: retry a failed write
            self.write()
            if not self.dirty:
                break
            time.sleep(0.2)
    def _sound_loop(self):
        while not self.halt.is_set():
            if TAPPED.wait(0.5):
                TAPPED.clear()
                if self.sound and not self.halt.is_set():
                    self.knocker.knock()                     # presses during a tok make one more tok, not a queue
    def roll(self):
        day = self.today_date().isoformat()
        if day != self.day:
            # with nothing loaded and nothing typed there is nothing to save: a file that could not be read stays as it is
            self.dirty = self.dirty or self.total > 0
            self.day, self.done = day, 0
    def add(self, n):
        if n <= 0:
            return
        t = self.mono()
        passed = milestone(self.done, self.done + n)
        self.done, self.total, self.dirty, self.last_hit = self.done + n, self.total + n, True, t
        if passed:
            self.banner, self.banner_until = passed, t + BANNER_S
        if self.floats and t - self.floats[-1][0] < BEAT:
            self.floats[-1][1] += n
        else:
            self.serial += 1
            self.floats = self.floats[-1:] + [[t, n]]
    def tick(self):
        self.roll()
        now = self.count()
        n, self.seen = now - self.seen, now
        self.add(n)
    def write(self):
        if self.dirty:
            self.saved_at = self.mono()
            if self.save({"day": self.day, "today": self.done, "total": self.total}) is not False:
                self.dirty = False                           # else it is tried again after SAVE_EVERY
    def on_key(self, key):
        if key == "F13":
            self.tick()
            self.add(1)
            self.hint_until = self.mono() + HINT_S
            TAPPED.set()
    def snapshot(self):
        self.tick()
        t = self.mono()
        if t >= self.next_opt:
            self.next_opt = t + OPT_EVERY
            self.sound = self.get_options(DEFAULTS).get("sound") is True
        if self.dirty and t - self.saved_at >= SAVE_EVERY:
            self.write()
        w = self.words
        floats = []
        for at, n in self.floats:
            stage = int((t - at) / BEAT)
            if stage < 3:
                floats.append((stage, w("功德+%d" % n, "+%d" % n, 11)))
        hit = bool(floats) and floats[-1][0] == 0
        if t < self.banner_until:
            foot = ("banner", w(self.banner[1], self.banner[2], 11))
        elif t < self.hint_until:
            foot = ("hint", w("INS 手動敲一下", "INS  TAP THE FISH", 11))
        else:
            foot = ("total", w("累積 " + grouped(self.total), "TOTAL " + grouped(self.total).replace("萬", "0K"), 11))
        return dict(today=str(self.done), title=w("打字積功德", "MERIT FISH", 12), sub=w("今日", "TODAY", 11),
                    floats=floats, hit=self.serial % 2 + 1 if hit else 0, foot=foot,
                    dim=t - self.last_hit >= DIM_AFTER and t >= self.hint_until)

# ---------------------------------------------------------------- drawing
GOLD = (255, 204, 92)
WOOD, WOOD_HI, WOOD_LO, WOOD_DARK = (170, 96, 42), (214, 140, 72), (122, 64, 26), (48, 22, 8)
CUSHION, CUSHION_LO = (176, 40, 48), (112, 22, 32)

def ellipse(cv, cx, cy, rx, ry, c, a=1.0):
    """Smooth filled ellipse."""
    k = min(rx, ry)
    for yy in range(int(cy - ry - 1), int(cy + ry + 2)):
        for xx in range(int(cx - rx - 1), int(cx + rx + 2)):
            d = math.hypot((xx + 0.5 - cx) / rx, (yy + 0.5 - cy) / ry)
            cv.blend(xx, yy, c, a * _cov((1.0 - d) * k))

def draw_fish(cv, hit):
    """Our own wooden fish: a round hollow block with a loop handle of two curled tails, a long slit mouth ending in
    a round hole, an eye and a few scales, on a red cushion. hit 1 / 2: squashed by the mallet, a lot / a little."""
    squash = {0: 0, 1: 3, 2: 2}[hit]
    cx, rx, ry = 57, 29 + squash, 19 - squash
    base = 67                                                  # the bottom stays on the cushion
    cy = base - ry
    ellipse(cv, cx, 69.5, 35, 4.5, CUSHION_LO)
    ellipse(cv, cx, 67.5, 33, 3.5, CUSHION)
    top = cy - ry
    cv.ring(cx + 1, top + 1, 8, 4.5, WOOD_LO, 0.5, 180)        # the handle
    cv.dot(cx - 7, top + 1.5, 3.2, WOOD_LO)
    cv.dot(cx + 9, top + 1.5, 3.2, WOOD_LO)
    ellipse(cv, cx, cy, rx, ry, WOOD_LO)
    ellipse(cv, cx - 1, cy - 1.5, rx - 2, ry - 2.5, WOOD)
    ellipse(cv, cx - 10, cy - ry * 0.48, rx * 0.36, ry * 0.2, WOOD_HI, 0.85)
    mouth = cy + ry * 0.34
    cv.polyline([(cx - rx + 2, mouth - 2), (cx - rx * 0.45, mouth + 1), (cx + 7, mouth + 1.5)], 3.0, WOOD_DARK)
    cv.dot(cx + 10, mouth + 1.5, 3.8, WOOD_DARK)
    ex, ey = cx - rx * 0.52, cy - ry * 0.16
    cv.dot(ex, ey, 4.2, WOOD_HI)
    cv.dot(ex, ey, 2.3, WOOD_DARK)
    for sx, sy in ((cx + 5, cy - ry * 0.34), (cx + 15, cy - ry * 0.28), (cx + 11, cy + 0.02 * ry)):
        cv.polyline(_arc(sx, sy, 4.5, 3.5, 20, 160, 6), 1.3, WOOD_LO)

def draw_mallet(cv, hit):
    """It swings from a hand just right of the fish: lifted when quiet, down on the block on a hit."""
    hx, hy = {0: (85, 29), 1: (72, 34), 2: (73, 33)}[hit]
    cv.polyline([(hx, hy), (96, 46 if hit == 0 else 41)], 3.0, (196, 150, 96))
    cv.dot(hx, hy, 5.5, (150, 34, 40))
    cv.dot(hx - 1.5, hy - 1.5, 2.0, (214, 82, 82))
    if hit:                                                    # the knock
        for x0, y0, x1, y1 in ((72, 25, 72, 20), (65, 27, 61, 23), (79, 26, 83, 22)):
            cv.polyline([(x0, y0), (x1, y1)], 1.4, GOLD)

def blit(cv, rows, x, y, color, a=1.0):
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != "0" and X0 <= x + dx <= X1:
                cv.blend(x + dx, y + dy, color, a * int(ch, 16) / 15.0)

def put(cv, item, x, y, color, align="c", a=1.0):
    """A text item whose line starts at y; x is its left edge, centre or right edge (align l, c, r). Kept inside the
    safe area."""
    if item[0] == "R":
        width = item[1]
    else:
        size = fit_size(item[1], R - L + 1, (8, 7), 0.16)
        width = smooth_width(item[1], size, 0.16)
    x0 = int(x if align == "l" else x - width / 2.0 if align == "c" else x - width + 1)
    x0 = max(X0, min(x0, X1 + 1 - width))
    if item[0] == "R":
        blit(cv, item[2], x0, y, color, a)
    else:
        if a < 1:
            color = tuple(int(v * a) for v in color)
        draw_smooth(cv, item[1], x0, y + max(0, (item[2] - size) // 2), size, color, 0.16)

def render(s):
    cv = Canvas()
    put(cv, s["title"], L, 2, GOLD, "l")
    put(cv, s["sub"], R, 2, LABEL2, "r")
    draw_fish(cv, s["hit"])
    draw_mallet(cv, s["hit"])
    size = fit_size(s["today"], 46, (18, 16, 14, 12, 11, 9), 0.17)
    rsmooth(cv, s["today"], R, 17, size, LABEL, 0.17)
    for stage, item in s["floats"]:                            # rising and fading
        put(cv, item, 118, (58, 46, 35)[stage], GOLD, "c", (1.0, 0.75, 0.4)[stage])
    kind, item = s["foot"]
    if kind == "banner":
        cv.rrect(X0 + 2, 72, X1 - X0 - 3, 14, 7, GOLD)
        put(cv, item, CX, 73, BLACK)
    else:
        put(cv, item, CX, 74, GRAY1)
    if s["dim"]:
        cv.px = bytearray(v * 2 // 5 for v in cv.px)
    return cv

# ---------------------------------------------------------------- sample screens and checks
# glyphs of the sample screens' Chinese (WenQuanYi Zen Hei, anti-aliased), so that the previews can show Chinese
# without Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "eNq1WDuOHDcQvYoxqTeo4p+6iqCALLIvIShyZAGKHCi0EwcODCcCHBjwaWz5Gq7ip6d7rZnlGPYsdlBvm92sH9+r3rcXxMur"
    "t5evLq9e66fXFwC4PP0P32/ePF2+5j183wP2K6vWdtuyRBuRvb1uYQ/x7+m/yEFu375963/mANZyEIh8jy0CJCsWKQDVnl5l"
    "VT1beb9qE0C03Yv5lPUc4GKN9MyuT9MK92r0JUu1uuFD/qk1/7glOCOyR0Ew1CwzcyWLbB6WLqpbVhLc4kjjKY69I3osf3rN"
    "P5MzmWYlBLV7pcduvlQ1/+a6pzi95zUjInAcJT7mn1k9g2EbltqtjMNyDrqFGYbFrnAx1XjKtj9ve7D/7Jp/Upne49v1bz7H"
    "blULPu531Jk/7PmrCC6OLpl3LPvn1vxTmRu7WdxVfCJl3zSvOh9ywp41Nepr4u4p3zi6Uz9e37DkH7uX+/kowhulWWb2lS5z"
    "X1ucr64xDeev9ylpOTTtKWmesnX//vjtPXuIeHXxvOiI0hGFqq9IERJOpMjx7zi8rqgYGAahlcBRyAED1xuT2scc9lN03D3r"
    "AxLmvSKDt/08hPfn++/vhadPqAwUYmTCngixYMpbzoOhSl9ZvowU0ES6Bi1t1FAM7LCIQtkT6GFHmAMHWMNM590yHMP78M39"
    "6uGgX+djypQG2VmN5bTyBkrUWIQ//oWVDyKzGN7vv641p7XSLRMVpEyVGV1QlEvR9GsmqBA5oo1ib0AVkeS7MT+Bto5/tDCB"
    "IcUlp/EUrir3X1a6J4KcI0D0uSMr8wGNWhpYrd7njz+uhcex8GdSN82Evoj+7X3b6b5yugbL4f31w6e74dmOtDFymMfB1yFo"
    "uM4hQhaFr9GY5TpqHGe2SCClbLqdq6yKENo1kqKmwANYZ3AukUdWoY6EJUMdh8FDKhSYp8z0DBfD++nDInPKcR7h2VKLz8Im"
    "vZEyoLXFWgk2la2kFnpqp5RHjmCt7aNrLAn28Ud7JtKidR9Pkqj+jlCyVCrVNCurRcDGKMBC3GhWvRzep1+WwsPaXC6uo6Q1"
    "u+InMqYYM9FpJaBPVoUhE3JiS9CDrsAkwVuf140PNjllOzvq7CAYVmlsyo0QRWq0e6g533GelLxmDX1Q5yif3XCA6QynRlAu"
    "ma5QrP4SdFCJZ6Jx1QlZjDKNdBG3ldlKWKvBxBHKGHoQDi0B78qRBIXq5/j8YggHev35473g8QxZ1ScsND7diQJ7OprkGxL6"
    "IHSHXWM8OhHOeazzybrd2egnnGUZlqCrbjn4ri0rldeS1LDPN6S99xv/Nsbg6WZoeRsgE3rPhS+z8tkGFMrqw4MtENjH4mi8"
    "b7GItI9Ar6fkZDeOrkvyspnwKjrsTEq9a0R1ci5mSCA8UPnP3353M3h8pj1nWOQFKLOw2Eaz3OKjfgepuEIVr1D5LeAVVl+f"
    "LX4YtiGmvUHINqbVfiH4QdzLZ34fBE0ooXVno1bkYkLjN9XHRKbZRn6tmDJlpH5IGteqzUByzg3VSSW36bdrrIp8LzUG7/87"
    "IGiway4KVSTuqatYYzY8849/Z3iI0qCn43Yj+Hfv/gZTIuY2"
)

def preview_text():
    return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))

class Fake:
    """A fake timer, date and key counter."""
    def __init__(self, day=(2026, 9, 18)):
        self.t, self.n, self.day = 1000.0, 0, datetime.date(*day)
    def mono(self):
        return self.t
    def count(self):
        return self.n
    def date(self):
        return self.day

class FakeKnocker:
    def __init__(self): self.knocks = 0
    def knock(self): self.knocks += 1

def sample_app(f, text=None, saved=None, writes=None, options=None):
    def load(defaults):
        return dict(defaults, **(saved or {}))
    a = App(persist=False, count=f.count, mono=f.mono, today=f.date, load=load,
            save=(writes.append if writes is not None else None), options=options or (lambda d: dict(d)),
            text=text, knocker=FakeKnocker())
    return a

def preview_snapshots(text):
    def at(today, total):
        f = Fake()
        a = sample_app(f, text, {"day": "2026-09-18", "today": today, "total": total})
        a.hint_until = 0.0
        return f, a
    f, a = at(326, 48210)
    one = a.snapshot()
    f, a = at(741, 52003)
    f.n += 3
    two = a.snapshot()
    f, a = at(999, 60517)
    f.n += 1
    three = a.snapshot()
    return [("1_quiet.png", one), ("2_typing.png", two), ("3_milestone.png", three)]

def previews():
    return preview_snapshots(preview_text())

def glyph_needs():
    """(px, char) pairs that drawing the sample screens asks for."""
    class Spy:
        def __init__(self): self.need = set()
        def raster(self, s, px):
            self.need.update((px, ch) for ch in s)
            return 10, tuple("f" * 10 for _ in range(px + 2))
    spy = Spy()
    preview_snapshots(spy)
    return spy.need

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("keys are chord-only", sorted(KEYS), [0x7C])
    check("F12 is not the quit key", QUIT_KEY, False)
    check("INS table", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+ESC": "QUIT"})
    # the hook's part: a number goes up, nothing else is kept; the INS tap's own code is not a key press
    before = COUNT[0]
    for vk in (0x41, 0x20, 0x0D, 0x10, 0x7B):
        watch_key(vk)
    for vk in (0x7C, 0x7D, 0x7E, 0x7F):
        watch_key(vk)
    check("five keys, five presses", COUNT[0] - before, 5)
    check("the sound thread is told", TAPPED.is_set(), True)
    # counting, saving
    f, writes = Fake(), []
    a = sample_app(f, saved={"day": "2026-09-18", "today": 10, "total": 500}, writes=writes)
    a.words.ready = True
    s = a.snapshot()
    check("carries on from the save", (s["today"], a.total, s["floats"], s["hit"]), ("10", 500, [], 0))
    f.n += 4; s = a.snapshot()
    check("four presses", (s["today"], a.total, s["floats"], s["hit"] > 0), ("14", 504, [(0, ("S", "+4", 11))], True))
    check("not written yet", writes, [])
    f.t += 0.2; f.n += 1; s = a.snapshot()
    check("presses within a beat share one float", s["floats"], [(0, ("S", "+5", 11))])
    f.t += BEAT; s = a.snapshot()
    check("it rises", ([x[0] for x in s["floats"]], s["hit"]), ([1], 0))
    first = a.serial
    f.n += 1; s = a.snapshot()
    check("a new one below the old", ([x[0] for x in s["floats"]], a.serial), ([1, 0], first + 1))
    f.t += 3 * BEAT + 0.01; s = a.snapshot()
    check("they go", s["floats"], [])
    f.t += SAVE_EVERY; a.snapshot()
    check("written once, numbers and date only", writes, [{"day": "2026-09-18", "today": 16, "total": 506}])
    f.t += SAVE_EVERY; a.snapshot()
    check("nothing new, not written again", len(writes), 1)
    a.on_key("F13")
    check("INS taps once", (a.done, a.total), (17, 507))
    f.n += 2; a.stop()
    check("stop writes the rest", writes[-1], {"day": "2026-09-18", "today": 19, "total": 509})
    # a new day
    f.day = datetime.date(2026, 9, 19); f.n += 1
    s = a.snapshot()
    check("today starts again, the total goes on", (s["today"], a.total), ("1", 510))
    b = sample_app(Fake((2026, 9, 20)), saved={"day": "2026-09-18", "today": 19, "total": 509})
    check("an old day in the save", (b.done, b.total), (0, 509))
    b = sample_app(Fake(), saved={"day": "2026-09-18", "today": -4, "total": -1})
    check("negative numbers in the save", (b.done, b.total), (0, 0))
    # the save file: a backup copy, a damaged or missing file, a failed write
    folder = tempfile.mkdtemp(prefix="azoth_sim_")
    path = os.path.join(folder, "counts.json")
    blank = {"day": "", "today": 0, "total": 0}
    saved = {"day": "2026-09-18", "today": 7, "total": 900}
    def damage(p, text=""):
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    def on_disk():
        out = {}
        for name in sorted(os.listdir(folder)):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                out[name] = f.read()
        return out
    def open_app(clock):
        return App(count=clock.count, mono=clock.mono, today=clock.date, load=lambda d: load_counts(d, path),
                   save=lambda d: save_counts(d, path), options=lambda d: dict(d), knocker=FakeKnocker())
    check("no file yet", load_counts(blank, path), blank)
    check("written, with a copy", (save_counts(saved, path), sorted(on_disk())), (True, ["counts.json", "counts.json.bak"]))
    check("read back", load_counts(blank, path), saved)
    for bad in ("", "{not json", "[1]", "{}"):
        damage(path, bad)
        check("main file %r: the copy is used" % bad, load_counts(blank, path), saved)
    os.remove(path)
    check("main file gone: the copy is used", load_counts(blank, path), saved)
    damage(path); damage(path + ".bak")
    before = on_disk()
    f = Fake((2026, 9, 21))
    a = open_app(f)
    f.t += SAVE_EVERY + 1; a.snapshot(); a.stop()
    check("nothing loaded, nothing typed: nothing written", (a.dirty, on_disk() == before), (False, True))
    os.remove(path); os.remove(path + ".bak")
    os.mkdir(path)                                           # a target that cannot be replaced
    check("a failed write is reported", save_counts(saved, path), False)
    a = open_app(f)
    f.n += 5; a.snapshot(); f.t += SAVE_EVERY; a.snapshot()
    check("and stays to be written", (a.dirty, a.total), (True, 5))
    os.rmdir(path)
    f.t += SAVE_EVERY; a.snapshot()
    check("then it is written", (a.dirty, load_counts(blank, path)["total"]), (False, 5))
    tries = []
    a = sample_app(Fake(), writes=None)
    a.save, a.dirty = lambda d: tries.append(1) or len(tries) > 1, True
    a.stop()
    check("stop retries a failed write", (len(tries), a.dirty), (2, False))
    for name in os.listdir(folder):
        os.remove(os.path.join(folder, name))
    os.rmdir(folder)
    # milestones
    check("milestone", [milestone(*p) and milestone(*p)[0] for p in ((99, 100), (100, 101), (90, 600), (0, 99))],
          [100, None, 500, None])
    f = Fake()
    a = sample_app(f, saved={"day": "2026-09-18", "today": 999, "total": 999})
    a.words.ready = True
    f.n += 1
    check("banner", a.snapshot()["foot"], ("banner", ("S", "1000 TODAY", 11)))
    f.t += BANNER_S + HINT_S
    check("then the total", a.snapshot()["foot"], ("total", ("S", "TOTAL 1,000", 11)))
    check("large totals are short", [grouped(n) for n in (0, 1234567, 123456789)], ["0", "1,234,567", "12345萬"])
    # dimming
    f.t += DIM_AFTER
    check("dimmed when idle", a.snapshot()["dim"], True)
    f.n += 1
    check("bright again", a.snapshot()["dim"], False)
    # sound: off unless chosen
    opts = {"sound": False}
    f = Fake()
    a = sample_app(f, options=lambda d: dict(opts))
    a.start()
    def tap_and_wait():
        a.on_key("F13")
        time.sleep(0.2)
        return a.knocker.knocks
    check("silent by default", (DEFAULTS["sound"], tap_and_wait()), (False, 0))
    opts["sound"] = True
    f.t += OPT_EVERY + 0.1; a.snapshot()
    check("sound switched on in the store", tap_and_wait(), 1)
    a.stop()
    check("thread ended", a.thread.is_alive(), False)
    with wave.open(io.BytesIO(knock_wav()), "rb") as w:
        n = w.getnframes()
        smp = struct.unpack("<%dh" % n, w.readframes(n))
        check("wav", (w.getnchannels(), w.getsampwidth(), w.getframerate(), n), (1, 2, RATE, int(0.14 * RATE)))
    check("soft and starts and ends quietly", (0 < max(map(abs, smp)) < 32767 * 0.36, smp[0], abs(smp[-1])), (True, 0, 0))
    class Winsound:                                          # the first knock fails, as without an audio device
        SND_MEMORY, SND_NODEFAULT, calls = 4, 2, 0
        def PlaySound(self, data, flags):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("Failed to play sound")
    had, old = "winsound" in sys.modules, sys.modules.get("winsound")
    try:
        fw = sys.modules["winsound"] = Winsound()
        k = Knocker(); k.knock(); k.knock()
        check("one failed knock does not end the sound", fw.calls, 2)
        sys.modules["winsound"] = None                       # importing it now fails, as away from Windows
        k = Knocker(); k.knock(); k.knock()
        check("no winsound, no crash", k.snd, False)
    finally:
        if had: sys.modules["winsound"] = old
        else: sys.modules.pop("winsound", None)
    # screens inside the safe area, Chinese and English, with big numbers
    def outside(sn):
        cv = render(sn)
        return any(any(cv.px[y * W * 3:(y * W + X0) * 3]) or any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3])
                   for y in range(H))
    wrong = []
    for text in (preview_text(), None):
        for today, total in ((0, 0), (99, 10 ** 6), (10 ** 7, 10 ** 9)):
            f = Fake()
            a = sample_app(f, text, {"day": "2026-09-18", "today": today, "total": total})
            a.words.ready = True
            for step, n in enumerate((0, 1, 1, 100000, 0, 0, 0)):
                f.n += n; f.t += BEAT if step != 2 else 0.1
                if step == 5:
                    a.hint_until = a.banner_until = 0.0
                if step == 6:
                    f.t += DIM_AFTER
                if outside(a.snapshot()):
                    wrong.append((today, step))
    check("inside the safe area", wrong[:3], [])
    table = preview_text().t
    check("every character of the sample screens has a glyph",
          sorted(p for p in glyph_needs() if p[1] not in table.get(str(p[0]), {})), [])
    print("merit sim:", "ok" if ok else "FAILED")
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
