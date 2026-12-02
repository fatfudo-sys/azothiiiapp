"""ROG AZOTH II desk stretch.

A gentle stretching coach for the office: short routines of seated and standing moves at the desk, eye breaks and
box breathing, guided step by step with a figure, a cue and a countdown ring, a beep at every side switch and move.
After a set time at the keyboard (default 50 minutes) it reminds you to move. Minutes stretched today, the day
streak and the last seven days are kept. The moves are gentle: never push into pain; this is not medical advice.
Keys (only these are swallowed, normal typing is untouched): hold INS
  INS start / pause   INS+RIGHT or INS+DOWN next routine / skip the move   INS+BACKSPACE or INS+ENTER views
  (ROUTINES, TODAY, REMINDER) / end the routine (press twice)   INS+ESC quit
  Spare keys: F9 start / pause   F10 next   F11 views / end   F12 quit
  In the REMINDER view next changes the interval (OFF/30/45/50/60 min); on the reminder INS starts a 1-minute stretch.
Kept in the save file: the chosen routine, the reminder interval, active minutes since the last stretch and the
seconds stretched per day (60 days). Active time is the time with key presses in the last two minutes; the page only
notes THAT a key was pressed, never which one. Ten minutes without a key count as a break.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, datetime, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "deskyoga"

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

# ---------------------------------------------------------------- the app
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README). Inside the carousel the carousel owns INS: INS+ENTER and INS+1/2/3 reach F9/F10/F11.
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+DOWN": "F10", "INS+BACKSPACE": "F11", "INS+ENTER": "F11"}
EVERY = (0, 30, 45, 50, 60)            # reminder interval in minutes of keyboard time; 0 = off
ALERT_S, CONFIRM_S, DONE_S, NEXT_S = 60, 5, 300, 5
ACTIVE_S, AWAY_S, GAP_S, KEEP_DAYS, DAY_MIN_S = 120, 600, 30, 60, 30
SEEN = [0]                             # key presses seen by the hook: a count only

def watch_key(vk):
    SEEN[0] += 1

ACCENT = SYS_MINT
ACC_DIM = (52, 130, 128)
FAR = (124, 124, 130)
SIDES = ("LEFT", "RIGHT")

# ---------------------------------------------------------------- the moves
# title, cue ("{S}" = LEFT/RIGHT, or one cue per pose), sides, beat (seconds per pose), mode: "rep" cycles the poses,
# "phase" shows them one after another over the move. The poses are drawn by the functions further down.
MOVES = {
    "neck":    ("NECK TILT", "TILT HEAD {S}", 2, 2, "rep"),
    "turn":    ("HEAD TURN", "TURN HEAD {S}", 2, 2, "rep"),
    "shrug":   ("SHRUG & DROP", ["SHOULDERS TO EARS", "LET THEM DROP"], 1, 2, "rep"),
    "rolls":   ("SHOULDER ROLLS", "ROLL SHOULDERS BACK", 1, 1, "rep"),
    "chest":   ("CHEST OPENER", ["HANDS BEHIND HEAD", "OPEN ELBOWS WIDE"], 1, 2, "rep"),
    "twist":   ("SEATED TWIST", "TWIST TO THE {S}", 2, 3, "rep"),
    "wrist":   ("WRIST STRETCH", ["{S} FINGERS UP", "{S} FINGERS DOWN"], 2, 1, "phase"),
    "fingers": ("FINGER SPREAD", ["SOFT FIST", "SPREAD FINGERS WIDE"], 1, 2, "rep"),
    "ankle":   ("ANKLE CIRCLES", "CIRCLE {S} FOOT", 2, 1, "rep"),
    "fold":    ("FORWARD FOLD", ["SIT TALL", "FOLD, ARMS HANG"], 1, 3, "rep"),
    "four":    ("FIGURE FOUR", "{S} ANKLE ON KNEE", 2, 3, "rep"),
    "catcow":  ("SEATED CAT-COW", ["ROUND YOUR BACK", "ARCH, CHEST UP"], 1, 2, "rep"),
    "reach":   ("OVERHEAD REACH", ["HANDS UP", "REACH UP TALL"], 1, 2, "rep"),
    "hug":     ("KNEE HUG", "HUG {S} KNEE IN", 2, 3, "rep"),
    "pushup":  ("DESK PUSH-UPS", ["LOWER TO DESK", "PUSH AWAY"], 1, 2, "rep"),
    "bend":    ("SIDE BEND", "REACH OVER TO {S}", 2, 3, "rep"),
    "calf":    ("CALF RAISES", ["HEELS DOWN", "UP ON YOUR TOES"], 1, 1, "rep"),
    "quad":    ("QUAD STRETCH", "HOLD {S} ANKLE", 2, 3, "rep"),
    "dog":     ("DESK DOWN DOG", ["HANDS ON DESK", "WALK BACK, HIPS BACK"], 1, 3, "rep"),
    "march":   ("MARCH IN PLACE", "KNEES UP, SWING ARMS", 1, 1, "rep"),
    "far":     ("20-20-20", "LOOK 20 FEET AWAY", 1, 2, "rep"),
    "palm":    ("PALMING", ["RUB HANDS WARM", "CUP PALMS ON EYES", "CUP PALMS ON EYES"], 1, 1, "phase"),
    "look":    ("LOOK AROUND", ["LOOK UP", "LOOK RIGHT", "LOOK DOWN", "LOOK LEFT"], 1, 2, "rep"),
    "box":     ("BOX BREATHING", ["BREATHE IN", "HOLD", "BREATHE OUT", "HOLD"], 1, 4, "box"),
}
# name, [(move, seconds per side), ...]
ROUTINES = (
    ("QUICK BREAK", [("reach", 20), ("neck", 10), ("rolls", 20)]),
    ("NECK & SHOULDERS", [("neck", 20), ("turn", 15), ("shrug", 30), ("rolls", 30), ("chest", 30), ("twist", 20),
                          ("reach", 30), ("box", 48)]),
    ("BACK & HIPS", [("catcow", 40), ("twist", 20), ("fold", 30), ("four", 30), ("hug", 20), ("bend", 20),
                     ("dog", 40)]),
    ("WRISTS & EYES", [("wrist", 20), ("fingers", 20), ("rolls", 20), ("chest", 20), ("far", 20), ("look", 24),
                       ("palm", 30)]),
    ("STAND UP", [("march", 40), ("calf", 30), ("quad", 25), ("bend", 20), ("pushup", 30), ("dog", 40),
                  ("march", 30), ("ankle", 15)]),
)

def steps_of(r):
    """The timeline of a routine: [(move number, move id, side or None, seconds, start second)]."""
    out, t = [], 0
    for k, (mid, secs) in enumerate(ROUTINES[r][1]):
        for side in ((0, 1) if MOVES[mid][2] == 2 else (None,)):
            out.append((k, mid, side, secs, t))
            t += secs
    return out

STEPS = [steps_of(r) for r in range(len(ROUTINES))]
TOTAL = [st[-1][4] + st[-1][3] for st in STEPS]

def n_poses(mid):
    c = MOVES[mid][1]
    return len(c) if isinstance(c, list) else 2 if mid not in ("rolls", "ankle") else 3

def pose_at(mid, el, secs):
    """Which pose shows `el` whole seconds into a move of `secs` seconds."""
    n, beat, mode = n_poses(mid), MOVES[mid][3], MOVES[mid][4]
    if mode == "phase":
        return min(n - 1, el * n // max(1, secs))
    return (el // beat) % n

def cue_of(mid, pose, side):
    c = MOVES[mid][1]
    c = c[pose % len(c)] if isinstance(c, list) else c
    return c.replace("{S}", SIDES[side] if side is not None else "").strip()

# ---------------------------------------------------------------- the figure
# Local coordinates: x to the right, y up is negative, (0, 0) on the floor under the middle of the figure.
TORSO, NECK, UARM, FARM, THIGH, SHIN, FOOT = 14, 7.5, 8, 7.5, 10.5, 11.5, 4

def _v(a, l):
    """A vector of length l at angle a in degrees: 0 points up, 90 forward (right), 180 down."""
    r = math.radians(a)
    return (math.sin(r) * l, -math.cos(r) * l)

def _p(p, a, l):
    v = _v(a, l)
    return (p[0] + v[0], p[1] + v[1])

def _ik(a, b, l1, l2, bend):
    """(middle joint, end) of a two-part limb from a reaching for b; bend +1 or -1 picks the side of the joint."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    d = max(1e-6, math.hypot(dx, dy))
    ux, uy = dx / d, dy / d
    d = min(d, l1 + l2 - 1e-3)
    x = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
    h = math.sqrt(max(0.0, l1 * l1 - x * x)) * bend
    return (a[0] + ux * x - uy * h, a[1] + uy * x + ux * h), (a[0] + ux * d, a[1] + uy * d)

