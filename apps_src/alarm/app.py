"""ROG AZOTH II alarm clock.

Three alarms, each with a time, on/off and a repeat rule (EVERY DAY, WEEKDAYS, WEEKENDS, ONCE). The screen shows
the time now, the alarm that rings next with how long until then, and the three alarms. When an alarm's minute
arrives the screen flashes and the PC beeps every few seconds, for one minute at most or until you press a key.
A ONCE alarm switches itself off when it rings. Alarms ring only while this app runs and the PC is awake.
Keys (only these are swallowed, normal typing is untouched; hold F10/F11 to change a value quickly):
  F9 step through: view -> alarm 1 hour -> minute -> on/off -> repeat -> alarm 2 ... -> view
     (setting ends by itself after 20 seconds without a key)
  F10 / F11 value up / down   F9, F10 or F11 stops a ringing alarm   F12 quit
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
APP = "alarm"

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
REPEAT = (0x79, 0x7A)
INS_KEYS = {"INS": "F9", "INS+UP": "F10", "INS+DOWN": "F11"}
RULES = ("EVERY DAY", "WEEKDAYS", "WEEKENDS", "ONCE")
FIELDS = ("HOUR", "MINUTE", "ON/OFF", "REPEAT")
WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
SLOTS = 3
RING_S, BEEP_S, EDIT_S = 60, 3, 20                       # ring this long at most; beep this often; setting ends after
TUNE = ((1760, 110), (1319, 110), (1760, 110), (1319, 110), (1760, 110), (1319, 110))
DEFAULTS = ((7, 0, 0, 1), (9, 0, 0, 2), (12, 0, 0, 3))   # hour, minute, on, rule: nothing rings until it is switched on

def valid(a):
    """An alarm is [hour, minute, on (0 or 1), index of its repeat rule]."""
    return (isinstance(a, list) and len(a) == 4 and all(type(v) is int for v in a)
            and 0 <= a[0] < 24 and 0 <= a[1] < 60 and a[2] in (0, 1) and 0 <= a[3] < len(RULES))

def rings_on(rule, wd):
    """May an alarm with this rule ring on weekday wd (0 = Monday)? ONCE takes whichever day comes first."""
    return wd < 5 if rule == 1 else wd >= 5 if rule == 2 else True

def next_ring(a, now):
    """When alarm `a` rings next: the first minute after the current one with its time, on a day its rule allows."""
    base = now.replace(second=0, microsecond=0)
    for d in range(8):                                   # every rule allows a day within a week
        t = (base + datetime.timedelta(days=d)).replace(hour=a[0], minute=a[1])
        if t > base and rings_on(a[3], t.weekday()):
            break
    return t

def soonest(alarms, now):
    """(index, when) of the alarm that rings next among those switched on, or None when all are off."""
    best = None
    for i, a in enumerate(alarms):
        if a[2]:
            t = next_ring(a, now)
            if best is None or t < best[1]:
                best = (i, t)
    return best

def until(mins):
    if mins < 60:
        return "%d MIN" % mins
    if mins < 1440:
        return "%dH %02dM" % (mins // 60, mins % 60)
    return "%dD %dH" % (mins // 1440, mins % 1440 // 60)

class App:
    def __init__(self, clock=datetime.datetime.now, persist=True, sound=None, mono=time.monotonic):
        self.clock, self.persist, self.mono = clock, persist, mono
        # previews and checks run with persist off: they stay silent unless they pass their own `sound`
        self.sound = sound or (beep if persist else (lambda *tones: None))
        d = {"alarms": []}
        s = load_settings(d) if persist else d
        saved = [list(a) for a in s["alarms"] if valid(a)]
        self.alarms = saved[:SLOTS] if len(saved) >= SLOTS else [list(a) for a in DEFAULTS]
        self.cursor, self.edit_until = 0, 0.0            # cursor 0 = view, then four fields for each alarm
        self.ring, self.ring_t0, self.next_beep = None, 0.0, 0.0
        self.last_min = clock().replace(second=0, microsecond=0)      # alarms ring when a new minute begins
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self): pass
    def _save(self):
        if self.persist:
            save_settings({"alarms": self.alarms})
    def on_key(self, key):
        mono = self.mono()
        self.hint_until = mono + 5
        if self.ring is not None:                        # while it rings every key only stops it
            self.ring = None
            return
        self.edit_until = mono + EDIT_S
        if key == "F9":
            self.cursor = (self.cursor + 1) % (SLOTS * len(FIELDS) + 1)
        elif self.cursor:
            a, field = self.alarms[(self.cursor - 1) // 4], (self.cursor - 1) % 4
            step = 1 if key == "F10" else -1
            if field == 0: a[0] = (a[0] + step) % 24
            elif field == 1: a[1] = (a[1] + step) % 60
            elif field == 2: a[2] = 1 - a[2]
            else: a[3] = (a[3] + step) % len(RULES)
            self._save()
    def _start_ring(self, due, mono):
        first = self.alarms[due[0]]
        self.ring, self.ring_t0, self.next_beep = (due[0], first[0], first[1], first[3]), mono, mono
        self.cursor = 0
        once = [i for i in due if self.alarms[i][3] == 3]
        for i in once:
            self.alarms[i][2] = 0                        # a ONCE alarm has done its job
        if once:
            self._save()
    def snapshot(self):
        now, mono = self.clock(), self.mono()
        cur = now.replace(second=0, microsecond=0)
        if cur != self.last_min:                         # a new minute has begun: is an alarm due?
            self.last_min = cur
            due = [i for i, a in enumerate(self.alarms)
                   if a[2] and (a[0], a[1]) == (cur.hour, cur.minute) and rings_on(a[3], cur.weekday())]
            if due:
                self._start_ring(due, mono)
        if self.ring is not None and mono - self.ring_t0 >= RING_S:
            self.ring = None                             # nobody came: give up
        base = dict(hh=now.hour, mm=now.minute, wd=now.weekday(), day=now.day, month=now.month)
        if self.ring is not None:
            if mono >= self.next_beep:
                self.next_beep = mono + BEEP_S
                self.sound(*TUNE)
            return dict(base, ringing=True, flash=int(mono - self.ring_t0) % 2 == 0, ring=self.ring)
        if self.cursor and mono >= self.edit_until:
            self.cursor = 0
        nxt = soonest(self.alarms, now)
        return dict(base, ringing=False, cursor=self.cursor, rows=[tuple(a) for a in self.alarms],
                    nxt=(nxt[0], int((nxt[1] - cur).total_seconds()) // 60) if nxt else None,
                    hint=mono < self.hint_until)

def attention(s):
    """Inside the carousel: come to the front while an alarm rings."""
    return bool(s.get("ringing"))

ACCENT = SYS_ORANGE
ROW_Y, ROW_H = 34, 13                                    # the first alarm card and its height; one pixel between cards

def switch(cv, x, y, on):
    """A switch 15 x 9 pixels: green with the knob on the right when on, gray with the knob on the left when off."""
    cv.rrect(x, y, 15, 9, 4.5, SYS_GREEN if on else GRAY4)
    cv.dot(x + (10.5 if on else 4.5), y + 4.5, 3.0, LABEL if on else GRAY1)

def cell(cv, text, x, y, size, colour, picked):
    """One value of an alarm row; the one being set stands on a pill in the accent. Returns the x where it ends."""
    w = smooth_width(text, size, 0.16)
    if picked:
        cv.rrect(x - 2, y - 2, w + 4, size + 4, 3, ACCENT)
    draw_smooth(cv, text, x, y, size, BLACK if picked else colour, 0.16)
    return x + w

def big_time(cv, hh, mm, x, y, size, hour_c, min_c, colon_c):
    """HH:MM in large digits with a colour for each part; returns the x where it ends."""
    for text, colour in (("%02d" % hh, hour_c), (":", colon_c), ("%02d" % mm, min_c)):
        draw_smooth(cv, text, x, y, size, colour, 0.16)
        x += smooth_width(text, size, 0.16) + max(1, int(size * 0.12 + 0.5))
    return x

def render(s):
    cv = Canvas()
    if s["ringing"]:                                     # the whole safe area in the accent, every other second
        i, hh, mm, rule = s["ring"]
        fg, big, sub = ACCENT, LABEL, GRAY1
        if s["flash"]:
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
            fg = big = sub = BLACK
        csmooth(cv, "ALARM %d" % (i + 1), 6, 10, fg, 0.17)
        csmooth(cv, "%02d:%02d" % (hh, mm), 22, 30, big, 0.17)
        csmooth(cv, RULES[rule], 59, 8, fg, 0.16)
        footer(cv, ins_label("F9", INS_KEYS) + " STOP", sub)
        return cv
    c, rows, nxt = s["cursor"], s["rows"], s["nxt"]
    sel, field = divmod(c - 1, 4) if c else (-1, -1)
    header(cv, "SET ALARM %d" % (sel + 1) if c else "NEXT ALARM" if nxt else "ALARM", ACCENT,
           "%02d:%02d" % (s["hh"], s["mm"]))
    show = sel if c else nxt[0] if nxt else -1           # the big time: the alarm being set, or the next to ring
    if show < 0:
        x = L + smooth_width("--:--", 18, 0.16) + 8
        draw_smooth(cv, "--:--", L, 13, 18, GRAY3, 0.16)
        draw_smooth(cv, "ALL OFF", x, 18, 8, LABEL2, 0.15)
    else:
        x = big_time(cv, rows[show][0], rows[show][1], L, 13, 18, ACCENT if field == 0 else LABEL,
                     ACCENT if field == 1 else LABEL, GRAY1) + 4
        if c:
            draw_smooth(cv, FIELDS[field], x, 13, 8, ACCENT, 0.17)
            draw_smooth(cv, "ON" if rows[sel][2] else "OFF", x, 24, 8, SYS_GREEN if rows[sel][2] else GRAY2, 0.16)
        else:
            left = until(nxt[1])
            draw_smooth(cv, "IN", x, 13, 7, LABEL2, 0.15)
            draw_smooth(cv, left, x, 23, fit_size(left, R - x + 1, (9, 8, 7), 0.16), LABEL, 0.16)
    for i, (hh, mm, on, rule) in enumerate(rows):        # each alarm on its own card: time, repeat rule, switch
        y = ROW_Y + i * (ROW_H + 1)
        mine = i == sel
        first = bool(nxt) and nxt[0] == i and not c
        cv.rrect(X0 + 1, y, X1 - X0 - 1, ROW_H, 5, GRAY5 if mine else GRAY6)
        ink = ACCENT if first else LABEL if on else GRAY2
        x = cell(cv, "%02d" % hh, L + 3, y + 3, 8, ink, mine and field == 0) + 2
        draw_smooth(cv, ":", x, y + 3, 8, GRAY1 if on else GRAY2, 0.16)
        x = cell(cv, "%02d" % mm, x + 4, y + 3, 8, ink, mine and field == 1)
        cell(cv, RULES[rule], x + 5, y + 3, 7, LABEL2 if on else GRAY3, mine and field == 3)
        if mine and field == 2:
            cv.rrect(R - 19, y + 1, 17, ROW_H - 2, 5.5, ACCENT)
        switch(cv, R - 18, y + 2, on)
    if c:
        up, dn = ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS)
        both = up + "/" + dn[4:] if up[:4] == dn[:4] == "INS+" else up + "/" + dn
        footer(cv, "%s NEXT  %s +/-" % (ins_label("F9", INS_KEYS), both))
    elif s["hint"]:
        footer(cv, ins_label("F9", INS_KEYS) + " SET ALARMS")
    else:
        footer(cv, "%s %02d %s" % (WDAYS[s["wd"]], s["day"], MONTHS[s["month"] - 1]), GRAY2)
    return cv

class FakeTime:
    """A clock for previews and checks: the time of day and the monotonic seconds move together."""
    def __init__(self, t):
        self.t, self.m, self.beeps = t, 1000.0, 0
    def clock(self): return self.t
    def mono(self): return self.m
    def sound(self, *tones): self.beeps += 1
    def go(self, secs):
        self.t += datetime.timedelta(seconds=secs); self.m += secs
    def to(self, t):
        self.go((t - self.t).total_seconds())

def _app(t, alarms):
    f = FakeTime(t)
    a = App(f.clock, persist=False, sound=f.sound, mono=f.mono)
    a.alarms = [list(x) for x in alarms]
    return a, f

def previews():
    D = datetime.datetime
    sample = ((7, 30, 1, 1), (9, 0, 1, 2), (22, 30, 0, 3))
    a, f = _app(D(2026, 12, 2, 14, 31), sample)
    f.go(60)
    one = a.snapshot()                                   # the next alarm and the list
    for _ in range(6):
        a.on_key("F9")
    two = a.snapshot()                                   # setting the minute of alarm 2
    b, f = _app(D(2026, 12, 3, 7, 29, 58), sample)
    f.go(2)
    three = b.snapshot()                                 # ringing (silent: the sound is a stand-in)
    return [("1_next.png", one), ("2_set.png", two), ("3_ringing.png", three)]

def sim():
    D, ok = datetime.datetime, True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("valid()", [valid(x) for x in ([7, 30, 1, 1], [24, 0, 0, 0], [7, 60, 1, 0], [7, 30, 2, 0], [7, 30, 1, 4],
                                         [7, 30, True, 0], [7, 30, 1], "0730", None)], [True] + [False] * 8)
    check("rules by weekday", [[rings_on(r, wd) for wd in range(7)] for r in range(4)],
          [[True] * 7, [True] * 5 + [False] * 2, [False] * 5 + [True] * 2, [True] * 7])
    # when it rings next; 2026-12-02 is a Wednesday
    wed, fri, sat, sun = D(2026, 12, 2, 14, 32, 40), D(2026, 12, 4, 8, 0), D(2026, 12, 5, 10, 0), D(2026, 12, 6, 10, 0)
    check("every day: later today", next_ring([15, 0, 1, 0], wed), D(2026, 12, 2, 15, 0))
    check("every day: tomorrow", next_ring([7, 30, 1, 0], wed), D(2026, 12, 3, 7, 30))
    check("every day: the next minute counts, the current one is over", (next_ring([14, 33, 1, 0], wed),
                                                                        next_ring([14, 32, 1, 0], wed)),
          (D(2026, 12, 2, 14, 33), D(2026, 12, 3, 14, 32)))
    check("every day: across midnight", next_ring([0, 10, 1, 0], D(2026, 12, 31, 23, 50)), D(2027, 1, 1, 0, 10))
    check("every day: the weekend is like any other day", (next_ring([7, 30, 1, 0], fri), next_ring([7, 30, 1, 0], sat),
                                                            next_ring([7, 30, 1, 0], sun)),
          (D(2026, 12, 5, 7, 30), D(2026, 12, 6, 7, 30), D(2026, 12, 7, 7, 30)))
    check("weekdays: Friday morning, still to come", next_ring([8, 30, 1, 1], fri), D(2026, 12, 4, 8, 30))
    check("weekdays: Friday, after it rang -> Monday", next_ring([7, 30, 1, 1], fri), D(2026, 12, 7, 7, 30))
    check("weekdays: from Saturday and Sunday -> Monday", (next_ring([7, 30, 1, 1], sat), next_ring([7, 30, 1, 1], sun)),
          (D(2026, 12, 7, 7, 30), D(2026, 12, 7, 7, 30)))
    check("weekdays: Sunday night across midnight", next_ring([0, 0, 1, 1], D(2026, 12, 6, 23, 59)), D(2026, 12, 7, 0, 0))
    check("weekdays: Friday night, not Saturday 00:10", next_ring([0, 10, 1, 1], D(2026, 12, 4, 23, 50)), D(2026, 12, 7, 0, 10))
    check("weekends: from Wednesday -> Saturday", next_ring([9, 0, 1, 2], wed), D(2026, 12, 5, 9, 0))
    check("weekends: Saturday after it rang -> Sunday", next_ring([9, 0, 1, 2], sat), D(2026, 12, 6, 9, 0))
    check("weekends: Sunday after it rang -> next Saturday", next_ring([9, 0, 1, 2], sun), D(2026, 12, 12, 9, 0))
    check("weekends: Friday night across midnight", next_ring([0, 10, 1, 2], D(2026, 12, 4, 23, 50)), D(2026, 12, 5, 0, 10))
    check("weekends: Sunday night, not Monday 00:10", next_ring([0, 10, 1, 2], D(2026, 12, 6, 23, 50)), D(2026, 12, 12, 0, 10))
    check("once: today or tomorrow, whatever the weekday", (next_ring([15, 0, 1, 3], wed), next_ring([7, 30, 1, 3], wed),
                                                            next_ring([0, 10, 1, 3], D(2026, 12, 4, 23, 50)),
                                                            next_ring([9, 0, 1, 3], sun)),
          (D(2026, 12, 2, 15, 0), D(2026, 12, 3, 7, 30), D(2026, 12, 5, 0, 10), D(2026, 12, 7, 9, 0)))
    check("the soonest of those switched on", soonest([[7, 30, 1, 1], [9, 0, 1, 2], [15, 0, 0, 0]], fri),
          (1, D(2026, 12, 5, 9, 0)))
    check("a tie goes to the first", soonest([[9, 0, 0, 0], [7, 30, 1, 0], [7, 30, 1, 3]], wed)[0], 1)
    check("all off", soonest([[7, 30, 0, 1], [9, 0, 0, 2], [15, 0, 0, 0]], wed), None)
    check("until()", [until(n) for n in (1, 59, 60, 1018, 1439, 1440, 4000)],
          ["1 MIN", "59 MIN", "1H 00M", "16H 58M", "23H 59M", "1D 0H", "2D 18H"])
    # ringing: alarm 1 every day and alarm 2 once, both at 07:30
    a, f = _app(D(2026, 12, 2, 7, 29, 30), ((7, 30, 1, 0), (7, 30, 1, 3), (8, 0, 0, 0)))
    s = a.snapshot()
    check("before", (s["ringing"], s["nxt"], attention(s)), (False, (0, 1), False))
    f.go(29.9)
    check("one tenth of a second early", (a.snapshot()["ringing"], f.beeps), (False, 0))
    f.go(0.1)
    s = ring = a.snapshot()
    check("rings as the minute begins", (s["ringing"], s["flash"], s["ring"], f.beeps, attention(s)),
          (True, True, (0, 7, 30, 0), 1, True))
    check("the ONCE alarm switched itself off, the other stays on", [x[2] for x in a.alarms], [1, 0, 0])
    f.go(1); s = a.snapshot()
    check("flashes once a second, beeps every few", (s["flash"], f.beeps), (False, 1))
    check("same second, same picture", a.snapshot(), s)
    f.go(2); s = a.snapshot()
    check("second beep", (s["flash"], f.beeps), (False, 2))
    before = [list(x) for x in a.alarms]
    a.on_key("F10")
    s = a.snapshot()
    check("a key stops it and changes nothing else", (s["ringing"], s["cursor"], a.alarms, attention(s)),
          (False, 0, before, False))
    f.go(20); s = a.snapshot()
    check("only once in its minute", (s["ringing"], f.beeps, s["nxt"]), (False, 2, (0, 1440)))
    f.go(60)
    check("nor in the next", a.snapshot()["ringing"], False)
    f.to(D(2026, 12, 3, 7, 29, 59)); a.snapshot(); f.go(1); s = a.snapshot()
    check("the next day: the daily alarm again", (s["ringing"], s["ring"][0], a.alarms[1][2]), (True, 0, 0))
    seen, n0 = [], f.beeps
    for _ in range(RING_S):
        f.go(1); seen.append(a.snapshot()["ringing"])
    check("left alone it stops after a minute", (seen[:RING_S - 1] == [True] * (RING_S - 1), seen[-1], f.beeps - n0),
          (True, False, RING_S // BEEP_S - 1))
    f.go(5)
    check("and stays quiet", (a.snapshot()["ringing"], f.beeps - n0), (False, RING_S // BEEP_S - 1))
    # rules decide the day: 2026-12-05 is a Saturday
    b, f = _app(D(2026, 12, 5, 8, 59, 59), ((9, 0, 1, 1), (9, 0, 0, 0), (9, 1, 1, 2)))
    b.snapshot(); f.go(1)
    check("a weekday alarm is silent on Saturday, so is one switched off", (b.snapshot()["ringing"], f.beeps), (False, 0))
    f.go(60); s = b.snapshot()
    check("the weekend alarm rings", (s["ringing"], s["ring"]), (True, (2, 9, 1, 2)))
    b.on_key("F9")
    check("F9 stops it too, without starting to set", (b.snapshot()["ringing"], b.cursor), (False, 0))
    f.to(D(2026, 12, 5, 9, 5)); b.snapshot()
    f.to(D(2026, 12, 6, 9, 2)); s = b.snapshot()
    check("a minute that was slept through is not made up for; next is Monday", (s["ringing"], s["nxt"]), (False, (0, 1438)))
    c, f = _app(D(2026, 12, 2, 7, 30, 10), ((7, 30, 1, 0),) * 3)
    check("no ring when started in the middle of the minute", c.snapshot()["ringing"], False)
    # setting
    a, f = _app(D(2026, 12, 2, 14, 32), ((0, 0, 0, 0), (23, 59, 1, 3), (12, 0, 0, 2)))
    a.on_key("F10"); a.on_key("F11")
    check("in the view F10/F11 change nothing", (a.cursor, a.alarms[0]), (0, [0, 0, 0, 0]))
    a.on_key("F9"); a.on_key("F11")
    check("hour wraps down", (a.cursor, a.alarms[0]), (1, [23, 0, 0, 0]))
    a.on_key("F10"); a.on_key("F10")
    check("hour wraps up", a.alarms[0], [1, 0, 0, 0])
    a.on_key("F9"); a.on_key("F11")
    check("minute wraps down, the hour stays", (a.cursor, a.alarms[0]), (2, [1, 59, 0, 0]))
    a.on_key("F10"); a.on_key("F10")
    check("minute wraps up", a.alarms[0], [1, 1, 0, 0])
    a.on_key("F9"); a.on_key("F10")
    check("on", (a.cursor, a.alarms[0]), (3, [1, 1, 1, 0]))
    a.on_key("F11"); a.on_key("F11")
    check("off and on again", a.alarms[0], [1, 1, 1, 0])
    a.on_key("F9"); a.on_key("F11")
    check("repeat wraps down", (a.cursor, RULES[a.alarms[0][3]]), (4, "ONCE"))
    a.on_key("F10"); a.on_key("F10")
    check("repeat wraps up", RULES[a.alarms[0][3]], "WEEKDAYS")
    a.on_key("F9"); a.on_key("F10"); a.on_key("F9"); a.on_key("F10")
    check("then alarm 2", (a.cursor, a.alarms[1], a.alarms[0]), (6, [0, 0, 1, 3], [1, 1, 1, 1]))
    s = a.snapshot()
    check("snapshot while setting", (s["cursor"], s["rows"][1], s["nxt"]), (6, (0, 0, 1, 3), (1, 568)))
    steps = 0
    while a.cursor:
        a.on_key("F9"); steps += 1
    check("after alarm 3 comes the view", (steps, a.snapshot()["cursor"]), (7, 0))
    a.on_key("F9"); f.go(EDIT_S - 1)
    left = a.snapshot()["cursor"]
    f.go(1)
    check("setting ends by itself", (left, a.snapshot()["cursor"]), (1, 0))
    a.on_key("F9"); a.on_key("F9")
    a.alarms[2] = [14, 33, 1, 0]
    f.to(D(2026, 12, 2, 14, 33)); s = a.snapshot()
    check("an alarm interrupts setting", (s["ringing"], s["ring"][0], a.cursor), (True, 2, 0))
    a.on_key("F11")
    check("the key that stops it sets nothing", (a.snapshot()["ringing"], a.alarms[2], a.cursor), (False, [14, 33, 1, 0], 0))
    f.go(4)
    check("hint after a key", a.snapshot()["hint"], True)
    f.go(1)
    check("hint ends", a.snapshot()["hint"], False)
    quiet = App(persist=False)
    check("checks never beep", (quiet.sound is beep, quiet.sound((880, 100))), (False, None))
    shots = [x[1] for x in previews()] + [ring, dict(ring, flash=False), s, quiet.snapshot()]
    view = previews()[0][1]
    shots += [dict(view, cursor=k) for k in range(1, SLOTS * 4 + 1)]
    shots += [dict(view, nxt=None, rows=[(0, 0, 0, 0)] * 3, hint=True), dict(view, nxt=(2, 6 * 1440 + 61))]
    for sn in shots:
        render(sn)
        check("attention answers yes or no", attention(sn) in (True, False), True)
    print("alarm sim:", "ok" if ok else "FAILED")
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
