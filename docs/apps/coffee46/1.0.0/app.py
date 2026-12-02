"""ROG AZOTH II 4:6 pour-over timer.

A brew timer for the 4:6 pour-over method: the water is split 40 % / 60 %. The first 40 % goes in two pours that
set the balance of sweetness and acidity, the last 60 % in two to four pours that set the strength. A pour starts
every 45 seconds (every 30 s when the last part has four pours, so the brew still ends near 3:30). The screen shows
the elapsed time, which pour is due, the scale weight to pour up to, the size of this pour, a ring counting down to
the next pour and the weights still to come. A beep sounds 3 s before each pour and at the pour itself. After the
last pour it shows DRAWDOWN; press INS when the bed has drained (or it ends by itself at 3:30) to see the total time.
Settings (setup screen, saved): coffee dose (10-40 g; water = dose x 15), taste (balanced 60/60, sweeter 50/70,
brighter 70/50 for a 20 g dose, scaled with the dose) and strength (light / medium / strong = 4, 5 or 6 pours).
Their defaults (and the beep) can also be set on the store page.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS start / pause (drawdown: finished, done: new brew)   INS+BACKSPACE reset   INS+UP / INS+DOWN pick a setting
  INS+LEFT / INS+RIGHT change it   INS+ESC quit
  Spare keys: F9 start / pause   F10 change the setting   F11 next setting (setup) or reset   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "coffee46"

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
# F13-F16 are not on the keyboard: they are reached only through INS chords, so no real key is taken for them
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}
REPEAT = (0x79, 0x7C)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F13", "INS+DOWN": "F14", "INS+UP": "F15",
            "INS+BACKSPACE": "F16", "INS+ENTER": None}

RATIO = 15                     # grams of water per gram of coffee
DOSES = (10, 40)
TASTES = ("BALANCED", "SWEETER", "BRIGHTER")
TASTE_SPLIT = ((6, 6), (5, 7), (7, 5))          # the first 40 % in twelfths: 60/60, 50/70, 70/50 g for 20 g
STRENGTHS = ("LIGHT", "MEDIUM", "STRONG")
STRENGTH_POURS = (2, 3, 4)                      # pours in the last 60 %
OPT_TASTE = ("balanced", "sweeter", "brighter")
OPT_STRENGTH = ("light", "medium", "strong")
PRE_S = 3                      # warning beep this long before a pour
DONE_AT = 210                  # the brew is over at 3:30
NOW_S = 6                      # a pour counts as "now" this long after it is due
HINT_S, OPT_EVERY = 5, 5
ACCENT = SYS_ORANGE
TRACK = tuple(v // 5 for v in ACCENT)
FIELDS = ("dose", "taste", "strength")

def schedule(dose, taste, strength):
    """[(start second, grams of this pour, scale weight after it), ...] for the 4:6 method."""
    total = dose * RATIO
    first = int(total * 0.4 + 0.5)
    a, _ = TASTE_SPLIT[taste]
    p1 = int(first * a / 12.0 + 0.5)
    amounts = [p1, first - p1]
    n = STRENGTH_POURS[strength]
    rest = total - first
    amounts += [rest // n + (1 if i >= n - rest % n else 0) for i in range(n)]
    gap = 45 if n <= 3 else 30
    times = [0, 45] + [90 + k * gap for k in range(n)]
    out, cum = [], 0
    for t, g in zip(times, amounts):
        cum += g
        out.append((t, g, cum))
    return out

def fmt(secs):
    return "%d:%02d" % (secs // 60, secs % 60)

class App:
    def __init__(self, clock=time.monotonic, persist=True, beeper=None, options=None):
        self.clock, self.persist = clock, persist
        self.beeper = beep if beeper is None else beeper
        self.options = options if options is not None else (load_options if persist else None)
        d = {"dose": 20, "taste": 0, "strength": 1, "beep": True, "opt": ""}
        self.s = load_settings(d) if persist else dict(d)
        self._valid()
        self.sel, self.opt_at = 0, -1e9
        self.hint_until = clock() + 8
        self._sync()
        self._reset()
    def start(self): pass
    def stop(self): pass
    def _valid(self):
        s = self.s
        s["dose"] = max(DOSES[0], min(DOSES[1], s["dose"] if isinstance(s["dose"], int) else 20))
        s["taste"] = s["taste"] if s["taste"] in (0, 1, 2) else 0
        s["strength"] = s["strength"] if s["strength"] in (0, 1, 2) else 1
    def _sync(self):
        """Take the store page's options when they changed since they were last taken (keys may override them)."""
        self.opt_at = self.clock()
        if self.options is None:
            return
        try:
            o = self.options({"dose": 20, "taste": "balanced", "strength": "medium", "beep": True})
            sig = json.dumps(o, sort_keys=True)
        except Exception:
            return
        if sig == self.s["opt"]:
            return
        self.s["opt"] = sig
        try:
            self.s["dose"] = int(o["dose"])
        except (TypeError, ValueError):
            pass
        if o["taste"] in OPT_TASTE:
            self.s["taste"] = OPT_TASTE.index(o["taste"])
        if o["strength"] in OPT_STRENGTH:
            self.s["strength"] = OPT_STRENGTH.index(o["strength"])
        self.s["beep"] = bool(o["beep"])
        self._valid()
        self._save()
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def _reset(self):
        self.started, self.running, self.acc, self.t0 = False, False, 0.0, 0.0
        self.total, self.fired, self.flash_until = None, set(), 0.0
        self.plan = schedule(self.s["dose"], self.s["taste"], self.s["strength"])
    def elapsed(self):
        return self.acc + (self.clock() - self.t0 if self.running else 0.0)
    def _beep(self, *tones):
        if self.s["beep"]:
            self.beeper(*tones)
    def _finish(self):
        self.total, self.acc, self.running = int(min(self.elapsed(), DONE_AT)), 0.0, False
        self.flash_until = self.clock() + 3
        self.fired.add("end")
        self._beep((1568, 150), (1175, 150), (1568, 300))
    def _adjust(self, step, wrap):
        f = FIELDS[self.sel]
        if f == "dose":
            v = self.s["dose"] + step
            lo, hi = DOSES
            self.s["dose"] = (lo if v > hi else hi if v < lo else v) if wrap else max(lo, min(hi, v))
        else:
            self.s[f] = (self.s[f] + step) % 3
        self._save()
        self.plan = schedule(self.s["dose"], self.s["taste"], self.s["strength"])
    def on_key(self, key):
        self.hint_until = self.clock() + HINT_S
        if key == "F9":
            if self.total is not None:
                self._reset()
            elif not self.started:
                self.plan = schedule(self.s["dose"], self.s["taste"], self.s["strength"])
                self.started, self.running, self.t0 = True, True, self.clock()
                self.fired.add(("pour", 0))
                self._beep((1175, 180), (1568, 220))
            elif self.elapsed() >= self.plan[-1][0] + NOW_S and self.running:
                self._finish()                                  # drained: the brew is over
            elif self.running:
                self.acc, self.running = self.elapsed(), False
            else:
                self.t0, self.running = self.clock(), True
        elif key == "F16" or (key == "F11" and self.started):
            self._reset()
        elif not self.started:
            if key == "F11" or key == "F14":
                self.sel = (self.sel + 1) % len(FIELDS)
            elif key == "F15":
                self.sel = (self.sel - 1) % len(FIELDS)
            elif key == "F10":
                self._adjust(1, True)
            elif key == "F13":
                self._adjust(-1, True)
    def _tick(self, e):
        """Beeps: 3 s before each pour and at it. Each one once; a beep long overdue (after a pause) stays quiet."""
        due = []
        for i, (t, _, _) in enumerate(self.plan):
            if i:
                due += [(t - PRE_S, ("pre", i)), (t, ("pour", i))]
        play = None
        for t, ev in due:
            if ev not in self.fired and t <= e:
                self.fired.add(ev)
                if e - t < 1.5:
                    play = ev
        if play:
            if play[0] == "pre":
                self._beep((880, 120))
            else:
                self._beep((1175, 180), (1568, 220))
        if e >= DONE_AT and self.total is None:
            self._finish()
    def snapshot(self):
        now = self.clock()
        hint = now < self.hint_until
        base = dict(dose=self.s["dose"], taste=self.s["taste"], strength=self.s["strength"], hint=hint,
                    water=self.s["dose"] * RATIO, pours=len(self.plan), plan=[c for _, _, c in self.plan])
        if self.total is not None:
            base.update(phase="done", secs=self.total, flash=now < self.flash_until and int(now * 2) % 2 == 0)
            return base
        if not self.started:
            if now - self.opt_at >= OPT_EVERY:
                self._sync()
                self.plan = schedule(self.s["dose"], self.s["taste"], self.s["strength"])
            base.update(phase="setup", sel=self.sel, dose=self.s["dose"], taste=self.s["taste"],
                        strength=self.s["strength"], water=self.s["dose"] * RATIO, pours=len(self.plan),
                        plan=[c for _, _, c in self.plan])
            return base
        e = self.elapsed()
        if self.running:
            self._tick(e)
            if self.total is not None:
                return self.snapshot()
        secs = int(e)
        i = max(k for k, (t, _, _) in enumerate(self.plan) if t <= e)
        t_i, grams, cum = self.plan[i]
        if i + 1 < len(self.plan):
            nxt = self.plan[i + 1][0]
            left = max(0, int(nxt - e + 0.999))
            base.update(phase="brew", pour=i + 1, target=cum, grams=grams, left=left,
                        frac=round(left / float(nxt - t_i), 2), upcoming=[c for _, _, c in self.plan[i + 1:]],
                        now=e - t_i < NOW_S)
        else:
            left = max(0, int(DONE_AT - e + 0.999))
            base.update(phase="drawdown" if e >= t_i + NOW_S else "brew", pour=i + 1, target=cum, grams=grams,
                        left=left, frac=round(left / float(DONE_AT - t_i), 2), upcoming=[], now=e - t_i < NOW_S)
        base.update(secs=secs, running=self.running)
        return base