def A(a1, a2, foot=90):                   # a limb by its two angles
    return ("a", a1, a2, foot)

def T(x, y, bend=1, foot=90):             # a limb reaching for a point
    return ("t", x, y, bend, foot)

def P(mx, my, ex, ey, foot=90):           # a limb through two given points
    return ("p", (mx, my), (ex, ey), foot)

def _limb(s, spec, l1, l2):
    if spec[0] == "a":
        mid = _p(s, spec[1], l1)
        return [s, mid, _p(mid, spec[2], l2)]
    if spec[0] == "t":
        mid, end = _ik(s, (spec[1], spec[2]), l1, l2, spec[3])
        return [s, mid, end]
    return [s, spec[1], spec[2]]

class Fig:
    """Strokes, dots and rounded boxes in local coordinates, each with a tone; painted mirrored or not."""
    def __init__(self):
        self.items = []
    def line(self, pts, t, tone):
        self.items.append(("l", [(float(x), float(y)) for x, y in pts], t, tone))
    def dot(self, p, r, tone):
        self.items.append(("d", (float(p[0]), float(p[1])), r, tone))
    def box(self, x, y, w, h, r, tone):
        self.items.append(("r", (x, y, w, h), r, tone))
    def arc(self, c, rx, ry, a0, a1, t, tone, head=True):
        """An arc (angles: 0 right, 90 down) with an arrow head at its end: a hint of motion."""
        pts = [(c[0] + rx * math.cos(math.radians(a0 + (a1 - a0) * i / 12.0)),
                c[1] + ry * math.sin(math.radians(a0 + (a1 - a0) * i / 12.0))) for i in range(13)]
        self.line(pts, t, tone)
        if head:
            self.arrow_head(pts[-2], pts[-1], tone)
    def arrow_head(self, a, b, tone, size=2.8):
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        for d in (2.5, -2.5):
            self.line([b, (b[0] - size * math.cos(ang + d / 2.0), b[1] - size * math.sin(ang + d / 2.0))], 1.4, tone)
    def where(self, ox, oy, mirror, sc=1.0):
        def tx(x):
            return ox - x * sc if mirror else ox + x * sc
        k = 1 + (sc - 1) * 0.6                        # strokes grow a little less than the figure
        for kind, g, r, tone in self.items:
            if kind == "l":
                yield kind, [(tx(x), oy + y * sc) for x, y in g], r * k, tone
            elif kind == "d":
                yield kind, (tx(g[0]), oy + g[1] * sc), r * sc, tone
            else:
                x, y, w, h = g
                x0 = ox - (x + w) * sc if mirror else ox + x * sc
                yield kind, (int(round(x0)), int(round(oy + y * sc)), int(round(w * sc)), int(round(h * sc))), r * sc, tone
    def paint(self, cv, ox, oy, mirror=False, ink=None, sc=1.0):
        ink = ink or INK
        for kind, g, r, tone in self.where(ox, oy, mirror, sc):
            c = ink.get(tone, LABEL)
            if kind == "l":
                cv.polyline(g, r, c)
            elif kind == "d":
                cv.dot(g[0], g[1], r, c)
            else:
                cv.rrect(g[0], g[1], g[2], g[3], r, c)
    def bounds(self, ox, oy, mirror=False, sc=1.0):
        xs, ys = [], []
        for kind, g, r, tone in self.where(ox, oy, mirror, sc):
            if kind == "l":
                xs += [x - r / 2.0 for x, _ in g] + [x + r / 2.0 for x, _ in g]
                ys += [y - r / 2.0 for _, y in g] + [y + r / 2.0 for _, y in g]
            elif kind == "d":
                xs += [g[0] - r, g[0] + r]; ys += [g[1] - r, g[1] + r]
            else:
                xs += [g[0], g[0] + g[2]]; ys += [g[1], g[1] + g[3]]
        return min(xs), max(xs), min(ys), max(ys)

INK = {"b": LABEL, "f": FAR, "a": ACCENT, "af": ACC_DIM, "p": GRAY3, "q": GRAY5, "k": BLACK, "m": ACCENT}
INK_ALERT = {"b": BLACK, "f": (24, 92, 90), "a": BLACK, "af": (24, 92, 90), "p": (40, 140, 136), "q": (60, 170, 166),
             "k": ACCENT, "m": BLACK}

def chair_side(f):
    f.box(-14, -13, 17, 3, 1.5, "p")
    f.line([(-13, -12), (-14.5, -30)], 2.4, "p")
    f.line([(-12, -11), (-12, 0)], 1.6, "p")
    f.line([(1.5, -11), (1.5, 0)], 1.6, "p")

def desk_side(f, x0=14, top=-23):
    f.box(x0, top, 30 - x0, 3, 1.5, "p")
    f.line([(28, top + 2), (28, 0)], 1.8, "p")

def chair_front(f):
    f.line([(-9.5, -13), (-9.5, -27), (9.5, -27), (9.5, -13)], 1.6, "q")
    f.box(-10, -14, 20, 3, 1.5, "p")
    f.line([(-9, -12), (-9.5, 0)], 1.6, "p")
    f.line([(9, -12), (9.5, 0)], 1.6, "p")

def floor(f, x0=-28, x1=28):
    f.line([(x0, 0.5), (x1, 0.5)], 1.0, "q")

ARM_LAP = A(165, 105)
SIT = A(90, 180)
SIT_FAR = A(86, 178)

def tone(hl, tag, far=False):
    return ("af" if far else "a") if tag in hl else ("f" if far else "b")

def side(f, hip=(-4, -14), t=0.0, head=0.0, arms=None, legs=None, hl="", curve=0.0, sh=(0, 0), seat=True,
         desk=None, ground=False):
    """A figure seen from its left side, facing right. arms/legs: (near, far). hl: parts drawn in the accent:
    h head, t torso, A/a near/far arm, L/l near/far leg."""
    arms, legs = arms or (ARM_LAP, ARM_LAP), legs or (SIT, SIT_FAR)
    if ground:
        floor(f)
    if seat:
        chair_side(f)
    if desk is not None:
        desk_side(f, *desk)
    top = _p(hip, t, TORSO)
    s = (top[0] + sh[0], top[1] + sh[1])
    def leg(spec, tn):
        pts = _limb(hip, spec, THIGH, SHIN)
        f.line(pts, 2.6, tn)
        f.line([pts[2], _p(pts[2], spec[-1], FOOT)], 2.2, tn)
    def arm(spec, tn):
        pts = _limb(s, spec, UARM, FARM)
        f.line(pts, 2.3, tn)
        f.dot(pts[2], 1.5, tn)
    arm(arms[1], tone(hl, "a", True))
    leg(legs[1], tone(hl, "l", True))
    mid = ((hip[0] + s[0]) / 2.0, (hip[1] + s[1]) / 2.0)
    if curve:
        dx, dy = s[0] - hip[0], s[1] - hip[1]
        d = math.hypot(dx, dy) or 1.0
        mid = (mid[0] + dy / d * curve, mid[1] - dx / d * curve)
    f.line([hip, mid, s], 3.4, tone(hl, "t"))
    leg(legs[0], tone(hl, "L"))
    a = t + head
    f.line([s, _p(s, a, 4)], 2.4, tone(hl, "t"))
    hc = _p(s, a, NECK)
    f.dot(hc, 4.0, tone(hl, "h"))
    e = _p(_p(hc, a + 90, 1.9), a, 0.5)
    f.dot(e, 0.8, "k")
    arm(arms[0], tone(hl, "A"))
    return s, hc

