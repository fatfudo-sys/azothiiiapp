"""ROG AZOTH II Taipei Bus Arrivals -- when your bus comes, for the stops you watch.

One card per route and stop: the route big, where it is heading, the stop, and the estimated arrival ("3 分",
"進站中", "未發車", "末班駛離", "今日停駛"). A list view shows four at a time. A short beep when a watched bus is two
minutes away or less (once for each bus; it can be switched off).
Chinese text is drawn with the Windows font "Microsoft JhengHei" (through GDI); elsewhere the English names are shown.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next card   INS+LEFT previous card   INS+ENTER cards / list   INS+ESC quit
  Spare keys: F9 next   F10 previous   F11 cards / list   F12 quit
Data: Taipei City open data bus feeds (tcgbusfs.blob.core.windows.net, no key): estimated times every 30 or 60 s;
the route and stop lists once a day, kept in the app's folder so names can be matched offline.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, codecs, datetime, gzip, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time
import unicodedata, urllib.request, zlib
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
APP = "taipeibus"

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

# ---------------------------------------------------------------- network
def http_json(url, timeout=15, limit=1_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too large")
    return json.loads(data.decode("utf-8"))

class Poller:
    """Calls fetch() on a background thread every `every` seconds (sooner after poke()) and keeps the last good result.
    A failure keeps the old data and records the error; after errors the next try comes sooner, but never in a tight loop."""
    def __init__(self, fetch, every, retry=60):
        self.fetch, self.every, self.retry = fetch, every, retry
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.data, self.at, self.err, self.ver = None, 0.0, "", 0
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def poke(self):
        self.wake.set()
    def _run(self):
        fails = 0
        while True:
            self.wake.clear()
            try:
                d = self.fetch()
                with self.lock:
                    self.data, self.at, self.err = d, time.time(), ""; self.ver += 1
                fails = 0
            except Exception as e:
                fails += 1
                with self.lock:
                    self.err = type(e).__name__; self.ver += 1
            self.wake.wait(self.every if not fails else min(self.every, self.retry * fails))
    def get(self):
        with self.lock:
            return self.data, self.at, self.err, self.ver

# ---------------------------------------------------------------- the app
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
# hold INS (see the kit README): tap = next card, INS+< / > = previous / next, INS+ENTER = list
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
BASE = "https://tcgbusfs.blob.core.windows.net/blobbus/"
URL_EST, URL_STOPS, URL_ROUTES = BASE + "GetEstimateTime.gz", BASE + "GetStop.gz", BASE + "GetRoute.gz"
OPTS = {"stops": [], "every": 30, "beep": True}
MAX_LINES, MAX_CARDS = 10, 20
NAMES_RETRY = 600                              # a failed download of the name lists is tried again after ten minutes
ACCENT = SYS_GREEN
BIG_PX, MID_PX, SMALL_PX = 16, 13, 12         # Chinese text heights in pixels
ELLIPSIS = chr(0x2026)
CACHE_NAME = "taipeibus_names.json.gz"

# ---------------------------------------------------------------- the data files
# Each file is gzip-compressed JSON: {"EssentialInfo": {...}, "BusInfo": [{...}, {...}, ...]} where every BusInfo row
# is a flat object. They are read as a stream and only the rows wanted are kept, so the whole file is never in memory.
OBJ = re.compile(r"\{[^{}]*\}")
SID = re.compile(r'"stopid"\s*:\s*"?(-?\d+)', re.I)

def feed_chunks(chunks, keep, limit=150_000_000):
    """Hand every flat {...} object in a stream of (maybe gzip) bytes to keep(text)."""
    unz, dec, tail, total, head = None, codecs.getincrementaldecoder("utf-8-sig")("replace"), "", 0, b""
    for raw in chunks:
        if head is not None:                                   # the first two bytes say whether it is gzip
            head += raw
            if len(head) < 2:
                continue
            raw, head = head, None
            if raw[:2] == b"\x1f\x8b":
                unz = zlib.decompressobj(16 + zlib.MAX_WBITS)
        data = unz.decompress(raw) if unz else raw
        total += len(data)
        if total > limit:
            raise ValueError("file too large")
        text = tail + dec.decode(data)
        end = text.rfind("}")
        if end < 0:
            tail = text
        else:
            for m in OBJ.finditer(text, 0, end + 1):
                keep(m.group())
            tail = text[end + 1:]
        if len(tail) > 1_000_000:
            raise ValueError("not a list of rows")

def row(text):
    """One BusInfo row with its keys in lower case (the feeds are not consistent: RouteID, routeId ...), or {}."""
    try:
        d = json.loads(text)
    except ValueError:
        return {}
    return {str(k).lower(): v for k, v in d.items()} if isinstance(d, dict) else {}

def as_int(v, default=None):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default

def estimates_from(chunks, want):
    """{(route id, stop id): seconds or a special code} for the wanted pairs. Codes: -1 not departed, -2 not stopping
    (traffic control), -3 last bus gone, -4 no service today."""
    out, sids = {}, {s for _, s in want}
    def keep(text):
        m = SID.search(text)                                   # most rows are skipped without parsing them
        if m and int(m.group(1)) not in sids:
            return
        d = row(text)
        rid, sid = as_int(d.get("routeid")), as_int(d.get("stopid"))
        if sid in sids and (rid, sid) in want:
            eta = as_int(d.get("estimatetime"))
            if eta is not None:
                out[(rid, sid)] = eta
    feed_chunks(chunks, keep)
    return out

def names_from(route_chunks, stop_chunks):
    """The two name lists, compact: routes {id: [name, name en, departure, destination, departure en, destination en]},
    stops [[id, route id, name, name en, direction 0/1, order], ...]."""
    routes, stops = {}, []
    def keep_route(text):
        d = row(text)
        rid = as_int(d.get("id"))
        if rid is not None and d.get("namezh"):
            routes[str(rid)] = [str(d.get(k) or "") for k in ("namezh", "nameen", "departurezh", "destinationzh",
                                                                "departureen", "destinationen")]
    def keep_stop(text):
        d = row(text)
        sid, rid = as_int(d.get("id")), as_int(d.get("routeid"))
        if sid is not None and rid is not None and d.get("namezh"):
            stops.append([sid, rid, str(d["namezh"]), str(d.get("nameen") or ""), as_int(d.get("goback"), 0),
                          as_int(d.get("seqno"), 0)])
    feed_chunks(route_chunks, keep_route)
    feed_chunks(stop_chunks, keep_stop)
    if not routes or not stops:
        raise ValueError("empty name lists")
    return {"routes": routes, "stops": stops}

def fetch_names():
    return names_from(_stream(URL_ROUTES), _stream(URL_STOPS))

def _stream(url, timeout=60):
    """The bytes of a download, 64 KB at a time (a generator, so nothing is read before it is needed)."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        while True:
            b = r.read(65536)
            if not b:
                return
            yield b