# ---------------------------------------------------------------- drawing
def hint_line(s):
    own = INS_KEYS
    if s["phase"] == "setup":
        return "%s GO  INS+ARROWS SET" % ins_label("F9", own)
    if s["phase"] == "done":
        return "%s NEW BREW" % ins_label("F9", own)
    if s["phase"] == "drawdown":
        return "%s DRAINED  INS+BKSP RESET" % ins_label("F9", own)
    return "%s %s  INS+BKSP RESET" % (ins_label("F9", own), "PAUSE" if s["running"] else "GO")

def render_setup(cv, s):
    header(cv, "4:6 BREW", ACCENT, "SETUP")
    rows = (("DOSE", "%d G" % s["dose"]), ("TASTE", TASTES[s["taste"]]), ("STRENGTH", STRENGTHS[s["strength"]]))
    for k, (name, val) in enumerate(rows):
        y = 13 + k * 15
        cv.rrect(X0 + 1, y, X1 - X0 - 1, 13, 5, GRAY6)
        if k == s["sel"]:
            cv.rframe(X0 + 1, y, X1 - X0 - 1, 13, 5, ACCENT, 1.2)
        draw_smooth(cv, name, L + 3, y + 3, 7, LABEL2 if k != s["sel"] else LABEL, 0.15)
        rsmooth(cv, val, R - 3, y + 2, 9, ACCENT if k == s["sel"] else LABEL, 0.16)
    summary = "%d G WATER  %d POURS" % (s["water"], s["pours"])
    csmooth(cv, summary, 60, fit_size(summary, R - L, [8, 7]), LABEL, 0.15)
    if s["hint"]:
        footer(cv, hint_line(s))
    else:
        line = " ".join(str(c) for c in s["plan"])
        csmooth(cv, line, 77, 7, GRAY1, 0.15)