def front(f, hip=(0, -14), t=0.0, head=0.0, turn=0.0, arms=None, legs=None, hl="", sw=5.5, shrug=(0, 0), tl=1.0,
          seat=True, stand=False, hands_over=False, far_l=False):
    """A figure facing you. arms/legs: (the one on the right of the screen, the one on the left).
    hl: h head, t torso, s shoulders, A/a right/left arm, L/l right/left leg."""
    if stand:
        hip = (hip[0], -24)
        legs = legs or (P(3.8, -13.2, 4.5, -2.5, 100), P(-3.8, -13.2, -4.5, -2.5, -100))
        floor(f)
    else:
        legs = legs or (P(6, -12, 6.5, -2.5, 100), P(-6, -12, -6.5, -2.5, -100))
    arms = arms or (P(8.5, -21, 6.5, -14.5), P(-8.5, -21, -6.5, -14.5))
    if seat and not stand:
        chair_front(f)
    top = _p(hip, t, TORSO * tl)
    c, sn = math.cos(math.radians(t)), math.sin(math.radians(t))
    rs = (top[0] + c * sw, top[1] + sn * sw - shrug[0])
    ls = (top[0] - c * sw, top[1] - sn * sw - shrug[1])
    hr, hl_ = (hip[0] + c * 3, hip[1] + sn * 3), (hip[0] - c * 3, hip[1] - sn * 3)
    for spec, h0, tn in ((legs[0], hr, tone(hl, "L")), (legs[1], hl_, tone(hl, "l"))):
        pts = _limb(h0, spec, THIGH, SHIN + 0.5)
        f.line(pts, 2.6, tn)
        f.line([pts[2], _p(pts[2], spec[-1], 2.6)], 2.2, tn)
    if far_l:                                          # the left arm reaches behind the body
        pts = _limb(ls, arms[1], UARM, FARM)
        f.line(pts, 2.3, "f")
        f.dot(pts[2], 1.5, "f")
    f.line([hl_, hr], 2.6, tone(hl, "t"))
    f.line([hip, top], 3.4, tone(hl, "t"))
    f.line([ls, top, rs], 2.6, "a" if "s" in hl else tone(hl, "t"))
    hands = []
    for spec, s0, tn in ((arms[0], rs, tone(hl, "A")), (arms[1], ls, tone(hl, "a")))[:1 if far_l else 2]:
        pts = _limb(s0, spec, UARM, FARM)
        f.line(pts, 2.3, tn)
        hands.append((pts[2], tn))
    if not hands_over:
        for p, tn in hands:
            f.dot(p, 1.5, tn)
    a = t + head
    f.line([top, _p(top, a, 4)], 2.4, tone(hl, "t"))
    hc = _p(top, a, NECK)
    f.dot(hc, 4.0, tone(hl, "h"))
    if not hands_over:
        ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
        for ex in ((-1.6, 1.6) if abs(turn) < 0.5 else (2.0 * turn,)):
            x, y = ex + turn * 1.4, -0.4
            f.dot((hc[0] + x * ca - y * sa, hc[1] + x * sa + y * ca), 0.75, "k")
        if abs(turn) >= 0.5:
            f.dot((hc[0] + turn * 3.9 * ca, hc[1] + turn * 3.9 * sa + 0.6), 1.3, tone(hl, "h"))
    else:
        for p, tn in hands:
            f.dot(p, 2.6, tn)
    return top, hc

# one function per move: draw pose i of it (the "LEFT" side; the right side is drawn mirrored)
def d_neck(f, i):
    _, hc = front(f, head=(0, -42)[i], hl="h")
    if i:
        f.arc((0, -28), 11, 11, -100, -150, 1.4, "m")

def d_turn(f, i):
    _, hc = front(f, turn=(0, -1)[i], hl="h")
    if i:
        a, b = (hc[0] - 6.5, hc[1] + 0.5), (hc[0] - 12.0, hc[1] + 0.5)
        f.line([a, b], 1.4, "m")
        f.arrow_head(a, b, "m")

def d_shrug(f, i):
    up = (4.0, -0.5)[i]
    top, _ = front(f, shrug=(up, up), hl="s", arms=(A(172, 178), A(-172, -178)))
    for sx in (-1, 1):
        x = sx * 12.5
        if i == 0:
            f.line([(x, -27), (x, -34)], 1.4, "m"); f.arrow_head((x, -27), (x, -34.5), "m")
        else:
            f.line([(x, -33), (x, -26)], 1.4, "m"); f.arrow_head((x, -33), (x, -25.5), "m")

def d_rolls(f, i):
    off = ((1.0, -2.4), (-2.4, -0.4), (0.6, 1.8))[i]
    s, _ = side(f, sh=off)
    base = (s[0] - off[0] - 0.5, s[1] - off[1] + 0.5)
    f.arc(base, 5.0, 5.0, 70 - i * 15, -200 - i * 15, 1.4, "m")
    f.dot(s, 2.2, "a")

def d_chest(f, i):
    if i == 0:
        arms = (P(6.5, -36.0, 1.5, -37.5), P(-6.5, -36.0, -1.5, -37.5))
    else:
        arms = (P(13.0, -35.5, 3.0, -38.0), P(-13.0, -35.5, -3.0, -38.0))
    front(f, arms=arms, hl="Aa" if i else "")

def d_twist(f, i):
    if i == 0:
        front(f)
        return
    front(f, turn=-1, sw=3.5, t=-3, arms=(P(2.0, -21.0, -6.0, -15.0), P(-9.0, -22.5, -9.5, -16.5)), far_l=True)
    f.arc((0, -20), 11, 3.5, 10, 170, 1.6, "m")

def d_wrist(f, i):
    near = A(90, 90)
    s, _ = side(f, arms=(near, T(9.0, -28.5 + (-4.0 if i == 0 else 4.0), -1)), hl="A")
    w = (s[0] + UARM + FARM, s[1])
    tip = (w[0] + 1.0, w[1] + (-6.0 if i == 0 else 6.0))
    f.line([w, tip], 2.6, "a")
    f.arc(w, 7.5, 7.5, 10 if i == 0 else -10, -50 if i == 0 else 50, 1.3, "m")

def hand(f, cx, cy, spread, flip):
    """A hand seen from the back, fingers up: a soft fist or spread fingers. flip mirrors the thumb."""
    tn = "a" if spread else "b"
    f.box(cx - 5, cy - 4, 10, 11, 3.5, tn)
    if not spread:
        f.box(cx - 5.5, cy - 4, 11, 11.5, 3.5, tn)
    if spread:
        for k, a in enumerate((-24, -8, 8, 24)):
            base = (cx - 3.6 + k * 2.4, cy - 3)
            f.line([base, _p(base, a, (6.5, 8.0, 7.5, 6.0)[k])], 2.0, tn)
        b = (cx + 4.5 * flip, cy + 2)
        f.line([b, _p(b, 62 * flip, 6.0)], 2.2, tn)
    else:
        f.box(cx - 5.5, cy - 9, 11, 7, 3, tn)
        for k in range(1, 4):
            f.line([(cx - 5.5 + k * 2.75, cy - 8), (cx - 5.5 + k * 2.75, cy - 4.5)], 0.8, "k")
        f.line([(cx + 4.5 * flip, cy + 1), (cx + 1.0 * flip, cy - 1.5)], 2.0, tn)

def d_fingers(f, i):
    hand(f, -11, -24, i == 1, -1)
    hand(f, 11, -24, i == 1, 1)

def d_ankle(f, i):
    foot = (35, 100, 160)[i]
    side(f, legs=(A(90, 128, foot), SIT_FAR), hl="L")
    ank = _p(_p((-4, -14), 90, THIGH), 128, SHIN)
    f.arc(ank, 7, 7, 200, -100, 1.3, "m")

def d_fold(f, i):
    if i == 0:
        side(f)
    else:
        side(f, t=68, head=40, arms=(A(160, 168), A(156, 165)), hl="t")

def d_four(f, i):
    legs = (P(6, -12, 6.5, -2.5, 100), P(-12.0, -16.0, 5.5, -15.0, 110))
    arms = (P(8.5, -21, 4.5, -17.5), P(-9.5, -21, -10.5, -18.0))
    if i == 0:
        front(f, legs=legs, arms=arms, hl="l")
    else:
        front(f, legs=legs, arms=(P(8.0, -19, 3.5, -17.5), P(-9.0, -19, -10.5, -18.0)), tl=0.72, head=0, hl="l")

def d_catcow(f, i):
    knees = (T(6.5, -16, -1), T(6.0, -16.5, -1))
    if i == 0:
        side(f, t=12, head=45, curve=3.2, arms=knees, hl="t")
    else:
        side(f, t=4, head=-18, curve=-2.6, arms=knees, hl="t")

def d_reach(f, i):
    if i == 0:
        arms = (P(10.5, -32.5, 2.5, -40.5), P(-10.5, -32.5, -2.5, -40.5))
    else:
        arms = (T(1.5, -43.5, 1), T(-1.5, -43.5, -1))
    front(f, arms=arms, hl="Aa")

def d_hug(f, i):
    if i == 0:
        side(f, legs=(A(55, 175), SIT_FAR), arms=(T(5.0, -19.0, 1), T(4.0, -19.0, 1)), hl="L")
    else:
        side(f, t=6, legs=(A(18, 172), SIT_FAR), arms=(T(2.5, -18.0, 1), T(1.5, -18.5, 1)), hl="L")

