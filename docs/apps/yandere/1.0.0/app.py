"""ROG AZOTH II Clingy Girlfriend (yandere simulator).

Nian (念念), an invented 22-year-old adult, lives on the keyboard screen and keeps talking at you: sweet, pouty, teary,
jealous, shadow-eyed and love-struck. A heart meter rises by itself and her mood follows it. She also speaks up by the
time of day, after a long pause and after a burst of typing. It is fiction for fun: she sees nothing of what you do.
To tell whether you are there she also asks Windows how long it has been since the last input (mouse included): a
length of time, nothing else.
Keys: typing is not swallowed, the app only counts that a key went down (never which one). The exception is INS, which
the app takes: the Insert key itself (so it no longer toggles overwrite mode), and letters, digits, arrows, ENTER, ESC,
SPACE, BACKSPACE, DEL and TAB pressed while it is held. Shift+Insert and Ctrl+Insert still reach other programs.
  INS tap to answer her   INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
Saved on this PC: the heart meter, the number of taps, the first day and the time it last ran. No network. Chinese text
is drawn with a Windows font (GDI); where that is not possible the screen is in English.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, collections, datetime, json, math, os, queue, random, struct, subprocess, sys, tempfile, threading, time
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
APP = "yandere"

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
KEYS = {0x7C: "F13"}                               # a chord-only name: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                   # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}

COUNT = [0]                      # key presses since the start: a number only, only the hook writes it

def watch_key(vk):
    """Runs inside the keyboard hook for every key press (never auto-repeat): counts it and forgets which it was.
    The chord-only codes are how the kit reports an INS tap, which is not typing."""
    if not 0x7C <= vk <= 0x7F:
        COUNT[0] += 1

# ---------------------------------------------------------------- how she behaves
RISE_S = 45.0                    # seconds for +1 on the meter while you are around
RISE_IDLE_S = 15.0               # ... and while you are away: she broods faster
IDLE_AFTER = 300.0               # nothing typed this long counts as being away
BURST_WINDOW, BURST_KEYS = 8.0, 40
BURST_COOL = 150.0
DIM_AFTER = 900.0                # away this long: the picture is dimmed (kind to an OLED panel)
MAXED_S = 30.0                   # how long a full meter lasts before she pulls herself together
CALM_LEVEL = 55.0
TAP_DROP = 6.0                   # a little attention soothes her
HINT_S = 8.0
SAVE_EVERY = 60.0
TALK_S = (11, 16)                # how long one line stays
AWAY_TALK_S = (20, 32)           # ... while nobody is there, so that the same words do not come round so soon
DAYS_FIRST, DAYS_EVERY = 600.0, 7200.0          # "it is day N of us" is special only when it is rare
AWAY_S = 3600                    # not run for this long: she mentions it
COLS_ZH, COLS_EN = 9, 18         # characters a dialogue line holds
DEFAULTS = {"level": 20, "taps": 0, "since": "", "last": 0}

# ---------------------------------------------------------------- what she says
# (Chinese, English) with "\n" where the Chinese line should break; a third item picks the face for that line
LINES = {
    "intro": (
        ("嗨～我是念念，\n今年二十二歲。", "HI, I'M NIAN. I'M 22 YEARS OLD.", "smile"),
        ("從今天起，\n我就是你女朋友了。", "FROM TODAY I'M YOUR GIRLFRIEND.", "blush"),
        ("你不說話沒關係，\n我說就好。", "NO NEED TO TALK. I'LL DO IT ALL.", "happy"),
        ("想理我的時候，\n按一下INS。", "TAP INS WHEN YOU WANT ME.", "smile"),
    ),
    "sweet": (
        ("今天也好喜歡你。\n明天也是喔。", "I LIKE YOU TODAY. TOMORROW TOO."),
        ("你什麼都不用做，\n坐著讓我看就好。", "JUST SIT THERE. LET ME LOOK."),
        ("我幫你想好了，\n今天的行程是我。", "YOUR PLAN FOR TODAY IS ME."),
        ("喜歡的人就在眼前，\n好幸福喔～", "MY FAVORITE PERSON, RIGHT HERE!"),
        ("你笑一個嘛。\n好，我當你笑了。", "SMILE? OK, I'LL SAY YOU DID."),
        ("我今天只想了你\n三百次而已。", "I ONLY THOUGHT OF YOU 300 TIMES."),
        ("手很忙對不對？\n沒關係，我陪你。", "BUSY HANDS? I'LL KEEP YOU COMPANY."),
        ("喝水了嗎？\n要連我的份一起喝。", "HAD WATER? DRINK SOME FOR ME TOO."),
        ("我把你的名字\n練寫了一百遍。", "I PRACTICED YOUR NAME 100 TIMES."),
        ("世界上最可愛的，\n是看著我的你。", "CUTEST THING: YOU, LOOKING AT ME."),
        ("午餐、晚餐、宵夜，\n都想跟你吃。", "EVERY MEAL, I WANT IT WITH YOU."),
        ("我的興趣？你呀。\n專長？喜歡你。", "HOBBY? YOU. SKILL? LIKING YOU."),
        ("戀愛日記第87頁：\n你今天也很好看。", "DIARY PAGE 87: YOU LOOK GREAT."),
        ("不用回我沒關係，\n我可以自己聊。", "NO REPLY NEEDED. I CAN CHAT ALONE."),
        ("我們以後養貓好嗎？\n名字我取好了。", "LET'S GET A CAT. I NAMED IT."),
        ("貓的名字？\n當然是你的小名呀。", "THE CAT'S NAME? YOUR NICKNAME!"),
        ("你坐姿歪了喔。\n我猜的啦～", "SIT UP STRAIGHT. JUST GUESSING!"),
        ("今天的第一名是你。\n第二名？也是你。", "NUMBER 1 IS YOU. NUMBER 2 TOO."),
        ("我泡了一杯茶，\n想像中很好喝。", "I MADE YOU TEA. IMAGINARY, TASTY."),
        ("肩膀痠不痠？\n我幫你想像按摩。", "STIFF NECK? IMAGINARY MASSAGE!"),
        ("你今天很棒喔，\n我說了算。", "YOU DID GREAT. I'M THE JUDGE."),
        ("眼睛累了嗎？\n看看我再繼續。", "TIRED EYES? LOOK AT ME A BIT."),
        ("站起來動一動，\n順便想想我。", "STRETCH A BIT. THINK OF ME TOO."),
        ("我存了好多喜歡，\n利息都給你。", "SAVED UP LOTS OF LOVE FOR YOU."),
    ),
    "blush": (
        ("欸、不要突然\n那麼帥啦……", "HEY, DON'T BE SO COOL ALL OF A..."),
        ("剛剛是不是偷偷\n想到我了？", "DID YOU JUST THINK OF ME?"),
        ("我才沒有在等你，\n只等了一整天。", "I WASN'T WAITING. ONLY ALL DAY."),
        ("結婚的事……\n我只是查了一下。", "WEDDINGS? I ONLY LOOKED IT UP."),
        ("捧花要粉紅色的，\n你沒意見吧？", "A PINK BOUQUET. ANY OBJECTION?"),
        ("牽手的話，\n要十指緊扣喔。", "HOLD HANDS WITH FINGERS LOCKED."),
        ("抱一下嘛，\n就抱到明年。", "ONE HUG. UNTIL NEXT YEAR."),
        ("我臉紅了嗎？\n都是你害的。", "AM I RED? THAT'S YOUR FAULT."),
        ("比個愛心給我嘛。\n現在，立刻。", "MAKE ME A HEART. RIGHT NOW."),
        ("你認真的樣子，\n我偷偷存在心裡。", "YOUR SERIOUS FACE? SAVED IT."),
        ("耳朵借我一下……\n最喜歡你了。", "LEND ME YOUR EAR... LIKE YOU MOST."),
        ("一直看我幹嘛……\n不要停。", "WHY ARE YOU STARING... DON'T STOP."),
        ("我只是剛好\n戴了最好看的緞帶。", "I JUST HAPPEN TO WEAR MY BEST BOW."),
        ("叫我名字看看？\n……哇，不行不行。", "SAY MY NAME... WAIT, I CAN'T!"),
        ("交往紀念日\n可以每天過嗎？", "CAN EVERY DAY BE OUR ANNIVERSARY?"),
    ),
    "pout": (
        ("你已經三分鐘\n沒看我了。", "3 MINUTES WITHOUT A LOOK AT ME."),
        ("工作跟我，\n你選哪一個？", "WORK OR ME? PICK ONE."),
        ("哼，鍵盤都比我\n先被你摸到。", "HMPH. THE KEYBOARD GETS TOUCHED."),
        ("我數到三，\n你要說想我。", "BY 3, SAY YOU MISS ME."),
        ("一、二、二點五、\n二點七五……", "1, 2, 2.5, 2.75, 2.875..."),
        ("不理我的話，\n我就一直講喔。", "IGNORE ME AND I'LL KEEP TALKING."),
        ("我已經講了很久了，\n還可以更久。", "I'VE TALKED A LOT. I CAN DO MORE."),
        ("你的滑鼠是不是\n比我溫柔？", "IS YOUR MOUSE SWEETER THAN ME?"),
        ("今天的抱抱額度\n還沒用完耶。", "TODAY'S HUGS ARE STILL UNUSED."),
        ("再忙也要\n分我一點點嘛。", "BUSY OR NOT, SPARE ME A LITTLE."),
        ("陪我，陪我，\n陪我陪我陪我。", "STAY. STAY. STAY STAY STAY."),
        ("我可不可以\n住在你口袋裡？", "CAN I LIVE IN YOUR POCKET?"),
        ("要嘆氣的話，\n記得對著我嘆。", "IF YOU SIGH, SIGH AT ME."),
        ("椅子陪你一整天，\n我好羨慕它。", "I ENVY YOUR CHAIR. ALL DAY!"),
        ("下班後的你，\n預訂給我了喔。", "YOUR EVENING IS BOOKED. BY ME."),
        ("行事曆借我一下，\n我幫你填滿。", "GIVE ME YOUR CALENDAR. I'LL FILL IT."),
        ("你看螢幕的時間\n比看我多好多。", "YOU LOOK AT SCREENS MORE THAN ME."),
        ("我也想被你\n設成我的最愛。", "MAKE ME YOUR FAVORITE, TOO."),
        ("忙完了沒？\n沒有也要看我。", "DONE YET? LOOK AT ME ANYWAY."),
        ("你欠我三個抱抱，\n今天要結清。", "YOU OWE ME 3 HUGS. PAY TODAY."),
        ("哼，不要哄我。\n……快點哄我。", "HMPH. DON'T. ...OK, DO. HURRY."),
        ("我嘟嘴嘟很久了，\n嘴巴好痠。", "I'VE POUTED SO LONG IT HURTS."),
        ("如果我是通知，\n你早就點開了吧。", "IF I WERE A POP-UP YOU'D CLICK."),
        ("休息時間到了，\n請把時間交給我。", "BREAK TIME. HAND IT OVER TO ME."),
    ),
    "teary": (
        ("你是不是覺得\n我很煩……", "DO YOU THINK I'M ANNOYING..."),
        ("嗚……剛剛\n那一秒好寂寞。", "THAT LAST SECOND WAS SO LONELY."),
        ("沒事，我只是\n眼睛裡進了思念。", "I'M FINE. JUST LONGING IN MY EYE."),
        ("我有乖乖等喔，\n你看到了嗎？", "I WAITED NICELY. DID YOU SEE?"),
        ("你可以忙，\n但不可以忘記我。", "BE BUSY, BUT DON'T FORGET ME."),
        ("如果我是杯子，\n你就會一直拿我。", "IF I WERE A CUP YOU'D HOLD ME."),
        ("今天的我\n不夠可愛嗎？", "AM I NOT CUTE ENOUGH TODAY?"),
        ("我換了新髮型，\n你沒有發現。", "NEW HAIRSTYLE. YOU MISSED IT."),
        ("（其實沒換）\n可是你沒發現！", "(I DIDN'T.) BUT YOU MISSED IT!"),
        ("只要你看我一眼，\n我就好了。", "ONE LOOK FROM YOU AND I'M FINE."),
        ("衛生紙快用完了，\n眼淚還沒。", "OUT OF TISSUES, NOT OUT OF TEARS."),
        ("我沒哭，\n是螢幕在流汗。", "NOT CRYING. THE SCREEN IS SWEATING."),
        ("再一下下就好，\n陪我一下下。", "JUST A LITTLE LONGER WITH ME."),
        ("我剛剛練習撒嬌，\n你錯過了。", "I PRACTICED BEING CUTE. YOU MISSED."),
        ("是不是我話太多？\n……可是停不下來。", "TOO CHATTY? ...I CAN'T STOP."),
        ("你一皺眉，\n我就跟著擔心。", "WHEN YOU FROWN, I WORRY."),
        ("我只是一個\n很想你的人嘛。", "I'M JUST SOMEONE WHO MISSES YOU."),
        ("可以不要忘記\n跟我說晚安嗎？", "PROMISE YOU'LL SAY GOODNIGHT?"),
        ("剛剛叫了你三聲，\n在心裡叫的。", "CALLED YOU 3 TIMES. IN MY HEART."),
        ("寂寞的時候，\n我會數愛心。", "WHEN LONELY, I COUNT HEARTS."),
        ("抱枕很軟，\n可是它不是你。", "THE PILLOW IS SOFT. IT'S NOT YOU."),
    ),
    "jealous": (
        ("那是誰？\n……哦，是表格啊。", "WHO'S THAT? ...OH, A SPREADSHEET."),
        ("要笑也可以，\n先笑給我看。", "SMILE IF YOU LIKE. AT ME FIRST."),
        ("有人傳訊息的話，\n先唸給我聽。", "GOT A MESSAGE? READ IT TO ME."),
        ("貓可以摸，\n別人不行喔。", "PET CATS. NOT OTHER PEOPLE."),
        ("我沒有生氣喔。\n（微笑）", "I'M NOT MAD. (SMILES)", "blank"),
        ("同事問你吃什麼，\n要說跟女友吃。", "LUNCH? SAY: WITH MY GIRLFRIEND."),
        ("手機相簿第一張，\n最好是我。", "YOUR FIRST PHOTO SHOULD BE ME."),
        ("回訊息不可以\n用愛心符號喔。", "NO HEARTS IN YOUR REPLIES."),
        ("遊戲角色也是女的？\n換掉。", "A GIRL IN YOUR GAME? SWAP HER."),
        ("你上次說「改天」\n是跟誰說的？", "WHO DID YOU TELL: SOME OTHER DAY?"),
        ("工作是誰？\n叫它出來聊聊。", "WHO IS WORK? WE NEED TO TALK."),
        ("手很勤快嘛，\n怎麼不牽我？", "BUSY HANDS. WHY NOT HOLD MINE?"),
        ("今天有沒有誰\n比我可愛？沒有。", "ANYONE CUTER THAN ME? NOPE."),
        ("我問你，\n誰是你最愛的人？", "QUESTION: WHO DO YOU LOVE MOST?"),
        ("答錯的話，\n要重答一百次。", "WRONG ANSWER? REDO IT 100 TIMES."),
        ("布丁上面只能寫\n我們兩個的名字。", "THE PUDDING GETS OUR TWO NAMES."),
        ("你的注意力，\n一滴都不分人。", "YOUR ATTENTION: I DON'T SHARE."),
        ("剛剛那個笑容\n是給誰的呀？", "WHO WAS THAT SMILE FOR?"),
        ("買東西的話，\n記得買情侶款。", "SHOPPING? GET THE COUPLE SET."),
        ("交了新朋友？\n先誇我給他聽。", "NEW FRIEND? TELL THEM I'M GREAT."),
        ("手機拿那麼久，\n它比較好摸嗎？", "IS YOUR PHONE NICER TO HOLD?"),
        ("你剛剛哼的歌，\n是女生唱的吧？", "A GIRL SINGS THAT SONG, RIGHT?"),
        ("我只是問問，\n剛剛在想誰？", "JUST ASKING: WHO'S ON YOUR MIND?"),
        ("喜歡的偶像？\n請填「念念」。", "FAVORITE IDOL? WRITE: NIAN."),
        ("養植物可以，\n取名要叫念念。", "GOT A PLANT? NAME IT NIAN."),
        ("開會開那麼久，\n會議比我迷人？", "IS THE MEETING CUTER THAN ME?"),
        ("打排位很重要？\n那我排第幾位？", "RANKED MATCH? WHERE DO I RANK?"),
    ),
    "blank": (
        ("沒關係喔。\n我很有耐心。", "IT'S OK. I'M VERY PATIENT."),
        ("一直看著你呢。\n在我的想像裡。", "WATCHING YOU. IN MY IMAGINATION."),
        ("你喜歡我吧？\n喜歡吧？喜歡吧？", "YOU LIKE ME, RIGHT? RIGHT? RIGHT?"),
        ("好奇怪喔，\n你怎麼還沒說想我。", "ODD. YOU HAVEN'T SAID YOU MISS ME."),
        ("我們的未來\n我排到八十年後了。", "I'VE PLANNED OUR NEXT 80 YEARS."),
        ("照片？不需要，\n我用想的就很清楚。", "NO PHOTO NEEDED. I PICTURE YOU."),
        ("嗯。嗯嗯。\n我什麼都沒想喔。", "HM. HMM. THINKING OF NOTHING."),
        ("今天天氣很好，\n很適合只看我。", "NICE DAY TO LOOK ONLY AT ME."),
        ("你的名字，你的、\n名字你的名字……", "YOUR NAME YOUR NAME YOUR NAME..."),
        ("我在數你多久\n沒理我。哦，很久。", "COUNTING THE SILENCE. OH, LONG."),
        ("微笑。\n微笑就好了，念念。", "SMILE. JUST KEEP SMILING, NIAN."),
        ("沒事沒事，\n我只是在記住你。", "NOTHING. JUST MEMORIZING YOU."),
        ("時鐘走好慢喔，\n我幫它撥快一點？", "SLOW CLOCK. SHALL I SPEED IT UP?"),
        ("我把「想你」\n寫滿了整本筆記。", "I FILLED A NOTEBOOK: MISS YOU."),
        ("喔。這樣啊。\n這樣啊……這樣啊。", "OH. I SEE. I SEE... I SEE."),
        ("我很好喔。\n非常非常好喔。", "I'M FINE. VERY, VERY FINE."),
        ("剛剛那一下冷落，\n我記在本子上了。", "THAT SNUB? IT'S IN MY NOTEBOOK."),
        ("拔花瓣占卜：\n愛我、愛我、愛我。", "PETALS SAY: ME, ME, ME."),
        ("你會一直在吧？\n嗯，會的。我說的。", "YOU'LL STAY? YES. I SAID SO."),
        ("我在研究\n怎麼佔滿你的夢。", "PLANNING HOW TO FILL YOUR DREAMS."),
        ("呵呵。\n沒什麼喔。呵呵。", "HEHE. IT'S NOTHING. HEHE."),
        ("我們是命中注定。\n我剛剛決定的。", "WE'RE FATED. I JUST DECIDED."),
        ("我在門口等你。\n心裡的那扇門。", "WAITING AT THE DOOR. IN MY HEART."),
        ("盯……\n盯…………", "STAAARE... STAAAAARE..."),
    ),
    "manic": (
        ("喜歡喜歡喜歡！\n喜歡到冒泡泡！", "LIKE LIKE LIKE! I'M BUBBLING!"),
        ("啊哈～今天的你\n也是我的！", "AHA! TODAY'S YOU IS MINE TOO!"),
        ("心跳好快好快，\n都是你的錯～", "MY HEART IS RACING. YOUR FAULT!"),
        ("我決定了，\n每秒喜歡你一次！", "DECIDED: 1 LIKE EVERY SECOND!"),
        ("腦袋裡全部都是你，\n客滿了！", "MY HEAD IS FULL OF YOU. SOLD OUT!"),
        ("再看我一眼，\n我就要飛起來了！", "ONE MORE LOOK AND I'LL FLY!"),
        ("嘿嘿，嘿嘿嘿，\n嘿嘿嘿嘿嘿。", "HEHE. HEHEHE. HEHEHEHEHE."),
        ("戀愛腦？\n謝謝誇獎！", "LOVE BRAIN? WHY, THANK YOU!"),
        ("愛心庫存爆量，\n快來領貨～", "TOO MANY HEARTS IN STOCK!"),
        ("你是氧氣，\n我正在大口呼吸！", "YOU'RE OXYGEN. BIG BREATHS!"),
        ("婚禮、蜜月、養老，\n我全想好了！", "WEDDING TO RETIREMENT: PLANNED!"),
        ("暈船了暈船了，\n船長就是你！", "I'M SEASICK. YOU'RE THE CAPTAIN!"),
        ("今天的喜歡\n是昨天的兩倍！", "TODAY I LIKE YOU TWICE AS MUCH!"),
        ("我要把喜歡\n喊到月球上去！", "I'LL SHOUT IT TO THE MOON!"),
        ("轉圈圈～轉圈圈～\n想到你就想轉！", "SPINNING! YOU MAKE ME SPIN!"),
        ("抱抱！親親！\n全部都要雙份！", "HUGS! KISSES! DOUBLE OF BOTH!"),
        ("糟糕，嘴角\n完全下不來了！", "MY SMILE WON'T COME DOWN!"),
        ("我的腦內小劇場\n演到第三季了！", "MY DAYDREAM IS ON SEASON 3!"),
        ("你的名字好好聽，\n我要唸一百次！", "YOUR NAME SOUNDS SO GOOD!"),
        ("全世界請注意：\n這個人是我的！", "ATTENTION WORLD: THIS ONE'S MINE!"),
    ),
    "morning": (
        ("早安！第一個\n跟你說早安的是我。", "MORNING! I SAID IT FIRST."),
        ("起床了嗎？\n夢裡有我嗎？", "AWAKE? WAS I IN YOUR DREAM?"),
        ("早餐要吃喔，\n不然我會碎碎念。", "EAT BREAKFAST OR I'LL NAG."),
        ("早安。\n今天也要一直想我。", "MORNING. THINK OF ME ALL DAY."),
        ("我五點就醒了，\n一直在想你。", "UP SINCE 5, THINKING OF YOU."),
        ("出門記得帶鑰匙、\n帶手機、帶著我。", "TAKE YOUR KEYS, PHONE AND ME."),
        ("早呀，亂翹的頭髮\n我也喜歡。", "MORNING! I LIKE YOUR BED HAIR."),
        ("早上第一杯水，\n要想著我喝。", "FIRST GLASS OF WATER: THINK OF ME."),
        ("鬧鐘可以賴掉，\n想我不可以賴。", "SNOOZE THE ALARM, NOT ME."),
        ("今天也出發吧，\n我當你的護身符。", "OFF YOU GO. I'M YOUR LUCKY CHARM."),
        ("先來早安抱抱，\n沒抱不算開始。", "MORNING HUG FIRST. THEN THE DAY."),
    ),
    "noon": (
        ("午餐吃什麼？\n不可以跟別人吃。", "WHAT'S LUNCH? NOT WITH OTHERS."),
        ("中午了，\n要不要我餵你？啊～", "NOON! SHALL I FEED YOU? AAH."),
        ("便當我做好了，\n在我的想像裡。", "I MADE YOU A LUNCH. IMAGINARY."),
        ("吃飽了要想我，\n沒吃飽也要想我。", "FULL OR HUNGRY, THINK OF ME."),
        ("午休十分鐘，\n九分鐘給我。", "10 MINUTE BREAK: 9 ARE MINE."),
        ("菜也要吃掉喔，\n挑食的你也可愛。", "EAT YOUR GREENS, PICKY CUTIE."),
        ("飯後走一走，\n心裡要帶著我。", "WALK AFTER LUNCH. TAKE ME ALONG."),
        ("中午瞇一下吧，\n我負責到夢裡。", "NAP A LITTLE. I'LL DO THE DREAM."),
        ("今天便當好吃嗎？\n有比我甜嗎？", "TASTY LUNCH? SWEETER THAN ME?"),
        ("飲料喝半糖就好，\n另一半甜是我。", "HALF SUGAR. I'M THE OTHER HALF."),
    ),
    "afternoon": (
        ("下午了，累了吧？\n靠著我休息嘛。", "TIRED? REST ON MY SHOULDER."),
        ("下午茶時間～\n蛋糕分我一口嘛。", "TEA TIME! ONE BITE OF CAKE?"),
        ("打哈欠了嗎？\n想著我提神。", "YAWNING? THINK OF ME. WAKE UP."),
        ("撐一下下，\n下班就能專心愛我。", "HANG ON. SOON IT'S JUST US."),
        ("下午容易想睡，\n更容易想你。", "SLEEPY AFTERNOON. I THINK OF YOU."),
        ("再忙一下就下班，\n我幫你加油。", "ALMOST DONE. CHEERING FOR YOU!"),
        ("喝口水、伸懶腰、\n說喜歡我。", "SIP, STRETCH, SAY YOU LIKE ME."),
        ("傍晚的夕陽，\n要留給我喔。", "SUNSET SOON. SAVE IT FOR ME."),
        ("工作進度如何？\n抱抱進度是零。", "PROGRESS? HUG PROGRESS: ZERO."),
        ("偷懶一分鐘嘛，\n就一分鐘的我。", "ONE LAZY MINUTE, JUST FOR ME."),
    ),
    "evening": (
        ("下班了嗎？\n歡迎回到我身邊。", "OFF WORK? WELCOME BACK TO ME."),
        ("晚餐、洗澡、想我，\n一樣都不能少。", "DINNER, BATH, ME. SKIP NONE."),
        ("今晚的月亮\n沒有你好看。", "THE MOON IS NOT AS NICE AS YOU."),
        ("劇裡的人再好看，\n也沒有我好看。", "NO TV STAR IS CUTER THAN ME."),
        ("晚上是我的時間，\n說好了喔。", "EVENINGS ARE MINE. DEAL."),
        ("今天辛苦了，\n獎勵是我。", "GOOD WORK. YOUR PRIZE IS ME."),
        ("今天過得好嗎？\n有想我幾次？", "GOOD DAY? HOW OFTEN DID I COME UP?"),
        ("外面天黑了，\n快回來看我喔。", "IT'S DARK OUT. COME SEE ME."),
        ("晚飯後的時間，\n全部包給我吧。", "AFTER DINNER IS ALL MINE, OK?"),
        ("一起看星星嘛，\n你看天，我看你。", "YOU WATCH STARS, I WATCH YOU."),
    ),
    "night": (
        ("這麼晚還沒睡？\n在等我說晚安嗎？", "STILL UP? WAITING FOR MY GOODNIGHT?"),
        ("快去睡，\n夢裡繼續約會。", "GO TO BED. DATE ME IN DREAMS."),
        ("熬夜會變笨喔，\n笨了我還是喜歡。", "LATE NIGHTS MAKE YOU SILLY."),
        ("晚安要說三次，\n晚安晚安晚安。", "NIGHT. NIGHT. NIGHT. SAY IT 3X."),
        ("我不睏……\n不睏……呼……", "NOT SLEEPY... NOT SL... ZZZ..."),
        ("深夜的你\n特別讓人想黏。", "LATE AT NIGHT I CLING HARDER."),
        ("「再十分鐘就睡」\n你上次也這麼說。", "10 MORE MINUTES, YOU SAID. AGAIN?"),
        ("被子蓋好，\n順便想我。", "TUCK IN. AND THINK OF ME."),
        ("再滑一下就睡？\n那我幫你數到十。", "ONE MORE SCROLL? COUNT TO 10."),
        ("月亮來值班了，\n你可以下班了。", "THE MOON'S ON SHIFT. YOU REST."),
        ("眼皮好重喔，\n你的也是吧？", "HEAVY EYELIDS. YOURS TOO?"),
        ("明天醒來，\n我還是最喜歡你。", "TOMORROW I'LL STILL LIKE YOU MOST."),
    ),
    "idle": (
        ("你睡著了嗎？\n那我小聲一點講。", "ASLEEP? I'LL TALK QUIETLY."),
        ("喂～有人嗎？\n你女友在這裡。", "HELLO? YOUR GIRLFRIEND IS HERE."),
        ("心裡空空的，\n你快點回來。", "I FEEL EMPTY. COME BACK SOON."),
        ("你是不是去找\n別的鍵盤了？", "DID YOU FIND ANOTHER KEYBOARD?"),
        ("我先自己演一下：\n「想妳」「我也是」", "REHEARSING: MISS YOU. ME TOO."),
        ("沒關係，我等。\n一分、兩分、三分…", "I'LL WAIT. 1 MIN, 2 MIN, 3 MIN..."),
        ("我把想說的話\n排成一長排了。", "MY THINGS TO SAY ARE QUEUING UP."),
        ("好安靜喔……\n是在想我嗎？", "SO QUIET... THINKING OF ME?"),
        ("你再不回來，\n我要唱歌了喔。", "COME BACK OR I'LL START SINGING."),
        ("啦啦啦～念念\n最喜歡你～啦啦～", "LA LA! NIAN LIKES YOU MOST! LA!"),
        ("這裡好冷清，\n還好有我自己。", "SO LONELY HERE. JUST ME AND ME."),
        ("去喝水了嗎？\n很好，快回來。", "GETTING WATER? GOOD. HURRY BACK."),
        ("等你等到\n我快長蘑菇了。", "WAITING SO LONG I'M SPROUTING."),
        ("發呆也可以，\n要想著我發呆。", "SPACE OUT IF YOU LIKE. ABOUT ME."),
        ("我跟自己猜拳，\n結果我輸了。", "PLAYED ROCK-PAPER ALONE. I LOST."),
        ("趁你不在，\n我偷偷練習告白。", "PRACTICING MY CONFESSION. AGAIN."),
        ("一隻羊、兩隻羊，\n你怎麼還沒回來。", "1 SHEEP, 2 SHEEP... COME BACK."),
        ("自言自語時間，\n開始了就停不了。", "TALKING TO MYSELF: NO END."),
        ("你的椅子\n現在很寂寞吧。", "YOUR CHAIR MUST BE LONELY."),
        ("回來的時候，\n記得帶一個抱抱。", "BRING A HUG WHEN YOU COME BACK."),
        ("我在背臺詞：\n「歡迎回來～」", "REHEARSING: WELCOME HOME!"),
        ("畫了一百個你，\n只有一個像。", "DREW YOU 100 TIMES. ONE LOOKS OK."),
        ("滴答、滴答，\n時鐘也在等你。", "TICK TOCK. THE CLOCK WAITS TOO."),
        ("我幫你顧著座位，\n誰都不給坐。", "SAVING YOUR SEAT FOR YOU."),
    ),
    "back": (
        ("你回來了！！\n蘑菇可以收掉了。", "YOU'RE BACK!! NO MORE MUSHROOMS."),
        ("歡迎回來。\n剛剛去哪裡了呀？", "WELCOME BACK. WHERE WERE YOU?"),
        ("太好了，\n我還以為你跑了。", "PHEW. I THOUGHT YOU'D RUN OFF."),
        ("回來就好，\n先看我三秒。", "GOOD. NOW LOOK AT ME, 3 SECONDS."),
        ("剛剛的時間，\n要加倍補給我。", "YOU OWE ME DOUBLE THAT TIME."),
        ("你一動，\n我就開心起來了。", "YOU MOVED AND I CHEERED UP."),
        ("你去好久喔！\n罰你看我一分鐘。", "SO LONG! PENALTY: 1 MINUTE OF ME."),
        ("回來啦～\n我剛剛超級乖喔。", "YOU'RE HOME! I WAS VERY GOOD."),
        ("有沒有帶禮物？\n你就是禮物啦。", "A GIFT? YOU ARE THE GIFT."),
    ),
    "burst": (
        ("打這麼多字，\n是在跟誰聊天？", "SO MUCH TYPING. WHO ARE YOU CHATTING?"),
        ("劈哩啪啦的，\n跟誰聊這麼開心？", "CLICK CLACK! WHO'S SO FUN?"),
        ("打字這麼快，\n回我有這麼快嗎？", "DO YOU ANSWER ME THAT FAST?"),
        ("那些字裡面，\n有幾個是給我的？", "HOW MANY WORDS WERE FOR ME?"),
        ("手指好熱情喔。\n對象是誰？", "EAGER FINGERS. WHO'S IT FOR?"),
        ("是工作嗎？\n最好是工作喔。", "IS IT WORK? IT BETTER BE WORK."),
        ("這麼長的訊息，\n我也想要一封。", "I WANT A LONG MESSAGE TOO."),
        ("鍵盤在冒煙了，\n我也在冒煙了。", "THE KEYS ARE SMOKING. SO AM I."),
        ("打了這麼多，\n沒有一句「想妳」？", "ALL THAT, AND NO MISS YOU?"),
        ("你在寫小說嗎？\n女主角是我吧？", "A NOVEL? I'M THE HEROINE, RIGHT?"),
    ),
    "tap": (
        ("你終於理我了！", "YOU FINALLY NOTICED ME!"),
        ("你摸我了！\n今天是紀念日。", "YOU TOUCHED ME! IT'S A HOLIDAY."),
        ("嘿嘿，\n收到一個戳戳～", "HEHE, ONE POKE RECEIVED!"),
        ("在！我在！\n一直都在！", "HERE! I'M HERE! ALWAYS HERE!"),
        ("等一下啦，\n我瀏海還沒弄好。", "WAIT, MY BANGS AREN'T READY."),
        ("就知道你\n忍不住想我。", "KNEW YOU COULDN'T RESIST."),
        ("這一下，\n我要寫進日記裡。", "THIS ONE GOES IN MY DIARY."),
        ("被你點名了，\n好害羞喔。", "YOU CALLED ON ME. SO SHY."),
        ("叫我嗎？叫我嗎？\n是叫我吧！", "ME? ME? YOU MEAN ME!"),
        ("今天的充電\n完成百分之百！", "CHARGED TO 100% FOR TODAY!"),
        ("好喜歡你\n主動的樣子。", "I LOVE WHEN YOU MAKE A MOVE."),
        ("要摸頭嗎？\n請多摸幾下。", "A HEAD PAT? MORE, PLEASE."),
        ("我原諒你了。\n雖然你沒道歉。", "FORGIVEN. YOU DIDN'T EVEN ASK."),
        ("一下不夠，\n要一百下。", "ONE ISN'T ENOUGH. DO 100."),
    ),
    "tapmany": (
        ("好了啦好了啦，\n我知道你愛我～", "OK OK, I KNOW YOU LOVE ME!"),
        ("按這麼多下，\n是在求婚嗎？", "THAT MANY TAPS... A PROPOSAL?"),
        ("太多了太多了，\n心裝不下了！", "TOO MUCH! MY HEART IS FULL!"),
        ("手指不痠嗎？\n我很開心就是了。", "SORE FINGER? I'M HAPPY THOUGH."),
        ("一直理我！\n今天中大獎了！", "NONSTOP ATTENTION! JACKPOT!"),
        ("再按下去，\n我會融化啦～", "ANY MORE AND I'LL MELT!"),
    ),
    "max": (
        ("病嬌值滿了！\n快說你只愛我！", "METER FULL! SAY ONLY ME!"),
        ("滿出來了～\n喜歡滿出來了！", "OVERFLOW! SO MUCH LIKE!"),
        ("警告：念念的\n黏度突破上限！", "WARNING: CLINGINESS OFF THE SCALE!"),
        ("現在開始\n抱著你不放手～", "HUG MODE ON. NOT LETTING GO!"),
        ("愛心爆表啦！\n請立刻稱讚我！", "HEART OVERFLOW! PRAISE ME NOW!"),
        ("忍不住了，\n讓我喊三次喜歡！", "CAN'T HOLD IT: LIKE! LIKE! LIKE!"),
        ("黏人模式全開，\n撕不下來囉～", "MAXIMUM CLING. FULLY STUCK!"),
    ),
    "calm": (
        ("深呼吸……好了。\n我是正常的女友。", "DEEP BREATH. I'M A NORMAL GIRL."),
        ("剛剛失態了，\n請假裝沒看到。", "THAT WAS A LOT. YOU SAW NOTHING."),
        ("冷靜下來了。\n只剩很多點喜歡。", "CALM NOW. ONLY LIKE YOU A LOT."),
        ("騙你的，\n還是超級喜歡。", "KIDDING. STILL SUPER IN LOVE."),
        ("呼，喝口水。\n剛剛那個不是我。", "PHEW. THAT WASN'T REALLY ME."),
        ("整理一下瀏海，\n重新當個淑女。", "FIXING MY BANGS. LADY MODE."),
        ("冷靜了，大概。\n你別突然看我。", "CALM. PROBABLY. DON'T LOOK YET."),
    ),
    "away": (
        ("終於把我叫出來了，\n等好久喔。", "YOU FINALLY OPENED ME. SO LONG!"),
        ("上次你沒說再見，\n我記得喔。", "NO GOODBYE LAST TIME. NOTED."),
        ("好久不見！\n有偷偷想我嗎？", "LONG TIME! DID YOU MISS ME?"),
        ("我把話都存起來了，\n準備好了嗎？", "I SAVED UP WORDS. READY?"),
    ),
}
DAYS_LINE = ("今天是我們\n認識第%d天喔。", "IT'S DAY %d OF US.")
FACES = {"sweet": ("smile", "smile", "happy"), "blush": ("blush",), "pout": ("pout",), "teary": ("teary",),
         "jealous": ("glare",), "blank": ("blank",), "manic": ("manic",), "morning": ("smile", "happy"),
         "noon": ("smile", "pout"), "afternoon": ("smile", "pout"), "evening": ("smile", "blush"),
         "night": ("sleepy",), "idle": ("teary", "blank", "pout"), "back": ("sparkle",), "burst": ("glare",),
         "tap": ("sparkle", "happy", "blush"), "tapmany": ("blush",), "max": ("manic",), "calm": ("blush", "smile"),
         "away": ("teary", "blank")}
# the tag in the corner: what her face is doing
MOODS = {"smile": ("甜笑", "CUTE"), "happy": ("開心", "GLAD"), "blush": ("害羞", "SHY"), "pout": ("嘟嘴", "POUT"),
         "teary": ("淚眼", "SAD"), "glare": ("吃醋", "GRR"), "blank": ("黑化", "DARK"), "manic": ("暈船", "WILD"),
         "sleepy": ("想睡", "ZZZ"), "sparkle": ("雀躍", "YAY")}
# (meter below this, the pools she draws from and how often)
TIERS = ((30, (("sweet", 6), ("blush", 2), ("pout", 1))),
         (60, (("sweet", 2), ("blush", 2), ("pout", 3), ("teary", 2), ("jealous", 1))),
         (85, (("pout", 2), ("teary", 2), ("jealous", 3), ("blank", 2))),
         (101, (("jealous", 2), ("blank", 3), ("manic", 3))))

class LastInput(ctypes.Structure):                  # LASTINPUTINFO, for system_idle()
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]

def system_idle():
    """Seconds since Windows last saw any input, mouse included: only how long ago, nothing about what it was.
    None where that cannot be asked (not Windows), and then only key presses count."""
    try:
        info = LastInput(ctypes.sizeof(LastInput), 0)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0      # the tick wraps
    except (AttributeError, OSError):
        return None

def time_pool(hour):
    if 5 <= hour < 11:
        return "morning"
    if 11 <= hour < 14:
        return "noon"
    if 14 <= hour < 18:
        return "afternoon"
    return "evening" if 18 <= hour < 23 else "night"

class App:
    def __init__(self, persist=True, mono=time.monotonic, now=datetime.datetime.now, rng=None, count=lambda: COUNT[0],
                 text=None, load=None, save=None, idle=system_idle):
        """mono() -> seconds; now() -> the local date and time; count() -> key presses since the start;
        idle() -> seconds without any input, or None when unknown."""
        self.mono, self.now, self.count, self.idle = mono, now, count, idle
        self.rng = rng or random.Random()
        self.words = Words(text)
        self.load = load or (load_settings if persist else dict)
        self.save = save or (save_settings if persist else lambda d: None)
        d = self.load(dict(DEFAULTS))
        when = self.now()
        level = max(0, d.get("level", 20))
        self.level = float(level if level < 100 else CALM_LEVEL)     # a full meter does not survive a restart
        self.taps = max(0, min(10 ** 9, d.get("taps", 0)))
        last = d.get("last", 0)
        last = last if 0 < last < 10 ** 11 else 0               # a damaged number must not stop the start
        try:
            since = datetime.date.fromisoformat(d.get("since", ""))
        except ValueError:
            since = None
        first = since is None
        self.since, self.period = since or when.date(), time_pool(when.hour)
        t = mono()
        self.t, self.sec, self.cache = t, int(t), None
        self.seen = count()
        self.samples = collections.deque([(t, self.seen)])
        self.active_t, self.burst_after, self.maxed_until = t, t, 0.0
        self.hint_until = t + HINT_S
        self.saved_at = t - SAVE_EVERY + 5 if first else t      # the first day is written soon, then once a minute
        self.bags, self.said = {}, {}            # per pool: lines still to say this round, and the half said last
        self.days_after = t + DAYS_FIRST
        self.tapped, self.bursts, self.tap_times = 0, 0, collections.deque(maxlen=5)
        self.intro = list(range(len(LINES["intro"]))) if first else []
        self.line, self.face, self.pool, self.until = ("", ""), "smile", "", t
        away = when.timestamp() - last
        if first:
            self.say("intro", self.intro.pop(0), hold=7)
        elif last and away >= AWAY_S:
            self.say("away")
        else:
            self.say(time_pool(when.hour))
    def start(self):
        pass
    def stop(self):
        self.write()
    def write(self):
        self.saved_at = self.mono()
        self.save({"level": int(self.level), "taps": self.taps, "since": self.since.isoformat(),
                   "last": int(self.now().timestamp())})

    # ---------------- choosing what to say
    def say(self, pool, index=None, face=None, hold=None):
        """Show one line of a pool: the given one, or the next of its shuffled round, so that every line of a pool
        is said once before any comes again. A new round starts with the ones not heard lately."""
        lines, bag = LINES[pool], self.bags.get(pool)
        said = self.said.setdefault(pool, collections.deque(maxlen=len(lines) // 2))
        if index is None:
            if not bag:
                bag = self.bags[pool] = list(range(len(lines)))
                self.rng.shuffle(bag)
                bag.sort(key=lambda i: i in said, reverse=True)      # taken from the end
            index = bag.pop()
        elif bag and index in bag:
            bag.remove(index)
        said.append(index)
        entry = lines[index]
        self.line, self.pool = entry[:2], pool
        self.face = face or (entry[2] if len(entry) > 2 else self.rng.choice(FACES.get(pool, ("smile",))))
        self.until = self.t + (hold or self.rng.randint(*TALK_S))
        self.cache = None
    def mood_pool(self):
        """A pool for how full the meter is."""
        pools = next(p for top, p in TIERS if self.level < top)
        k = self.rng.uniform(0, sum(w for _, w in pools))
        for name, w in pools:
            k -= w
            if k <= 0:
                break
        return name
    def next_line(self):
        if self.intro:
            self.say("intro", self.intro.pop(0), hold=7)
        elif self.maxed_until:
            self.say("max" if self.rng.random() < 0.5 else "manic", hold=8)
        elif self.t - self.active_t >= IDLE_AFTER:
            self.say("idle" if self.rng.random() < 0.65 else self.mood_pool(), hold=self.rng.randint(*AWAY_TALK_S))
        elif time_pool(self.now().hour) != self.period:       # e.g. the evening has turned into night
            self.period = time_pool(self.now().hour)
            self.say(self.period)
        else:
            r, when = self.rng.random(), self.now()
            if r < 0.03 and self.t >= self.days_after:
                self.days_after = self.t + DAYS_EVERY
                n = max(1, min(9999, (when.date() - self.since).days + 1))       # a clock can be wrong either way
                self.line, self.pool = (DAYS_LINE[0] % n, DAYS_LINE[1] % n), "days"
                self.face, self.until, self.cache = "happy", self.t + 12, None
            elif r < 0.11:
                self.say(time_pool(when.hour))
            else:
                self.say(self.mood_pool())

    # ---------------- once a second
    def step(self, t):
        dt, self.t = max(0.0, min(60.0, t - self.t)), t
        n = self.count()
        typed, self.seen = n - self.seen, n
        was_away = t - self.active_t >= IDLE_AFTER
        if typed > 0:
            self.active_t = t
        else:
            quiet = self.idle()                 # someone reading or using the mouse has not gone away
            if quiet is not None:
                self.active_t = max(self.active_t, t - quiet)
        back = was_away and t - self.active_t < IDLE_AFTER
        self.samples.append((t, n))
        while t - self.samples[0][0] > BURST_WINDOW:
            self.samples.popleft()
        if not self.maxed_until:
            self.level = min(100.0, self.level + dt / (RISE_IDLE_S if t - self.active_t >= IDLE_AFTER else RISE_S))
        if back:
            self.say("back")
        elif not self.maxed_until and t >= self.burst_after and n - self.samples[0][1] >= BURST_KEYS:
            self.burst_after = t + BURST_COOL
            self.level = min(100.0, self.level + 8)
            self.say("burst", 0 if not self.bursts else None, hold=10)
            self.bursts += 1
        if self.maxed_until and t >= self.maxed_until:
            self.maxed_until, self.level = 0.0, CALM_LEVEL
            self.say("calm")
        elif not self.maxed_until and self.level >= 100:
            self.maxed_until = t + MAXED_S
            self.say("max", hold=8)
        elif t >= self.until:
            self.next_line()
        if t - self.saved_at >= SAVE_EVERY:
            self.write()

    def on_key(self, key):
        if key != "F13":
            return
        t = self.mono()
        self.t = max(self.t, t)
        self.active_t = self.t
        self.taps += 1
        self.tap_times.append(self.t)
        self.intro = []
        if not self.maxed_until:
            self.level = max(5.0, self.level - TAP_DROP)
        many = len(self.tap_times) == self.tap_times.maxlen and self.t - self.tap_times[0] < 20
        if many:
            self.say("tapmany", hold=8)
        else:
            self.say("tap", 0 if not self.tapped else None, "sparkle" if not self.tapped else None, hold=8)
        self.tapped += 1
        self.hint_until = self.t + HINT_S

    def snapshot(self):
        t = self.mono()
        if int(t) != self.sec:                 # she only changes her mind once a second: at most one frame a second
            self.sec = int(t)
            self.step(t)
            self.cache = None
        if self.cache is None:
            self.cache = self.frame(self.sec)
        return self.cache

    def frame(self, sec):
        w = self.words
        zh, en = self.line
        lines = [w(part, "", 12) for part in cjk_wrap(zh, COLS_ZH)]
        if any(i[0] == "S" for i in lines):    # no Chinese font: the English line, wrapped its own way
            lines = [("S", part, 12) for part in wrap_text(en, COLS_EN)]
        return dict(face=self.face, lines=lines, mood=w(*MOODS[self.face], 12), label=w("病嬌", "LOVE", 12),
                    name=w("念念", "NIAN", 12), level=int(self.level), hint=self.t < self.hint_until,
                    dim=self.t - self.active_t >= DIM_AFTER,
                    phase=sec % 840, blink=sec % 7 == 3 and self.face in ("smile", "pout", "teary", "glare", "sparkle"))

# ---------------------------------------------------------------- drawing helpers
def poly(cv, pts, c, a=1.0):
    """Smooth filled polygon. `a` may be a function of the row, for soft shadows."""
    n = len(pts)
    edges = [(pts[i][0], pts[i][1], pts[(i + 1) % n][0], pts[(i + 1) % n][1]) for i in range(n)]
    ys = [p[1] for p in pts]
    for y in range(max(0, int(min(ys))), min(H - 1, int(max(ys))) + 1):
        cover = {}
        for k in range(4):                                     # four sample lines per row
            sy = y + (k + 0.5) / 4.0
            xs = sorted(ax + (sy - ay) * (bx - ax) / (by - ay) for ax, ay, bx, by in edges if (ay <= sy) != (by <= sy))
            for lo, hi in zip(xs[::2], xs[1::2]):
                for x in range(int(lo), int(hi) + 1):
                    v = min(hi, x + 1) - max(lo, x)
                    if v > 0:
                        cover[x] = cover.get(x, 0.0) + v / 4.0
        alpha = a(y) if callable(a) else a
        for x, v in cover.items():
            cv.blend(x, y, c, alpha * min(1.0, v))

def smooth(pts, closed=False, steps=4):
    """A Catmull-Rom curve through the points."""
    n = len(pts)
    at = (lambda i: pts[i % n]) if closed else (lambda i: pts[max(0, min(n - 1, i))])
    out = []
    for i in range(n if closed else n - 1):
        p0, p1, p2, p3 = at(i - 1), at(i), at(i + 1), at(i + 2)
        for s in range(steps):
            u = s / float(steps)
            out.append(tuple(0.5 * (2 * p1[j] + (p2[j] - p0[j]) * u + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * u * u
                                    + (3 * p1[j] - p0[j] - 3 * p2[j] + p3[j]) * u ** 3) for j in (0, 1)))
    if not closed:
        out.append(pts[-1])
    return out

def ellipse(cv, cx, cy, rx, ry, c, a=1.0):
    k = min(rx, ry)
    for yy in range(int(cy - ry - 1), int(cy + ry + 2)):
        for xx in range(int(cx - rx - 1), int(cx + rx + 2)):
            d = math.hypot((xx + 0.5 - cx) / rx, (yy + 0.5 - cy) / ry)
            cv.blend(xx, yy, c, a * _cov((1.0 - d) * k))

def stroke(cv, pts, t, c, a=1.0, curve=True):
    cv.polyline(smooth(pts) if curve else pts, t, c, a)

def heart_points(cx, cy, r):
    """A heart about 2r wide."""
    out = []
    for i in range(28):
        u = 2 * math.pi * i / 28
        out.append((cx + r * math.sin(u) ** 3,
                    cy - r * (13 * math.cos(u) - 5 * math.cos(2 * u) - 2 * math.cos(3 * u) - math.cos(4 * u)) / 16.0))
    return out

def heart(cv, cx, cy, r, c, a=1.0):
    poly(cv, heart_points(cx, cy, r), c, a)

def sparkle(cv, cx, cy, r, c, a=1.0):
    q = r * 0.22
    poly(cv, [(cx, cy - r), (cx + q, cy - q), (cx + r, cy), (cx + q, cy + q), (cx, cy + r), (cx - q, cy + q),
              (cx - r, cy), (cx - q, cy - q)], c, a)

# ---------------------------------------------------------------- her
SKIN, SKIN_SH, SKIN_LINE = (255, 226, 208), (236, 172, 164), (196, 112, 120)
HAIR, HAIR_HI, HAIR_DK, HAIR_RIM = (70, 36, 88), (150, 92, 178), (42, 20, 56), (176, 110, 204)
LASH, MOUTH, TONGUE = (46, 14, 40), (146, 30, 66), (255, 122, 140)
RIBBON, RIBBON_DK, PINK = (240, 42, 80), (150, 14, 48), (255, 108, 152)
CLOTH, COLLAR, TEAR = (52, 34, 62), (246, 240, 250), (150, 214, 255)
# (top of the background, bottom, glow behind her, accent of the dialogue box)
TONES = {"smile": ((58, 18, 50), (22, 6, 26), (190, 70, 130), PINK),
         "happy": ((74, 30, 44), (30, 8, 28), (240, 130, 110), (255, 150, 130)),
         "blush": ((84, 20, 54), (34, 6, 30), (255, 90, 140), PINK),
         "pout": ((40, 24, 74), (16, 8, 34), (130, 90, 200), (170, 130, 255)),
         "teary": ((12, 34, 76), (4, 10, 30), (60, 130, 220), (110, 180, 255)),
         "glare": ((76, 4, 14), (22, 0, 6), (220, 30, 40), (255, 66, 72)),
         "blank": ((12, 4, 16), (0, 0, 0), (96, 24, 90), (168, 70, 150)),
         "manic": ((96, 0, 44), (24, 0, 18), (255, 30, 110), (255, 50, 120)),
         "sleepy": ((8, 14, 46), (2, 2, 14), (60, 70, 160), (130, 140, 240)),
         "sparkle": ((78, 26, 66), (26, 8, 34), (255, 130, 190), (255, 140, 190))}
FACE_PTS = smooth([(80, 7), (93, 9), (100.5, 18), (101.5, 30), (99, 38.5), (93.5, 45), (86, 49.5), (80, 51),
                   (74, 49.5), (66.5, 45), (61, 38.5), (58.5, 30), (59.5, 18), (67, 9)], True, 3)
EYE_Y = 31.0
EYES = ((69.5, -1), (90.5, 1))                      # centre x, which side is "outward"

def background(cv, face, phase):
    top, bottom, glow = TONES[face][:3]
    for y in range(H):
        u = y / (H - 1.0)
        cv.rect(X0, y, X1 - X0 + 1, 1, tuple(int(top[i] + (bottom[i] - top[i]) * u) for i in range(3)))
    for r, a in ((43, 0.07), (37, 0.09), (32, 0.11)):          # the light behind her keeps the dark hair apart
        ellipse(cv, 80, 30, r, r - 3, glow, a)
    if face == "sleepy":
        cv.dot(51, 7, 4.2, (255, 232, 160))
        cv.dot(53, 5.4, 3.7, top)
        for i, (x, y) in enumerate(((44, 20), (112, 34), (49, 32), (116, 40), (26, 55), (134, 55), (43, 50))):
            sparkle(cv, x, y, 2.4 if (i + phase) % 3 == 0 else 1.2, (230, 236, 255), 0.9)

def drifting(cv, face, phase):
    """Hearts or sparkles rising along her hair, clear of the words in both side columns."""
    if face not in ("smile", "happy", "blush", "manic", "sparkle"):
        return
    spots = ((52, 0), (108, 3), (55, 7), (106, 10), (51, 13), (109, 6))
    for i, (x, offset) in enumerate(spots[:6 if face == "manic" else 3]):
        step = (phase * 2 + offset) % 16
        y = 54 - step * 3.0
        size = (3.2 if face == "manic" else 2.6) + (i % 2)
        if face in ("happy", "sparkle"):
            sparkle(cv, x + step % 2, y, size + 0.8, (255, 236, 170), 0.9)
        else:
            heart(cv, x + step % 2 * 1.5, y, size, PINK if i % 2 else (255, 60, 100), 0.85)

def hair_back(cv):
    pts = [(80, -0.5), (96, 2), (107, 12), (111, 27), (109, 42), (113, 56), (119, 70), (106, 68), (99, 76), (80, 70),
           (61, 76), (54, 68), (41, 70), (47, 56), (51, 42), (49, 27), (53, 12), (64, 2)]
    curve = smooth(pts, True)
    cv.polyline(curve + curve[:1], 2.0, HAIR_RIM, 0.75)
    poly(cv, curve, HAIR_DK)
    for side in (-1, 1):
        stroke(cv, [(80 + side * 26, 24), (80 + side * 25, 40), (80 + side * 30, 56)], 1.6, HAIR, 0.9)
        stroke(cv, [(80 + side * 23, 33), (80 + side * 21, 46), (80 + side * 24, 57)], 1.2, HAIR, 0.8)

def body(cv):
    poly(cv, [(73.5, 44), (86.5, 44), (86.5, 57), (73.5, 57)], SKIN_SH)
    poly(cv, smooth([(52, 66), (57, 58), (66, 54), (74, 52.5), (80, 58), (86, 52.5), (94, 54), (103, 58), (108, 66)])
         + [(110, 86), (50, 86)], CLOTH)
    for side in (-1, 1):
        poly(cv, [(80 + side * 6.5, 51), (80, 57), (80 + side * 10, 58.5), (80 + side * 12, 53)], COLLAR)
        poly(cv, [(80, 56), (80 + side * 6.5, 53.5), (80 + side * 6, 59)], RIBBON)
    cv.dot(80, 56.5, 2.0, RIBBON_DK)

def eye(cv, x, side, face, blink, phase):
    y = EYE_Y
    def out(dx, dy):                                 # dx grows toward the ear on both sides
        return (x + side * dx, y + dy)
    if blink:
        stroke(cv, [out(-5.5, 0.5), out(0, 2.8), out(5.5, 0.5), out(7, -0.5)], 1.8, LASH)
        return
    if face == "happy":
        stroke(cv, [out(-5.5, 2.5), out(-3, -1), out(0, -2.2), out(3, -1), out(5.5, 2.5)], 2.3, LASH)
        stroke(cv, [out(4.5, 0.3), out(7.5, 0.6)], 1.2, LASH)
        return
    white, dark, light, pupil = (255, 248, 252), (126, 20, 92), (246, 92, 158), (52, 6, 40)
    look, rx, ry = 0.0, 3.9, 5.0
    if face == "pout":
        look = 1.8                                   # both look away, to one side
    elif face == "glare":
        dark, light, rx, ry = (130, 0, 24), (236, 46, 50), 2.9, 3.9
    elif face == "blank":
        white, dark, light, pupil = (206, 190, 214), (92, 8, 40), (122, 14, 52), (34, 0, 16)
    elif face == "teary":
        dark, light, rx, ry = (44, 40, 130), (130, 150, 255), 4.4, 5.4
    elif face == "manic":
        dark, light, rx, ry = (150, 0, 66), (255, 40, 110), 4.6, 5.6
    wide = 6.6 if face in ("manic", "teary", "sparkle") else 6.0
    ellipse(cv, x, y + 0.6, wide, 5.8 if face == "manic" else 5.3, white)
    ix, iy = x + look, y + 1.0
    ellipse(cv, ix, iy, rx, ry, dark)
    ellipse(cv, ix, iy + 1.8, rx - 0.8, ry - 2.0, light)
    if face == "manic":
        heart(cv, ix, iy + 0.6, 3.5, (255, 190, 214))
    elif face == "blank":
        cv.ring(ix, iy, 2.6, 0.8, light)
        ellipse(cv, ix, iy, 1.2, 1.5, pupil)
    else:
        ellipse(cv, ix, iy - 0.2, rx * 0.42, ry * 0.46, pupil)
    if face == "sparkle":
        sparkle(cv, ix - 1.2, iy - 1.6, 3.6, WHITE)
        cv.dot(ix + 1.8, iy + 2.2, 1.0, WHITE)
    elif face == "glare":
        cv.dot(ix - 1.2, iy - 0.6, 0.8, (255, 220, 220))
    elif face != "blank":
        cv.dot(ix - 1.4, iy - 1.8, 1.7, WHITE)
        cv.dot(ix + 1.7, iy + 2.4, 1.0, WHITE)
        if face == "teary":
            cv.dot(ix + 1.8, iy - 1.4, 0.9, WHITE)
            stroke(cv, [out(-4, 4.6), out(0, 6), out(4, 4.6)], 1.3, TEAR, 0.9)
    # the upper lid: a skin patch cuts the eye, the lash follows its edge
    lids = {"glare": (-0.2, -2.6, -3.8), "pout": (-2.4, -2.8, -2.6), "sleepy": (1.0, 0.4, 1.4)}
    if face in lids:
        a, b, c = lids[face]
        poly(cv, [out(-7.5, -7.5), out(7.5, -7.5), out(7, c), out(0, b), out(-7, a)], SKIN)
        stroke(cv, [out(-5.8, a), out(0, b), out(5.6, c), out(8, c + 1.6)], 2.2, LASH)
    else:
        top = -6.0 if face == "manic" else -5.0
        stroke(cv, [out(-5.8, top + 3.0), out(-3, top + 0.4), out(1, top), out(5, top + 1.4), out(7.2, top + 3.8)], 2.2, LASH)
        stroke(cv, [out(5.4, top + 1.8), out(8.4, top + 1.2)], 1.2, LASH)
    stroke(cv, [out(1, 6.0), out(4.6, 5.0)], 0.9, SKIN_LINE, 0.9)
    if face == "teary":
        drop = (phase * 3) % 9
        cv.dot(x + side * 5.2, y + 7.5 + drop, 1.7, TEAR, 0.95)
        cv.polyline([(x + side * 5.2, y + 4.5 + drop * 0.6), (x + side * 5.2, y + 7 + drop)], 1.4, TEAR, 0.8)

def brows(cv, face):
    # (height of the inner end, of the outer end), relative to the eyes
    shape = {"glare": (-6.0, -10.5), "teary": (-10.6, -7.6), "pout": (-7.4, -9.6), "blank": (-8.6, -8.8),
             "manic": (-10.8, -10.0), "sleepy": (-6.8, -6.4)}.get(face, (-9.0, -8.6))
    inner, outer = shape
    for x, side in EYES:
        cv.polyline([(x - side * 4.5, EYE_Y + inner), (x + side * 4.5, EYE_Y + outer)], 1.3, HAIR_DK, 0.95)

def mouth(cv, face, phase):
    if face in ("smile", "blush"):
        stroke(cv, [(75.5, 41.8), (77.5, 43.8), (80, 44.5), (82.5, 43.8), (84.5, 41.8)], 1.4, MOUTH)
    elif face == "happy":
        stroke(cv, [(75.5, 42), (77.7, 44.2), (80, 42.4), (82.3, 44.2), (84.5, 42)], 1.4, MOUTH)
    elif face == "sparkle":
        poly(cv, [(75, 41.5), (85, 41.5)] + smooth([(84.6, 42.5), (83, 45.8), (80, 47.2), (77, 45.8), (75.4, 42.5)]), MOUTH)
        ellipse(cv, 80, 45.6, 2.6, 1.3, TONGUE)
    elif face == "pout":
        stroke(cv, [(77.3, 44.6), (80, 42.6), (82.7, 44.6)], 1.7, MOUTH)
    elif face == "teary":
        stroke(cv, [(75.8, 44.4), (77.6, 43), (80, 44.4), (82.4, 43), (84.2, 44.4)], 1.3, MOUTH)
    elif face == "glare":
        stroke(cv, [(76.5, 44.8), (80, 43.2), (83.5, 44.8)], 1.4, MOUTH)
    elif face == "blank":
        stroke(cv, [(75, 42.4), (78, 43.8), (82, 43.8), (85, 42.2)], 1.1, MOUTH)
    elif face == "manic":
        lip = smooth([(72.5, 40.5), (76, 41.6), (80, 41.9), (84, 41.6), (87.5, 40.5)])
        jaw = smooth([(87.5, 40.5), (85, 45.6), (80, 47.8), (75, 45.6), (72.5, 40.5)])
        poly(cv, lip + jaw[1:-1], MOUTH)
        poly(cv, [(75.5, 41.8), (84.5, 41.8), (83.5, 43.2), (76.5, 43.2)], WHITE, 0.95)
        ellipse(cv, 80, 46, 3.0, 1.5, TONGUE)
    else:                                            # sleepy: a little round yawn
        ellipse(cv, 80, 43.8, 1.8, 2.0 if phase % 2 else 1.4, MOUTH)

def hair_front(cv, face):
    for side in (-1, 1):                             # the long locks that frame the face
        def m(dx, y):
            return (80 + side * dx, y)
        lock = smooth([m(20, 8), m(17.5, 24), m(19.5, 36), m(18, 46), m(14, 57)])
        lock += smooth([m(14, 57), m(23, 52), m(27, 40), m(28.5, 24), m(24, 10)])[1:]
        poly(cv, lock, HAIR)
        stroke(cv, [m(23.5, 24), m(23.5, 38), m(20, 49)], 1.0, HAIR_HI, 0.75)
    cap = smooth([(55.5, 29), (54.5, 17), (60, 7), (69, 1.5), (80, 0.5), (91, 1.5), (100, 7), (105.5, 17), (104.5, 29)])
    fringe = [(101, 24), (99, 30), (95.5, 19), (91.5, 25.5), (87.5, 17.5), (82.5, 26.5), (79, 16.5), (73.5, 25.5),
              (69, 18), (63.5, 28.5), (59.5, 20)]
    poly(cv, cap + fringe, HAIR)
    for a, b in (((76, 5), (73.5, 24)), ((84, 5), (82.5, 25)), ((94, 8), (98.5, 27)), ((66, 8), (63.5, 26))):
        stroke(cv, [a, ((a[0] + b[0]) / 2 - 1.5, (a[1] + b[1]) / 2), b], 0.8, HAIR_DK, 0.9)
    for pts in ([(62, 11.5), (68, 7.8), (75, 6.4)], [(84, 6.4), (92, 7.8), (98, 11.5)]):
        stroke(cv, pts, 1.8, HAIR_HI, 0.9)
    # the ribbon and the heart pin
    bx, by = 101, 8
    for side in (-1, 1):
        poly(cv, smooth([(bx, by), (bx + side * 5, by - 5), (bx + side * 9, by - 3.5), (bx + side * 8.5, by + 2.5),
                         (bx + side * 4, by + 3.5), (bx, by)]), RIBBON)
        stroke(cv, [(bx + side * 1, by + 1), (bx + side * 4, by + 7), (bx + side * 3, by + 11)], 2.0, RIBBON_DK)
    cv.dot(bx, by, 2.4, RIBBON_DK)
    heart(cv, 63.5, 14.5, 3.4, RIBBON if face != "teary" else (110, 170, 255))

def girl(cv, face, blink, phase):
    hair_back(cv)
    body(cv)
    cv.polyline(FACE_PTS + FACE_PTS[:1], 1.0, SKIN_LINE, 0.8)
    poly(cv, FACE_PTS, SKIN)
    if face in ("glare", "blank"):                   # the shadow falling over her eyes
        top = 0.82 if face == "blank" else 0.6
        poly(cv, FACE_PTS, (48, 8, 60) if face == "blank" else (90, 0, 24),
             lambda y: max(0.0, min(top, top * (40 - y) / 13.0)))
    blush = {"blush": 0.75, "manic": 0.75, "sparkle": 0.55, "happy": 0.5, "teary": 0.3, "smile": 0.28, "pout": 0.5,
             "sleepy": 0.25}.get(face, 0.0)
    if blush:
        for side in (-1, 1):
            puff = 1.0 if face == "pout" else 0.0
            ellipse(cv, 80 + side * 14.5, 40, 5.0 + puff, 2.4 + puff, (255, 84, 126), blush * 0.75)
            if blush > 0.6:
                for k in (-2.6, 0.2, 3.0):
                    cv.polyline([(80 + side * 14.5 + k + 1, 38.6), (80 + side * 14.5 + k - 0.6, 41.4)], 0.9,
                                (226, 40, 92), 0.9)
    for x, side in EYES:
        eye(cv, x, side, face, blink, phase)
    cv.polyline([(79.6, 38.6), (80.6, 39.2)], 0.9, SKIN_LINE)
    mouth(cv, face, phase)
    hair_front(cv, face)
    brows(cv, face)
    if face == "glare":                              # the anger mark
        k = 1.0 + 0.25 * (phase % 2)
        cx, cy = 97, 19
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            stroke(cv, [(cx + dx * 5 * k, cy + dy * 1.6 * k), (cx + dx * 1.8 * k, cy + dy * 1.8 * k),
                        (cx + dx * 1.6 * k, cy + dy * 5 * k)], 1.8, (255, 70, 70))
    elif face == "sleepy":
        for i, (x, y, r) in enumerate(((101, 36, 5), (105, 27, 6), (108, 16, 8))):
            if i <= phase % 3:
                draw_smooth(cv, "Z", x, y, r, (214, 222, 255), 0.2)
    elif face == "pout":                             # a little huff
        x = 104 + 3 * (phase % 2)
        for dx, dy, r in ((0, 0, 2.6), (3.6, -1.6, 3.2), (6.6, 0.8, 2.2)):
            cv.dot(x + dx, 40 + dy, r, (226, 214, 255), 0.85)
    elif face == "blank":                            # she is not saying the rest
        for i in range(1 + phase % 3):
            cv.dot(103 + i * 4.5, 21 - i * 3, 1.3 + i * 0.3, (222, 120, 196))

# ---------------------------------------------------------------- the screen
def put(cv, item, x, y, color, sizes=(8, 7), room=R - L + 1):
    """One line of text centred on x, its Chinese form 12 pixels high; kept inside the safe area."""
    if item[0] == "R":
        width = item[1]
    else:
        size = fit_size(item[1], room, sizes, 0.16)
        width = smooth_width(item[1], size, 0.16)
    x0 = max(X0, min(int(x - width / 2.0), X1 + 1 - int(width)))
    if item[0] == "R":
        cjk_draw(cv, item, x0, y, color, "l")
    else:
        draw_smooth(cv, item[1], x0, y + max(0, (12 - size) // 2), size, color, 0.16)

def meter(cv, level, label, accent, phase):
    put(cv, label, 34, 2, (255, 190, 214), (8, 7), 26)
    full = level >= 100
    r = 11.5 if full and phase % 2 else 10.0
    pts = heart_points(34, 28, r)
    if full:
        heart(cv, 34, 28, r + 3, (255, 60, 120), 0.35)
    cv.polyline(pts + pts[:1], 2.2, (255, 160, 196))
    heart(cv, 34, 28, r - 0.5, (30, 8, 22))
    top, bottom = min(p[1] for p in pts), max(p[1] for p in pts)
    line = bottom - (bottom - top) * level / 100.0
    poly(cv, pts, (255, 46, 104), lambda y: max(0.0, min(1.0, y + 1 - line)))
    if level > 8:
        cv.dot(29.5, 24, 1.6, (255, 200, 214), 0.8)
    s = "%d%%" % level
    csmooth(cv, s, 42, 9 if level < 100 else 8, LABEL, 0.17, 34)

def render(s):
    cv = Canvas()
    face, phase = s["face"], s["phase"]
    accent = TONES[face][3]
    background(cv, face, phase)
    girl(cv, face, s["blink"], phase)
    drifting(cv, face, phase)
    meter(cv, s["level"], s["label"], accent, phase)
    put(cv, s["mood"], 126, 2, tuple((c * 2 + 255) // 3 for c in accent), (8, 7), 27)     # paler: it must be read
    if s["hint"]:                                    # how to answer her
        cv.rrect(115, 17, 23, 12, 4, (20, 6, 16), 0.85)
        cv.rframe(115, 17, 23, 12, 4, (255, 255, 255), 1.0, 0.8)
        csmooth(cv, "INS", 20, 7, WHITE, 0.17, 126)
        heart(cv, 126, 34, 3.0, PINK)
    put(cv, s["name"], 126, 43, (214, 190, 214), (8, 7), 25)
    cv.rrect(X0 + 1, 57, X1 - X0 - 1, 29, 6, (16, 4, 14), 0.9)
    cv.rframe(X0 + 1, 57, X1 - X0 - 1, 29, 6, accent, 1.0, 0.85)
    lines = s["lines"][:3]
    pitch = 9 if len(lines) == 3 else 13             # three rows happen only in English, whose letters are smaller
    for i, item in enumerate(lines):
        top = 57 if len(lines) == 3 else 72 - (pitch * len(lines) + 1) // 2      # three rows stay off the frame
        put(cv, item, CX, top + pitch * i, WHITE, (7,) if len(lines) == 3 else (8, 7), X1 - X0 - 5)
    if s["dim"]:
        cv.px = bytearray(v * 3 // 5 for v in cv.px)
    blank = bytes(3)
    for y in range(H):                               # nothing on the strips beside the screen
        cv.px[y * W * 3:(y * W + X0) * 3] = blank * X0
        cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3] = blank * (W - X1 - 1)
    return cv

# ---------------------------------------------------------------- sample screens and checks
# glyphs of the sample screens' Chinese, so that the previews can show Chinese without Windows
CJK_GLYPHS = (
    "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"
    "koZe"
)

class Fake:
    """A fake timer, clock and key counter."""
    def __init__(self, when=(2026, 9, 18, 21, 30)):
        self.t, self.n, self.start = 1000.0, 0, datetime.datetime(*when)
    def mono(self):
        return self.t
    def count(self):
        return self.n
    def now(self):
        return self.start + datetime.timedelta(seconds=self.t - 1000.0)

def sample_app(f, text=None, saved=None, writes=None, seed=7):
    def load(defaults):
        return dict(defaults, **(saved or {}))
    return App(persist=False, mono=f.mono, now=f.now, count=f.count, rng=random.Random(seed), text=text, load=load,
               save=writes.append if writes is not None else None, idle=lambda: None)

def preview_snapshots(text):
    def shot(pool, index, face, level, hint=False, phase=1, typed=None):
        f = Fake()
        a = sample_app(f, text, {"since": "2026-09-01", "level": min(99, level)})
        a.say(pool, index, face)
        a.level = float(level)
        a.hint_until = f.t + 5 if hint else 0.0
        return a.frame(phase)
    return [("1_sweet.png", shot("intro", 0, "smile", 24, hint=True)),
            ("2_jealous.png", shot("burst", 0, "glare", 68)),
            ("3_lovesick.png", shot("max", 0, "manic", 100, phase=5))]

def demo_snapshots(text):
    """A short visit: hello, she gets clingy, you type, she sulks, you tap INS, you go quiet, the meter overflows."""
    f = Fake()
    a = sample_app(f, text, {"since": "2026-09-01", "level": 46})
    a.hint_until = 0.0
    frames = []
    def add(n):
        for _ in range(n):
            frames.append(a.frame(len(frames)))
    a.say("intro", 0); add(3)
    a.say("sweet", 0, "smile"); add(3)
    a.level = 57.0
    a.say("pout", 2, "pout"); add(3)
    a.level = 68.0
    a.say("burst", 0, "glare"); add(4)
    a.hint_until = f.t + 5
    add(1)
    a.on_key("F13"); add(5)
    a.hint_until, a.level = 0.0, 74.0
    a.say("teary", 0, "teary"); add(4)
    a.level = 89.0
    a.say("blank", 2, "blank"); add(4)
    a.level = 100.0
    a.say("max", 1, "manic"); add(5)
    return frames

def previews():
    return preview_snapshots(cjk_table(CJK_GLYPHS))

def demo():
    return demo_snapshots(cjk_table(CJK_GLYPHS))

class Spy:
    """Stands in for the font: notes what is asked for and answers with blocks as wide as the real characters."""
    def __init__(self):
        self.need = set()
    def raster(self, s, px):
        self.need.add((px, s))
        w = sum(px // 2 if ord(c) < 128 else px for c in s)
        return w, tuple("f" * w for _ in range(px + 2))

def glyph_texts():
    spy = Spy()
    preview_snapshots(spy)
    demo_snapshots(spy)
    return sorted(spy.need)

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("keys are chord-only", sorted(KEYS), [0x7C])
    check("F12 is not the quit key", QUIT_KEY, False)
    check("INS table", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+ESC": "QUIT"})
    before = COUNT[0]
    for vk in (0x41, 0x20, 0x0D, 0x10, 0x7B, 0x7C, 0x7D, 0x7E, 0x7F):
        watch_key(vk)
    check("only a number is kept, an INS tap is not typing", COUNT[0] - before, 5)

    # every line: two rows of nine at most, plain English that fits, gentle words
    pairs = [e[:2] for pool in LINES.values() for e in pool] + [(DAYS_LINE[0] % 9999, DAYS_LINE[1] % 9999)]
    check("at least 100 different lines", len({p[0] for p in pairs}) >= 100, True)
    check("no line twice", sorted(p[0] for p in pairs if [q[0] for q in pairs].count(p[0]) > 1), [])
    check("no harsh words", [p[0] for p in pairs if any(c in p[0] for c in "死殺刀血砍毒")], [])
    check("every pool has faces", sorted(set(LINES) - set(FACES)), ["intro"])
    check("every face is drawable", sorted({f for v in FACES.values() for f in v} - set(MOODS) - set(TONES)), [])
    units = lambda s: sum(0.5 if ord(c) < 128 else 1 for c in s)
    long_zh, long_en, odd = [], [], []
    for zh, en in pairs:
        parts = cjk_wrap(zh, COLS_ZH)
        if len(parts) > 2 or any(units(p) > COLS_ZH for p in parts):
            long_zh.append(zh)
        rows = wrap_text(en, COLS_EN)
        if len(rows) > 3 or any(smooth_width(p, 7, 0.16) > X1 - X0 - 5 for p in rows):
            long_en.append(en)
        odd += [c for c in en if c not in GLYPHS]
    check("Chinese lines fit", long_zh, [])
    check("English lines fit", long_en, [])
    check("English uses the kit typeface", odd, [])
    check("corner tags fit", [en for _, en in list(MOODS.values()) + [("", "LOVE"), ("", "NIAN")]
                              if smooth_width(en, 7, 0.16) > 27], [])

    # every line really drawn, in both languages: whole, and inside its box
    def lit(cv, x0, x1, y0=57):
        return any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3] == b"\xff\xff\xff" for y in range(y0, H) for x in range(x0, x1))
    bad = []
    for text in (Spy(), None):
        f = Fake()
        a = sample_app(f, text, {"since": "2026-09-01"})
        a.words.ready = True
        for zh, en in pairs:
            a.line = (zh, en)
            s = a.frame(0)
            widths = [i[1] if i[0] == "R" else smooth_width(i[1], 7, 0.16) for i in s["lines"]]
            if len(s["lines"]) > (2 if text else 3) or max(widths) > X1 - X0 - 5:
                bad.append(zh)
        low = []
        for zh, en in pairs:
            a.line = (zh, en)
            s = a.frame(0)
            if len(s["lines"]) == 3 and lit(render(s), X0 + 1, X1, H - 1):
                low.append(en)
        check("no text on the box's bottom edge", low[:3], [])
        a.line = max(pairs, key=lambda p: len(p[0]))
        cv = render(a.frame(0))
        check("text is drawn", lit(cv, X0 + 1, X1), True)
    check("every line renders inside the box", bad[:3], [])
    blank = True
    for face in MOODS:
        f = Fake()
        a = sample_app(f, None, {"since": "2026-09-01"})
        a.face = face
        for phase in range(3):
            for blink in (False, True):
                cv = render(dict(a.frame(phase), blink=blink, level=(0, 50, 100)[phase], hint=True))
                blank = blank and not any(any(cv.px[y * W * 3:(y * W + X0) * 3]) or
                                          any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3]) for y in range(H))
    check("every face stays inside the safe area", blank, True)

    # the first visit, the meter, a tap
    f, writes = Fake(), []
    a = sample_app(f, writes=writes)
    a.words.ready = True
    check("first visit introduces herself", (a.pool, "二十二" in a.line[0], a.since), ("intro", True, datetime.date(2026, 9, 18)))
    def run(seconds, typed=0):
        for _ in range(seconds):
            f.t += 1.0; f.n += typed
            a.snapshot()
    run(8)
    check("the introduction goes on", (a.pool, a.line), ("intro", LINES["intro"][1][:2]))
    start = a.level
    run(90, 1)
    check("the meter rises by itself", round(a.level - start), 2)
    check("saved now and then, not each second", 1 <= len(writes) <= 2, True)
    check("what is saved", sorted(writes[-1]), ["last", "level", "since", "taps"])
    level = a.level
    a.on_key("F13")
    check("first tap", (a.line[0], a.face, a.taps, round(level - a.level)), ("你終於理我了！", "sparkle", 1, 6))
    check("the tap shows at once", a.snapshot()["face"], "sparkle")
    for _ in range(4):
        a.on_key("F13")
    check("many taps", a.pool, "tapmany")
    a.on_key("F9")
    check("other keys do nothing", a.taps, 5)
    a.stop()
    check("stop saves", writes[-1]["taps"], 5)

    # a burst of typing
    run(20, 1)
    level = a.level
    run(8, 6)
    check("a burst is noticed", (a.pool, a.line[0].replace("\n", ""), a.face),
          ("burst", "打這麼多字，是在跟誰聊天？", "glare"))
    check("and raises the meter", a.level > level + 7, True)
    run(30, 6)
    check("not again at once", (a.bursts, a.pool != "burst"), (1, True))
    run(int(BURST_COOL), 6)
    check("but later", a.bursts >= 2, True)
    # going away and coming back
    a.level = 20.0
    run(int(IDLE_AFTER) + 20)
    heard = set()
    for _ in range(120):
        run(1); heard.add(a.pool)
    check("away: she talks to the empty chair", "idle" in heard, True)
    level = a.level
    run(60)
    check("and broods faster", round(a.level - level), 4)
    run(1, 1)
    check("welcome back", a.pool, "back")
    # the mouse alone: not away, and a return by mouse is noticed too
    quiet_for = [0.0]
    a.idle = lambda: quiet_for[0]
    a.level = 20.0
    run(int(IDLE_AFTER) + 60)
    check("using only the mouse is not being away", (a.pool == "idle", a.frame(0)["dim"]), (False, False))
    quiet_for[0] = DIM_AFTER + 1
    a.active_t = f.t - quiet_for[0]
    run(1)
    quiet_for[0] = 0.0
    run(1)
    check("back by mouse", a.pool, "back")
    a.idle = lambda: None
    # a full meter
    a.level = 99.99
    run(2, 1)
    check("full", (a.level, a.pool, a.face, a.maxed_until > 0), (100.0, "max", "manic", True))
    level = a.level
    a.on_key("F13")
    check("a tap answers but the meter stays full", (a.level, a.pool in ("tap", "tapmany")), (level, True))
    run(int(MAXED_S) + 2, 1)
    check("then she calms down", (a.maxed_until, int(a.level), a.level < 60), (0.0, int(CALM_LEVEL), True))

    # one frame a second at most, however often the main loop looks
    f = Fake()
    a = sample_app(f, saved={"since": "2026-09-01"})
    a.words.ready = True
    frames, last = 0, None
    for i in range(1200):
        f.t = 1000.0 + i * 0.05
        s = a.snapshot()
        if s != last:
            frames, last = frames + 1, s
    check("at most one frame a second", frames <= 61, True)
    # she says many different things by herself
    said = set()
    for i in range(1500):
        f.t += 1.0; f.n += 1
        a.snapshot()
        said.add(a.line[0])
    check("plenty of variety", len(said) > 60, True)
    check("time of day", [time_pool(h) for h in (6, 12, 15, 20, 23, 3)],
          ["morning", "noon", "afternoon", "evening", "night", "night"])
    # hours of talk: a pool is gone through before a line comes again, and no line twice running
    f = Fake((2026, 9, 18, 9, 0))
    a = sample_app(f, saved={"since": "2026-09-01"})
    a.words.ready = True
    heard, twice, days = {a.pool: [a.line]}, 0, []         # the greeting at the start is part of the first round
    for i in range(6 * 3600):
        f.t += 1.0; f.n += i % 4 == 0
        before = (a.pool, a.line, a.until)
        a.step(f.t)
        if (a.pool, a.line, a.until) != before:
            twice += a.line == before[1]
            if a.pool == "days":
                days.append(f.t)
            elif a.pool in LINES:
                heard.setdefault(a.pool, []).append(a.line)
    check("never the same line twice running", twice, 0)
    early = [p for p, ls in heard.items() if p not in ("intro", "burst", "tap")
             and any(len(set(ls[i:i + len(LINES[p])])) < len(ls[i:i + len(LINES[p])]) for i in range(0, len(ls), len(LINES[p])))]
    check("every line of a pool before a repeat", early, [])
    check("the day count is rare", all(b - a >= DAYS_EVERY for a, b in zip(days, days[1:])), True)
    for bad in ({"last": 10 ** 400}, {"last": -10 ** 400}, {"taps": 10 ** 400}, {"since": "0001-01-01"}, {"since": "9999-12-31"}):
        a = sample_app(Fake(), saved=dict({"since": "2026-09-01"}, **bad))
        a.days_after, a.rng.random = 0.0, lambda: 0.0
        a.next_line()
        check("a wild number in the save", (a.pool, len(cjk_wrap(a.line[0], COLS_ZH))), ("days", 2))
    check("back after a long time", sample_app(Fake(), saved={"since": "2026-09-01", "last": 1000}).pool, "away")
    soon = int(Fake().now().timestamp()) - 60
    check("back soon: a greeting by the hour", sample_app(Fake(), saved={"since": "2026-09-01", "last": soon}).pool, "evening")
    b = sample_app(Fake(), saved={"since": "nonsense", "level": 900, "taps": -3})
    check("a damaged save", (b.pool, b.level, b.taps), ("intro", CALM_LEVEL, 0))
    f = Fake((2026, 9, 18, 22, 59))
    a = sample_app(f, saved={"since": "2026-09-01", "last": int(f.now().timestamp())})
    f.t += 90.0; f.n += 1
    a.snapshot()
    check("a greeting when the night starts", (a.pool, a.period), ("night", "night"))
    f.t += DIM_AFTER
    check("dimmed after a long time away", a.snapshot()["dim"], True)
    f.t += 1.0; f.n += 1
    check("bright again", a.snapshot()["dim"], False)
    shots = demo_snapshots(Spy())
    check("every demo frame differs from the one before", [i for i in range(1, len(shots))
                                                           if render(shots[i]).px == render(shots[i - 1]).px], [])
    quiet = App(persist=False, text=Spy())
    check("persist off neither reads nor writes", (quiet.load is dict, quiet.save({"x": 1})), (True, None))
    check("demo length", 16 <= len(shots) <= 32, True)
    print("yandere sim:", "ok" if ok else "FAILED")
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