def render_brew(cv, s):
    dd = s["phase"] == "drawdown"
    paused = not s["running"]
    header(cv, "DRAWDOWN" if dd else "POUR %d/%d" % (s["pour"], s["pours"]), ACCENT,
           "PAUSED" if paused else "%d G" % s["dose"], SYS_ORANGE if paused else LABEL2)
    cx, cy, r = 41, 39, 16
    cv.ring(cx, cy, r, 4, TRACK)
    col = (LABEL if dd else ACCENT) if not paused else GRAY2
    cv.ring(cx, cy, r, 4, col, s["frac"])
    num = str(s["left"])
    csmooth(cv, num, cy - 7, 14, LABEL if not paused else LABEL2, 0.17, cx)
    rx = 66
    draw_smooth(cv, fmt(s["secs"]), rx, 13, 20, LABEL if not paused else LABEL2, 0.17)
    if dd:
        draw_smooth(cv, "%d G" % s["target"], rx, 38, 11, LABEL, 0.16)
        draw_smooth(cv, "LET IT DRAIN", rx, 53, 7, LABEL2, 0.15)
    else:
        tgt = "TO %d G" % s["target"]
        draw_smooth(cv, tgt, rx, 38, fit_size(tgt, R - rx, [11, 10, 9]), LABEL, 0.16)
        draw_smooth(cv, "POUR %d G" % s["grams"], rx, 53, 8, ACCENT if s["now"] else LABEL2, 0.15)
    if s["upcoming"]:
        line = "NEXT " + "  ".join(str(c) for c in s["upcoming"][:4])
        draw_smooth(cv, line, L, 64, fit_size(line, R - L, [8, 7]), GRAY1, 0.15)
    else:
        draw_smooth(cv, "UNTIL 3:30" if dd else "LAST POUR", L, 64, 8, GRAY1, 0.15)
    if s["hint"]:
        footer(cv, hint_line(s))
    else:
        footer(cv, "%s  %s" % (TASTES[s["taste"]], STRENGTHS[s["strength"]]), GRAY2)