def fetch_estimates(want):
    return estimates_from(_stream(URL_EST), want)

# ---------------------------------------------------------------- matching what the user typed
def norm(s):
    """For comparing names: full-width to half-width, 台 = 臺, no spaces, upper case."""
    s = unicodedata.normalize("NFKC", s or "").replace("台", "臺")
    return "".join(s.split()).upper()

def parse_line(line):
    """"307@臺北車站" or "307@臺北車站@撫遠街" (only the direction toward that destination) -> (route, stop, toward)."""
    parts = [p.strip() for p in unicodedata.normalize("NFKC", line or "").split("@")]
    if len(parts) < 2 or not parts[0] or not parts[1]:
        return None
    return parts[0], parts[1], parts[2] if len(parts) > 2 else ""

def resolve(lines, names):
    """The cards for the watched lines: one for each direction of the route that stops there (or one with an error)."""
    routes, cards = names["routes"], []
    by_name = {}
    for rid, r in routes.items():
        for n in {norm(r[0]), norm(r[1])} - {""}:
            by_name.setdefault(n, []).append(int(rid))
    for line in [x for x in lines if x.strip()][:MAX_LINES]:
        p = parse_line(line)
        if not p:
            cards.append(dict(line=line, err="format"))
            continue
        rids = by_name.get(norm(p[0]))
        if not rids:
            cards.append(dict(line=line, err="route"))
            continue
        q, toward = norm(p[1]), norm(p[2])
        cand = [s for s in names["stops"] if s[1] in rids]
        for test in (lambda n: n == q, lambda n: n.startswith(q), lambda n: q in n):
            hit = [s for s in cand if test(norm(s[2])) or test(norm(s[3]))]
            if hit:
                break
        best = {}
        for s in sorted(hit, key=lambda s: (s[1], s[4], s[5])):
            best.setdefault((s[1], s[4]), s)                   # the first matching stop of each direction
        found = []
        for (rid, go), s in sorted(best.items()):
            r = routes.get(str(rid), [""] * 6)
            dest, dest_en = (r[3], r[5]) if go == 0 else (r[2], r[4])
            if toward and toward not in norm(dest) and toward not in norm(dest_en):
                continue
            found.append(dict(line=line, err="", rid=rid, sid=s[0], route=r[0], route_en=r[1], dest=dest, dest_en=dest_en,
                              stop=s[2], stop_en=s[3]))
        cards.extend(found or [dict(line=line, err="stop")])
    return cards[:MAX_CARDS]

def eta_state(sec):
    """(kind, minutes) for an estimate in seconds, or a special code, or None when the feed has no row."""
    if sec is None:
        return "none", 0
    if sec < 0:
        return {-1: "notyet", -2: "skip", -3: "last", -4: "off"}.get(sec, "none"), 0
    if sec < 60:
        return "now", 0
    return "min", sec // 60

STATUS = {"now": ("進站中", "ARRIVING"), "notyet": ("未發車", "NOT DEPARTED"), "skip": ("交管不停靠", "NOT STOPPING"),
          "last": ("末班駛離", "LAST BUS GONE"), "off": ("今日停駛", "NO SERVICE"), "none": ("暫無資料", "NO ESTIMATE")}
ERRORS = {"format": "NEEDS ROUTE AND STOP", "route": "ROUTE NOT FOUND", "stop": "STOP NOT FOUND"}
SHORT = {"now": "NOW", "notyet": "NOT YET", "skip": "SKIP", "last": "ENDED", "off": "NO SVC", "none": "--"}

def eta_color(kind, mins):
    if kind == "now" or (kind == "min" and mins <= 2):
        return SYS_ORANGE
    if kind == "min":
        return SYS_GREEN if mins <= 10 else LABEL
    return {"notyet": GRAY1, "skip": SYS_ORANGE, "last": SYS_RED, "off": SYS_RED}.get(kind, GRAY2)

def beep_due(armed, key, sec):
    """The beep rule, once for each bus: a card is armed until its bus is two minutes away or less, then beeps once and
    stays quiet until the estimate jumps above three minutes again (that bus has passed) or turns into a code."""
    if sec is not None and 0 <= sec <= 120:
        if armed.get(key, True):
            armed[key] = False
            return True
        return False
    if sec is None or sec < 0 or sec > 180:
        armed[key] = True
    return False