def d_pushup(f, i):
    ank, hnd = (-15.5, -3.0), (12.0, -24.0)
    sh = ((6.0, -31.0), (1.5, -34.5))[i]                # shoulder: near the desk (arms bent) or away (straight)
    a = math.degrees(math.atan2(sh[0] - ank[0], ank[1] - sh[1]))
    hip = _p(ank, a, THIGH + SHIN - 0.5)
    side(f, hip=hip, t=a, head=-10, seat=False, desk=(10, -23), ground=True,
         legs=(T(ank[0], ank[1], -1, 125), T(ank[0] + 1, ank[1], -1, 125)),
         arms=(T(hnd[0], hnd[1], -1), T(hnd[0] - 1, hnd[1], -1)), hl="Aa")

def d_bend(f, i):
    if i == 0:
        front(f, stand=True, arms=(A(55, 30), A(-170, -178)), hl="A")
    else:
        front(f, stand=True, t=-20, head=-6, arms=(A(-16, -66), A(-162, -172)), hl="tA")

def d_calf(f, i):
    lift = (0.0, 2.0)[i]
    ank, foot = (-5.0, -2.5 - lift), (90, 148)[i]
    side(f, hip=(-5, -24 - lift), seat=False, desk=(1, -22), ground=True,
         legs=(T(ank[0], ank[1], 1, foot), T(ank[0] + 1, ank[1], 1, foot)),
         arms=(T(2.5, -23.5, -1), A(185, 178)), hl="Ll")
    if i:
        f.line([(-11, -2), (-11, -9)], 1.4, "m")
        f.arrow_head((-11, -2), (-11, -9.5), "m")

def d_quad(f, i):
    shin = (-95, -22)[i]
    knee = _p((-4, -24), 184, THIGH)
    ank = _p(knee, shin, SHIN)
    side(f, hip=(-4, -24), seat=False, desk=(1, -22), ground=True,
         legs=(A(184, shin, shin - 90), T(-3.0, -2.5, 1)),
         arms=(T(ank[0] - 0.5, ank[1], 1), T(2.0, -23.5, -1)), hl="L")

def d_dog(f, i):
    if i == 0:
        side(f, hip=(-12, -24), t=58, head=-20, seat=False, desk=(10, -22), ground=True,
             legs=(T(-16, -2.5, 1), T(-15, -2.5, 1)), arms=(T(13, -23.5, -1), T(12, -23.5, -1)), hl="t")
    else:
        side(f, hip=(-16, -24), t=96, head=20, seat=False, desk=(10, -22), ground=True,
             legs=(T(-16, -2.5, 1), T(-15, -2.5, 1)), arms=(T(13, -23.5, 1), T(12, -23.5, 1)), hl="t")

def d_march(f, i):
    up, down = A(96, 180, 100), T(-1, -2.5, 1)
    if i == 0:
        side(f, hip=(-2, -24), seat=False, ground=True, legs=(up, down), arms=(A(205, 190), A(155, 110)), hl="L")
    else:
        side(f, hip=(-2, -24), seat=False, ground=True, legs=(T(-2, -2.5, 1), A(96, 180, 100)),
             arms=(A(150, 105), A(205, 190)), hl="l")

def eye(f, cx, cy, rx, ry, px, py, ir):
    f.line([(cx + rx * math.cos(math.radians(a)), cy - ry * math.sin(math.radians(a))) for a in range(0, 181, 12)],
           1.8, "b")
    f.line([(cx + rx * math.cos(math.radians(a)), cy + ry * 0.8 * math.sin(math.radians(a))) for a in range(0, 181, 12)],
           1.8, "b")
    f.dot((cx + px, cy + py), ir, "a")
    f.dot((cx + px, cy + py), ir * 0.45, "k")
    f.dot((cx + px - ir * 0.35, cy + py - ir * 0.4), ir * 0.22, "b")

def d_far(f, i):
    eye(f, -18, -30, 9, 6.5, 2.5, 0, 3.4)
    f.line([(10, -16), (18, -30), (23, -23), (26, -27), (30, -16)], 1.8, "p")
    f.dot((22, -37), 2.6, "p")
    for k in range(4):
        x = -6 + k * 4.5 + (2.2 if i else 0)
        f.dot((x, -30 + k * 0.6), 0.9, "m")
    f.line([(-28, -16), (30, -16)], 1.0, "q")

def d_palm(f, i):
    if i == 0:
        _, hc = front(f, arms=(P(9.5, -19.5, 1.5, -23.0), P(-9.5, -19.5, -1.5, -23.0)), hl="Aa")
        for sx in (-1, 1):
            f.line([(sx * 4.5, -27), (sx * 6.5, -29), (sx * 5.0, -31)], 1.0, "m")
    else:
        front(f, arms=(P(10.0, -25.0, 2.4, -35.0), P(-10.0, -25.0, -2.4, -35.0)), hands_over=True, hl="Aa")

def d_look(f, i):
    px, py = ((0, -4.0), (8.0, 0), (0, 3.5), (-8.0, 0))[i]
    eye(f, 0, -30, 20, 12, px, py, 5.6)

def d_box(f, i):
    q = (0.55, 1.0, 0.55, 0.15)[i % 4]
    h = 8 + 14 * q
    f.box(-22, -47, 44, 44, 6, "q")
    f.box(int(-h), int(-25 - h), int(2 * h), int(2 * h), 4, "a")

DRAW = {"neck": d_neck, "turn": d_turn, "shrug": d_shrug, "rolls": d_rolls, "chest": d_chest, "twist": d_twist,
        "wrist": d_wrist, "fingers": d_fingers, "ankle": d_ankle, "fold": d_fold, "four": d_four, "catcow": d_catcow,
        "reach": d_reach, "hug": d_hug, "pushup": d_pushup, "bend": d_bend, "calf": d_calf, "quad": d_quad,
        "dog": d_dog, "march": d_march, "far": d_far, "palm": d_palm, "look": d_look, "box": d_box}
FIG_X, FIG_Y = 52, 62                    # where the figure's floor point sits on the screen
# seated moves are drawn larger: the figure is shorter than a standing one
SCALE = dict({m: 1.22 for m in MOVES}, reach=1.08, pushup=1.0, bend=1.0, calf=1.0, quad=1.0, dog=1.0, march=1.0,
             fingers=1.3, far=1.0, look=1.0, box=1.0)

def figure(mid, pose):
    f = Fig()
    DRAW[mid](f, pose)
    return f

# ---------------------------------------------------------------- days
def local_day(t):
    try:
        return datetime.date.fromtimestamp(t)
    except (OverflowError, OSError, ValueError):
        return datetime.date(1970, 1, 1)

def clean_log(v):
    """Saved seconds per day -> {iso day: seconds}, the newest KEEP_DAYS days only."""
    out = {}
    if isinstance(v, dict):
        for k, s in v.items():
            try:
                datetime.date.fromisoformat(k)
            except (TypeError, ValueError):
                continue
            if type(s) in (int, float) and 0 <= s <= 86400:
                out[k] = float(s)
    return dict(sorted(out.items())[-KEEP_DAYS:])

def clean(d):
    """Saved data -> (routine, interval, log, active seconds, when saved)."""
    d = d if isinstance(d, dict) else {}
    sel = d["sel"] if type(d.get("sel")) is int and 0 <= d["sel"] < len(ROUTINES) else 0
    every = d["every"] if type(d.get("every")) is int and d["every"] in EVERY else 50
    acc = d.get("acc")
    acc = float(acc) if type(acc) in (int, float) and 0 <= acc <= 3600 * 2 else 0.0
    at = d.get("at")
    at = float(at) if type(at) in (int, float) and 1 <= at <= 1e11 else 0.0
    return sel, every, clean_log(d.get("log")), acc, at

def streak(log, today):
    """Days in a row with at least half a minute of stretching, ending today (or yesterday, if today has none yet)."""
    d = today if log.get(today.isoformat(), 0) >= DAY_MIN_S else today - datetime.timedelta(days=1)
    n = 0
    while log.get(d.isoformat(), 0) >= DAY_MIN_S and n < 9999:
        n += 1
        d -= datetime.timedelta(days=1)
    return n