def render_done(cv, s):
    fg, sub, col = LABEL, LABEL2, SYS_GREEN
    if s["flash"]:
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
        fg = sub = col = BLACK
    header(cv, "DONE", col, "%d G" % s["dose"], sub)
    csmooth(cv, fmt(s["secs"]), 17, 30, fg, 0.17)
    csmooth(cv, "TOTAL  %d G WATER" % s["water"], 56, 8, sub, 0.15)
    if s["hint"] or s["flash"]:
        footer(cv, hint_line(s), sub if s["flash"] else GRAY1)
    else:
        footer(cv, "%s  %s" % (TASTES[s["taste"]], STRENGTHS[s["strength"]]), GRAY2)

def render(s):
    cv = Canvas()
    if s["phase"] == "setup":
        render_setup(cv, s)
    elif s["phase"] == "done":
        render_done(cv, s)
    else:
        render_brew(cv, s)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def previews():
    c = FakeClock()
    a = App(c, persist=False, beeper=lambda *t: None)
    a.sel = 1
    one = a.snapshot()
    c.t += 10
    a.on_key("F9"); c.t += 62.4
    a.hint_until = 0
    two = a.snapshot()
    c.t += 140
    a.on_key("F9")
    a.flash_until = 0; a.hint_until = 0
    three = a.snapshot()
    return [("1_setup.png", one), ("2_pour.png", two), ("3_done.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # schedule maths for every dose, taste and strength
    for dose in range(DOSES[0], DOSES[1] + 1):
        for taste in range(3):
            for strength in range(3):
                p = schedule(dose, taste, strength)
                total = dose * RATIO
                tag = "%d/%d/%d" % (dose, taste, strength)
                if len(p) != 2 + STRENGTH_POURS[strength] or p[-1][2] != total or sum(g for _, g, _ in p) != total:
                    check("schedule " + tag, p, "sums to %d" % total)
                if p[1][2] != int(total * 0.4 + 0.5):
                    check("40 % " + tag, p[1][2], int(total * 0.4 + 0.5))
                if [t for t, _, _ in p] != sorted(set(t for t, _, _ in p)) or p[-1][0] > 180 or p[0][0] != 0:
                    check("times " + tag, [t for t, _, _ in p], "rising, last <= 180")
                rest = [g for _, g, _ in p[2:]]
                if max(rest) - min(rest) > 1 or min(g for _, g, _ in p) <= 0:
                    check("even 60 % " + tag, rest, "even")
    check("20 g balanced medium", schedule(20, 0, 1),
          [(0, 60, 60), (45, 60, 120), (90, 60, 180), (135, 60, 240), (180, 60, 300)])
    check("20 g sweeter", [g for _, g, _ in schedule(20, 1, 1)][:2], [50, 70])
    check("20 g brighter", [g for _, g, _ in schedule(20, 2, 1)][:2], [70, 50])
    check("light", [(t, g) for t, g, _ in schedule(20, 0, 0)], [(0, 60), (45, 60), (90, 90), (135, 90)])
    check("strong", [(t, g) for t, g, _ in schedule(20, 0, 2)],
          [(0, 60), (45, 60), (90, 45), (120, 45), (150, 45), (180, 45)])
    check("30 g balanced", [g for _, g, _ in schedule(30, 0, 1)], [90, 90, 90, 90, 90])
    check("odd dose sums", [g for _, g, _ in schedule(13, 0, 0)], [39, 39, 58, 59])
    # setup keys
    c = FakeClock(); beeps = []
    a = App(c, persist=False, beeper=lambda *t: beeps.append(t))
    s = a.snapshot()
    check("setup", (s["phase"], s["dose"], s["water"], s["pours"], s["plan"]), ("setup", 20, 300, 5, [60, 120, 180, 240, 300]))
    a.on_key("F10")
    check("dose +", a.s["dose"], 21)
    a.on_key("F13"); a.on_key("F13")
    check("dose -", a.s["dose"], 19)
    for _ in range(21):
        a.on_key("F10")
    check("dose up to 40", a.s["dose"], 40)
    a.on_key("F10")
    check("dose wraps", a.s["dose"], 10)
    a.on_key("F13")
    check("dose wraps down", a.s["dose"], 40)
    a.on_key("F14"); a.on_key("F10")
    check("taste next", (a.sel, a.s["taste"]), (1, 1))
    a.on_key("F13"); a.on_key("F13")
    check("taste wraps", a.s["taste"], 2)
    a.on_key("F15"); a.on_key("F15")
    check("select wraps up", a.sel, 2)
    a.on_key("F10")
    check("strength", (a.s["strength"], a.snapshot()["pours"]), (2, 6))
    a.on_key("F11")
    check("spare F11 picks the next setting", a.sel, 0)
    a.s.update(dose=20, taste=0, strength=1); a.plan = schedule(20, 0, 1)
    # brewing, timing and beeps
    a.on_key("F9")
    check("start beeps the first pour", len(beeps), 1)
    s = a.snapshot()
    check("pour 1", (s["phase"], s["pour"], s["target"], s["grams"], s["left"], s["upcoming"]),
          ("brew", 1, 60, 60, 45, [120, 180, 240, 300]))
    a.on_key("F10"); a.on_key("F14")
    check("settings locked while brewing", (a.s["dose"], a.sel), (20, 0))
    c.t += 41.5; a.snapshot()
    check("no beep yet", len(beeps), 1)
    c.t += 0.6; a.snapshot()
    check("3 s warning", (len(beeps), beeps[-1]), (2, ((880, 120),)))
    c.t += 0.6; a.snapshot()
    check("warning only once", len(beeps), 2)
    c.t += 2.5; s = a.snapshot()
    check("pour 2", (len(beeps), s["pour"], s["target"], s["grams"], s["now"]), (3, 2, 120, 60, True))
    a.on_key("F9"); c.t += 300; s = a.snapshot()
    check("pause holds", (s["secs"], s["running"], len(beeps)), (45, False, 3))
    a.on_key("F9"); c.t += 46; s = a.snapshot()
    check("resume", (s["secs"], s["pour"], s["target"], s["left"]), (91, 3, 180, 44))
    a.on_key("F9"); c.t += 200; a.on_key("F9")
    c.t += 50; s = a.snapshot()
    check("long pause: overdue beeps stay quiet", (s["pour"], len(beeps)), (4, 4))
    c.t += 40; s = a.snapshot()
    check("last pour", (s["pour"], s["target"], s["upcoming"], s["phase"], len(beeps)), (5, 300, [], "brew", 5))
    c.t += 10; s = a.snapshot()
    check("drawdown", (s["phase"], s["left"]), ("drawdown", 19))
    c.t += 25; s = a.snapshot()
    check("done at 3:30", (s["phase"], s["secs"]), ("done", 210))
    check("done beep", beeps[-1], ((1568, 150), (1175, 150), (1568, 300)))
    a.on_key("F9")
    check("INS after done: new brew", a.snapshot()["phase"], "setup")
    # finishing the drawdown by hand, reset, beep off
    a.on_key("F9"); c.t += 195
    a.on_key("F9"); s = a.snapshot()
    check("drained early", (s["phase"], s["secs"]), ("done", 195))
    a.on_key("F16")
    check("reset", (a.snapshot()["phase"], a.started), ("setup", False))
    a.on_key("F9"); c.t += 20; a.on_key("F11")
    check("spare F11 resets a brew", a.snapshot()["phase"], "setup")
    n = len(beeps); a.s["beep"] = False
    a.on_key("F9"); c.t += 45; a.snapshot()
    check("beep off", len(beeps), n)
    # options from the store page
    opts = {"dose": 18, "taste": "brighter", "strength": "strong", "beep": True}
    b = App(c, persist=False, beeper=lambda *t: None, options=lambda d: dict(d, **opts))
    check("options", (b.s["dose"], b.s["taste"], b.s["strength"]), (18, 2, 2))
    b.on_key("F10")
    c.t += 10; b.snapshot()
    check("keys win until the options change", b.s["dose"], 19)
    opts["dose"] = 25; c.t += 10; b.snapshot()
    check("changed options apply", b.s["dose"], 25)
    opts["dose"] = 400; c.t += 10; b.snapshot()
    check("options are clamped", b.s["dose"], 40)
    bad = App(c, persist=False, beeper=lambda *t: None, options=lambda d: 1 / 0)
    check("broken options", bad.s["dose"], 20)
    for _, sn in previews():
        render(sn)
    for st in range(3):
        d = App(c, persist=False, beeper=lambda *t: None)
        d.s["strength"] = st; d.plan = schedule(20, 0, st)
        d.on_key("F9")
        for k in range(0, 240, 5):
            c.t += 5; render(d.snapshot())
        d.on_key("F9"); render(d.snapshot())
    print("coffee46 sim:", "ok" if ok else "FAILED")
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