def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with the ASCII fallback."""
    WB, HB = 256, 24                                           # the drawing surface
    def __init__(self, face="Microsoft JhengHei"):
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
                                                                 ctypes.POINTER(wt.SIZE)])):
            f = getattr(gdi32, fn); f.restype = res; f.argtypes = args
        self.g, self.face, self.fonts = gdi32, face, {}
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
    def _use(self, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4): grey edges, no colour fringes
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, self.face)
        self.g.SelectObject(self.dc, self.fonts[px])
    def width(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows)."""
    def __init__(self, table):
        self.t = table
    def width(self, s, px):
        g = self.t.get(str(px), {})
        return sum(g[ch][0] if ch in g else px // 2 for ch in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for ch in s:
            adv, rr = g.get(ch, (px // 2, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: ASCII fallback
        return None


DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def drawable(s):
    """Can the kit's own typeface draw this route name (307, 1503, BL25 ...)?"""
    return bool(s) and all(ch in DRAWABLE for ch in unicodedata.normalize("NFKC", s).upper())

def clip(measure, text, width):
    """The text cut to fit `width` pixels, with an ellipsis when something was cut."""
    if measure(text) <= width:
        return text
    while text and measure(text + ELLIPSIS) > width:
        text = text[:-1]
    return text + ELLIPSIS

# ---------------------------------------------------------------- the app
LIST_ROWS, ROW_H, ROUTE_W = 4, 18, 31

class App:
    def __init__(self, now=time.time, mono=time.monotonic, text=None, fetch_est=fetch_estimates,
                 fetch_list=fetch_names, beeper=beep, clock_text=None, persist=True):
        self.now, self.mono, self.persist = now, mono, persist
        self.clock_text = clock_text or (lambda t: time.strftime("%H:%M", time.localtime(t)))
        self.fetch_est, self.fetch_list, self.beeper = fetch_est, fetch_list, beeper
        self.text, self.text_ready = text, text is not None
        self.cache_path = os.path.join(os.path.dirname(SAVE), CACHE_NAME)
        self.opts, self.opts_at = dict(OPTS), -1e9
        self.names, self.names_try, self.names_exc = None, -1e9, None
        self.poller = Poller(self._fetch, OPTS["every"], 30)
        self.idx, self.list, self.n = 0, False, 0
        self.armed, self.rasters = {}, {}
        self.hint_until = mono() + 8
    def start(self):
        self._options()
        self.poller.start()
    def stop(self): pass
    def _options(self):
        m = self.mono()
        if self.persist and m - self.opts_at > 5:
            self.opts_at = m
            o = load_options(OPTS)
            o["stops"] = [str(x).strip() for x in o["stops"] if str(x).strip()][:MAX_LINES] \
                if isinstance(o["stops"], list) else []
            o["every"] = 60 if o["every"] == 60 else 30
            changed = o["stops"] != self.opts["stops"]
            self.opts = o
            self.poller.every = o["every"]
            if changed:
                self.poller.poke()                             # new stops: look them up now, not in a minute
        return self.opts
    # -- the name lists, kept for a day in the app's folder
    def _today(self):
        return time.strftime("%Y-%m-%d", time.localtime(self.now()))
    def _load_cache(self):
        try:
            with gzip.open(self.cache_path, "rt", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d.get("routes"), dict) and isinstance(d.get("stops"), list):
                return d
        except (OSError, ValueError, EOFError, AttributeError):
            pass
        return None
    def _save_cache(self, d):
        try:
            with gzip.open(self.cache_path + ".tmp", "wt", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(self.cache_path + ".tmp", self.cache_path)
        except OSError:
            pass
    def _ensure_names(self):
        if self.names is None and self.persist:
            self.names = self._load_cache()
        day = self._today()
        if (self.names is None or self.names.get("day") != day) and self.mono() - self.names_try >= NAMES_RETRY:
            self.names_try = self.mono()
            try:
                d = self.fetch_list()
                d["day"] = day
                self.names, self.names_exc = d, None
                if self.persist:
                    self._save_cache(d)
            except Exception as e:                             # yesterday's lists are still good enough
                self.names_exc = e
        if self.names is None:
            raise self.names_exc or ValueError("no stop list")
    def _fetch(self):
        self._ensure_names()
        key = tuple(self.opts["stops"])
        cards = resolve(key, self.names)
        want = {(c["rid"], c["sid"]) for c in cards if not c["err"]}
        return dict(key=key, cards=cards, est=self.fetch_est(want) if want else {})
    # -- keys
    def on_key(self, key):
        n = self.n or 1
        if key == "F9":
            self.idx = (self.idx + 1) % n
        elif key == "F10":
            self.idx = (self.idx - 1) % n
        elif key == "F11":
            self.list = not self.list
        self.hint_until = self.mono() + 5
    # -- Chinese text
    def _engine(self):
        if not self.text_ready:
            self.text, self.text_ready = windows_text(), True
        return self.text
    def _r(self, s, px, width=None):
        """A raster of s at px pixels (cut to `width`), or None when there is no way to draw Chinese."""
        t = self._engine()
        if t is None or not s:
            return None
        key = (s, px, width)
        if key not in self.rasters:
            try:
                if len(self.rasters) > 400:
                    self.rasters.clear()
                self.rasters[key] = t.raster(clip(lambda x: t.width(x, px), s, width) if width else s, px)
            except Exception:
                self.text = None                               # GDI failed: English names from now on
                return None
        return self.rasters[key]
    def _width(self, s, px):
        t = self._engine()
        try:
            return t.width(s, px) if t else 0
        except Exception:
            return 0
    def _card(self, c, kind, mins, row, both=False):
        """Everything one card or list row draws (rasters for Chinese, ASCII text for the fallback). A list row names the
        stop, or where the bus heads when the line watches both directions (`both`)."""
        if c["err"]:
            return dict(err=ERRORS[c["err"]], line_r=self._r(c["line"], SMALL_PX, R - L), line=ascii_only(c["line"]),
                        how=self._r("格式：路線@站牌", SMALL_PX))
        route = c["route"]
        d = dict(err="", kind=kind, mins=mins, color=eta_color(kind, mins),
                 status=SHORT[kind] if row and kind != "min" else STATUS.get(kind, ("", ""))[1],
                 route=route.upper() if drawable(route) else ascii_only(c["route_en"]) or "?")
        if not drawable(route):
            d["route_r"] = self._r(route, SMALL_PX if row else BIG_PX, ROUTE_W if row else 84)
        d["rw"] = d["route_r"][0] if d.get("route_r") else smooth_width(d["route"], 9, 0.17)
        if row:
            label, label_en = ("往" + c["dest"], "TO " + ascii_only(c["dest_en"])) if both and c["dest"] else \
                (c["stop"], ascii_only(c["stop_en"]))
            if kind == "min":
                d["eta_r"], ew = self._r("分", SMALL_PX), smooth_width(str(mins), 9) + 2 + self._width("分", SMALL_PX)
            else:
                d["eta_r"] = self._r(STATUS[kind][0], SMALL_PX)
                ew = self._width(STATUS[kind][0], SMALL_PX) if d["eta_r"] else smooth_width(d["status"], 7)
            if kind == "min" and not d["eta_r"]:
                ew = smooth_width(str(mins), 9) + 2 + smooth_width("MIN", 7)
            d["x"] = L + 1 + min(ROUTE_W, d["rw"]) + 5                  # where the stop name starts
            d["stop_r"] = self._r(label, SMALL_PX, R - d["x"] - ew - 4)
            d["stop"] = label_en
        else:
            d["dest_r"] = self._r("往" + c["dest"], SMALL_PX, R - L) if c["dest"] else None
            d["stop_r"] = self._r(c["stop"], MID_PX, R - L)
            d["eta_r"] = self._r("分" if kind == "min" else STATUS[kind][0], MID_PX if kind == "min" else BIG_PX)
            d.update(dest=("TO " + ascii_only(c["dest_en"])) if c["dest_en"] else "", stop=ascii_only(c["stop_en"]))
        d["cjk"] = self._engine() is not None
        return d
    def view(self, data, at, err):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        o, m, now = self._options(), self.mono(), self.now()
        base = dict(hint=m < self.hint_until, list=self.list)
        if not o["stops"]:
            return dict(base, state="empty", ex=self._r("例如 307@臺北車站", SMALL_PX))
        if not data or data["key"] != tuple(o["stops"]):
            return dict(base, state="wait", err=err, names=self.names is not None)
        secs = []
        for c in data["cards"]:
            sec = None if c["err"] else data["est"].get((c["rid"], c["sid"]))
            if sec is not None and sec >= 0:
                sec = max(0, sec - int(now - at))              # the estimate counts down between downloads
            secs.append(sec)
            if not c["err"] and beep_due(self.armed, (c["rid"], c["sid"]), sec) and o["beep"]:
                self.beeper((1319, 110), (1760, 170))
        n = self.n = len(data["cards"])
        self.idx %= n
        if self.list:
            first = self.idx // LIST_ROWS * LIST_ROWS
            shown = range(first, min(n, first + LIST_ROWS))
        else:
            shown = [self.idx]
        lines = [c["line"] for c in data["cards"]]
        cards = tuple((i, self._card(data["cards"][i], *eta_state(secs[i]), self.list,
                                     lines.count(data["cards"][i]["line"]) > 1)) for i in shown)
        return dict(base, state="ok", i=self.idx, n=n, cards=cards, err=bool(err),
                    old=now - at > 3 * o["every"] + 30, at=self.clock_text(at))
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err)

# ---------------------------------------------------------------- drawing
def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    _, rows = r
    lim = X1 + 1 - x
    for dy, row_ in enumerate(rows):
        for dx, ch in enumerate(row_[:lim]):
            if ch != "0":
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

HINT, HINT_LIST = "INS NEXT  INS+3 LIST", "INS NEXT  INS+3 CARDS"     # INS+3 = INS+ENTER, shorter to show

def render_card(cv, s, c):
    rsmooth(cv, "%d/%d" % (s["i"] + 1, s["n"]), R, 2, 7, LABEL2, 0.15)
    rsmooth(cv, "OLD" if s["old"] else s["at"], R, 11, 7, SYS_ORANGE if s["old"] or s["err"] else LABEL2, 0.15)
    if c["err"]:
        if c["line_r"]:
            blit(cv, c["line_r"], L, 4, LABEL)
        else:
            draw_smooth(cv, c["line"][:16], L, 4, 8, LABEL)
        draw_smooth(cv, c["err"], L, 28, 8, SYS_ORANGE, 0.16)
        draw_smooth(cv, "CHECK THE STORE PAGE", L, 42, 7, LABEL2)
        if c["how"]:
            blit(cv, c["how"], L, 52, LABEL2)
        return
    if c.get("route_r"):
        blit(cv, c["route_r"], L, 0, ACCENT)
    else:
        size = fit_size(c["route"], 84, (16, 13, 11, 9), 0.17)
        draw_smooth(cv, c["route"], L, 3 + (16 - size) // 2, size, ACCENT, 0.17)
    if c["cjk"]:
        if c["dest_r"]:
            blit(cv, c["dest_r"], L, 22, LABEL2)
        blit(cv, c["stop_r"], L, 36, LABEL)
    else:
        draw_smooth(cv, clip(lambda t: smooth_width(t, 7), c["dest"], R - L), L, 24, 7, LABEL2)
        draw_smooth(cv, clip(lambda t: smooth_width(t, 8), c["stop"] or "?", R - L), L, 38, 8, LABEL)
    if c["kind"] == "min":
        num = str(c["mins"])
        draw_smooth(cv, num, L, 54, 22, c["color"], 0.17)
        x = L + smooth_width(num, 22, 0.17) + 4
        if c["eta_r"]:
            blit(cv, c["eta_r"], x, 60, c["color"])
        else:
            draw_smooth(cv, "MIN", x, 68, 8, c["color"], 0.16)
    elif c["eta_r"]:
        blit(cv, c["eta_r"], L, 55, c["color"])
    else:
        draw_smooth(cv, c["status"], L, 60, fit_size(c["status"], R - L, (12, 10, 8), 0.16), c["color"], 0.16)

def render_row(cv, s, i, c, y):
    if i == s["i"]:
        cv.rrect(X0 + 1, y - 1, X1 - X0 - 1, ROW_H - 1, 4, GRAY6)
    if c["err"]:
        if c["line_r"]:
            blit(cv, c["line_r"], L + 1, y, GRAY1)
        else:
            draw_smooth(cv, c["line"][:14], L + 1, y + 4, 8, GRAY1)
        rsmooth(cv, "?", R - 1, y + 4, 9, SYS_ORANGE, 0.17)
        return
    if c.get("route_r"):
        blit(cv, c["route_r"], L + 1, y, ACCENT)
    else:
        draw_smooth(cv, c["route"], L + 1, y + 3, fit_size(c["route"], ROUTE_W - 2, (9, 8, 7), 0.17), ACCENT, 0.17)
    xr = R - 1
    if c["kind"] == "min":
        if c["eta_r"]:
            blit(cv, c["eta_r"], xr - c["eta_r"][0] + 1, y, c["color"])
            xr -= c["eta_r"][0] + 2
        else:
            rsmooth(cv, "MIN", xr, y + 5, 7, c["color"], 0.15)
            xr -= smooth_width("MIN", 7) + 2
        rsmooth(cv, str(c["mins"]), xr, y + 3, 9, c["color"], 0.17)
    elif c["eta_r"]:
        blit(cv, c["eta_r"], xr - c["eta_r"][0] + 1, y, c["color"])
    else:
        rsmooth(cv, c["status"], xr, y + 4, 7, c["color"], 0.15)
    if c["cjk"]:
        if c["stop_r"]:
            blit(cv, c["stop_r"], c["x"], y, LABEL)
    else:
        w = R - c["x"] - 4 - (smooth_width(str(c["mins"]), 9) + 2 + smooth_width("MIN", 7) if c["kind"] == "min" else
                              smooth_width(c["status"], 7))
        draw_smooth(cv, clip(lambda t: smooth_width(t, 7), c["stop"], w), c["x"], y + 5, 7, LABEL)

def render(s):
    cv = Canvas()
    if s["state"] in ("empty", "wait"):
        csmooth(cv, "BUS", 6, 14, ACCENT, 0.17)
        if s["state"] == "empty":
            csmooth(cv, "NO STOPS YET", 28, 9, LABEL, 0.16)
            csmooth(cv, "ON THE STORE PAGE", 42, 7, LABEL2)
            if s["ex"]:
                blit(cv, s["ex"], CX - s["ex"][0] // 2, 52, LABEL2)
        else:
            csmooth(cv, "LOADING" if s["names"] else "LOADING STOPS", 30, 9, LABEL, 0.16)
            csmooth(cv, ("NO DATA: " + s["err"].upper())[:24] if s["err"] else "TAIPEI OPEN DATA", 46, 7,
                    SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, HINT if s["hint"] else "TAIPEI CITY OPEN DATA", GRAY1 if s["hint"] else GRAY2)
        return cv
    if s["list"]:
        for k, (i, c) in enumerate(s["cards"]):
            render_row(cv, s, i, c, 2 + k * ROW_H)
        if s["hint"]:
            footer(cv, HINT_LIST)
        elif s["n"] > LIST_ROWS:
            footer(cv, "%d-%d / %d" % (s["cards"][0][0] + 1, s["cards"][-1][0] + 1, s["n"]), GRAY2)
    else:
        render_card(cv, s, s["cards"][0][1])
        if s["hint"]:
            cv.rect(X0, 75, X1 - X0 + 1, H - 75, BLACK)
            footer(cv, HINT)
    return cv

# ---------------------------------------------------------------- previews and checks
# rows shaped like the real feeds (made up for the checks: the ids and times are not real)
ESSENTIAL = {"Location": {"name": "臺北市"}, "UpdateTime": "2026-12-02 08:15:30", "CoordinateSystem": "WGS84",
             "Version": 1.0}
SAMPLE_ROUTES = [
    {"Id": 10417, "providerId": 100, "providerName": "首都客運", "nameZh": "307", "nameEn": "307", "departureZh": "莒光",
     "destinationZh": "撫遠街", "departureEn": "Juguang", "destinationEn": "Fuyuan St."},
    {"Id": 10785, "nameZh": "紅30", "nameEn": "R30", "departureZh": "捷運圓山站", "destinationZh": "美麗華",
     "departureEn": "MRT Yuanshan Sta.", "destinationEn": "Miramar"},
    {"Id": 15132, "nameZh": "棕9", "nameEn": "BR9", "departureZh": "景美", "destinationZh": "師大分部",
     "departureEn": "Jingmei", "destinationEn": "NTNU Gongguan Campus"},
    {"Id": 11120, "nameZh": "299", "nameEn": "299", "departureZh": "輔大", "destinationZh": "永春高中",
     "departureEn": "Fu Jen Univ.", "destinationEn": "Yongchun Senior High School"},
    {"Id": 11262, "nameZh": "262", "nameEn": "262", "departureZh": "民生社區", "destinationZh": "中和",
     "departureEn": "Minsheng Community", "destinationEn": "Zhonghe"}]
SAMPLE_STOPS = [
    {"Id": 36231, "routeId": 10417, "nameZh": "臺北車站", "nameEn": "Taipei Main Sta.", "seqNo": 30, "goBack": "0"},
    {"Id": 36232, "routeId": 10417, "nameZh": "臺北車站", "nameEn": "Taipei Main Sta.", "seqNo": 18, "goBack": "1"},
    {"Id": 36240, "routeId": 10417, "nameZh": "臺北車站(忠孝)", "nameEn": "Taipei Main Sta.(Zhongxiao)", "seqNo": 31,
     "goBack": "0"},
    {"Id": 51002, "routeId": 10785, "nameZh": "捷運圓山站", "nameEn": "MRT Yuanshan Sta.", "seqNo": 1, "goBack": "0"},
    {"Id": 51090, "routeId": 10785, "nameZh": "美麗華", "nameEn": "Miramar", "seqNo": 22, "goBack": "0"},
    {"Id": 61200, "routeId": 15132, "nameZh": "師大分部", "nameEn": "NTNU Gongguan Campus", "seqNo": 25, "goBack": "0"},
    {"Id": 70011, "routeId": 11120, "nameZh": "公館", "nameEn": "Gongguan", "seqNo": 40, "goBack": "0"},
    {"Id": 70012, "routeId": 11120, "nameZh": "公館", "nameEn": "Gongguan", "seqNo": 12, "goBack": "1"},
    {"Id": 80400, "routeId": 11262, "nameZh": "中正紀念堂", "nameEn": "C.K.S. Memorial Hall", "seqNo": 15, "goBack": "1"}]
SAMPLE_EST = [
    {"RouteID": 10417, "StopID": 36231, "EstimateTime": "200", "GoBack": "0"},
    {"RouteID": 10417, "StopID": 36232, "EstimateTime": "-1", "GoBack": "1"},
    {"RouteID": 10785, "StopID": 51002, "EstimateTime": "40", "GoBack": "0"},
    {"RouteID": 15132, "StopID": 61200, "EstimateTime": "-3", "GoBack": "0"},
    {"RouteID": 11120, "StopID": 70011, "EstimateTime": "610", "GoBack": "0"},
    {"RouteID": 11262, "StopID": 80400, "EstimateTime": "-4", "GoBack": "1"},
    {"RouteID": 99999, "StopID": 36231, "EstimateTime": "5", "GoBack": "0"}]
SAMPLE_LINES = ["307@台北車站", "紅30＠圓山", "棕9@師大分部", "299@公館@永春", "262@中正紀念堂"]
SAMPLE_NOW = 1796170530.0                     # 2026-12-02 00:15:30 UTC = 08:15:30 in Taipei

def gz(rows, chunk=97):
    """A feed as the server sends it: gzip-compressed JSON, cut into small chunks to test the stream reader."""
    data = gzip.compress(json.dumps({"EssentialInfo": ESSENTIAL, "BusInfo": rows}, ensure_ascii=False).encode("utf-8"),
                         mtime=0)
    return [data[i:i + chunk] for i in range(0, len(data), chunk)]

# glyphs of the sample text (WenQuanYi Zen Hei, anti-aliased), so that the previews can show Chinese without Windows:
# {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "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"
)

class FakeClock:
    def __init__(self):
        self.t, self.w0 = 1000.0, SAMPLE_NOW - 1000.0
    def mono(self): return self.t
    def wall(self): return self.w0 + self.t

def _app(text="glyphs", lines=SAMPLE_LINES, beeps=None):
    c = FakeClock()
    if text == "glyphs":
        text = GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    a = App(now=c.wall, mono=c.mono, text=text, fetch_est=lambda want: estimates_from(gz(SAMPLE_EST), want),
            clock_text=lambda t: time.strftime("%H:%M", time.gmtime(t + 8 * 3600)),
            fetch_list=lambda: names_from(gz(SAMPLE_ROUTES), gz(SAMPLE_STOPS)),
            beeper=(lambda *t: beeps.append(t)) if beeps is not None else (lambda *t: None), persist=False)
    a.opts = dict(OPTS, stops=list(lines))
    a.hint_until = 0
    return a, c

class BoxText:
    """For the checks: every character a full box, 13 px wide (Chinese) or 7 px (anything else)."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 7 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def previews():
    a, c = _app()
    data = a._fetch()
    one = a.view(data, c.wall() - 10, "")
    a.on_key("F9"); a.on_key("F9"); a.hint_until = 0
    two = a.view(data, c.wall() - 10, "")
    a.on_key("F10"); a.on_key("F10"); a.on_key("F11"); a.hint_until = 0
    three = a.view(data, c.wall() - 10, "")
    return [("1_card.png", one), ("2_arriving.png", two), ("3_list.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # the stream reader: gzip or plain, any chunk size, nested header ignored, multi-byte characters split anywhere
    est_want = {(10417, 36231), (10417, 36232), (10785, 51002), (15132, 61200), (11262, 80400)}
    want_est = {(10417, 36231): 200, (10417, 36232): -1, (10785, 51002): 40, (15132, 61200): -3, (11262, 80400): -4}
    for size in (1, 7, 97, 100000):
        check("estimates, chunks of %d" % size, estimates_from(gz(SAMPLE_EST, size), est_want), want_est)
    plain = json.dumps({"EssentialInfo": ESSENTIAL, "BusInfo": SAMPLE_STOPS}, ensure_ascii=False).encode("utf-8")
    got = []
    feed_chunks([plain[i:i + 5] for i in range(0, len(plain), 5)], lambda t: got.append(row(t).get("namezh")))
    check("plain JSON, UTF-8 split across chunks", [g for g in got if g], [s["nameZh"] for s in SAMPLE_STOPS])
    check("a row's keys in any case", (row('{"RouteId": 1, "stopID": "2"}'), row("{bad}")), ({"routeid": 1, "stopid": "2"}, {}))
    try:
        feed_chunks([b"{" + b"x" * 1_100_000], lambda t: None)
        check("garbage is refused", "accepted", "error")
    except ValueError:
        pass
    names = names_from(gz(SAMPLE_ROUTES), gz(SAMPLE_STOPS))
    check("name lists", (len(names["routes"]), len(names["stops"]), names["routes"]["10417"][:4],
                         names["stops"][1]), (5, 9, ["307", "307", "莒光", "撫遠街"],
                                              [36232, 10417, "臺北車站", "Taipei Main Sta.", 1, 18]))
    check("special codes", [eta_state(x) for x in (None, -1, -2, -3, -4, -9, 0, 59, 60, 179, 610)],
          [("none", 0), ("notyet", 0), ("skip", 0), ("last", 0), ("off", 0), ("none", 0), ("now", 0), ("now", 0),
           ("min", 1), ("min", 2), ("min", 10)])
    # matching what people type
    check("norm: full-width, 台 = 臺, spaces", (norm("台北 車站"), norm("ＢＲ９"), norm("臺北車站（忠孝）")),
          ("臺北車站", "BR9", "臺北車站(忠孝)"))
    check("lines", (parse_line("307@臺北車站"), parse_line("307＠臺北車站＠撫遠街"), parse_line("307"),
                    parse_line("@x")), (("307", "臺北車站", ""), ("307", "臺北車站", "撫遠街"), None, None))
    cards = resolve(SAMPLE_LINES + ["999@不存在", "307@不存在", "亂打"], names)
    check("cards", [(c.get("route"), c.get("stop"), c.get("dest"), c["err"]) for c in cards],
          [("307", "臺北車站", "撫遠街", ""), ("307", "臺北車站", "莒光", ""), ("紅30", "捷運圓山站", "美麗華", ""),
           ("棕9", "師大分部", "師大分部", ""), ("299", "公館", "永春高中", ""), ("262", "中正紀念堂", "民生社區", ""),
           (None, None, None, "route"), (None, None, None, "stop"), (None, None, None, "format")])
    check("exact name beats a longer one", [c["sid"] for c in resolve(["307@臺北車站@撫遠街"], names)], [36231])
    check("prefix match", [c["sid"] for c in resolve(["307@臺北車站(忠"], names)], [36240])
    check("English names work too", [c["sid"] for c in resolve(["R30@MRT YUANSHAN STA."], names)], [51002])
    check("at most ten lines", len(resolve(["307@臺北車站@莒光"] * 12, names)), 10)
    # the beep rule
    armed, rings = {}, []
    for sec in (400, 200, 130, 115, 60, 20, 0, 150, 100, 500, 110, -3, 90, None, 100):
        rings.append(beep_due(armed, "k", sec))
    check("beep once for each bus", [i for i, r in enumerate(rings) if r], [3, 10, 12, 14])
    check("a bus already close at the start beeps", beep_due({}, "k", 30), True)
    # the app, with the sample feeds
    beeps = []
    a, c = _app(BoxText(), beeps=beeps)
    v = a.view(None, 0.0, "URLError")
    check("nothing yet", (v["state"], v["err"], v["names"]), ("wait", "URLError", False))
    data = a._fetch()
    check("one fetch", (len(data["cards"]), sorted(data["est"].values())), (6, [-4, -3, -1, 40, 200, 610]))
    v = a.view(data, c.wall() - 10, "")
    k = v["cards"][0][1]
    check("first card", (v["state"], v["i"], v["n"], k["kind"], k["mins"], k["route"], v["old"], v["at"][1]),
          ("ok", 0, 6, "min", 3, "307", False, "8"))
    check("the arriving bus beeps once", (len(beeps), a.view(data, c.wall() - 10, "") is not None, len(beeps)), (1, True, 1))
    c.t += 140
    a.view(data, c.wall() - 150, "")
    check("the estimate counts down between downloads: 307 is now 50 s away and beeps", len(beeps), 2)
    a.opts["beep"] = False
    a.armed.clear()
    a.view(data, c.wall() - 150, "")
    check("beep switched off", len(beeps), 2)
    c.t += 300
    check("stale data is flagged", a.view(data, c.wall() - 400, "URLError")["old"], True)
    for key, want in (("F10", 5), ("F9", 0), ("F9", 1)):
        a.on_key(key)
        check("card after " + key, a.view(data, c.wall(), "")["i"], want)
    a.on_key("F11")
    v = a.view(data, c.wall(), "")
    check("list view: the page with the selected card", (v["list"], [i for i, _ in v["cards"]]), (True, [0, 1, 2, 3]))
    check("list view: both directions of a line say where they head", [cc["stop_r"][0] > 0 for _, cc in v["cards"][:3]],
          [True, True, True])
    b2, _ = _app(None)
    b2.text_ready, b2.list = True, True
    check("list rows in English", [cc["stop"] for _, cc in b2.view(b2._fetch(), c.wall(), "")["cards"]],
          ["TO FUYUAN ST.", "TO JUGUANG", "MRT YUANSHAN STA.", "NTNU GONGGUAN CAMPUS"])
    a.on_key("F10"); a.on_key("F10")
    check("list view, second page", [i for i, _ in a.view(data, c.wall(), "")["cards"]], [4, 5])
    a.opts = dict(OPTS, stops=["262@中正紀念堂"])
    check("changed stops wait for their own data", a.view(data, c.wall(), "")["state"], "wait")
    a.opts = dict(OPTS)
    check("no stops", a.view(data, c.wall(), "")["state"], "empty")
    b, c2 = _app(None)
    b.text_ready = True                                        # as if GDI were missing: English names
    vb = b.view(b._fetch(), c2.wall(), "")
    kb = vb["cards"][0][1]
    check("ASCII fallback", (kb["cjk"], kb["stop"], kb["dest"], kb["route"]),
          (False, "TAIPEI MAIN STA.", "TO FUYUAN ST.", "307"))
    b.on_key("F9"); b.on_key("F9")
    check("a Chinese route name falls back to its English one",
          b.view(b._fetch(), c2.wall(), "")["cards"][0][1]["route"], "R30")
    class Broken:
        def width(self, s, px): raise OSError("gdi")
        def raster(self, s, px): raise OSError("gdi")
    d, c3 = _app(Broken())
    vd = d.view(d._fetch(), c3.wall(), "")
    check("a failing GDI falls back", (vd["cards"][0][1]["cjk"], d.text), (False, None))
    e, c4 = _app(BoxText())
    e.fetch_list = lambda: (_ for _ in ()).throw(OSError("offline"))
    try:
        e._fetch(); check("no lists, no cache: an error", "data", "error")
    except OSError:
        pass
    e.names = dict(names, day="2026-12-01")
    check("yesterday's lists are used while the new ones fail", len(e._fetch()["cards"]), 6)
    check("and not tried again for ten minutes", e.mono() - e.names_try < NAMES_RETRY, True)
    check("clip", clip(lambda t: len(t) * 10, "一二三四五", 35), "一二" + ELLIPSIS)
    check("INS chords: the hint's INS+3 is INS+ENTER", (ins_table(KEYS, INS_KEYS)["INS+ENTER"],
                                                          ins_table(KEYS, INS_KEYS)["INS+3"]), ("F11", "F11"))
    for t in (HINT, HINT_LIST, "ON THE STORE PAGE", "CHECK THE STORE PAGE", "TAIPEI CITY OPEN DATA"):
        check("fits: " + t, smooth_width(t, 7) <= R - L, True)
    shots = [sn for _, sn in previews()]
    r = shots[0]["cards"][0][1]["stop_r"]
    check("glyph rasters for the previews", (len(r[1]) >= MID_PX, all(len(x) == r[0] for x in r[1])), (True, True))
    for sn in shots + [v, vb, vd, a.view(None, 0.0, ""), a.view(None, 0.0, "HTTPError"),
                       dict(shots[0], hint=True), dict(shots[2], hint=True),
                       dict(vb, list=True, cards=tuple((i, b._card(cc, "min", 12, True)) for i, cc in
                                                       enumerate(resolve(SAMPLE_LINES, names)[:4])))]:
        render(sn)
    a.opts = dict(OPTS, stops=["999@不存在", "x"])
    err_view = a.view(a._fetch(), c.wall(), "")
    render(err_view)
    a.on_key("F11")
    render(a.view(a._fetch(), c.wall(), ""))
    render(dict(a.view(None, 0.0, ""), state="empty", ex=None))
    class UnitGdi:                                             # notes the lengths GDI is given and when it is flushed
        calls = []
        def CreateFontW(self, *a): return 0
        def SelectObject(self, dc, obj): pass
        def GetTextExtentPoint32W(self, dc, s, n, size): self.calls.append(n)
        def TextOutW(self, dc, x, y, s, n): self.calls.append(n)
        def GdiFlush(self): self.calls.append("flush")
    g = object.__new__(GdiText)
    g.g, g.dc, g.face, g.fonts = UnitGdi(), 0, "", {}
    g.bits = g.buf = ctypes.create_string_buffer(GdiText.WB * GdiText.HB * 4)
    g.width("A\U0001F600", 12); g.raster("A\U0001F600", 12)
    check("GDI gets UTF-16 units, then is flushed", g.g.calls, [3, 3, 3, "flush"])
    print("taipeibus sim:", "ok" if ok else "FAILED")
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
