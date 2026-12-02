"""ROG AZOTH II Water Sprout.

A hydration habit with a plant in a pot: every glass of water you log waters it, and each day you reach your goal
(6, 8, 10 or 12 glasses) it grows one stage, from seed to fruit. A grown plant moves to the greenhouse and the
next of six species is sown. Between 07:00 and 22:00, while the goal is not reached, the plant droops when the
reminder interval (30 / 45 / 60 / 90 minutes) has passed since the last glass, and the app beeps once.
A day under the goal wilts the plant one level; three such days in a row and it withers (INS plants a new seed).
Days the PC was off count as days under the goal. Views: today, history, greenhouse, settings.
Keys (only these are swallowed, normal typing is untouched):
  INS (or F9) I drank a glass (in settings: next field)   INS+RIGHT / INS+ENTER (or F10) next view
  INS+BACKSPACE (or F11) undo the last glass within 10 minutes (in settings: change the value)   F12 quit
Keeps azoth_sprout_save.json: glasses per day, days at goal, the plant, the greenhouse, goal and interval.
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
APP = "sprout"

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
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F10", "INS+BACKSPACE": "F11"}
GOALS, EVERY = (6, 8, 10, 12), (30, 45, 60, 90)
DAY_START, DAY_END = 7 * 3600, 22 * 3600       # reminders and drooping only from 07:00 to 22:00
ALERT_S, UNDO_S, NOTE_S, VIEW_S = 60, 600, 3, 30
TOP = 30                                       # glasses counted per day at most
DEAD_AT = 3                                    # days under the goal in a row that kill the plant
CATCH_UP = 400                                 # days settled at most after a long absence
KEEP_LOG, KEEP_MET, KEEP_HOUSE = 60, 400, 999
VIEWS = ("main", "stats", "house", "settings")
STAGE_NAMES = ("SEED", "SPROUT", "SEEDLING", "YOUNG", "BLOOM", "FRUIT")
FRUIT = len(STAGE_NAMES) - 1

# ---------------------------------------------------------------- the six species, one sprite per stage (2 x 2 px cells)
SPECIES = (
    ("SUCCULENT", (
        (".T.", "tTt"),
        ("T...T", "tT.Tt", ".tTt."),
        ("...T...", "T.tTt.T", "tTtTtTt", ".ttttt."),
        (".....T.....", "....tTt....", "..T.tTt.T..", "T.tTtTtTt.T", "tT.tTTTt.Tt", "tTttTTTttTt", ".ttttttttt."),
        ("....p.p....", "...ppypp...", "....ppp....", ".....g.....", ".....g.....", ".....g.....",
         "....tTt....", "..T.tTt.T..", "T.tTtTtTt.T", "tT.tTTTt.Tt", "tTttTTTttTt", ".ttttttttt."),
        ("......p.p......", ".....pTTTp.....", "...p..tTt..p...", "...Tt.tTt.tT...", ".p.tTttTttTt.p.",
         ".TttTtTTTtTttT.", "tTt.tTTTTTt.tTt", "tTTttTTTTTttTTt", ".tTtttTTTtttTt.", ".pT.ttttttt.Tp.",
         "tTTt.ttttt.tTTt"))),
    ("SUNFLOWER", (
        (".k.", "kBk", ".k."),
        ("GG.GG", ".GsG.", "..s.."),
        ("GG...GG", ".GGsGG.", "...s...", "...sGG.", ".GGs...", "...s..."),
        ("....gGg....", "....GgG....", ".....s.....", ".....sGGG..", "..GGGsGGGG.", ".GGGGs.....", ".....s.....",
         ".....sGGG..", "...GGsGGGG.", ".GGGGs.....", ".....s....."),
        ("....y.y.y....", "..yyyyyyyyy..", ".yyykkkkkyyy.", "yyykkbkbkkyyy", ".yykbkbkbkyy.", "yyykkbkbkkyyy",
         ".yyykkkkkyyy.", "..yyyyyyyyy..", "....y.s.y....", "......s......", "......sGGGG..", "..GGGGsGGGGG.",
         ".GGGG.s......", "......s......", "......sGGG...", "..GGGGs......", "......s......"),
        ("...o..o..o...", ".o.ooooooo.o.", "..okkkkkkko..", ".okkBkBkBkko.", "ookBkBkBkBkoo", ".okkBkBkBkko.",
         "ookBkBkBkBkoo", ".okkBkBkBkko.", "..okkkkkkko..", ".o.ooooooo.o.", "...o..s..o...", "......s......",
         "......sgGGG..", "..GGGgsGGGGg.", ".GGGG.s......", "......sGGGg..", ".gGGGGs......", "......s......"))),
    ("CACTUS", (
        (".x.", "cCc", "ccc"),
        (".x.x.", "xcCcx", ".cCc.", ".ccc."),
        ("..x..", ".cCc.", "xcCcx", ".cCc.", "xcCcx", ".cCc.", ".cCc."),
        ("....x....", "...cCc...", "..xcCcx..", "...cCc.x.", "..xcCc.c.", "...cCc.C.", "..xcCccc.", "...cCc...",
         "..xcCcx..", "...cCc...", "...cCc..."),
        ("....ppp....", "....pyp....", "...ccCcc...", "..xcCCCcx..", "...cCCCc.p.", "..xcCCCcxc.", ".p.cCCCc.C.",
         ".c.cCCCc.Cx", "xC.cCCCccc.", ".C.cCCCc.x.", ".cccCCCc...", "..xcCCCcx..", "...cCCCc...", "..xcCCCcx..",
         "...cCCCc..."),
        ("...rr.rr...", "...ccCcc...", "..xcCCCcxrr", "...cCCCc.cc", "rr.cCCCcxcC", "cc.cCCCc.Cc", "cCxcCCCc.cC",
         "Cc.cCCCcxcc", "cC.cCCCcccc", "cCxcCCCc...", "ccccCCCc...", "..xcCCCcx..", "...cCCCc...", "..xcCCCcx..",
         "...cCCCc...", "..xcCCCcx..", "...cCCCc..."))),
    ("MINT", (
        ("k.k", ".k."),
        ("ll.ll", ".lsl.", "..s.."),
        ("..lGl..", "lGlslGl", "...s...", ".lGsGl.", "...s..."),
        ("....lGl....", "...lGGGl...", ".lGl.s.lGl.", "lGGGlslGGGl", ".l.s.s.s.l.", "..lGlslGl..", ".lGGGsGGGl.",
         "...s.s.s...", "....sss...."),
        ("..v...v...v..", "..v...v...v..", ".vvv.vvv.vvv.", "..s...s...s..", ".lGl.lGl.lGl.", "lGGGlGGGlGGGl",
         ".lsl.lsl.lsl.", "lGGGl.s.lGGGl", ".l.s..s..s.l.", "..lGlssslGl..", ".lGGGsssGGGl.", "....s.s.s....",
         ".....sss....."),
        ("...b...b...b...", "..lGl.lGl.lGl..", ".lGGGlGGGlGGGl.", "lGGlGGlslGGlGGl", ".lGl.lGsGl.lGl.",
         "lGGGl.lsl.lGGGl", ".lsGGl.s.lGGsl.", "lGGGlGGsGGlGGGl", ".l.s.lGsGl.s.l.", "..lGlGGsGGlGl..",
         ".lGGGl.s.lGGGl.", "...s.s.s.s.s...", "....s.s.s.s....", ".....sssss.....", "......sss......"))),
    ("TOMATO", (
        (".B.", "BwB"),
        ("gG.Gg", ".GsG.", "..s..", "..s.."),
        ("..GgG..", "...s...", "gGGsGGg", "G..s..G", "...sGg.", ".gGs...", "...s..."),
        ("....GgG...B", ".....s....B", "..gGGsGGg.B", ".G...s...GB", ".....sGGg.B", ".gGGGs..G.B", ".G...s....B",
         ".....sGGGgB", "..gGGs...GB", ".G...s....B", ".....s....B", ".....s....B"),
        ("......y.....B", ".....yyy....B", "......s.....B", "..gGGGsGGGg.B", ".G..y.s.y..GB", "...yyys.yyy.B",
         ".....ss.....B", ".gGGGGsGGGGgB", ".G...s.....GB", "..y..s..y...B", ".yyy.sGyyy..B", "..gGGs.....gB",
         ".G...s......B", ".....s......B", ".....s......B", ".....s......B"),
        (".....gGg....B", "......s.....B", "..gGGGsGGGg.B", ".G.or.s.or.GB", "...rr.s.rr..B", ".or..ss..or.B",
         ".rr.gGsGg.rrB", "..gGGGsGGGGgB", ".G...s.....GB", "..or.s..or..B", "..rr.s..rr..B", ".or.gsGg.or.B",
         ".rr.Gs...rr.B", ".....s......B", "..gGGs......B", ".....s......B", ".....s......B"))),
    ("LEMON TREE", (
        (".B.", "bBb", ".b."),
        ("...GG", "GG.G.", ".Gb..", "..b.."),
        ("..gGg..", ".gGGGg.", "..gbg..", "G..b...", "Gg.b.gG", "..bb...", "...b..."),
        ("....gGg....", "..gGGGGGg..", ".gGGlGGGGg.", ".gGlGGGGGg.", ".gGGGGGGGg.", "..gGGbGGg..", "....gbg....",
         ".....b.....", ".....b.....", ".....b.....", ".....bk....", "....bbbk..."),
        (".....gGGGg.....", "...gGGwGGGGg...", "..gGlGGGGwGGg..", ".gGwGGGGGGGGGg.", ".gGGGGlGwGGGGg.",
         "gGGGGwGGGGGwGGg", "gGlGGGGGGGGGGGg", ".gGGwGGGGGwGGg.", ".gGGGGGGGGGGGg.", "..gGGGGbGGwGg..",
         "....gGgbgGg....", "......bb.......", ".......b.......", ".......b.......", ".......b.......",
         ".......bk......", "......bbbk....."),
        (".....gGGGg.....", "...gGGGGGGGg...", "..gGLLGGGGGGg..", ".gGGLLGGGGLLGg.", ".gGGGGGGGGLLGg.",
         "gGLLGGGlGGGGGGg", "gGLLGGGGGLLGGGg", ".gGGGGGGGLLGGg.", ".gGGLLGGGGGGGg.", "..gGLLGbGGGLLg.",
         "....gGgbgGgLL..", "......bb.......", ".......b.......", ".......b.......", ".......b.......",
         ".......b.......", ".......bk......", "......bbbk....."))),
)
INK = {"t": (34, 150, 128), "T": (112, 226, 200), "p": (255, 132, 180), "y": SYS_YELLOW, "g": (24, 112, 54),
       "G": SYS_GREEN, "l": (150, 236, 128), "s": (36, 150, 70), "k": (84, 52, 30), "b": (150, 100, 56),
       "B": (206, 160, 104), "o": SYS_ORANGE, "c": (28, 132, 76), "C": (72, 198, 110), "x": (236, 236, 204),
       "v": (184, 136, 252), "r": SYS_RED, "w": (250, 250, 244), "L": (255, 234, 80)}
BLOOMS = "pyovrwL"                             # flower and fruit colours: they fade first on a dead plant
STRAW, DUST = (178, 150, 70), (112, 92, 64)
POTS = (((255, 190, 120), (214, 116, 60), (140, 66, 30)), ((120, 190, 255), (40, 110, 210), (16, 60, 130)),
        ((246, 232, 200), (210, 190, 150), (150, 130, 96)), ((200, 246, 236), (90, 200, 186), (34, 126, 116)),
        ((200, 200, 208), (128, 128, 140), (76, 76, 86)), ((214, 190, 255), (140, 100, 230), (80, 50, 150)))

def iso(day):
    return datetime.date.fromordinal(day).isoformat()

def ordinal(text):
    """An ISO date -> its ordinal, 0 when it is not one."""
    try:
        return datetime.date.fromisoformat(text).toordinal() if isinstance(text, str) and len(text) == 10 else 0
    except ValueError:
        return 0

def new_plant(sp):
    return {"sp": sp % len(SPECIES), "stage": 0, "wilt": 0, "dead": False, "grew": "", "was": 0, "up": False}

def clean(d):
    """Saved data -> a complete, sane state. Anything missing, of the wrong type or out of range gets its default."""
    d = d if isinstance(d, dict) else {}
    def num(v, lo, hi, default):
        return v if type(v) is int and lo <= v <= hi else default
    day = ordinal(d.get("day"))
    times = d.get("times")
    if not (day and isinstance(times, list) and len(times) <= TOP and all(type(v) is int and 0 <= v < 86400 for v in times)):
        times = []
    log = d.get("log") if isinstance(d.get("log"), dict) else {}
    log = {k: v for k, v in log.items() if ordinal(k) and type(v) is int and 0 <= v <= TOP}
    log = dict(sorted(log.items())[-KEEP_LOG:])
    met = d.get("met") if isinstance(d.get("met"), list) else []
    met = sorted(set(k for k in met if ordinal(k)))[-KEEP_MET:]
    house = d.get("house") if isinstance(d.get("house"), list) else []
    house = [v for v in house if type(v) is int and 0 <= v < len(SPECIES)][-KEEP_HOUSE:]
    p = d.get("plant") if isinstance(d.get("plant"), dict) else {}
    plant = new_plant(num(p.get("sp"), 0, len(SPECIES) - 1, len(house) % len(SPECIES)))
    plant.update(stage=num(p.get("stage"), 0, FRUIT, 0), wilt=min(DEAD_AT, num(p.get("wilt"), 0, 99, 0)),
                 dead=p.get("dead") is True, was=num(p.get("was"), 0, DEAD_AT, 0), up=p.get("up") is True,
                 grew=p["grew"] if ordinal(p.get("grew")) else "")
    if plant["wilt"] >= DEAD_AT:
        plant["dead"] = True
    if plant["dead"]:
        plant["wilt"] = DEAD_AT
    goal, every = d.get("goal"), d.get("every")
    last = d.get("last") if isinstance(d.get("last"), str) and len(d.get("last")) <= 32 else ""
    return {"day": iso(day) if day else "", "times": sorted(times), "first": num(d.get("first"), 0, 86399, 0) if day else 0,
            "since": num(d.get("since"), -1, 86399, -1) if day else -1, "log": log, "met": met, "plant": plant,
            "house": house, "goal": goal if goal in GOALS and type(goal) is int else 8,
            "every": every if every in EVERY and type(every) is int else 60, "last": last}

DEFAULTS = clean({})

class App:
    def __init__(self, now=datetime.datetime.now, mono=time.monotonic, sound=beep, persist=True, saved=None):
        self.now, self.mono, self.sound, self.persist = now, mono, sound, persist
        try:
            raw = saved if saved is not None else load_settings(DEFAULTS) if persist else DEFAULTS
        except Exception:
            raw = DEFAULTS
        self.d = clean(json.loads(json.dumps(raw)) if isinstance(raw, dict) else raw)
        self.view, self.field = "main", 0
        self.alert_at = None                   # second of the day at which the reminder on screen began
        self.note, self.note_until = "", 0.0
        self.hint_until, self.key_at = mono() + 8, mono()
        self._clock()
    def start(self): pass
    def stop(self): pass
    def _save(self):
        if self.persist:
            save_settings(self.d)
    # ---- days
    def _clock(self):
        """(today's ordinal, second of the day). A new day settles the days that ended, then starts empty."""
        n = self.now()
        t, sod = n.toordinal(), n.hour * 3600 + n.minute * 60 + n.second
        d, day = self.d, ordinal(self.d["day"])
        if day != t:
            if day and t > day:
                for k in range(min(t - day, CATCH_UP)):
                    self._settle(day + k)
            d.update(day=iso(t), times=[], first=sod, since=-1)
            self.alert_at = None
            self._save()
        return t, sod
    def _settle(self, day):
        """The end of one day: a fruiting plant goes to the greenhouse, a day under the goal wilts the plant."""
        p, d = self.d["plant"], self.d
        if p["dead"]:
            return
        if p["stage"] >= FRUIT:
            d["house"] = (d["house"] + [p["sp"]])[-KEEP_HOUSE:]
            d["plant"] = new_plant(p["sp"] + 1)                  # the next species in turn
        elif iso(day) not in d["met"] and p["stage"] > 0:      # a seed in the soil waits; a growing plant wilts
            p["wilt"] += 1
            if p["wilt"] >= DEAD_AT:
                p["dead"], p["wilt"] = True, DEAD_AT
    def _count_changed(self, t):
        """Keep the log, the days at goal and the plant in step with today's count."""
        d, p, today = self.d, self.d["plant"], iso(t)
        n = len(d["times"])
        d["log"][today] = n
        d["log"] = dict(sorted(d["log"].items())[-KEEP_LOG:])
        if n >= d["goal"]:
            if today not in d["met"]:
                d["met"] = sorted(d["met"] + [today])[-KEEP_MET:]
            if not p["dead"] and p["grew"] != today:
                p.update(was=p["wilt"], up=p["stage"] < FRUIT, wilt=0, grew=today)
                if p["up"]:
                    p["stage"] += 1
                self._tell("GREW: " + STAGE_NAMES[p["stage"]] if p["stage"] < FRUIT else "IT BEARS FRUIT!")
                self.sound((660, 90), (880, 90), (1320, 160))
        elif today in d["met"]:                                   # an undo took the goal back
            d["met"].remove(today)
            if p["grew"] == today:
                if p["up"]:
                    p["stage"] -= 1
                p.update(wilt=p["was"], grew="", up=False)
    def _tell(self, text):
        self.note, self.note_until = text, self.mono() + NOTE_S
    # ---- reminders
    def _waited_from(self):
        """The wait for the next glass starts at the last glass, the day's first use or 07:00, whichever is latest."""
        d = self.d
        return max([d["first"], DAY_START] + d["times"][-1:])
    def _next(self):
        """Second of the day after which the next reminder is due, or None if none will come today."""
        d = self.d
        if len(d["times"]) >= d["goal"]:
            return None
        at = max(self._waited_from(), d["since"]) + d["every"] * 60
        return at if at < DAY_END else None
    # ---- keys
    def _drink(self, t, sod):
        d, p = self.d, self.d["plant"]
        if p["dead"]:                                             # the press that replants also counts the glass
            d["plant"] = new_plant(p["sp"])
            self._tell("NEW SEED PLANTED")
        if len(d["times"]) >= TOP:
            self._tell("THAT IS A LOT!")
            return
        d["times"].append(sod)
        d["last"] = self.now().replace(microsecond=0).isoformat()
        if self.note_until <= self.mono():
            self._tell("GLUG! %d/%d" % (len(d["times"]), d["goal"]))
        self._count_changed(t)
    def _undo(self, t, sod):
        d = self.d
        if not d["times"]:
            self._tell("NOTHING TO UNDO")
        elif not 0 <= sod - d["times"][-1] <= UNDO_S:
            self._tell("UNDO ONLY IN 10 MIN")
        else:
            d["times"].pop()
            self._tell("GLASS TAKEN BACK")
            self._count_changed(t)
    def on_key(self, key):
        t, sod = self._clock()
        self.alert_at = None                                      # any key answers the reminder
        m = self.mono()
        self.key_at, self.hint_until = m, m + 5
        if self.view == "settings":
            if key == "F9":
                self.field = 1 - self.field
            elif key == "F11":
                d = self.d
                if self.field == 0:
                    d["goal"] = GOALS[(GOALS.index(d["goal"]) + 1) % len(GOALS)]
                    if len(d["times"]):
                        self._count_changed(t)                    # a lower goal may be reached already
                else:
                    d["every"] = EVERY[(EVERY.index(d["every"]) + 1) % len(EVERY)]
                    d["since"] = sod                              # the wait starts again with the new interval
        elif key == "F9":
            self.view = "main"
            self._drink(t, sod)
        elif key == "F11":
            if self.view == "main":
                self._undo(t, sod)
            else:
                self.view = "main"
        if key == "F10":
            self.view = VIEWS[(VIEWS.index(self.view) + 1) % len(VIEWS)]
            self.field = 0
        self._save()
    # ---- the picture's data
    def week(self, t):
        d = self.d
        return [(d["log"].get(iso(t - k), 0), iso(t - k) in d["met"], datetime.date.fromordinal(t - k).weekday())
                for k in range(6, -1, -1)]
    def streak(self, t):
        met, k = set(self.d["met"]), 0
        start = t if iso(t) in met else t - 1
        while iso(start - k) in met and k < KEEP_MET:
            k += 1
        return k
    def snapshot(self):
        t, sod = self._clock()
        d, p, m = self.d, self.d["plant"], self.mono()
        at = self._next()
        if at is not None and at < sod < DAY_END:
            d["since"] = self.alert_at = sod                      # once per interval: the next wait starts here
            self.sound((880, 160), (1175, 240))
            self._save()
            at = self._next()
        if self.view != "main" and m - self.key_at > VIEW_S:
            self.view = "main"
        n = len(d["times"])
        alert = self.alert_at is not None and 0 <= sod - self.alert_at < ALERT_S
        waking = DAY_START <= sod < DAY_END
        thirsty = n < d["goal"] and waking and sod - self._waited_from() > d["every"] * 60
        if p["dead"]: status = "dead"
        elif n >= d["goal"]: status = "goal"
        elif not waking or at is None: status = "quiet"
        elif thirsty: status = "thirsty"
        else: status = "wait"
        left = self.hint_until - m
        hint = 0 if left <= 0 else 2 if left <= 2.5 else 1
        house = [d["house"].count(i) for i in range(len(SPECIES))]
        return dict(view=self.view, count=n, goal=d["goal"], every=d["every"], sp=p["sp"], stage=p["stage"],
                    wilt=p["wilt"], dead=p["dead"], droop=thirsty or alert, alert=alert, status=status,
                    wait=max(1, (at - sod + 59) // 60) if status == "wait" and at is not None else 0,
                    note=self.note if m < self.note_until else "", hint=hint, tick=int(m) // 3 % 2,
                    field=self.field, streak=self.streak(t), week=self.week(t), house=house,
                    grown=len(d["house"]), late=sod >= DAY_END)

def attention(s):
    """Inside the carousel: come to the front for at most a minute when the next glass is due."""
    return bool(s.get("alert"))

# ---------------------------------------------------------------- drawing
ACCENT, PX, SOIL_Y, TX = SYS_CYAN, 42, 56, 68      # water colour, the pot's centre, top of the soil, text column

def mix(c, to, k):
    return tuple(int(a + (b - a) * k) for a, b in zip(c, to))

def plant_ink(wilt, dead):
    """The sprite colours: greens turn to straw as the plant wilts; a withered plant is all dust."""
    if dead:
        return {ch: mix(c, DUST, 0.85 if ch in BLOOMS else 0.7) for ch, c in INK.items()}
    k = 0.28 * wilt
    return {ch: mix(c, STRAW, k) for ch, c in INK.items()} if k else INK

def droop_of(s):
    return 4 if s["dead"] else min(4, s["wilt"] + (3 if s["droop"] else 0))

def draw_sprite(cv, rows, cx, base, ink, sc=2, droop=0):
    """A sprite standing on `base` (its bottom row ends there), centred on cx. Drooping shears the top over to the
    right, more the higher a row is, and sinks the top rows a little."""
    h, w = len(rows), len(rows[0])
    x0 = int(cx - w * sc / 2.0 + 0.5)
    for r, row in enumerate(rows):
        up = (h - 1 - r) / float(max(1, h - 1))           # 1 at the top, 0 at the bottom
        dx = int(round(droop * up * up))
        dy = int(round(droop * 0.5 * up * up * up))
        y = base - (h - r) * sc + dy * sc
        for c, ch in enumerate(row):
            col = ink.get(ch)
            if col:
                cv.rect(x0 + (c + dx) * sc, y, sc, sc, col)

def pot(cv, sp, cx, top, dry):
    light, mid, dark = POTS[sp % len(POTS)]
    cv.rrect(cx - 11, top, 22, 4, 1.5, (120, 92, 60) if dry else (64, 42, 28))      # damp soil is darker
    for i in range(11):                                        # the body, each row a little narrower
        inset = 2.0 + i * 0.4
        x0, x1, y = cx - 14 + inset, cx + 15 - inset, top + 6 + i
        c = dark if i == 0 else mid
        cv.rect(int(x0) + 1, y, int(x1) - int(x0) - 1, 1, c)
        cv.blend(int(x0), y, c, 1 - x0 % 1); cv.blend(int(x1), y, c, x1 % 1)
        if i > 1:
            cv.blend(int(x0) + 3, y, light, 0.7); cv.rect(int(x1) - 4, y, 3, 1, dark)
    cv.rrect(cx - 14, top + 2, 30, 5, 2.5, light)
    cv.rrect(cx - 12, top + 16, 26, 3, 1.5, dark)

def potted(cv, s, cx=PX, top=SOIL_Y):
    rows = SPECIES[s["sp"]][1][s["stage"]]
    pot(cv, s["sp"], cx, top, s["droop"] or s["wilt"] > 0 or s["dead"])
    draw_sprite(cv, rows, cx, top + 1, plant_ink(s["wilt"], s["dead"]), 2, droop_of(s))

def cups(cv, n, goal, x, y, right, full, empty):
    """One small rounded cup per glass of the goal, the ones drunk filled with water."""
    pitch = min(9, (right - x + 3) // goal)
    for i in range(goal):
        cx = x + i * pitch
        w = pitch - 2
        cv.rrect(cx, y, w, 10, 2.0, empty)
        if i < n:
            cv.rrect(cx, y + 2, w, 8, 2.0, full)

def count_text(cv, s, x, y, ink, ink2, big=24):
    a, b = str(s["count"]), "/%d" % s["goal"]
    draw_smooth(cv, a, x, y, big, ink, 0.17)
    draw_smooth(cv, b, x + smooth_width(a, big, 0.17) + 2, y + big - big // 2, big // 2, ink2, 0.16)

STATUS = {"goal": ("GOAL REACHED", SYS_GREEN), "quiet": ("QUIET UNTIL 07:00", GRAY2),
          "thirsty": ("THIRSTY - DRINK UP", SYS_ORANGE), "dead": ("INS TO REPLANT", SYS_RED)}
DAYS = "MTWTFSS"

def bottom(cv, s, hints):
    """The footer: a note after a key, else the key hint, else the page's own caption (passed as hints[2])."""
    if s["note"]:
        footer(cv, s["note"], LABEL)
    elif s["hint"]:
        footer(cv, hints[s["hint"] - 1])
    else:
        footer(cv, hints[2][0], hints[2][1])

def render_main(cv, s):
    name = SPECIES[s["sp"]][0]
    tone = SYS_RED if s["dead"] else SYS_ORANGE if s["wilt"] else SYS_GREEN
    header(cv, name, tone)
    potted(cv, s)
    done = s["count"] >= s["goal"]
    count_text(cv, s, TX, 14, SYS_GREEN if done else LABEL, LABEL2)
    cups(cv, s["count"], s["goal"], TX, 42, R, SYS_GREEN if done else ACCENT, GRAY5)
    stage = "WITHERED" if s["dead"] else STAGE_NAMES[s["stage"]]
    draw_smooth(cv, stage, TX, 57, 8, tone, 0.17)
    if s["dead"]:
        draw_smooth(cv, "%d DRY DAYS" % DEAD_AT, TX, 68, 7, LABEL2, 0.15)
    elif s["wilt"]:
        draw_smooth(cv, "WILTING %d/%d" % (s["wilt"], DEAD_AT), TX, 68, 7, SYS_ORANGE, 0.15)
    else:
        for i in range(FRUIT + 1):                             # how far this plant has come
            cv.dot(TX + 3.5 + i * 7, 71.0, 2.4, SYS_GREEN if i <= s["stage"] else GRAY5)
    if s["status"] == "wait":
        cap = ("NEXT GLASS IN %dM" % s["wait"] if s["wait"] < 60 else "NEXT GLASS IN %dH %02dM" % divmod(s["wait"], 60), GRAY1)
    else:
        cap = STATUS[s["status"]]
        if s["status"] == "quiet" and not s["late"]:
            cap = ("REMINDERS DONE TODAY", GRAY2)
    bottom(cv, s, ("INS DRINK  INS+> VIEW", "INS+BACKSPACE UNDO", cap))

def render_alert(cv, s):
    cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
    cv.rrect(X0 + 3, 12, 46, 70, 6, BLACK)
    potted(cv, s, X0 + 26, 58)
    csmooth(cv, "THIRSTY!", 4, 8, BLACK, 0.17, cx=(X0 + 52 + R) // 2 + 1)
    csmooth(cv, "TIME FOR", 22, 8, BLACK, 0.16, cx=(X0 + 52 + R) // 2 + 1)
    csmooth(cv, "A GLASS", 33, 8, BLACK, 0.16, cx=(X0 + 52 + R) // 2 + 1)
    a, b = str(s["count"]), "/%d" % s["goal"]
    w = smooth_width(a, 16, 0.17) + 2 + smooth_width(b, 9, 0.16)
    x = (X0 + 52 + R) // 2 + 1 - w / 2.0
    draw_smooth(cv, a, x, 48, 16, BLACK, 0.17)
    draw_smooth(cv, b, x + smooth_width(a, 16, 0.17) + 2, 55, 9, BLACK, 0.16)
    csmooth(cv, "INS DRINK", 72, 7, BLACK, 0.17, cx=(X0 + 52 + R) // 2 + 1)

def render_stats(cv, s):
    header(cv, "HISTORY", ACCENT, "STREAK %d" % s["streak"])
    draw_smooth(cv, "TODAY %d/%d" % (s["count"], s["goal"]), L, 14, 8, LABEL, 0.15)
    days = [c for c, _, _ in s["week"][:-1] if c]
    if days:
        rsmooth(cv, "AVG %.1f" % (sum(days) / float(len(days))), R, 14, 8, LABEL2, 0.15)
    top, base, pitch, bw = 36, 66, 17, 11
    scale = float(max([s["goal"]] + [c for c, _, _ in s["week"]]))
    x0 = CX - (7 * pitch - (pitch - bw)) // 2
    gy = int(base - (base - top) * s["goal"] / scale + 0.5)
    for x in range(x0 - 1, x0 + 7 * pitch - (pitch - bw) + 1, 3):  # the goal as a dotted line
        cv.rect(x, gy, 1, 1, GRAY3)
    for i, (c, met, wd) in enumerate(s["week"]):
        x = x0 + i * pitch
        h = int((base - top) * c / scale + 0.5)
        if c:
            cv.rrect(x, base - max(h, 4), bw, max(h, 4), 3, SYS_GREEN if met else ACCENT)
            csmooth(cv, str(c), base - max(h, 4) - 9, 7, LABEL if i == 6 else LABEL2, 0.15, cx=x + bw / 2.0)
        else:
            cv.rrect(x, base - 3, bw, 3, 1.5, GRAY5)
        csmooth(cv, DAYS[wd], 69, 7, LABEL if i == 6 else GRAY2, 0.15, cx=x + bw / 2.0)
    if s["note"] or s["hint"]:
        bottom(cv, s, ("INS DRINK  INS+> VIEW", "INS+BACKSPACE MAIN", ("", GRAY1)))

def render_house(cv, s):
    header(cv, "GREENHOUSE", SYS_GREEN, str(s["grown"]))
    for i, (name, stages) in enumerate(SPECIES):
        x, y = L + (i % 3) * 39, 13 + (i // 3) * 30
        cur, n = i == s["sp"], s["house"][i]
        cv.rrect(x, y, 36, 28, 5, GRAY6)
        if cur:
            cv.rframe(x, y, 36, 28, 5, SYS_GREEN, 1.0)
        if n:
            draw_sprite(cv, stages[FRUIT], x + 12, y + 25, INK, 1)
            rsmooth(cv, str(n), x + 33, y + 4, 9 if n < 100 else 7, LABEL, 0.16)
        elif cur:                                               # growing now: its current stage
            draw_sprite(cv, stages[s["stage"]], x + 12, y + 25, plant_ink(s["wilt"], s["dead"]), 1)
            rsmooth(cv, "NOW", x + 33, y + 4, 7, SYS_GREEN, 0.15)
        else:                                                   # still to come: only its outline
            draw_sprite(cv, stages[FRUIT], x + 12, y + 25, {ch: GRAY4 for ch in INK}, 1)
            rsmooth(cv, "?", x + 33, y + 4, 9, GRAY2, 0.16)
    found = "%d OF %d KINDS FOUND" % (sum(1 for n in s["house"] if n), len(SPECIES))
    bottom(cv, s, ("INS DRINK  INS+> VIEW", "INS+BACKSPACE MAIN", (found, GRAY2)))

def options(cv, values, current, y, selected, unit):
    w, pitch = 25, 29
    x0 = CX - (len(values) * pitch - (pitch - w)) // 2
    for i, v in enumerate(values):
        x, on = x0 + i * pitch, v == current
        cv.rrect(x, y, w, 13, 6.5, (ACCENT if selected else GRAY3) if on else GRAY6)
        csmooth(cv, str(v), y + 3, 7, BLACK if on and selected else LABEL if on else LABEL2, 0.16, cx=x + w / 2.0)

def render_settings(cv, s):
    header(cv, "SETTINGS", ACCENT)
    for i, (label, unit, values, cur) in enumerate((("DAILY GOAL", "GLASSES", GOALS, s["goal"]),
                                                    ("REMIND EVERY", "MINUTES", EVERY, s["every"]))):
        y, sel = 14 + i * 30, s["field"] == i
        draw_smooth(cv, ("> " if sel else "") + label, L, y, 7, ACCENT if sel else LABEL2, 0.16)
        rsmooth(cv, unit, R, y, 7, GRAY2, 0.15)
        options(cv, values, cur, y + 10, sel, unit)
    if s["note"]:
        footer(cv, s["note"], LABEL)
    else:
        footer(cv, ("INS NEXT FIELD", "INS+BACKSPACE CHANGE")[s["tick"]])

def render(s):
    cv = Canvas()
    if s["alert"]:
        render_alert(cv, s)
    else:
        {"main": render_main, "stats": render_stats, "house": render_house,
         "settings": render_settings}.get(s["view"], render_main)(cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks
class FakeNow:
    """The date and time, the monotonic clock and a silent beep for previews and checks."""
    def __init__(self, hour=9, minute=0, day=2):
        self.dt, self.m, self.beeps = datetime.datetime(2026, 12, day, hour, minute), 1000.0, 0
    def now(self): return self.dt
    def mono(self): return self.m
    def sound(self, *tones):
        self.beeps += 1
    def go(self, secs):
        self.dt += datetime.timedelta(seconds=secs); self.m += secs
    def to(self, hour, minute=0, second=0):
        self.go((self.dt.replace(hour=hour, minute=minute, second=second) - self.dt).total_seconds())
    def next_day(self, hour=9):
        self.go(86400); self.to(hour)
    def app(self, saved=None):
        return App(self.now, self.mono, self.sound, persist=False, saved=saved)

def sample(f, sp, stage, glasses, house=(), wilt=0, every=60, goal=8, ago=37):
    """A saved state for the day of `f`: the plant, the greenhouse and a week of history."""
    t = f.dt.toordinal()
    hm = lambda h, m: h * 3600 + m * 60
    week = (8, 9, 6, 8, 10, 8)
    log = {iso(t - 6 + i): c for i, c in enumerate(week)}
    log[iso(t)] = glasses
    met = [k for k, v in log.items() if v >= goal]
    now = f.dt.hour * 3600 + f.dt.minute * 60
    times = sorted(max(hm(7, 0) + i, now - ago * 60 - i * 4500) for i in range(glasses))
    return {"day": iso(t), "times": times, "first": hm(8, 0), "since": -1, "log": log,
            "met": met, "goal": goal, "every": every, "house": list(house),
            "plant": {"sp": sp, "stage": stage, "wilt": wilt, "dead": False, "grew": iso(t if glasses >= goal else t - 1)}}

def previews():
    f = FakeNow(14, 37)
    a = f.app(sample(f, 1, 3, 5, house=[0]))
    a.hint_until = 0
    one = a.snapshot()
    f = FakeNow(15, 50)
    b = f.app(sample(f, 3, 4, 3, house=[0, 1, 2], wilt=1, ago=64))
    b.hint_until = 0
    two = b.snapshot()                                         # more than an hour since the last glass: the reminder
    f = FakeNow(19, 12)
    c = f.app(sample(f, 4, 2, 8, house=[0, 1, 2, 3, 0, 1, 2, 3, 0]))
    c.view, c.hint_until = "house", 0
    three = c.snapshot()
    return [("1_today.png", one), ("2_thirsty.png", two), ("3_greenhouse.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # glasses, the goal and growth
    f = FakeNow(9, 0); a = f.app()
    s = a.snapshot()
    check("fresh start", (s["count"], s["goal"], s["every"], s["sp"], s["stage"], s["status"], s["wait"], s["hint"]),
          (0, 8, 60, 0, 0, "wait", 60, 1))
    f.go(6); check("the second hint line", a.snapshot()["hint"], 2)
    f.go(3); check("then no hint", a.snapshot()["hint"], 0)
    for _ in range(7):
        a.on_key("F9"); f.go(600)
    s = a.snapshot()
    check("seven glasses", (s["count"], s["stage"], a.d["log"][iso(f.dt.toordinal())], s["status"]), (7, 0, 7, "wait"))
    a.on_key("F9")
    s = a.snapshot()
    check("the goal grows the plant", (s["count"], s["stage"], s["status"], s["note"], f.beeps, s["streak"]),
          (8, 1, "goal", "GREW: SPROUT", 1, 1))
    a.on_key("F9")
    check("more glasses do not grow it twice", (a.snapshot()["count"], a.snapshot()["stage"], f.beeps), (9, 1, 1))
    # undo
    f.go(300); a.on_key("F11"); a.on_key("F11")
    s = a.snapshot()
    check("undo within ten minutes, below the goal again", (s["count"], s["stage"], s["status"], s["streak"]),
          (7, 0, "wait", 0))
    a.on_key("F9")
    check("back to the goal: grown again", (a.snapshot()["stage"], a.d["plant"]["grew"]), (1, iso(f.dt.toordinal())))
    f.go(UNDO_S + 1); a.on_key("F11")
    check("too late to undo", (a.snapshot()["count"], a.snapshot()["note"]), (8, "UNDO ONLY IN 10 MIN"))
    b = f.app(); b.on_key("F11")
    check("nothing to undo", (b.snapshot()["count"], b.snapshot()["note"]), (0, "NOTHING TO UNDO"))
    # the stages up to fruit, the greenhouse and the next species
    for stage in range(2, FRUIT + 1):
        f.next_day()
        for _ in range(8): a.on_key("F9")
        check("day %d: %s" % (stage, STAGE_NAMES[stage]), (a.snapshot()["stage"], a.snapshot()["streak"]), (stage, stage))
    check("the fruit note", a.snapshot()["note"], "IT BEARS FRUIT!")
    f.next_day()
    s = a.snapshot()
    check("a fruiting plant goes to the greenhouse", (s["house"], s["grown"], s["sp"], s["stage"], s["wilt"]),
          ([1, 0, 0, 0, 0, 0], 1, 1, 0, 0))
    f.next_day(); f.next_day()
    check("a seed waits in the soil", (a.snapshot()["stage"], a.snapshot()["wilt"], a.snapshot()["dead"]), (0, 0, False))
    # wilting and death, day by day
    for _ in range(8): a.on_key("F9")
    f.next_day()
    for _ in range(5): a.on_key("F9")
    f.next_day()
    s = a.snapshot()
    check("a day under the goal wilts it", (s["stage"], s["wilt"], s["dead"], s["streak"]), (1, 1, False, 0))
    for _ in range(8): a.on_key("F9")
    check("the goal revives and grows it", (a.snapshot()["stage"], a.snapshot()["wilt"]), (2, 0))
    a.on_key("F11")
    check("undo also brings the wilt back", (a.snapshot()["stage"], a.snapshot()["wilt"]), (1, 1))
    a.on_key("F9")
    f.next_day(); f.next_day()
    check("wilt 1", (a.snapshot()["wilt"], a.snapshot()["dead"]), (1, False))
    f.next_day()
    check("wilt 2", (a.snapshot()["wilt"], a.snapshot()["dead"]), (2, False))
    f.next_day()
    s = a.snapshot()
    check("three days under the goal: withered", (s["wilt"], s["dead"], s["status"], s["stage"]), (3, True, "dead", 2))
    f.next_day(); f.next_day()
    check("a withered plant stays so", (a.snapshot()["dead"], a.snapshot()["house"]), (True, [1, 0, 0, 0, 0, 0]))
    a2 = f.app(json.loads(json.dumps(a.d)))
    check("withered after a restart too", (a2.snapshot()["dead"], a2.snapshot()["status"]), (True, "dead"))
    a2.on_key("F9")
    s = a2.snapshot()
    check("INS replants the same species and counts the glass", (s["dead"], s["sp"], s["stage"], s["wilt"], s["count"],
          s["note"]), (False, 1, 0, 0, 1, "NEW SEED PLANTED"))
    for _ in range(7): a2.on_key("F9")
    check("and the new seed grows", (a2.snapshot()["stage"], a2.snapshot()["note"]), (1, "GREW: SPROUT"))
    # days missed while the PC was off
    f = FakeNow(21, 0); a = f.app(sample(f, 2, 3, 8))
    a.d["plant"]["grew"] = iso(f.dt.toordinal())
    saved = json.loads(json.dumps(a.d))
    f.go(86400 + 3 * 3600)
    b = f.app(json.loads(json.dumps(saved)))
    check("one day off after a good day: wilt 1", (b.snapshot()["wilt"], b.snapshot()["stage"]), (1, 3))
    f.go(86400)
    b = f.app(json.loads(json.dumps(saved)))
    check("two days off: wilt 2", (b.snapshot()["wilt"], b.snapshot()["dead"]), (2, False))
    f.go(86400 * 500)
    b = f.app(json.loads(json.dumps(saved)))
    check("a long time off: withered, no hang", (b.snapshot()["dead"], b.snapshot()["count"]), (True, 0))
    f = FakeNow(21, 0); a = f.app(sample(f, 4, FRUIT, 8))
    f.go(86400 * 4)
    b = f.app(json.loads(json.dumps(a.d)))
    check("a fruiting plant is harvested even when the PC was off", (b.snapshot()["house"][4], b.snapshot()["sp"],
          b.snapshot()["stage"], b.snapshot()["wilt"]), (1, 5, 0, 0))
    f = FakeNow(9, 0); a = f.app(sample(f, 2, 3, 2))
    f.go(-86400 * 3)
    s = a.snapshot()
    check("the date set back: a new empty day, nothing settled", (s["count"], s["wilt"], s["stage"]), (0, 0, 3))
    # reminders: 07:00-22:00, under the goal, once per interval, attention for at most a minute
    f = FakeNow(6, 0); a = f.app()
    f.to(7, 59, 59); a.snapshot()
    check("waiting starts at 07:00", (f.beeps, a.snapshot()["status"], a.snapshot()["droop"]), (0, "wait", False))
    f.to(8, 0, 1)
    s = a.snapshot()
    check("the reminder", (s["alert"], attention(s), s["droop"], f.beeps, s["status"]), (True, True, True, 1, "thirsty"))
    f.go(ALERT_S - 2)
    check("it lasts", attention(a.snapshot()), True)
    f.go(2)
    s = a.snapshot()
    check("at most a minute, the plant still droops", (attention(s), s["droop"], s["status"], f.beeps),
          (False, True, "thirsty", 1))
    f.to(9, 0, 0)
    check("nothing more within the same interval", (attention(a.snapshot()), f.beeps), (False, 1))
    f.to(9, 0, 2)
    check("again an interval later", (attention(a.snapshot()), f.beeps), (True, 2))
    a.on_key("F10")
    s = a.snapshot()
    check("any key answers it", (attention(s), s["droop"], s["view"]), (False, True, "stats"))
    a.on_key("F9")
    s = a.snapshot()
    check("a glass from another view: back to the plant, no droop", (s["view"], s["count"], s["droop"], s["wait"]),
          ("main", 1, False, 60))
    f.to(21, 30, 1); a.snapshot()
    check("21:30 still reminds", (attention(a.snapshot()), f.beeps), (True, 3))
    f.to(22, 0, 0)
    s = a.snapshot()
    check("after 22:00 quiet, no droop", (s["alert"], s["droop"], s["status"], s["late"], f.beeps), (False, False, "quiet",
          True, 3))
    f = FakeNow(21, 30); a = f.app(); f.go(40 * 60)
    check("a wait ending after 22:00 is dropped", (a.snapshot()["alert"], f.beeps, a.snapshot()["status"]), (False, 0, "quiet"))
    f = FakeNow(10, 0); a = f.app(sample(f, 0, 2, 8))
    f.go(5 * 3600)
    check("no reminder once the goal is reached", (a.snapshot()["alert"], a.snapshot()["droop"], f.beeps), (False, False, 0))
    b = f.app(json.loads(json.dumps(a.d)))
    check("a restart does not repeat a reminder", (b.snapshot()["alert"], f.beeps), (False, 0))
    # settings
    f = FakeNow(10, 0); a = f.app()
    for _ in range(3): a.on_key("F10")
    check("F10 goes round the views", a.snapshot()["view"], "settings")
    a.on_key("F11")
    check("F11 changes the goal", (a.snapshot()["goal"], a.snapshot()["field"]), (10, 0))
    a.on_key("F9"); a.on_key("F11")
    check("F9 moves to the interval", (a.snapshot()["every"], a.snapshot()["field"], a.snapshot()["count"]), (90, 1, 0))
    for _ in range(3): a.on_key("F11")
    check("the interval goes round", a.snapshot()["every"], 60)
    a.on_key("F10")
    check("and F10 returns to the plant", a.snapshot()["view"], "main")
    for _ in range(6): a.on_key("F9")
    for _ in range(3): a.on_key("F10")
    a.on_key("F11"); a.on_key("F11")
    check("lowering the goal to the count grows the plant", (a.snapshot()["goal"], a.snapshot()["stage"]), (6, 1))
    a.on_key("F10"); a.on_key("F10")
    f.go(VIEW_S + 1)
    check("a view left alone returns to the plant", a.snapshot()["view"], "main")
    a.view = "house"; a.on_key("F11")
    check("F11 elsewhere returns to the plant", a.snapshot()["view"], "main")
    for _ in range(TOP + 5): a.on_key("F9")
    check("the count is capped", a.snapshot()["count"], TOP)
    # saved data
    check("what is saved comes back", clean(json.loads(json.dumps(a.d))), a.d)
    for bad in (None, [], "x", 5, {"day": "2026-13-45", "times": [1, 2], "goal": 7, "every": "60"},
                {"plant": [], "log": {"x": 3, "2026-12-01": -1, "2026-12-02": 4.5}, "met": [1, "2026-02-30"], "house": "x"},
                {"plant": {"sp": 9, "stage": -1, "wilt": 7}, "house": [0, 9, -1, True, 2], "goal": True, "last": 7}):
        c = clean(bad)
        check("corrupt save is repaired %r" % (bad,)[:40], (c["goal"], c["every"], c["times"], c["log"], c["met"],
              c["plant"]["stage"], c["plant"]["sp"] < len(SPECIES)), (8, 60, [], {}, [], 0, True))
    c = clean({"plant": {"sp": 9, "stage": -1, "wilt": 7}, "house": [0, 9, -1, True, 2]})
    check("bad greenhouse entries are dropped, a wilt of 7 is withered", (c["house"], c["plant"]["dead"], c["plant"]["wilt"]),
          ([0, 2], True, DEAD_AT))
    f = FakeNow(9, 0)
    a = f.app({"goal": 12, "every": 45})
    check("an old save without the newer fields", (a.d["goal"], a.d["every"], a.snapshot()["count"], a.d["plant"]["sp"]),
          (12, 45, 0, 0))
    d = App(persist=False)
    check("without arguments", (d.snapshot()["view"], attention(d.snapshot())), ("main", False))
    t = ins_table(KEYS, INS_KEYS)
    check("INS chords", [t.get(k) for k in ("INS", "INS+RIGHT", "INS+ENTER", "INS+BACKSPACE", "INS+1", "INS+2", "INS+3",
          "INS+ESC")], ["F9", "F10", "F10", "F11", "F9", "F10", "F11", "QUIT"])
    # every sprite is a rectangle and the plant keeps left of the text, drooping or not
    for name, stages in SPECIES:
        check(name + " has six stages", len(stages), FRUIT + 1)
        for k, rows in enumerate(stages):
            if len(set(len(r) for r in rows)) != 1 or len(rows[0]) > 15 or len(rows) > 18:
                check("%s stage %d rows" % (name, k), [len(r) for r in rows], "equal, <= 15 wide, <= 18 high")
    base = d.snapshot()
    for sp in range(len(SPECIES)):
        for stage in range(FRUIT + 1):
            for wilt, dead, droop in ((0, False, False), (0, False, True), (2, False, True), (3, True, False)):
                cv = Canvas()
                potted(cv, dict(base, sp=sp, stage=stage, wilt=wilt, dead=dead, droop=droop))
                cols = [x for x in range(W) for y in range(H) if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
                rows = [y for y in range(H) for x in range(X0, TX) if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
                if min(cols) < X0 or max(cols) > TX - 2 or min(rows) < 12:
                    check("%s %d %s keeps to its place" % (SPECIES[sp][0], stage, (wilt, droop)),
                          (min(cols), max(cols), min(rows)), "inside")
    for view in VIEWS:
        for st in ("wait", "goal", "quiet", "thirsty", "dead"):
            for hint in (0, 1, 2):
                render(dict(base, view=view, status=st, hint=hint, wait=75, count=12, goal=12, dead=st == "dead"))
        render(dict(base, view=view, note="GLUG! 3/8", alert=True, count=30, goal=6))
    render(dict(base, view="house", house=[150, 3, 0, 0, 1, 0], grown=154, sp=2, stage=4, wilt=2))
    render(dict(base, view="stats", week=[(30, True, 0)] + [(0, False, k) for k in range(1, 7)]))
    for _, sn in previews():
        render(sn)
        check("previews answer attention", attention(sn) in (True, False), True)
    print("sprout sim:", "ok" if ok else "FAILED")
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