def week(log, today):
    """Minutes of the last seven days (oldest first) and their weekday letters."""
    days = [today - datetime.timedelta(days=6 - k) for k in range(7)]
    return [int(log.get(d.isoformat(), 0) // 60) for d in days], "".join("MTWTFSS"[d.weekday()] for d in days)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, now=time.time, mono=time.monotonic, keys=None, day=local_day, persist=True, saved=None,
                 sound=None, host=None):
        self.now, self.mono, self.day, self.persist, self.sound = now, mono, day, persist, sound
        self.keys = keys or (lambda: SEEN[0])
        self.host = ("PAGE_FUNCS" in globals()) if host is None else host     # running as a page of the carousel
        d = {"sel": 0, "every": 50, "log": {}, "acc": 0.0, "at": 0.0}
        self.sel, self.every, self.log, self.acc, at = clean(saved if saved is not None else
                                                             load_settings(d) if persist else d)
        if not 0 <= now() - at < AWAY_S:              # saved long ago: that pause was a break
            self.acc = 0.0
        m = mono()
        self.view, self.run, self.pos, self.spent, self.paused = "list", None, 0.0, 0.0, False
        self.done, self.done_until, self.remind_until, self.armed_until = None, 0.0, 0.0, 0.0
        self.last, self.saved_at, self.seen_n, self.key_at = m, m, self.keys(), None
        self.hint_until = m + 8
        self._tick()
    def start(self):
        if self.sound is None:
            self.sound = beep
    def stop(self):
        self._save()
    def state(self):
        return {"sel": self.sel, "every": self.every, "log": {k: round(v, 1) for k, v in self.log.items()},
                "acc": round(self.acc, 1), "at": float(self.now())}
    def _save(self):
        self.saved_at = self.mono()
        if self.persist:
            save_settings(self.state())
    def _beep(self, *tones):
        try:
            if self.sound:
                self.sound(*tones)
        except Exception:
            pass
    # -- the routine
    def _step(self):
        st = STEPS[self.run]
        for k in range(len(st) - 1, -1, -1):
            if self.pos >= st[k][4]:
                return k
        return 0
    def _begin(self, r):
        self.run, self.pos, self.spent, self.paused = r, 0.0, 0.0, False
        self.done, self.remind_until, self.armed_until = None, 0.0, 0.0
    def _finish(self):
        m = self.mono()
        self.done = {"r": self.run, "spent": int(self.spent + 0.5)}
        self.run, self.view, self.acc, self.done_until = None, "list", 0.0, m + DONE_S
        self._save()
    def _advance(self, dt, t):
        old = self._step()
        self.pos += dt
        self.spent += dt
        k = self.day(t - dt).isoformat()             # the day the second began in
        self.log[k] = min(86400.0, self.log.get(k, 0.0) + dt)
        if len(self.log) > KEEP_DAYS:
            self.log = dict(sorted(self.log.items())[-KEEP_DAYS:])
        if self.pos >= TOTAL[self.run] - 1e-6:
            self._beep((660, 120), (880, 120), (1320, 260))
            self._finish()
            return
        new = self._step()
        if new != old:
            st = STEPS[self.run]
            if st[new][0] != st[old][0]:
                self._beep((880, 110), (1175, 160))    # the next move
            else:
                self._beep((740, 160))                 # the other side
    def _tick(self):
        m, t = self.mono(), self.now()
        dt, self.last = m - self.last, m
        n = self.keys()
        if n != self.seen_n:
            self.seen_n, self.key_at = n, m
        gap = not 0 <= dt <= GAP_S                      # the PC slept, or the clock jumped
        if self.run is not None:
            if gap:
                self.paused = True
            elif not self.paused:
                self._advance(dt, t)
        elif self.every and m >= self.remind_until:
            idle = m - self.key_at if self.key_at is not None else 0.0
            if gap:
                if dt >= AWAY_S:
                    self.acc = 0.0
            elif idle >= AWAY_S:
                self.acc = 0.0
            elif idle < ACTIVE_S:
                self.acc += dt
            if self.acc >= self.every * 60:
                self.acc, self.remind_until = 0.0, m + ALERT_S
                self._beep((660, 150), (990, 220))
                self._save()
        if self.done and m >= self.done_until:
            self.done = None
        if m - self.saved_at >= 60:
            self._save()
    def on_key(self, key):
        self._tick()
        m = self.mono()
        armed, self.armed_until = m < self.armed_until, 0.0
        self.hint_until = m + 6
        if m < self.remind_until:                       # the reminder: INS (F9) stretches, any other key: later
            self.remind_until = 0.0
            if key == "F9":
                self._begin(0)
        elif self.run is not None:
            if key == "F9":
                self.paused = not self.paused
            elif key == "F10":
                st, k = STEPS[self.run], self._step()
                nxt = [s for s in st if s[0] > st[k][0]]
                if nxt:
                    self.pos = float(nxt[0][4])
                else:
                    self._finish()
            elif key == "F11":
                if armed:
                    self._finish()
                else:
                    self.armed_until = m + CONFIRM_S
        elif self.done:                                 # any key puts the finished screen away
            self.done = None
        elif key == "F9":
            self._begin(self.sel)
        elif key == "F10":
            if self.view == "remind":
                self.every = EVERY[(EVERY.index(self.every) + 1) % len(EVERY)]
                if self.every:                         # a shorter interval never fires at once
                    self.acc = min(self.acc, self.every * 60.0 - 60)
            else:
                self.view, self.sel = "list", (self.sel + 1) % len(ROUTINES)
        elif key == "F11":
            self.view = {"list": "today", "today": "remind"}.get(self.view, "list")
        self._save()
    def snapshot(self):
        self._tick()
        m = self.mono()
        today = self.day(self.now())
        mins, letters = week(self.log, today)
        s = dict(host=self.host, hint=m < self.hint_until, hs=int(m // 3) % 2 if m < self.hint_until else 0,
                 today=mins[-1], streak=streak(self.log, today), week=mins, days=letters, sel=self.sel,
                 every=self.every, alert=False)
        if m < self.remind_until:
            s.update(view="alert", alert=True, mins=self.every)
        elif self.run is not None:
            st, k = STEPS[self.run], self._step()
            mv, mid, side, secs, start = st[k]
            el = max(0, int(self.pos - start))
            left = max(1, int(math.ceil(start + secs - self.pos - 1e-6)))
            pose = pose_at(mid, el, secs)
            nxt = ""
            if left <= NEXT_S:
                if k + 1 < len(st):
                    nxt = "NEXT: " + (SIDES[1] + " SIDE" if st[k + 1][0] == mv else MOVES[st[k + 1][1]][0])
                else:
                    nxt = "LAST ONE, ALMOST DONE"
            s.update(view="run", r=self.run, k=mv + 1, n=len(ROUTINES[self.run][1]), mid=mid, side=side, left=left,
                     secs=secs, el=el, pose=pose, cue=cue_of(mid, pose, side), nxt=nxt, paused=self.paused,
                     armed=m < self.armed_until, pct=int(100 * self.pos / TOTAL[self.run]))
        elif self.done:
            s.update(view="done", spent=self.done["spent"], r=self.done["r"])
        else:
            s.update(view=self.view, next_in=int(math.ceil((self.every * 60 - self.acc) / 60.0)) if self.every else 0)
        return s

def attention(s):
    """Inside the carousel: come to the front when it is time to move, for at most a minute or until a key."""
    return bool(s.get("alert"))

# ---------------------------------------------------------------- drawing the screens
def keys_of(s):
    return ("INS+1", "INS+2", "INS+3") if s.get("host") else ("INS", "INS+>", "INS+BKSP")

def hint_of(s):
    k0, k1, k2 = keys_of(s)
    v = s["view"]
    if v == "run":
        return [k0 + (" GO  " if s["paused"] else " PAUSE  ") + k1 + " SKIP", k2 + " TWICE: END"]
    if v == "list":
        return [k0 + " GO  " + k1 + " NEXT", k2 + " MORE VIEWS"]
    if v == "today":
        return [k0 + " START " + ROUTINES[s["sel"]][0], k2 + " REMINDER"]
    if v == "remind":
        return [k1 + " CHANGE", k2 + " ROUTINES"]
    return ["ANY KEY: OK"]

def mmss(secs):
    return "%d:%02d" % divmod(max(0, int(secs)), 60)

def draw_box(cv, s, ox, oy):
    """Box breathing: the square grows while you breathe in, stays, shrinks while you breathe out, stays."""
    el = s["el"]
    phase, inner = (el // 4) % 4, el % 4
    q = ((inner + 1) / 4.0, 1.0, 1 - (inner + 1) / 4.0, 0.0)[phase]
    h = int(round(8 + 14 * q))
    cy = oy - 25
    cv.rframe(ox - 22, cy - 22, 44, 44, 6, GRAY5, 1.0)
    cv.rframe(ox - h, cy - h, 2 * h, 2 * h, 4 if h > 10 else 3, ACCENT, 2.0)
    side = (inner + 1) / 4.0                            # a dot runs once round the outer square per breath
    corners = ((ox - 22, cy + 22), (ox - 22, cy - 22), (ox + 22, cy - 22), (ox + 22, cy + 22))
    a, b = corners[phase], corners[(phase + 1) % 4]
    cv.dot(a[0] + (b[0] - a[0]) * side, a[1] + (b[1] - a[1]) * side, 2.4, LABEL)
    csmooth(cv, "%d" % (4 - inner), cy - 6, 12, LABEL, 0.17, ox)

def render_run(cv, s):
    mid, paused = s["mid"], s["paused"]
    title = MOVES[mid][0]
    draw_smooth(cv, title, L, 2, fit_size(title, 84, (8, 7), 0.17), LABEL2 if paused else ACCENT, 0.17)
    rsmooth(cv, "%d/%d" % (s["k"], s["n"]), R, 2, 8, LABEL2, 0.14)
    if mid == "box":
        draw_box(cv, s, FIG_X, FIG_Y)
        cue = MOVES[mid][1][(s["el"] // 4) % 4]
    else:
        figure(mid, s["pose"]).paint(cv, FIG_X, FIG_Y, s["side"] == 1, None, SCALE[mid])
        cue = s["cue"]
    rx, ry = 111, 31
    col = GRAY2 if paused else ACCENT
    cv.ring(rx, ry, 16, 4, tuple(v // 5 for v in ACCENT))
    cv.ring(rx, ry, 16, 4, col, s["left"] / float(max(1, s["secs"])))
    csmooth(cv, "%d" % s["left"], ry - 6, 12, LABEL2 if paused else LABEL, 0.17, rx)
    if paused:
        csmooth(cv, "PAUSED", 52, 7, SYS_ORANGE, 0.16, rx)
    elif s["side"] is not None:
        csmooth(cv, SIDES[s["side"]] + " SIDE", 52, 7, LABEL2, 0.15, rx)
    csmooth(cv, cue, 66, fit_size(cue, R - L + 1, (8, 7), 0.15), LABEL, 0.15)
    if s["armed"]:
        footer(cv, "END? " + keys_of(s)[2] + " AGAIN", SYS_ORANGE)
    elif s["hint"]:
        footer(cv, hint_of(s)[s["hs"] % 2])
    elif s["nxt"]:
        footer(cv, s["nxt"], ACCENT)
    else:
        bar(cv, CX - 30, 79, 60, 3, s["pct"] / 100.0, GRAY2, GRAY5)

def render_alert(cv, s):
    cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
    csmooth(cv, "TIME TO MOVE", 5, 12, BLACK, 0.19)
    figure("bend", 0).paint(cv, 50, 74, False, INK_ALERT, 0.85)
    rx = 101
    csmooth(cv, "%d MIN" % s["mins"], 26, 11, BLACK, 0.18, rx)
    csmooth(cv, "AT THE DESK", 41, 7, BLACK, 0.16, rx)
    csmooth(cv, keys_of(s)[0] + ": 1 MIN", 55, 7, BLACK, 0.18, rx)
    csmooth(cv, "STRETCH", 65, 7, BLACK, 0.18, rx)
    footer(cv, "ANY OTHER KEY: LATER", (20, 80, 78))

def render_list(cv, s):
    header(cv, "DESK STRETCH", ACCENT, "MIN", GRAY2)
    for i, (name, moves) in enumerate(ROUTINES):
        y = 13 + i * 12
        on = i == s["sel"]
        if on:
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 5, GRAY6)
            cv.dot(L + 3, y + 5.5, 2, ACCENT)
        draw_smooth(cv, name, L + 9, y + 2, 7, LABEL if on else LABEL2, 0.16 if on else 0.15)
        rsmooth(cv, "%d" % max(1, int(TOTAL[i] / 60.0 + 0.5)), R - 3, y + 2, 7, ACCENT if on else GRAY2, 0.16)
    if s["hint"]:
        footer(cv, hint_of(s)[s["hs"] % 2])
    elif s["every"]:
        footer(cv, "TIME TO MOVE IN %d MIN" % s["next_in"], GRAY2)
    else:
        footer(cv, "REMINDER OFF", GRAY2)

def render_today(cv, s):
    header(cv, "TODAY", ACCENT, "LAST 7 DAYS")
    cx = 48
    csmooth(cv, "%d" % s["today"], 15, 20, LABEL if s["today"] else GRAY2, 0.17, cx)
    csmooth(cv, "MIN TODAY", 39, 7, LABEL2, 0.15, cx)
    n = s["streak"]
    csmooth(cv, "%d DAY%s" % (n, "" if n == 1 else "S"), 50, 9, ACCENT if n else GRAY2, 0.17, cx)
    csmooth(cv, "IN A ROW", 63, 7, LABEL2, 0.15, cx)
    top = max(10, max(s["week"]))
    for k, v in enumerate(s["week"]):
        x = 82 + k * 8
        cv.rrect(x, 18, 5, 44, 2.5, GRAY6)
        if v:
            h = max(5, int(44 * min(v, top) / float(top) + 0.5))
            cv.rrect(x, 62 - h, 5, h, 2.5, ACCENT if k == 6 else ACC_DIM)
        csmooth(cv, s["days"][k], 66, 7, LABEL if k == 6 else GRAY2, 0.15, x + 2.5)
    if s["hint"]:
        footer(cv, hint_of(s)[s["hs"] % 2])
    else:
        footer(cv, "WEEK: %d MIN" % sum(s["week"]), GRAY2)

def render_remind(cv, s):
    on = s["every"] > 0
    header(cv, "REMINDER", ACCENT, "ON" if on else "OFF", LABEL2 if on else GRAY2)
    if on:
        csmooth(cv, "%d" % s["every"], 15, 20, LABEL, 0.17)
        csmooth(cv, "MIN AT THE KEYBOARD", 40, 7, LABEL2, 0.15)
    else:
        csmooth(cv, "OFF", 17, 16, GRAY2, 0.17)
        csmooth(cv, "NO REMINDERS", 40, 7, LABEL2, 0.15)
    for k, v in enumerate(EVERY):
        x = X0 + 3 + k * 23
        sel = v == s["every"]
        if sel:
            cv.rrect(x, 52, 21, 12, 6, ACCENT)
        else:
            cv.rframe(x, 52, 21, 12, 6, GRAY4, 1.0)
        csmooth(cv, "OFF" if not v else "%d" % v, 55, 7, BLACK if sel else LABEL2, 0.16, x + 10.5)
    if s["hint"]:
        footer(cv, hint_of(s)[s["hs"] % 2])
    else:
        footer(cv, "THEN 1 MIN TO STRETCH" if on else "STRETCH WHEN YOU LIKE", GRAY2)

def render_done(cv, s):
    header(cv, ROUTINES[s["r"]][0] if s["r"] is not None else "DESK STRETCH", ACCENT)
    csmooth(cv, "WELL DONE", 16, 11, ACCENT, 0.18)
    csmooth(cv, mmss(s["spent"]), 33, 18, LABEL, 0.17)
    csmooth(cv, "STRETCHED", 55, 7, LABEL2, 0.15)
    tail = "TODAY %d MIN" % s["today"] + ("   STREAK %d" % s["streak"] if s["streak"] else "")
    csmooth(cv, tail, 66, 7, LABEL2, 0.15)
    footer(cv, "ANY KEY: OK")

def render(s):
    cv = Canvas()
    {"run": render_run, "alert": render_alert, "list": render_list, "today": render_today, "remind": render_remind,
     "done": render_done}.get(s.get("view"), render_list)(cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks
class Fake:
    """Clocks and a key counter for previews and checks; days are UTC days so the checks do not depend on a zone."""
    def __init__(self, hour=9.0):
        self.t = (datetime.date(2026, 12, 2) - datetime.date(1970, 1, 1)).days * 86400.0 + hour * 3600
        self.m, self.n, self.beeps, self.a = 500.0, 0, [], None
    def day(self, t):
        return datetime.date(1970, 1, 1) + datetime.timedelta(days=int(t // 86400))
    def go(self, secs, step=1.0, typing=False):
        """Let time pass in steps, as the once-a-second snapshot would; return the app's last snapshot."""
        s = None
        while secs > 1e-9:
            d = min(step, secs)
            self.t += d; self.m += d; secs -= d
            if typing:
                self.n += 1
            if self.a:
                s = self.a.snapshot()
        return s
    def app(self, saved=None, host=False):
        self.a = App(lambda: self.t, lambda: self.m, lambda: self.n, self.day, persist=False, saved=saved,
                     sound=lambda *x: self.beeps.append(x), host=host)
        return self.a

def sample_log(f):
    today = f.day(f.t)
    return {(today - datetime.timedelta(days=k)).isoformat(): v for k, v in
            enumerate((240.0, 300.0, 0.0, 480.0, 600.0, 180.0, 300.0))}

def previews():
    f = Fake(10.5)
    a = f.app({"sel": 1, "every": 50, "log": sample_log(f), "acc": 0.0, "at": f.t})
    a.on_key("F9")
    f.go(133)                                           # 3 s into the chest opener: elbows wide
    a.hint_until = 0
    one = a.snapshot()
    g = Fake(15.0)
    b = g.app({"sel": 3, "every": 50, "log": sample_log(g), "acc": 600.0, "at": g.t})
    b.hint_until = 0
    two = b.snapshot()
    h = Fake(16.0)
    c = h.app({"sel": 0, "every": 50, "log": sample_log(h), "acc": 50 * 60 - 5.0, "at": h.t})
    three = h.go(6, typing=True)
    return [("1_stretch.png", one), ("2_routines.png", two), ("3_reminder.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # the moves and routines themselves
    check("24 moves, all drawn", (len(MOVES), set(DRAW) == set(MOVES)), (24, True))
    check("every move is in a routine", set(MOVES) - {m for _, r in ROUTINES for m, _ in r}, set())
    check("routine lengths in seconds", TOTAL, [60, 278, 290, 174, 290])
    for mid, mv in MOVES.items():
        n = n_poses(mid)
        if not 2 <= n <= 4:
            ok = False; print("FAIL poses of", mid, n)
        for p in range(n):
            for side in ((0, 1) if mv[2] == 2 else (None,)):
                cue = cue_of(mid, p, side)
                if smooth_width(cue, 7, 0.15) > R - L + 1 or "{" in cue:
                    ok = False; print("FAIL cue too long", cue)
                f = figure(mid, p)
                for mirror in (False, True):
                    x0, x1, y0, y1 = f.bounds(FIG_X, FIG_Y, mirror, SCALE[mid])
                    if x0 < X0 or x1 > 92 or y0 < 10.5 or y1 > 64:
                        ok = False; print("FAIL pose outside its box", mid, p, mirror, (x0, x1, y0, y1))
                cv = Canvas()
                f.paint(cv, FIG_X, FIG_Y, side == 1, None, SCALE[mid])
                if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3] != b"\0\0\0" for y in range(H) for x in
                       list(range(X0)) + list(range(X1 + 1, W))):
                    ok = False; print("FAIL drawn outside the safe area", mid, p)
        if smooth_width("NEXT: " + mv[0], 7, 0.15) > R - L + 1:
            ok = False; print("FAIL title too long", mv[0])
    check("poses: rep cycles, phase runs once", ([pose_at("neck", e, 20) for e in range(0, 9, 2)],
                                                 [pose_at("wrist", e, 20) for e in (0, 9, 10, 19)],
                                                 [pose_at("palm", e, 30) for e in (0, 9, 10, 29)]),
          ([0, 1, 0, 1, 0], [0, 0, 1, 1], [0, 0, 1, 2]))
    check("cues", (cue_of("neck", 1, 0), cue_of("neck", 0, 1), cue_of("shrug", 1, None), cue_of("wrist", 0, 1)),
          ("TILT HEAD LEFT", "TILT HEAD RIGHT", "LET THEM DROP", "RIGHT FINGERS UP"))
    # a whole routine on the clock: QUICK BREAK = reach 20, neck 10 + 10, rolls 20
    f = Fake(); a = f.app()
    s = a.snapshot()
    check("fresh start", (s["view"], s["sel"], s["every"], s["today"], s["streak"], s["hint"], attention(s)),
          ("list", 0, 50, 0, 0, True, False))
    a.on_key("F9")
    s = a.snapshot()
    check("F9 starts the routine", (s["view"], s["mid"], s["k"], s["n"], s["left"], s["side"], s["cue"]),
          ("run", "reach", 1, 3, 20, None, "HANDS UP"))
    s = f.go(15)
    check("five seconds left: the next move is named", (s["left"], s["nxt"]), (5, "NEXT: NECK TILT"))
    check("no sound yet", f.beeps, [])
    s = f.go(5)
    check("next move, left side", (s["mid"], s["side"], s["left"], s["cue"], s["k"]), ("neck", 0, 10, "TILT HEAD LEFT", 2))
    check("with the next-move sound", f.beeps, [((880, 110), (1175, 160))])
    s = f.go(6)
    check("before the switch", (s["left"], s["nxt"]), (4, "NEXT: RIGHT SIDE"))
    s = f.go(4)
    check("the other side", (s["mid"], s["side"], s["left"], s["cue"]), ("neck", 1, 10, "TILT HEAD RIGHT"))
    check("with the side sound", f.beeps[-1], ((740, 160),))
    s = f.go(10)
    check("the last move", (s["mid"], s["k"], s["left"]), ("rolls", 3, 20))
    s = f.go(16)
    check("the last seconds", s["nxt"], "LAST ONE, ALMOST DONE")
    s = f.go(4)
    check("done: one minute stretched", (s["view"], s["spent"], s["today"], s["streak"], s["r"]), ("done", 60, 1, 1, 0))
    check("the sounds: next, side, next, done", [len(b) for b in f.beeps], [2, 1, 2, 3])
    s = f.go(DONE_S - 1)
    check("the finished screen stays a while", s["view"], "done")
    s = f.go(1)
    check("then the list again", s["view"], "list")
    a.on_key("F9"); a.on_key("F10")
    check("a key put the done screen away... F9 started, F10 skipped", (a.snapshot()["mid"], a.snapshot()["view"]),
          ("neck", "run"))
    a.on_key("F11"); a.on_key("F11")
    check("the end twice", a.snapshot()["view"], "done")
    # pause, skip, end
    f = Fake(); a = f.app(); a.on_key("F10"); a.on_key("F9")
    s = a.snapshot()
    check("F10 picked the next routine", (s["mid"], s["n"], s["r"]), ("neck", 8, 1))
    f.go(7); a.on_key("F9")
    s = f.go(100)
    check("paused: time stands still", (s["paused"], s["left"], s["mid"], a.spent), (True, 13, "neck", 7.0))
    a.on_key("F9")
    s = f.go(3)
    check("resumed", (s["paused"], s["left"]), (False, 10))
    a.on_key("F10")
    s = a.snapshot()
    check("F10 skips the rest of the move, both sides", (s["mid"], s["side"], s["left"], s["k"]), ("turn", 0, 15, 2))
    check("a skip makes no sound", f.beeps, [])
    a.on_key("F11")
    s = a.snapshot()
    check("F11 asks first", (s["view"], s["armed"]), ("run", True))
    f.go(CONFIRM_S + 1)
    a.on_key("F11")
    check("the question times out, so this F11 only asks again", (a.snapshot()["view"], a.snapshot()["armed"]),
          ("run", True))
    a.on_key("F9"); a.on_key("F11")
    check("another key calls it off (and pauses)", (a.snapshot()["armed"], a.snapshot()["paused"]), (True, True))
    a.on_key("F11")
    s = a.snapshot()
    check("the second F11 ends it: the time done is kept", (s["view"], s["spent"], s["today"]), ("done", 16, 0))
    check("seconds in the log", round(a.log[f.day(f.t).isoformat()], 1), 16.0)
    a.on_key("F10")
    check("a key puts the done screen away and does nothing else", (a.snapshot()["view"], a.sel), ("list", 1))
    a.on_key("F9")
    for _ in range(len(ROUTINES[1][1])):
        a.on_key("F10")
    check("skipping past the last move finishes", a.snapshot()["view"], "done")
    g = Fake(); b = g.app(); b.on_key("F9"); g.go(5); g.t += 3600; g.m += 3600
    s = b.snapshot()
    check("the PC slept during a routine: it pauses", (s["view"], s["paused"], s["left"]), ("run", True, 15))
    # views
    f = Fake(); a = f.app()
    seq = []
    for _ in range(3):
        a.on_key("F11"); seq.append(a.snapshot()["view"])
    check("F11 cycles the views", seq, ["today", "remind", "list"])
    a.on_key("F11"); a.on_key("F11")
    seq = []
    for _ in range(5):
        a.on_key("F10"); seq.append(a.snapshot()["every"])
    check("F10 in the reminder view changes the interval", seq, [60, 0, 30, 45, 50])
    a.on_key("F11"); a.on_key("F10")
    check("F10 elsewhere picks the next routine", (a.snapshot()["view"], a.sel), ("list", 1))
    a.on_key("F11"); a.on_key("F10")
    check("from TODAY too, and shows the list", (a.snapshot()["view"], a.sel), ("list", 2))
    # the reminder
    f = Fake(); a = f.app()
    s = f.go(49 * 60, 10)
    check("no key information: all time counts", (s["view"], s["next_in"], attention(s)), ("list", 1, False))
    s = f.go(60, 10)
    check("50 minutes: time to move", (s["view"], attention(s), s["mins"]), ("alert", True, 50))
    check("with a sound", f.beeps[-1], ((660, 150), (990, 220)))
    s = f.go(ALERT_S - 10, 10)
    check("it asks for a while", attention(s), True)
    s = f.go(10, 10)
    check("but at most a minute, then silently waits for the next interval", (s["view"], attention(s), s["next_in"]),
          ("list", False, 50))
    f.go(50 * 60, 10)
    a.on_key("F10")
    s = a.snapshot()
    check("any other key answers it", (s["view"], attention(s), a.sel), ("list", False, 0))
    f.go(50 * 60, 10)
    check("again", a.snapshot()["view"], "alert")
    a.on_key("F9")
    s = a.snapshot()
    check("F9 on the reminder starts the quick stretch", (s["view"], s["r"], s["mid"], attention(s)),
          ("run", 0, "reach", False))
    s = f.go(30)
    check("stretching: no call", (s["view"], attention(s)), ("run", False))
    s = f.go(30)
    check("done: no call", (s["view"], attention(s), a.acc), ("done", False, 0.0))
    f = Fake(); a = f.app({"every": 30}); f.n = 1
    s = f.go(25 * 60, 10, typing=True)
    check("typing counts", s["next_in"], 5)
    s = f.go(100, 10)
    check("no key for under two minutes still counts", s["next_in"], 4)
    s = f.go(240, 10)
    check("over two minutes without a key does not", (s["next_in"], a.acc), (4, 1610.0))
    s = f.go(300, 10)
    check("ten minutes away counts as a break", s["next_in"], 30)
    s = f.go(30 * 60, 10, typing=True)
    check("the 30 minute interval", s["view"], "alert")
    f.go(60)
    f.t += 7200; f.m += 7200
    check("a sleeping PC is a break too", a.snapshot()["next_in"], 30)
    f = Fake(); a = f.app({"every": 0})
    s = f.go(5 * 3600, 30, typing=True)
    check("OFF: never", (s["view"], attention(s), s["next_in"], f.beeps), ("list", False, 0, []))
    f = Fake(); a = f.app({"every": 60, "acc": 3000.0, "at": f.t})
    a.on_key("F11"); a.on_key("F11"); a.on_key("F10"); a.on_key("F10")
    s = a.snapshot()
    check("a shorter interval leaves a minute, it does not fire at once", (s["every"], s["view"], s["next_in"]),
          (30, "remind", 1))
    # days, streak, week, midnight
    f = Fake(23 + 59.5 / 60); a = f.app({"log": {(f.day(f.t) - datetime.timedelta(days=1)).isoformat(): 120.0}})
    s = a.snapshot()
    check("yesterday keeps the streak alive", (s["streak"], s["today"]), (1, 0))
    a.on_key("F9"); s = f.go(60)
    d1, d2 = f.day(f.t - 86400).isoformat(), f.day(f.t).isoformat()
    check("a stretch across midnight is split between the days", (round(a.log[d1]), round(a.log[d2])), (30, 30))
    check("both days count: a streak of three", (s["streak"], s["today"], s["week"][-3:]), (3, 0, [2, 0, 0]))
    check("week letters", week({}, datetime.date(2026, 12, 2))[1], "TFSSMTW")
    lg = {(datetime.date(2026, 12, 2) - datetime.timedelta(days=k)).isoformat(): 60.0 for k in (0, 1, 2, 4, 5)}
    check("streak counts back to a gap", streak(lg, datetime.date(2026, 12, 2)), 3)
    check("too little is not a day", streak({"2026-12-02": 20.0}, datetime.date(2026, 12, 2)), 0)
    big = {(datetime.date(2026, 1, 1) + datetime.timedelta(days=k)).isoformat(): 61.0 for k in range(100)}
    check("only 60 days are kept", (len(clean_log(big)), min(clean_log(big))), (60, "2026-02-10"))
    # saved data
    st = json.loads(json.dumps(a.state()))
    check("saved state", (st["sel"], st["every"], len(st["log"])), (0, 50, 3))
    b = f.app(st)
    check("read back", (b.log == a.log, b.snapshot()["streak"]), (True, 3))
    base = (0, 50, {}, 0.0, 0.0)
    check("malformed save data becomes the defaults",
          [clean(x) for x in (None, [], {}, {"sel": 9, "every": 40, "log": [1], "acc": "x", "at": None},
                              {"sel": True, "every": 50.0, "log": {"x": 5, "2026-13-40": 9, "2026-12-01": -1,
                                                                    "2026-12-02": "7", 5: 1},
                               "acc": float("nan"), "at": float("inf")})], [base] * 5)
    check("a good save is kept", clean({"sel": 4, "every": 0, "log": {"2026-12-02": 90}, "acc": 61.5, "at": 9.0}),
          (4, 0, {"2026-12-02": 90.0}, 61.5, 9.0))
    f = Fake(); c = f.app({"acc": 900.0, "at": f.t - 60, "every": 30})
    check("a quick restart keeps the active time", c.snapshot()["next_in"], 15)
    c = f.app({"acc": 900.0, "at": f.t - 3600, "every": 30})
    check("a restart after a long pause starts again", c.snapshot()["next_in"], 30)
    check("local day", local_day(time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))), datetime.date(2026, 12, 2))
    def boom():
        raise OSError("speaker")
    f = Fake(); a = App(lambda: f.t, lambda: f.m, lambda: 0, f.day, persist=False, sound=boom)
    a.on_key("F9"); f.go(25); a.snapshot()
    check("a failing sound is survived", a.snapshot()["view"], "run")
    watch_key(0x41)
    check("the hook only counts", SEEN[0] > 0, True)
    e = App(persist=False)
    check("without arguments", (e.snapshot()["view"], attention(e.snapshot()), e.host), ("list", False, "PAGE_FUNCS" in globals()))
    # every screen draws, the hints fit, in the app and in the carousel
    f = Fake(); a = f.app({"log": sample_log(f)})
    snaps = [a.snapshot()]
    for host in (False, True):
        a.host = host
        for v in ("list", "today", "remind"):
            a.view = v
            for ev in (0, 30, 50):
                a.every = ev
                snaps += [a.snapshot(), dict(a.snapshot(), hint=False), dict(a.snapshot(), hs=1)]
        for r in range(len(ROUTINES)):
            a.sel = r
            a.run, a.pos = None, 0.0
            a._begin(r)
            for k, stp in enumerate(STEPS[r]):
                a.pos = stp[4] + 0.5
                for extra in ({}, {"hint": False}, {"hint": False, "nxt": "NEXT: DESK DOWN DOG"}, {"paused": True},
                              {"armed": True}, {"hs": 1}):
                    snaps.append(dict(a.snapshot(), **extra))
            for el in range(48):
                snaps.append(dict(snaps[-1], mid="box", el=el, side=None))
        a.run = None
        a.done = {"r": 2, "spent": 290}
        snaps.append(a.snapshot())
        snaps.append(dict(a.snapshot(), r=None, streak=0))
        a.done = None
        a.remind_until = f.m + 30
        snaps += [a.snapshot(), dict(a.snapshot(), mins=120)]
        a.remind_until = 0.0
    edge = bytes(X0 * 3)
    for sn in snaps:
        cv = render(sn)
        if any(cv.px[y * W * 3:(y * W + X0) * 3] != edge or cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3] != edge[:-3]
               for y in range(H)):
            ok = False; print("FAIL drawn outside the safe area", sn["view"], sn.get("mid"))
        if attention(sn) not in (True, False):
            ok = False; print("FAIL attention", sn["view"])
        for h in hint_of(sn) + ["END? " + keys_of(sn)[2] + " AGAIN"]:
            if smooth_width(h, 7, 0.15) > R - L + 1:
                ok = False; print("FAIL hint too long", h)
    for _, sn in previews():
        render(sn)
    print("deskyoga sim:", "ok" if ok else "FAILED")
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
