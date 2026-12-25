"""ROG AZOTH II Next Meeting.

Your next meeting on the keyboard screen: title, start time, countdown and place (or "online"); while a meeting runs it
shows NOW with the time left, and it blinks in the last two minutes before a start. INS+ENTER lists today's events.
INS+DOWN hides titles and places.
Keys: hold INS (only INS chords are taken, normal typing is untouched; F12 is not taken):
  INS look further / next row   INS+ENTER today's list / back   INS+DOWN hide / show titles   INS+ESC quit
  Ctrl+Alt+Q or the store's stop button quit too. The three actions are the chord-only key names F13, F14 and F15.
Where the data comes from: up to three calendars that YOU enter on the store page: a private ICS address (Google
Calendar "secret address in iCal format", an Outlook published ICS link) or the path of a local .ics file. Fetched every
5 minutes over https only, at most 8 MB, read into memory only. The address is a secret: it is never drawn or logged.
Time zones use zoneinfo when Python has the data (Windows often has not), else the VTIMEZONE blocks of the file.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, bisect, calendar, datetime, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time
import unicodedata, urllib.error, urllib.request, zlib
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
APP = "nextmeeting"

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
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}       # chord-only names: the keyboard has no F13-F15, no real key is taken
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+ENTER": "F14", "INS+DOWN": "F15", "INS+BACKSPACE": None, "INS+1": None, "INS+2": None,
            "INS+3": None, "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None}
ACCENT, NOW_C, SOON_C = SYS_BLUE, SYS_GREEN, SYS_ORANGE
DEFAULTS = {"url1": "", "url2": "", "url3": "", "allday": True}
URL_KEYS = ("url1", "url2", "url3")
REFRESH_S, RETRY_S = 300, 60
OLD_S = 1800                          # data this long without a good refresh is marked OLD
MAX_BYTES = 8_000_000
SOON_S = 300                          # an upcoming meeting this close takes the page over from the one running
BLINK_S = 120
HORIZON_S = 31 * 86400
FETCH_S = 60                          # one download, from the request to its last byte
MAX_DAYS = 366                        # no occurrence is longer than this
MAX_PERIODS = 200_000                 # recurrence work for one calendar (periods walked, extra dates made)
MAX_OCC = 2000                        # occurrences kept of one calendar: the earliest
PEEK_MAX, PEEK_S, SEL_S, HINT_S, NOTE_S = 5, 20, 20, 9, 2.5
ROWS = 4
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

# ---------------------------------------------------------------- the PC's own time zone
class SystemZone:
    """Wall time of this PC <-> seconds since 1970, through the C library (it knows the PC's daylight saving)."""
    def to_epoch(self, dt):
        try:
            return time.mktime((dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second, 0, 0, -1))
        except (OverflowError, ValueError, OSError):          # Windows: years before 1970
            return float(calendar.timegm(dt.timetuple()) + time.timezone)
    def from_epoch(self, ts):
        t = time.localtime(ts)
        return datetime.datetime(t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, min(t.tm_sec, 59))

class FixedZone:
    """A zone a fixed number of hours from UTC (previews and checks, so they do not depend on the machine)."""
    def __init__(self, hours):
        self.off = hours * 3600
    def to_epoch(self, dt):
        return float(calendar.timegm(dt.timetuple()) - self.off)
    def from_epoch(self, ts):
        return datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=int(ts + self.off))

# ---------------------------------------------------------------- ICS text (RFC 5545)
LINE_RE = re.compile(r'([^":]*(?:"[^"]*"[^":]*)*):(.*)', re.S)
TIME_RE = re.compile(r"^(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)?(Z)?)?$")
DUR_RE = re.compile(r"^\+?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")
# host part of a meeting link (or a phrase calendars write as the place) -> the name shown
PROVIDERS = (("meet.google.com", "MEET"), ("zoom.us/", "ZOOM"), ("zoom.com/", "ZOOM"), ("zoom.com.cn/", "ZOOM"),
             ("teams.microsoft.com", "TEAMS"), ("teams.live.com", "TEAMS"), ("microsoft teams", "TEAMS"),
             ("webex.com", "WEBEX"), ("meeting.tencent.com", "TENCENT"), ("voovmeeting.com", "VOOV"),
             ("feishu.cn/", "FEISHU"), ("larksuite.com/", "LARK"), ("dingtalk.com/", "DINGTALK"),
             ("meet.jit.si", "JITSI"), ("whereby.com/", "WHEREBY"), ("discord.gg/", "DISCORD"),
             ("discord.com/", "DISCORD"), ("gotomeeting.com", "GOTOMEETING"), ("skype.com/", "SKYPE"))

def unfold(data):
    """Bytes of an .ics file -> logical lines. A line starting with a space or tab continues the one before; this is
    undone on the bytes, because a fold may split one UTF-8 character in two."""
    data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n").replace(b"\n ", b"").replace(b"\n\t", b"")
    return data.decode("utf-8", "replace").lstrip("\ufeff").split("\n")

def split_line(line):
    """"NAME;P=a;Q="b:c":value" -> ("NAME", {"P": "a", "Q": "b:c"}, "value"); ("", {}, "") when there is no colon."""
    m = LINE_RE.match(line)
    if not m:
        return "", {}, ""
    head, value = m.group(1), m.group(2)
    parts = head.split(";") if '"' not in head else re.findall(r'(?:"[^"]*"|[^;"])+', head)
    params = {}
    for p in parts[1:]:
        k, _, v = p.partition("=")
        params[k.strip().upper()] = v.strip().strip('"')
    return parts[0].strip().upper() if parts else "", params, value

def unescape(s):
    return re.sub(r"\\(.)", lambda m: " " if m.group(1) in "nN" else m.group(1), s)

def clean(s, limit=120):
    s = "".join(c if c >= " " and c != "\x7f" else " " for c in unescape(s))
    return " ".join(s.split())[:limit]

# a link ends at a space or separator, and at a closing bracket it did not open itself
URL_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://(?:[^\s;<>|()\uff0c\uff1b\u3001\uff08\uff09]|\([^\s()]*\))*")
TEAMS_RE = re.compile(r"microsoft teams(?:\s*meeting)?", re.I)
# what is left beside a link that only says what the link is
LINK_WORDS = {"zoom", "zoom meeting", "join zoom meeting", "google meet", "meet", "teams", "teams meeting", "webex",
              "cisco webex meeting", "online", "online meeting", "join", "link", "meeting link"}

def room_of(text):
    """The room named in a LOCATION: the text without its links and without the names of the online service."""
    linked = "://" in text
    rest = TEAMS_RE.sub("", URL_RE.sub("", text))
    rest = re.sub(r"[(\[<\uff08]\s*[)\]>\uff09]", "", rest)                     # brackets a link stood in
    parts = [p.strip(" \t,:/|-\u2013\u2014\uff0c\uff1a\u3001") for p in re.split(r"[;|\uff1b]", rest)]
    return "; ".join(p for p in parts if p and not (linked and p.lower() in LINK_WORDS))

def parse_time(value, params):
    """A DATE or DATE-TIME -> (kind, naive datetime, TZID): kind is "date" (all day), "utc", "zone" or "float"."""
    m = TIME_RE.match(value.strip())
    if not m:
        return None
    y, mo, d, h, mi, s, z = m.groups()
    try:
        dt = datetime.datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), min(int(s or 0), 59))
    except ValueError:
        return None
    if not 1600 <= dt.year <= 2200:                            # Outlook's VTIMEZONE starts in 1601
        return None
    if h is None:
        return ("date", dt, "")
    if z:
        return ("utc", dt, "")
    tzid = unescape(params.get("TZID", ""))                    # escaped or not, as the VTIMEZONE's own TZID
    return ("zone", dt, tzid) if tzid else ("float", dt, "")

def parse_times(value, params):
    """A comma separated list (EXDATE, RDATE); a PERIOD value counts by its start."""
    out = [parse_time(v.split("/")[0], params) for v in value.split(",")]
    return [t for t in out if t]

def parse_duration(v):
    m = DUR_RE.match(v.strip())
    if not m:
        return 0
    w, d, h, mi, s = (int(x or 0) for x in m.groups())
    return min(w * 604800 + d * 86400 + h * 3600 + mi * 60 + s, 366 * 86400)

def parse_offset(v):
    m = re.match(r"^([+-])(\d\d)(\d\d)(\d\d)?$", v.strip())
    if not m:
        return None
    sec = int(m.group(2)) * 3600 + int(m.group(3)) * 60 + int(m.group(4) or 0)
    return -sec if m.group(1) == "-" else sec

WEEKDAY = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}

def parse_rrule(v):
    """An RRULE -> dict, or None when it uses something this app cannot expand (then only DTSTART is shown)."""
    d = {}
    for part in v.strip().upper().split(";"):
        k, sep, val = part.partition("=")
        if sep:
            d[k.strip()] = val.strip()
    if d.get("FREQ") not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
        return None
    if any(k in d for k in ("BYWEEKNO", "BYYEARDAY", "BYHOUR", "BYMINUTE", "BYSECOND")):
        return None
    try:
        byday = []
        for item in filter(None, d.get("BYDAY", "").split(",")):
            nth = int(item[:-2] or 0)
            if not -53 <= nth <= 53:
                return None
            byday.append((nth, WEEKDAY[item[-2:]]))
        byday = list(dict.fromkeys(byday))                     # no list grows with repeated values
        nums = lambda key, lo, hi: sorted({n for n in (int(x) for x in d.get(key, "").split(",") if x)
                                           if lo <= n <= hi and n})
        r = dict(freq=d["FREQ"], interval=max(1, int(d.get("INTERVAL", "1"))),
                 count=int(d["COUNT"]) if "COUNT" in d else None, until=None, byday=byday,
                 bymonthday=nums("BYMONTHDAY", -31, 31), bymonth=nums("BYMONTH", 1, 12),
                 bysetpos=nums("BYSETPOS", -366, 366), wkst=WEEKDAY[d.get("WKST", "MO")])
    except (ValueError, KeyError):
        return None
    if r["freq"] == "YEARLY" and r["byday"] and not r["bymonth"]:
        return None                                            # "the 20th Monday of the year": not expanded
    if "UNTIL" in d:
        r["until"] = parse_time(d["UNTIL"], {})
    return r

def parse_ics(data):
    """An .ics file (bytes) -> {"events": [...], "zones": {TZID: [observance ...]}}. ValueError when it is not a whole
    calendar (a web page, or a download cut short)."""
    lines = unfold(data)
    heads = [ln.strip().upper() for ln in lines]
    if "BEGIN:VCALENDAR" not in heads[:50] or "END:VCALENDAR" not in heads:
        raise ValueError("not a calendar")
    events, zones, stack = [], {}, []
    ev = tz = ob = None
    for line in lines:
        name, params, value = split_line(line)
        if name == "BEGIN":
            comp = value.strip().upper()
            stack.append(comp)
            if comp == "VEVENT":
                ev = {"uid": "", "title": "", "where": "", "online": "", "start": None, "end": None, "dur": None,
                      "rrule": "", "exdate": [], "rdate": [], "rid": None, "future": False, "cancelled": False, "seq": 0}
            elif comp == "VTIMEZONE":
                tz = {"id": "", "obs": []}
            elif comp in ("STANDARD", "DAYLIGHT") and tz is not None:
                ob = {"start": None, "from": None, "to": None, "rrule": "", "rdate": []}
            continue
        if name == "END":
            comp = value.strip().upper()
            if comp == "VEVENT" and ev is not None:
                if ev["start"]:
                    events.append(ev)
                ev = None
            elif comp == "VTIMEZONE" and tz is not None:
                if tz["id"] and tz["obs"]:
                    zones[tz["id"]] = tz["obs"]
                tz = None
            elif comp in ("STANDARD", "DAYLIGHT") and ob is not None:
                if ob["start"] and ob["to"] is not None:
                    ob["from"] = ob["to"] if ob["from"] is None else ob["from"]
                    if tz is not None:
                        tz["obs"].append(ob)
                ob = None
            if comp in stack:
                del stack[len(stack) - 1 - stack[::-1].index(comp):]
            continue
        top = stack[-1] if stack else ""
        if top == "VEVENT" and ev is not None:                  # not inside a VALARM: that has its own SUMMARY etc.
            if name == "UID":
                ev["uid"] = value.strip()[:300]
            elif name == "SUMMARY":
                ev["title"] = clean(value)
            elif name in ("LOCATION", "DESCRIPTION", "URL", "X-GOOGLE-CONFERENCE", "X-MICROSOFT-SKYPETEAMSMEETINGURL"):
                text = clean(value, 20000)
                low = text.lower()
                found = next((label for host, label in PROVIDERS if host in low), "")
                if found and (not ev["online"] or name == "LOCATION"):
                    ev["online"] = found
                if name.startswith("X-") and not ev["online"] and value.strip():
                    ev["online"] = "ONLINE"
                if name == "LOCATION":
                    ev["where"] = room_of(text)[:60]
                    if "://" in low:
                        ev["online"] = ev["online"] or "ONLINE"
            elif name == "DTSTART":
                ev["start"] = parse_time(value, params)
            elif name == "DTEND":
                ev["end"] = parse_time(value, params)
            elif name == "DURATION":
                ev["dur"] = parse_duration(value)
            elif name == "RRULE":
                ev["rrule"] = value.strip()
            elif name == "EXDATE":
                ev["exdate"] += parse_times(value, params)
            elif name == "RDATE":
                ev["rdate"] += parse_times(value, params)
            elif name == "RECURRENCE-ID":
                ev["rid"] = parse_time(value, params)
                ev["future"] = params.get("RANGE", "").upper() == "THISANDFUTURE"
            elif name == "STATUS":
                ev["cancelled"] = value.strip().upper() == "CANCELLED"
            elif name == "SEQUENCE":
                ev["seq"] = int(value) if value.strip().isdigit() else 0
        elif top == "VTIMEZONE" and tz is not None and name == "TZID":
            tz["id"] = unescape(value.strip())                 # TEXT: "\\," is a comma
        elif top in ("STANDARD", "DAYLIGHT") and ob is not None:
            if name == "DTSTART":
                t = parse_time(value, {})
                ob["start"] = t[1] if t else None
            elif name == "TZOFFSETFROM":
                ob["from"] = parse_offset(value)
            elif name == "TZOFFSETTO":
                ob["to"] = parse_offset(value)
            elif name == "RRULE":
                ob["rrule"] = value.strip()
            elif name == "RDATE":
                ob["rdate"] += [t[1] for t in parse_times(value, {})]
    return {"events": events, "zones": zones}

# ---------------------------------------------------------------- recurrence
def month_days(y, m, rule, default_day):
    """The days of one month a rule picks (before BYSETPOS)."""
    first_wd, n = calendar.monthrange(y, m)
    days = None
    if rule["bymonthday"]:
        days = {d if d > 0 else n + d + 1 for d in rule["bymonthday"]}
        days = {d for d in days if 1 <= d <= n}
    if rule["byday"]:
        picked = set()
        for nth, wd in rule["byday"]:
            all_wd = list(range(1 + (wd - first_wd) % 7, n + 1, 7))
            if nth == 0:
                picked.update(all_wd)
            elif -len(all_wd) <= nth <= len(all_wd):
                picked.add(all_wd[nth - 1 if nth > 0 else nth])
        days = picked if days is None else days & picked
    if days is None:
        days = {default_day} if default_day <= n else set()    # "the 31st": months without one are skipped
    return sorted(days)

def period_start(rule, start, k):
    """The first day of the k-th period: nothing in that period or any later one is earlier."""
    step, freq = k * rule["interval"], rule["freq"]
    if freq == "DAILY":
        return start + datetime.timedelta(days=step)
    if freq == "WEEKLY":
        return start - datetime.timedelta(days=(start.weekday() - rule["wkst"]) % 7) + datetime.timedelta(days=7 * step)
    if freq == "MONTHLY":
        y, m = divmod(start.year * 12 + start.month - 1 + step, 12)
        return datetime.date(y, m + 1, 1)
    return datetime.date(start.year + step, 1, 1)

def period_dates(rule, start, k):
    """The dates of the k-th period (day, week, month or year, INTERVAL apart) of a rule that started on `start`."""
    step, freq = k * rule["interval"], rule["freq"]
    if freq == "DAILY":
        d = period_start(rule, start, k)
        ok = (not rule["bymonth"] or d.month in rule["bymonth"]) and \
             (not rule["byday"] or d.weekday() in [w for _, w in rule["byday"]]) and \
             (not rule["bymonthday"] or d.day in rule["bymonthday"]
              or d.day - calendar.monthrange(d.year, d.month)[1] - 1 in rule["bymonthday"])
        out = [d] if ok else []
    elif freq == "WEEKLY":
        wkst, week = rule["wkst"], period_start(rule, start, k)
        wds = [w for _, w in rule["byday"]] or [start.weekday()]
        out = sorted({week + datetime.timedelta(days=(w - wkst) % 7) for w in wds})
        if rule["bymonth"]:
            out = [d for d in out if d.month in rule["bymonth"]]
    elif freq == "MONTHLY":
        y, m = divmod(start.year * 12 + start.month - 1 + step, 12)
        if rule["bymonth"] and m + 1 not in rule["bymonth"]:
            return []
        out = [datetime.date(y, m + 1, d) for d in month_days(y, m + 1, rule, start.day)]
    else:
        y = start.year + step
        months = rule["bymonth"] or (range(1, 13) if rule["bymonthday"] else [start.month])
        out = [datetime.date(y, m, d) for m in sorted(months) for d in month_days(y, m, rule, start.day)]
    if rule["bysetpos"] and out:
        n = len(out)
        out = sorted({out[p - 1 if p > 0 else p] for p in rule["bysetpos"] if -n <= p <= n})
    return out

class Budget:
    """The recurrence work one calendar may still cost: shared by all its series, so a broken feed cannot run on."""
    def __init__(self, left=MAX_PERIODS):
        self.left = left

def rule_dates(start, rule, first, last, budget=None):
    """Dates of a recurring event between `first` and `last` (both included), in order. `start` (DTSTART) is always the
    first instance and COUNT counts from it. UNTIL is checked by the caller, which knows the time zone."""
    budget = budget or Budget()
    count = rule["count"]
    if count is not None and count < 1:
        return
    n = 1
    if first <= start <= last:
        yield start
    k = 0
    if count is None and first > start:                        # no COUNT: jump close to the window
        span = {"DAILY": (first - start).days, "WEEKLY": (first - start).days // 7,
                "MONTHLY": (first.year - start.year) * 12 + first.month - start.month,
                "YEARLY": first.year - start.year}[rule["freq"]]
        k = max(0, span // rule["interval"] - 1)
    cost = 1 + len(rule["bysetpos"]) // 16
    for k in range(k, k + 40000):                              # bounded: a rule that never matches must end
        if budget.left <= 0:
            return
        try:
            if period_start(rule, start, k) > last:
                return
            dates = period_dates(rule, start, k)
        except (OverflowError, ValueError):
            return
        budget.left -= cost + max(0, len(dates) - 1)
        for d in dates:
            if d <= start:
                continue
            if d > last or (count is not None and n >= count):
                return
            n += 1
            if d >= first:
                yield d

# ---------------------------------------------------------------- time zones
class Zones:
    """Times of one calendar -> seconds since 1970: zoneinfo when it has the zone, else the file's VTIMEZONE, else
    the PC's own zone (the event is then marked: its time may be off)."""
    def __init__(self, vtz, local, use_zoneinfo=True):
        self.vtz, self.local, self.use, self.cache = vtz, local, use_zoneinfo, {}
    def zoneinfo(self, tzid):
        if tzid not in self.cache:
            z = None
            if self.use:
                try:
                    import zoneinfo
                    z = zoneinfo.ZoneInfo(tzid.lstrip("/"))
                except Exception:                              # no tzdata (usual on Windows) or not an IANA name
                    z = None
            self.cache[tzid] = z
        return self.cache[tzid]
    def known(self, t):
        return t[0] != "zone" or t[2] in self.vtz or self.zoneinfo(t[2]) is not None
    def epoch(self, t):
        kind, dt, tzid = t
        if kind == "utc":
            return float(calendar.timegm(dt.timetuple()))
        if kind == "zone":
            z = self.zoneinfo(tzid)
            if z is not None:
                return dt.replace(tzinfo=z).timestamp()
            off = vtz_offset(self.vtz.get(tzid) or [], dt)
            if off is not None:
                return float(calendar.timegm(dt.timetuple()) - off)
        return float(self.local.to_epoch(dt))

def onsets(ob, dt):
    """The moments (wall time before the change) an observance starts, near `dt`."""
    start = ob["start"]
    rule = parse_rrule(ob["rrule"]) if ob["rrule"] else None
    if rule is None or rule["freq"] != "YEARLY":
        return [start] + ob["rdate"]
    until = rule["until"]
    years = {dt.year, dt.year - 1}
    if until:
        years |= {until[1].year, until[1].year - 1}
    out = [start]
    for y in years:
        if y < start.year:
            continue
        for d in period_dates(dict(rule, interval=1), start.date(), y - start.year):
            onset = datetime.datetime.combine(d, start.time())
            if onset < start:
                continue
            if until and (onset - datetime.timedelta(seconds=ob["from"]) if until[0] == "utc" else onset) > until[1]:
                continue
            out.append(onset)
    return out

def vtz_offset(observances, dt):
    """Seconds east of UTC at the wall time `dt` according to VTIMEZONE observances, or None without any. A time the
    clocks skip keeps the old offset and a repeated time means the first one, as RFC 5545 says."""
    best, first = None, None
    for ob in observances:
        for onset in onsets(ob, dt):
            if onset + datetime.timedelta(seconds=max(0, ob["to"] - ob["from"])) <= dt and (best is None or onset > best[0]):
                best = (onset, ob["to"])
        if first is None or ob["start"] < first["start"]:
            first = ob
    if best:
        return best[1]
    return first["from"] if first else None

# ---------------------------------------------------------------- events -> occurrences
def match_key(t, zones):
    return ("d", t[1].date()) if t[0] == "date" else ("t", int(zones.epoch(t)))

def length_of(ev, zones):
    """All-day events: days (at least 1). Others: seconds. Never more than MAX_DAYS, whatever DTEND says."""
    start, end = ev["start"], ev["end"]
    if start[0] == "date":
        days = (end[1].date() - start[1].date()).days if end else (ev["dur"] or 0) // 86400
        return min(MAX_DAYS, max(1, days))
    if end:
        return min(MAX_DAYS * 86400, max(0, int(zones.epoch(end) - zones.epoch(start))))
    return ev["dur"] or 0

def instance(ev, t, length, zones, title="", where="", online=""):
    """One occurrence of `ev` starting at time value `t`."""
    allday = t[0] == "date"
    if allday:
        day = t[1]
        start = float(zones.local.to_epoch(day))
        end = float(zones.local.to_epoch(day + datetime.timedelta(days=length)))
    else:
        start = zones.epoch(t)
        end = start + length
    return dict(start=int(start), end=int(end), allday=allday, title=ev["title"] or title, where=ev["where"] or where,
                online=ev["online"] or online, tzq=not zones.known(t))

def cheap_first(group):
    """The order series are expanded in: a series with COUNT is walked from its start (the older, the dearer), the
    others jump to the window, so a broken old series cannot use up the budget of the rest."""
    for ev in group:
        if ev["rrule"]:
            return (2, -ev["start"][1].toordinal()) if "COUNT=" in ev["rrule"].upper() else (1, 0)
    return (0, 0)

def expand(cal, local, lo, hi, use_zoneinfo=True, budget=None):
    """Occurrences of a parsed calendar that overlap [lo, hi) (seconds since 1970), sorted by start; at most MAX_OCC
    of them (the earliest)."""
    zones = Zones(cal["zones"], local, use_zoneinfo)
    budget = budget or Budget()
    groups = {}
    for i, ev in enumerate(cal["events"]):
        groups.setdefault(ev["uid"] or "#%d" % i, []).append(ev)
    out = []
    order = lambda o: (o["start"], o["end"], o["title"])
    def add(o):
        if o["start"] < hi and (o["end"] > lo or o["start"] >= lo):
            out.append(o)
            if len(out) >= 2 * MAX_OCC:
                out.sort(key=order)
                del out[MAX_OCC:]
    for group in sorted(groups.values(), key=cheap_first):
        try:
            expand_group(group, zones, lo, hi, add, budget)
        except Exception:                                      # one broken event must not take the calendar with it
            continue
    out.sort(key=order)
    return out[:MAX_OCC]

def wall_in(t, like, zones):
    """The wall time of time value `t` as the zone of time value `like` counts it."""
    if t[0] == "date" or like[0] == "date" or (t[0], t[2]) == (like[0], like[2]):
        return t[1]
    utc = datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=int(zones.epoch(t)))
    offset = calendar.timegm(utc.timetuple()) - zones.epoch((like[0], utc, like[2]))
    return utc + datetime.timedelta(seconds=int(offset))

def moved_to(t, ov, rid, zones):
    """Where the instance at `t` goes under a THISANDFUTURE override: as far from the override's start as it was from
    the instance the override names (`rid`: that one's wall time, in the series' zone)."""
    s = ov["start"]
    if s[0] == "date":
        return ("date", s[1] + datetime.timedelta(days=(t[1].date() - rid.date()).days), "")
    if s[0] == "utc" and t[0] == "zone":                       # count in the series' zone: its clock changes
        return (t[0], t[1] + (wall_in(s, t, zones) - rid), t[2])
    return (s[0], s[1] + (t[1] - rid), s[2])

def expand_group(group, zones, lo, hi, add, budget):
    """All VEVENTs with one UID: the series itself, and the instances that were moved, changed or cancelled
    (RECURRENCE-ID; with RANGE=THISANDFUTURE also every later one). Of two versions of the same one, the higher
    SEQUENCE wins."""
    master, moved = None, {}
    for ev in group:
        if ev["rid"] is None:
            if master is None or ev["seq"] >= master["seq"]:
                master = ev
        else:
            key = match_key(ev["rid"], zones)
            if key not in moved or ev["seq"] >= moved[key]["seq"]:
                moved[key] = ev
    if master is not None and not master["cancelled"]:
        start = master["start"]
        allday = start[0] == "date"
        length = length_of(master, zones)
        gone = set(moved) | {match_key(t, zones) for t in master["exdate"]}
        days = lambda ev, n: n if ev["start"][0] == "date" else n // 86400 + 1
        days_long = days(master, length)
        later, early, late = [], 0, 0                          # THISANDFUTURE overrides, how far they move instances
        for ev in moved.values():
            if ev["future"]:
                rid = wall_in(ev["rid"], start, zones)
                same = (ev["start"][0] == "date") == allday
                size = length_of(ev, zones) if ev["end"] or ev["dur"] is not None or not same else length
                later.append((rid, ev, size))
                shift = (ev["start"][1] - rid).days
                early, late = max(early, min(MAX_DAYS, -shift + 1)), max(late, min(MAX_DAYS, shift + 1))
                days_long = max(days_long, days(ev, size))
        later.sort(key=lambda x: x[0])
        rids = [x[0] for x in later]
        first = zones.local.from_epoch(lo).date() - datetime.timedelta(days=days_long + 2 + late)
        last = zones.local.from_epoch(hi).date() + datetime.timedelta(days=2 + early)
        rule = parse_rrule(master["rrule"]) if master["rrule"] else None
        times = []
        if rule is None:
            times.append(start)
        else:
            until = rule["until"]
            for d in rule_dates(start[1].date(), rule, first, last, budget):
                t = (start[0], datetime.datetime.combine(d, start[1].time()), start[2])
                if until is not None and d != start[1].date():
                    if until[0] == "date" or allday:
                        if d > until[1].date():
                            break
                    elif until[0] == "utc":
                        if zones.epoch(t) > zones.epoch(until):
                            break
                    elif t[1] > until[1]:
                        break
                times.append(t)
        times += master["rdate"]
        seen = set()
        for t in times:
            key = match_key(t, zones)
            if key in gone or key in seen or (not allday and ("d", t[1].date()) in gone):
                continue
            seen.add(key)
            i = bisect.bisect_right(rids, wall_in(t, start, zones)) if later else 0
            if not i:
                add(instance(master, t, length, zones))
                continue
            rid, ev, size = later[i - 1]
            if not ev["cancelled"]:
                add(instance(ev, moved_to(t, ev, rid, zones), size, zones, master["title"], master["where"],
                             master["online"]))
    base = master or {"title": "", "where": "", "online": ""}
    for ev in moved.values():
        if not ev["cancelled"]:
            add(instance(ev, ev["start"], length_of(ev, zones), zones, base["title"], base["where"], base["online"]))

# ---------------------------------------------------------------- fetching
class FetchError(Exception):
    """Carries only a short code for the screen: never the address (it is a secret)."""

def source_of(text):
    """One option value -> ("url", https address), ("file", path), ("bad", why) or None when empty."""
    s = (text if isinstance(text, str) else "").strip().strip('"').strip()
    if not s:
        return None
    low = s.lower()
    if low.startswith("webcal://"):
        return ("url", "https://" + s[9:])
    if low.startswith("https://"):
        return ("url", s)
    if "://" in s:
        return ("bad", "HTTPS ONLY")
    if not low.endswith(".ics"):
        return ("bad", "NOT ICS")
    return ("file", os.path.expanduser(os.path.expandvars(s)))

class HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise FetchError("HTTPS ONLY")
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def download(url, opener, limit, deadline, clock):
    """The body of an https answer, read piece by piece: at most limit + 1 bytes, nothing after the deadline."""
    req = urllib.request.Request(url, headers={"User-Agent": "azoth-%s" % APP, "Accept": "text/calendar"})
    opener = opener or urllib.request.build_opener(HttpsOnly)
    parts, size = [], 0
    with opener.open(req, timeout=20) as r:                    # 20 s for each socket operation
        while size <= limit:
            if clock() > deadline:
                raise FetchError("TOO SLOW")
            piece = r.read1(min(65536, limit + 1 - size))
            if not piece:
                if getattr(r, "length", None):                 # closed before Content-Length
                    raise FetchError("OFFLINE")
                break
            parts.append(piece)
            size += len(piece)
    return b"".join(parts)

def fetch_source(kind, value, opener=None, limit=MAX_BYTES, total=FETCH_S, clock=time.monotonic):
    """The bytes of one calendar. Raises FetchError with a short code; no exception text ever leaves (it may hold the
    address). A download is given up after `total` seconds, also while the server is still dribbling its headers: it
    runs on a thread of its own, so the other calendars are not held up."""
    try:
        if kind == "bad":
            raise FetchError(value)
        if kind == "file":
            with open(value, "rb") as f:
                data = f.read(limit + 1)
        else:
            got, deadline = [], clock() + total
            def work():
                try:
                    got.append((download(value, opener, limit, deadline, clock), None))
                except BaseException as e:
                    got.append((None, e))
            worker = threading.Thread(target=work, daemon=True)
            worker.start()
            worker.join(total)
            if not got:
                raise FetchError("TOO SLOW")
            data, error = got[0]
            if error is not None:
                raise error
    except FetchError:
        raise
    except urllib.error.HTTPError as e:
        raise FetchError("HTTP %d" % e.code) from None
    except FileNotFoundError:
        raise FetchError("NO FILE") from None
    except Exception:
        raise FetchError("CANNOT READ" if kind == "file" else "OFFLINE") from None
    if len(data) > limit:
        raise FetchError("TOO LARGE")
    return data

class Source:
    def __init__(self, number, spec):
        self.number, self.spec = number, spec
        self.cal, self.at, self.err, self.fails, self.next = None, 0.0, "", 0, 0.0

# ---------------------------------------------------------------- text (Latin with the kit typeface, others with GDI)
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")
ELLIPSIS = chr(0x2026)

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def needs_font(s):
    """True when the text has letters the kit typeface cannot show even without accents (Chinese, kana, Hangul ...)."""
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

def face_for(s):
    if any(0xAC00 <= ord(c) <= 0xD7A3 or 0x1100 <= ord(c) <= 0x11FF or 0x3130 <= ord(c) <= 0x318F for c in s):
        return "Malgun Gothic"
    return "Microsoft JhengHei"

def utf16_len(s):
    """The length Windows counts: an emoji or a rare CJK letter is two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with the kit typeface (as in Now Playing)."""
    WB, HB = 256, 28
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")                         # our own instance: argtypes stay ours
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
    def _use(self, s, px):
        key = (face_for(s), px)
        if key not in self.fonts:                              # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[key] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, key[0])
        self.g.SelectObject(self.dc, self.fonts[key])
    def width(self, s, px):
        self._use(s, px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(s, px)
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
    except Exception:                                          # not Windows, or GDI refused: the kit typeface
        return None

def wrap_chars(measure, text, width, maxlines):
    """Lines of at most `width` pixels, broken character by character (CJK has no spaces); ellipsis when cut."""
    lines, cur = [], ""
    for ch in text:
        if cur and measure(cur + ch) > width:
            lines.append(cur.rstrip())
            cur = "" if ch == " " else ch
            if len(lines) == maxlines:
                break
        else:
            cur += ch
    else:
        if cur.strip():
            lines.append(cur.rstrip())
        return lines
    last = lines[-1]
    while last and measure(last + ELLIPSIS) > width:
        last = last[:-1]
    lines[-1] = last + ELLIPSIS
    return lines

def trim(s, width, size, weight=0.15):
    """The text cut short (with ..) so that it is at most `width` pixels wide in the kit typeface."""
    if smooth_width(s, size, weight) <= width:
        return s
    while s and smooth_width(s + "..", size, weight) > width:
        s = s[:-1]
    return s.rstrip() + ".."

def wrap_words(s, width, size, maxlines):
    words, lines, cur = s.split(), [], ""
    for i, w in enumerate(words):
        cand = (cur + " " + w).strip()
        if smooth_width(cand, size) <= width or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
            if len(lines) == maxlines - 1:
                cur = " ".join(words[i:])
                break
    lines.append(cur)
    return [trim(ln, width, size) for ln in lines[:maxlines]]

# ---------------------------------------------------------------- words for times
def hhmm(local, ts):
    return local.from_epoch(ts).strftime("%H:%M")

def countdown(sec):
    """What is left until a start: "M:SS" inside two minutes, then whole minutes (rounded up), hours, days."""
    sec = max(0, int(math.ceil(sec)))
    if sec < BLINK_S:
        return "%d:%02d" % (sec // 60, sec % 60)
    mins = (sec + 59) // 60
    if mins < 60:
        return "%d MIN" % mins
    if mins < 24 * 60:
        return "%dH %02dM" % (mins // 60, mins % 60)
    return "%dD %dH" % (mins // 1440, mins % 1440 // 60)

def day_word(local, ts, now):
    """"" today, "TOMORROW", else "MON 28"."""
    d, today = local.from_epoch(ts).date(), local.from_epoch(now).date()
    if d == today:
        return ""
    if d == today + datetime.timedelta(days=1):
        return "TOMORROW"
    return "%s %d" % (DAYS[d.weekday()], d.day)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, now=time.time, mono=time.monotonic, persist=True, local=None, options=None, fetch=None, text=None):
        """now: wall clock; mono: timers; local: the PC's zone; options() -> the store page's answers; fetch(kind,
        value) -> calendar bytes; text: a GdiText-like object (None: made on Windows when first needed)."""
        self.now, self.mono, self.persist = now, mono, persist
        self.local = local or SystemZone()
        self.options = options or ((lambda: load_options(DEFAULTS)) if persist else (lambda: dict(DEFAULTS)))
        self.fetch = fetch or fetch_source
        self.text, self.text_ready, self.cache = text, text is not None, {}
        self.lock, self.stopping, self.wake, self.thread = threading.Lock(), threading.Event(), threading.Event(), None
        self.sources, self.version, self.allday, self.looked = [], 0, True, False
        saved = load_settings({"list": False, "private": False}) if persist else {"list": False, "private": False}
        self.view_list, self.private = saved["list"], saved["private"]
        self.occ, self.occ_key, self.shown = [], None, False    # occurrences; shown: they include read data
        t = mono()
        self.peek, self.peek_until, self.sel, self.sel_until = 0, 0.0, 0, 0.0
        self.hint_until, self.hint_from, self.note, self.note_until = t + HINT_S, t, "", 0.0
    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
    def stop(self):
        self.stopping.set()
        self.wake.set()
    def _run(self):
        while not self.stopping.is_set():
            try:
                self.tick()
            except Exception:                                  # never a traceback: it could show an address
                pass
            self.wake.wait(3.0)
            self.wake.clear()
    def tick(self):
        """Take over changed options, fetch every calendar that is due and work out the occurrences."""
        opts = self.options()
        specs = [(i + 1, source_of(opts.get(k, ""))) for i, k in enumerate(URL_KEYS)]
        specs = [(n, s) for n, s in specs if s]
        with self.lock:
            if [(s.number, s.spec) for s in self.sources] != specs:
                old = {(s.number, s.spec): s for s in self.sources}
                self.sources = [old.get(k) or Source(*k) for k in specs]
                self.version += 1
            self.allday, self.looked = bool(opts.get("allday", True)), True
            todo = [s for s in self.sources if self.mono() >= s.next]
        self.refresh()                                         # other calendars, a new day, ten minutes
        for src in todo:
            if self.stopping.is_set():
                return
            self.load(src)
            self.refresh()                                     # a slow next calendar does not hold this one back
    def load(self, src):
        cal, err = None, ""
        try:
            cal = parse_ics(self.fetch(*src.spec))
        except FetchError as e:
            err = str(e)
        except ValueError:
            err = "NOT A CALENDAR"
        except Exception:
            err = "ERROR"
        with self.lock:
            now = self.mono()
            if cal is not None:
                src.cal, src.at, src.err, src.fails, src.next = cal, now, "", 0, now + REFRESH_S
            else:
                src.err, src.fails = err, src.fails + 1
                src.next = now + min(REFRESH_S, RETRY_S * 2 ** min(src.fails - 1, 4))
            self.version += 1
    # ---- what there is
    def refresh(self):
        """Occurrences of all calendars from today on, worked out again when a calendar, the day or ten minutes change.
        On the background thread only: the main loop reads the last result (self.occ) and never waits for this."""
        now = self.now()
        today = self.local.from_epoch(now).date()
        with self.lock:
            key = (self.version, today, int(now // 600))
            cals = [s.cal for s in self.sources if s.cal is not None]
        if key == self.occ_key:
            return
        lo = self.local.to_epoch(datetime.datetime.combine(today, datetime.time()))
        out, seen = [], set()
        for cal in cals:
            for o in expand(cal, self.local, lo, now + HORIZON_S):
                k = (o["title"], o["start"], o["end"])
                if k not in seen:                              # the same meeting invited into two calendars
                    seen.add(k)
                    out.append(o)
        out.sort(key=lambda o: (o["start"], o["end"], o["title"]))
        self.occ, self.occ_key, self.shown = out, key, bool(cals)
    def meetings(self, now):
        """(meetings running now, the latest started first; meetings still to come). All-day ones are not meetings."""
        timed = [o for o in self.occ if not o["allday"] and o["end"] - o["start"] < 86400]
        running = sorted((o for o in timed if o["start"] <= now < o["end"]), key=lambda o: (-o["start"], o["end"]))
        return running, [o for o in timed if o["start"] > now]
    def today_list(self, now):
        today = self.local.from_epoch(now).date()
        lo = self.local.to_epoch(datetime.datetime.combine(today, datetime.time()))
        hi = self.local.to_epoch(datetime.datetime.combine(today + datetime.timedelta(days=1), datetime.time()))
        rows = [o for o in self.occ if o["start"] < hi and (o["end"] > lo or o["start"] >= lo)]
        rows = [o for o in rows if self.allday or not o["allday"]]
        return sorted(rows, key=lambda o: (not o["allday"], o["start"], o["end"]))
    @staticmethod
    def auto_row(rows, now):
        for i, o in enumerate(rows):
            if not o["allday"] and o["end"] > now:
                return i
        return max(0, len(rows) - 1)
    # ---- keys
    def on_key(self, key):
        t, now = self.mono(), self.now()
        if key == "F13":
            if self.view_list:
                rows = self.today_list(now)
                if rows:
                    cur = self.sel if t < self.sel_until else self.auto_row(rows, now)
                    self.sel, self.sel_until = (cur + 1) % len(rows), t + SEL_S
            else:
                running, coming = self.meetings(now)
                auto_next = bool(coming) and (not running or coming[0]["start"] - now <= SOON_S)
                more = min(PEEK_MAX, len(coming) - (1 if auto_next else 0))
                self.peek = ((self.peek if t < self.peek_until else 0) + 1) % (more + 1) if more > 0 else 0
                self.peek_until = t + PEEK_S
        elif key == "F14":
            self.view_list, self.peek, self.sel_until = not self.view_list, 0, 0.0
            self._save()
        elif key == "F15":
            self.private = not self.private
            self.note, self.note_until = ("TITLES HIDDEN" if self.private else "TITLES SHOWN"), t + NOTE_S
            self._save()
        else:
            return
        self.hint_until = 0.0
    def _save(self):
        if self.persist:
            save_settings({"list": self.view_list, "private": self.private})
    # ---- what to show
    def _raster(self, s, px):
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 300:
                self.cache.clear()
            self.cache[key] = self.text.raster(s, px)
        return self.cache[key]
    def lines(self, s, px, size, width, maxlines):
        """Text as drawable lines: ("R", w, rows, px) through the Windows font when the kit typeface lacks its letters,
        else ("S", text, size) in capitals."""
        if not s:
            return []
        if needs_font(s):
            if not self.text_ready:
                self.text, self.text_ready = windows_text(), True
            if self.text is not None:
                try:
                    return [("R",) + self._raster(ln, px) + (px,)
                            for ln in wrap_chars(lambda t: self.text.width(t, px), s, width, maxlines)]
                except Exception:
                    self.text = None                           # GDI failed: the kit typeface from now on
        a = ascii_only(s)
        if not a:
            return [("S", "?", size)]
        if maxlines == 1:
            return [("S", trim(a, width, size), size)]
        if smooth_width(a, size) <= width:
            return [("S", a, size)]
        small = max(7, size - 1)
        return [("S", ln, small) for ln in wrap_words(a, width, small, maxlines)]
    def title_of(self, o, px, size, width, maxlines):
        return self.lines("PRIVATE" if self.private else o["title"] or "NO TITLE", px, size, width, maxlines)
    def place_of(self, o, width):
        """The place line: the room, or "ONLINE" with the service."""
        online = o["online"]
        label = "ONLINE" if online == "ONLINE" else "ONLINE: " + online if online else ""
        if o["where"] and not self.private:
            return self.lines(o["where"] + ("  + ONLINE" if online else ""), 11, 7, width, 1)
        return self.lines(label, 11, 7, width, 1)
    def problem(self, t):
        """The footer's word about a calendar that fails, or ""; old = the data shown may be out of date."""
        with self.lock:
            bad = [s for s in self.sources if s.err]
            old = any(s.cal is not None and t - s.at > OLD_S for s in self.sources)
            return ("CAL %d: %s" % (bad[0].number, bad[0].err) if bad else ""), old
    def snapshot(self):
        now, t = self.now(), self.mono()
        with self.lock:
            sources = list(self.sources)
        hint = int((t - self.hint_from) // 3) % 3 if t < self.hint_until else -1
        s = dict(view="list" if self.view_list else "main", state="", hint=hint,
                 note=self.note if t < self.note_until else "", clock=hhmm(self.local, now), problem="", old=False)
        if not sources:
            s["state"] = "setup" if self.looked else "loading"    # looked: the options have been read once
            return s
        s["problem"], s["old"] = self.problem(t)
        if all(src.cal is None for src in sources):
            s["state"] = "error" if all(src.err for src in sources) else "loading"
            return s
        if not self.shown:                                     # read, its occurrences not worked out yet
            s["state"] = "loading"
            return s
        if self.view_list:
            return self.list_page(s, now, t)
        return self.main_page(s, now, t)
    def main_page(self, s, now, t):
        running, coming = self.meetings(now)
        if t >= self.peek_until:
            self.peek = 0
        auto_next = bool(coming) and (not running or coming[0]["start"] - now <= SOON_S)
        width = R - L + 1
        if self.peek and coming:
            i = min(self.peek - (0 if auto_next else 1), len(coming) - 1)
            o, state = coming[i], "next"
        elif auto_next:
            o, state = coming[0], "next"
        elif running:
            o, state = running[0], "now"
        else:
            later = [o for o in self.occ if o["allday"] and o["start"] > now]
            s.update(state="none", allday=self.lines("PRIVATE" if self.private else later[0]["title"], 12, 8, width, 1)
                     if later else [], allday_day=day_word(self.local, later[0]["start"], now) if later else "")
            return s
        s.update(state=state, title=self.title_of(o, 13, 10, width, 2), place=self.place_of(o, width), tzq=o["tzq"],
                 peek=self.peek)
        if state == "next":
            left = o["start"] - now
            urgent = left <= BLINK_S
            s.update(left=countdown(left), at=hhmm(self.local, o["start"]), day=day_word(self.local, o["start"], now),
                     urgent=urgent, flash=urgent and int(now) % 2 == 0, busy=bool(running))
        else:
            left = o["end"] - now
            after = coming[0] if coming else None
            s.update(left=countdown(left), until=hhmm(self.local, o["end"]),
                     frac=round(max(0.0, min(1.0, (now - o["start"]) / max(1, o["end"] - o["start"]))), 2),
                     after=hhmm(self.local, after["start"]) if after and not day_word(self.local, after["start"], now) else "")
        return s
    def list_page(self, s, now, t):
        rows = self.today_list(now)
        d = self.local.from_epoch(now).date()
        s.update(state="list", date="%s %d" % (DAYS[d.weekday()], d.day), total=len(rows), rows=[], sel=0, detail=[])
        if not rows:
            return s
        sel = min(self.sel, len(rows) - 1) if t < self.sel_until else self.auto_row(rows, now)
        page = sel // ROWS * ROWS
        for o in rows[page:page + ROWS]:
            when = "ALL" if o["allday"] else hhmm(self.local, max(o["start"], self.local.to_epoch(
                datetime.datetime.combine(d, datetime.time()))))
            kind = "allday" if o["allday"] else "past" if o["end"] <= now else "now" if o["start"] <= now else "next"
            s["rows"].append((when, kind, self.title_of(o, 12, 8, R - L - 30, 1)))
        o = rows[sel]
        if o["allday"]:
            detail = "ALL DAY"
        else:
            online = o["online"] if o["online"] != "ONLINE" else ""
            place = online or ("ONLINE" if o["online"] else ascii_only("" if self.private else o["where"]))
            detail = trim(("TO %s  %s" % (hhmm(self.local, o["end"]), place)).strip(), R - L + 1, 7)
        s.update(sel=sel - page, index=sel + 1, detail=detail, tzq=o["tzq"])
        return s

# ---------------------------------------------------------------- drawing
def blit(cv, w, rows, x, y, color):
    """Draw a raster (rows of coverage digits) at x, y; columns right of the safe area are left out."""
    lim = X1 + 1 - x
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

def draw_line(cv, item, x, y, color, weight=0.15, centre=False):
    """One line from App.lines(): a raster at (x, y - 2) (its glyphs sit lower in their box), or kit text at (x, y)."""
    if item[0] == "R":
        blit(cv, item[1], item[2], max(X0, int(CX - item[1] / 2)) if centre else x, y - 2, color)
    elif centre:
        csmooth(cv, item[1], y, item[2], color, weight)
    else:
        draw_smooth(cv, item[1], x, y, item[2], color, weight)

def line_h(item):
    return item[3] + 2 if item[0] == "R" else item[2] + 4

def hint_text(s):
    """One action at a time (the three phases of the hint): two would not fit the width."""
    listing = s["view"] == "list"
    words = (("F13", "NEXT ROW" if listing else "LOOK AHEAD"), ("F14", "BACK" if listing else "TODAY'S LIST"),
             ("F15", "HIDE TITLES"))
    key, what = words[s["hint"] % 3]
    return "%s  %s" % (ins_label(key, INS_KEYS), what)

def bottom(cv, s, caption="", color=GRAY1):
    """The bottom line: what a key just did, the key hint, a failing calendar, else the page's caption."""
    if s["note"]:
        footer(cv, s["note"], LABEL)
    elif s["hint"] >= 0:
        footer(cv, hint_text(s), GRAY1)
    elif s["problem"]:
        footer(cv, trim(s["problem"], R - L + 1, 7), SYS_ORANGE)
    elif caption:
        footer(cv, caption, color)

def message(cv, s, title, color, lines):
    header(cv, "MEETINGS", ACCENT, s["clock"])
    csmooth(cv, title, 24, fit_size(title, R - L, (11, 10, 9, 8), 0.17), color, 0.17)
    for i, text in enumerate(lines):
        csmooth(cv, text, 43 + i * 12, fit_size(text, R - L, (8, 7)), LABEL2)
    bottom(cv, s)

def render(s):
    cv = Canvas()
    st = s["state"]
    right, rc = ("OLD", SYS_ORANGE) if s["old"] else (s["clock"], LABEL2)
    if st == "setup":
        message(cv, s, "NO CALENDAR", LABEL, ["ADD YOUR ICS ADDRESS", "ON THE STORE PAGE"])
    elif st == "loading":
        message(cv, s, "LOADING", LABEL2, ["READING CALENDAR"])
    elif st == "error":
        code = s["problem"].partition(": ")[2] or "ERROR"
        message(cv, s, "NO DATA", SYS_ORANGE, [code, "CHECK THE ADDRESS" if code != "OFFLINE" else "WILL TRY AGAIN"])
    elif st == "none":
        header(cv, "MEETINGS", ACCENT, right, rc)
        cv.ring(CX, 32, 13, 2.0, NOW_C)
        cv.polyline([(CX - 6, 32), (CX - 2, 36), (CX + 6, 28)], 2.0, NOW_C)
        csmooth(cv, "NO MEETINGS AHEAD", 51, 8, LABEL, 0.16)
        if s["allday"]:
            csmooth(cv, "%s ALL DAY" % (s["allday_day"] or "TODAY"), 63, 7, GRAY1)
            if not (s["note"] or s["problem"] or s["hint"] >= 0):
                draw_line(cv, s["allday"][0], L, 75, LABEL2, centre=True)
        bottom(cv, s)
    elif st == "list":
        render_list(cv, s)
    elif st == "next":
        urgent, flash = s["urgent"], s["flash"]
        if flash:
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, SOON_C)
        ink = BLACK if flash else LABEL
        soft = BLACK if flash else LABEL2
        col = BLACK if flash else SOON_C if urgent else ACCENT
        name = "NEXT +%d" % s["peek"] if s["peek"] else "BUSY, NEXT" if s["busy"] else "NEXT"
        day = "TMRW" if s["day"] == "TOMORROW" else s["day"][:3] or "AT"
        header(cv, name, col, "%s %s" % (day, s["at"]), soft)
        two = len(s["title"]) > 1
        size = fit_size(s["left"], R - L, (18, 16) if two else (20, 18, 16), 0.17)
        csmooth(cv, s["left"], 13 if two else 14, size, ink if not urgent or flash else SOON_C, 0.17)
        y = 35 if two else 42
        for item in s["title"]:
            draw_line(cv, item, L, y, ink, 0.16, True)
            y += line_h(item)
        if s["place"]:
            draw_line(cv, s["place"][0], L, 66 if two else 62, soft, centre=True)
        caption = "TIME ZONE UNKNOWN" if s["tzq"] else "OLD DATA" if s["old"] else ""
        if not flash:
            bottom(cv, s, caption, SYS_ORANGE)
    else:
        header(cv, "NOW", NOW_C, right, rc)
        size = fit_size(s["left"], R - L - 26, (17, 15, 13), 0.17)
        w = smooth_width(s["left"], size, 0.17) + 4 + smooth_width("LEFT", 8)
        x = CX - w / 2.0
        draw_smooth(cv, s["left"], x, 13, size, LABEL, 0.17)
        draw_smooth(cv, "LEFT", x + w - smooth_width("LEFT", 8), 13 + size - 8, 8, LABEL2)
        y = 35
        for item in s["title"]:
            draw_line(cv, item, L, y, LABEL, 0.16, True)
            y += line_h(item)
        bar(cv, L, 65, R - L + 1, 4, s["frac"], NOW_C, tuple(v // 5 for v in NOW_C))
        caption = "TIME ZONE UNKNOWN" if s["tzq"] else "TO %s%s" % (s["until"], "  NEXT " + s["after"] if s["after"] else "")
        bottom(cv, s, caption, SYS_ORANGE if s["tzq"] else LABEL2)
    return cv

def render_list(cv, s):
    header(cv, s["date"], ACCENT, "OLD" if s["old"] else "%d/%d" % (s["index"], s["total"]) if s["rows"] else s["clock"],
           SYS_ORANGE if s["old"] else LABEL2)
    if not s["rows"]:
        csmooth(cv, "NOTHING TODAY", 38, 9, LABEL2, 0.16)
        bottom(cv, s)
        return
    for i, (when, kind, title) in enumerate(s["rows"]):
        y = 13 + i * 15
        if i == s["sel"]:
            cv.rrect(X0, y, X1 - X0 + 1, 15, 4, GRAY5)
        tc = NOW_C if kind == "now" else GRAY2 if kind == "past" else ACCENT
        draw_smooth(cv, when, L, y + 4, 7, tc, 0.16)
        for item in title[:1]:
            colour = GRAY2 if kind == "past" else LABEL
            if item[0] == "R":
                blit(cv, item[1], item[2], L + 30, y, colour)
            else:
                draw_smooth(cv, item[1], L + 30, y + 4 - (item[2] - 7) // 2, item[2], colour)
    bottom(cv, s, ("TIME ZONE UNKNOWN" if s["tzq"] else s["detail"]), SYS_ORANGE if s["tzq"] else LABEL2)

# ---------------------------------------------------------------- sample screens and checks
# glyphs of the sample's Chinese text (WenQuanYi Zen Hei, anti-aliased), so that the previews can show Chinese without
# Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "eNqtWsuuHLkN/Ze79kJPSppfGcxCElU/MTCQIJtk481kmdUgi0EAB8kuH5TnX4TUu3q63XXbLrv7+liPEimKPKTuj29Svn3349s///GHt+++"
    "l/LD929iPW8f3oNyf9LTnqp19O99wwn58b5svtjzhx8+vP3rp9++Il6dHc1A/P/wAJ16Wm7TsqLACxQp58iIRgHw2PwU0XwgDvoWz8X765+v"
    "iqdOyMaBpjKPvpT21KUYm/KRUgqmjdNRC7B9lsgtCd16X6oKqG3Uws2rLZ/eh/ylnor37z/97vLuyR2ZohZSUdK6OzLROx+DYiTjUVdT0FVh"
    "M8gsfWujFVvIwQyUmpJkQ97wM8wYm0x30RfF++Wna+KZKpNYBggOnesLo0Ol6Q9r0+SSDRr+cJumnhEQqgEKf5CNUYe6swIxijqu7rOnnTLe"
    "G80IZBIhlVRy7G8QKmGeb4eUtM26r1PKh+L95ed3iCc28USIG1LJNbOyZIwyK5GaOWqU1GJtBEbhcDEnl0N3SZAF/buKBy7T/mFoojuek+YP"
    "8w26gC66755M0ieZmnFKlk7eF+8/f/z5Nc8poxwI6HzlRH/HWQBMobdJyNmZ5JWsAhkHtK3GVL2TbJkPWBc2hH7AGCXaTW6r9kFbKVYbGD6y"
    "hT7xqXH+95ffXxKv+ZXpFNx4H6GUSLCJZFXmQNpaA3UtvHsGqlvJpzd0FNiDTkQ/8BGik1d+NctD8T69Qzyhu26hIpzi9XX2cZr2Bw3vpUvJ"
    "L6S0ViKMnlIpKSB0ROIF9s55CJTXnDeIHuq5e9wviPf5knj2hIJrAW2Jl3fx+J9p7R51NsDiQYygMlmVnD2D2sVTQYdNoEBneKGYzBTPgBQW"
    "5HPxPv/tkniy+U3Vd4/PntVNBHIWZHUhUORteyKUcc6ojuik0BFLshqnFYZCIfRQQCcTdTaxiyfJi9KZqyoTWQFaFwbS5F/hMKaKdwgfwRuE"
    "fZ1S3hHvf7/5+wuuhVTc4llDzCiwB/K6eb54WxH5B/Ygs436gQM7UY50jgaS3FkOZBx5rI5cRkla81WBpCMiC0hH0D7ZvY+s3416qrOUNwMu"
    "QOwEBuP7x47B8MJ7b1jpWEZG/aTzRky/Wng6P3jiG9EsD3UHnjt75kUcDBketSXSd40OWMdRrFIX4M3YZ8I32npNeHmGLk0YKnnjrxoHcY6s"
    "zDla9mD0wLALT57IzKnY2SmcgYu6Yoq4GQKK6TkGn/Xn1hHmmAfXb3FB+E5qX9t5AydOj9EuqNFoXmGDzhM1si67SgyRN4g+JTLVlXSQk0Ai"
    "wt2lFWo7jlw6VP0ZZ8RWunsmuPkRlOJkcXcp7wvC555hLFgFSgOaQkyXnO/gibgcnKU1OW6FnrhEWvQxHCVnaQGytdVpk8aET8jbGdjEZK5x"
    "z+J6r8ZY1CKPkILPnYyDMI4Zg5N3hW+E+AXhq9xuElG2PZ3DrpqsQwujQIYKzJ9zY8mUCkG0ACbYRpOLxOww++47DTFqn2UcRLlS5yZP5Jll"
    "oKC5XuRQQpFjGTrbmEfgABEoeith7u58p8svmT2T/jNlLiX56RFyXHahfYowVRPI7hvjVY02U4aDq24hcrMDtWj0akWKdSuJ1WkdeuZ3lUnX"
    "DNhcOPOdTF8QftHptiY3X8sxxkf22HgeO1uJ1hOfQObZg5B6Cvo+zNaHY2NlfRPSz/IYFuYyG2yt6bHwn94l/GTbGcTmS1h4dXYtkp0Uqk64"
    "g3b0FDcJiJ6dubVGjt0tUa6CI46kGmhwTyrEfdiTjMGLsbUCwiPhP79m9nCGnh37Mdwsu3a5yHkVT/OZTzBDgx5jiZ47AWd+LqYumvDWmbhL"
    "G7PcoGIf2Tl6sRG1zFF34V1dqDN3hW80/arwq5KQNb9Uqiaeso74eMGCifeWY5EwNliru/B8SGAv/5AdJOd0dYfJKR/JR9h5KIi+o6kFE85O"
    "lCaog6qMnRkumuii6NDSGsKhOBZwCUgk58Fk3JIzVvY94TuJ/2qGF3uIPaYhVJtblkyOimJf28x0UAAmFzCjMQVvinsbNOQ5F2QeECZU0ZTc"
    "ofSpGGk4Ua2nj1SesBTE8JzkMMXXG8XXNzq4HXIJU3LRn/DS+F8H1TZb0eJbzOfn8mjGp/23FOCbKIdccKOhZuIWSB7jJ/3laX6OkqU6oFom"
    "5t6q+f1yCVOkrOMpZoprymkpwmXlKHnGTFJO9xM1T2jZSVnDy8hlRjxsTKaVvVMaPkNzGhVnBbYF/lRid6iyh7+WCveZd0sbXMHda6+lk9T2"
    "I19STk8hXrYc485XA5j2tEKSs49+VWezpyf0AKd6zZxPY41EgArI5wRvZwJADDPAxFztL2XdkSjdnjF/hArLxNivIx5hM/V3XzktxXhNOUmc"
    "0wzkahVzxDiwRM2UA1Xn2ha5yjcq7rSqAFBg1tx9H998FhbinJWiVc6sI81vIUcuf7L7phyLi7fVIHj+Fou98HmtR/pcjpma0V4m5ClUv4BS"
    "rgZ+K+8rp6Ugrymn3hnVjetZY6VB6YRtGBdEEI5gJfGI2BerDzaG5nT6hQRUu1NNOeUo+sgYe6QzWBTFMYw9mCVb+BomuF6fdPw+mbd6L2F3"
    "WHXYiXVWKeueCRFF8FJIS7TxvuX0FOXlYxU2HwRp7OM8VsRecEvXKY8seV1TQSFvQ4dpZB83PgP54m3zKcg9jtrc+8NekxBF9eylRTeTzjWL"
    "sPKXcM0h9xTmJeV0xZSBXTjh5mm3diFO7YFSF0mkr9BnmLUkBlyYBfd28YXxPV9ZmALRl/Bx0//o7fkLyvn0tcoR48oLgtgdXE0xbxyeooPD"
    "Tmbkdawc1s6cn5jx6F/zPo3y7DBpB8q8NDn29+Ewkwe4K3POV1q7Kf6xcj6/rBx3i1k5OKNBUw7e3PksXIXnu263fjlB4roKdzEGoegYnNI3"
    "4rr92LQ3yaTySRmu6B3L+hsNo78JxQoOl105UOs2xj9QTkuRXrMclia1Km61HCekoWSvWNOVk6XWluPrVkD0HtzIGr2QUputYKCs5UKZHYmV"
    "yhjQ4hxvgctsod6LtJsilFG2/uyKLQkPodURGWty3u5wAKN/ChBUKv4mgbofrXoK9S0YMsUYUfZCZarxI+8lgWJ88WZe7t20F1HABWc3zMRu"
    "b69p2Y6PXBa2gYhFUtjrSeGowaDfbQdFYRApBJbirzjkjx//DzU1Ado="
)

def sample_glyphs():
    return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8"))
                     if CJK_GLYPHS else {})

def vcal(*events, zones=""):
    """A small calendar for previews and checks; each event is its property lines."""
    body = "".join("BEGIN:VEVENT\r\n" + "\r\n".join(e) + "\r\nEND:VEVENT\r\n" for e in events)
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + zones + body + "END:VCALENDAR\r\n").encode("utf-8")

def sample_calendar():
    def ev(uid, start, end, title, *more):
        return ["UID:" + uid, "DTSTART;TZID=Asia/Taipei:20260310T" + start, "DTEND;TZID=Asia/Taipei:20260310T" + end,
                "SUMMARY:" + title] + list(more)
    tz = ("BEGIN:VTIMEZONE\r\nTZID:Asia/Taipei\r\nBEGIN:STANDARD\r\nDTSTART:19700101T000000\r\nTZOFFSETFROM:+0800\r\n"
          "TZOFFSETTO:+0800\r\nEND:STANDARD\r\nEND:VTIMEZONE\r\n")
    return vcal(ev("a", "090000", "093000", "Daily standup", "LOCATION:Room 2B"),
                ev("b", "100000", "110000", "產品週會", "X-GOOGLE-CONFERENCE:https://meet.google.com/abc-defg-hij"),
                ev("c", "113000", "120000", "Design review", "LOCATION:https://zoom.us/j/000000"),
                ev("d", "140000", "150000", "設計檢討", "LOCATION:三樓會議室"),
                ev("e", "163000", "170000", "1:1 sync", "DESCRIPTION:Join: https://teams.microsoft.com/l/x"),
                ["UID:f", "DTSTART;VALUE=DATE:20260310", "SUMMARY:Release day"], zones=tz)

class FakeClock:
    def __init__(self, t): self.t = t
    def __call__(self): return self.t

def at(h, m, s=0, day=10):
    """A moment of the sample day, in the sample's zone (UTC+8)."""
    return FixedZone(8).to_epoch(datetime.datetime(2026, 3, day, h, m, s))

def demo(when, data=None, text=None, urls=("sample.ics",), allday=True):
    """An app with the sample calendar already read, at a fixed moment."""
    clock, mono = FakeClock(when), FakeClock(500.0)
    opts = dict(DEFAULTS, allday=allday, **{k: u for k, u in zip(URL_KEYS, urls)})
    a = App(now=clock, mono=mono, persist=False, local=FixedZone(8), options=lambda: opts,
            fetch=lambda kind, value: data if data is not None else sample_calendar(), text=text or sample_glyphs())
    a.hint_until = 0.0
    a.tick()
    return a, clock, mono

def previews():
    a, _, _ = demo(at(9, 46))
    one = a.snapshot()
    b, _, _ = demo(at(11, 37, 20))
    two = b.snapshot()
    c, _, _ = demo(at(10, 12))
    c.on_key("F14")
    three = c.snapshot()
    return [("1_next.png", one), ("2_now.png", two), ("3_today.png", three)]

# VTIMEZONE as Outlook writes it (a Windows zone name zoneinfo does not know), for the fallback
EASTERN = ("BEGIN:VTIMEZONE\r\nTZID:Eastern Standard Time\r\nBEGIN:STANDARD\r\nDTSTART:16010101T020000\r\n"
           "TZOFFSETFROM:-0400\r\nTZOFFSETTO:-0500\r\nRRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=1SU;BYMONTH=11\r\nEND:STANDARD\r\n"
           "BEGIN:DAYLIGHT\r\nDTSTART:16010101T020000\r\nTZOFFSETFROM:-0500\r\nTZOFFSETTO:-0400\r\n"
           "RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=2SU;BYMONTH=3\r\nEND:DAYLIGHT\r\nEND:VTIMEZONE\r\n")

class BoxText:
    """For the checks: every character a full box, px wide (CJK) or 7 px (anything else)."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 7 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    D, DT = datetime.date, datetime.datetime
    utc = FixedZone(0)
    def stamp(ts):
        return utc.from_epoch(ts).strftime("%m-%d %H:%M")
    def starts(data, lo, hi, local=None, zi=False):
        return [stamp(o["start"]) for o in expand(parse_ics(data), local or utc, utc.to_epoch(lo), utc.to_epoch(hi), zi)]
    y0, y1 = DT(2026, 1, 1), DT(2027, 1, 1)
    def rec(rule, start="20260105T090000Z", *more, lo=y0, hi=y1):
        return starts(vcal(["UID:r", "DTSTART:" + start, "RRULE:" + rule] + list(more)), lo, hi)
    # ---- the text layer
    folded = "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTART:20260105T090000Z\r\nSUMMARY:ab\r\n c\r\n\tde".encode("utf-8")
    cut = "中".encode("utf-8")
    folded += b"\r\nLOCATION:x" + cut[:1] + b"\r\n " + cut[1:] + b"\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    ev = parse_ics(folded)["events"][0]
    check("unfolding, also inside a UTF-8 character", (ev["title"], ev["where"]), ("abcde", "x中"))
    check("LF-only and BOM", len(parse_ics(b"\xef\xbb\xbf" + folded.replace(b"\r\n", b"\n"))["events"]), 1)
    check("quoted parameter with : and ;", split_line('DTSTART;X="a:b;c";TZID=Europe/Berlin:20260101T000000'),
          ("DTSTART", {"X": "a:b;c", "TZID": "Europe/Berlin"}, "20260101T000000"))
    check("no colon", split_line("garbage"), ("", {}, ""))
    check("escapes", clean("a\\, b\\; c\\\\d\\nE\tf"), "a, b; c\\d E f")
    for bad in (b"<html>login</html>", b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n", b""):
        try:
            parse_ics(bad); check("not a whole calendar is refused", bad, ValueError)
        except ValueError:
            pass
    alarm = vcal(["UID:a", "DTSTART:20260105T090000Z", "SUMMARY:Real", "BEGIN:VALARM", "SUMMARY:Alarm",
                  "DESCRIPTION:https://zoom.us/j/1", "DURATION:PT10M", "END:VALARM"], ["UID:b", "SUMMARY:no start"])
    e = parse_ics(alarm)["events"]
    check("VALARM does not leak into its event; an event without a start is dropped",
          (len(e), e[0]["title"], e[0]["online"], e[0]["dur"]), (1, "Real", "", None))
    check("times", [parse_time(v, p) for v, p in (("20260105", {}), ("20260105T0930Z", {}), ("20261341", {}), ("x", {}),
                                                  ("20260105T235960", {"TZID": "A/B"}))],
          [("date", DT(2026, 1, 5), ""), ("utc", DT(2026, 1, 5, 9, 30), ""), None, None,
           ("zone", DT(2026, 1, 5, 23, 59, 59), "A/B")])
    check("durations", [parse_duration(v) for v in ("P1W", "P1DT2H3M4S", "PT45M", "-PT5M", "junk")],
          [604800, 93784, 2700, 0, 0])
    def place(*lines):
        x = parse_ics(vcal(["DTSTART:20260105T090000Z"] + list(lines)))["events"][0]
        return (x["where"], x["online"])
    check("a room", place("LOCATION:Room 3\\, 2F"), ("Room 3, 2F", ""))
    check("a room with a link in the text", place("LOCATION:Room 3", "DESCRIPTION:https://meet.google.com/x"),
          ("Room 3", "MEET"))
    check("a link as the place", place("LOCATION:https://example.org/room"), ("", "ONLINE"))
    check("Teams as the place", place("LOCATION:Microsoft Teams Meeting"), ("", "TEAMS"))
    check("zoom", place("URL:https://us02web.zoom.us/j/1"), ("", "ZOOM"))
    check("an unknown conference field", place("X-GOOGLE-CONFERENCE:https://example.org/c"), ("", "ONLINE"))
    # ---- recurrence
    check("daily with COUNT", rec("FREQ=DAILY;COUNT=3"), ["01-05 09:00", "01-06 09:00", "01-07 09:00"])
    check("daily INTERVAL + UNTIL (UTC, inclusive)", rec("FREQ=DAILY;INTERVAL=2;UNTIL=20260109T090000Z"),
          ["01-05 09:00", "01-07 09:00", "01-09 09:00"])
    check("UNTIL one second early", rec("FREQ=DAILY;UNTIL=20260106T085959Z"), ["01-05 09:00"])
    check("UNTIL as a date", rec("FREQ=DAILY;UNTIL=20260106"), ["01-05 09:00", "01-06 09:00"])
    check("weekdays", rec("FREQ=DAILY;BYDAY=MO,TU,WE,TH,FR;COUNT=6"),
          ["01-05 09:00", "01-06 09:00", "01-07 09:00", "01-08 09:00", "01-09 09:00", "01-12 09:00"])
    check("weekly without BYDAY", rec("FREQ=WEEKLY;COUNT=3"), ["01-05 09:00", "01-12 09:00", "01-19 09:00"])
    check("every other week, two days", rec("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH;COUNT=4"),
          ["01-05 09:00", "01-08 09:00", "01-19 09:00", "01-22 09:00"])
    check("WKST changes which weeks count", (rec("FREQ=WEEKLY;INTERVAL=2;COUNT=4;BYDAY=TU,SU;WKST=MO", "19970805T090000Z",
                                                  lo=DT(1997, 1, 1), hi=DT(1998, 1, 1)),
                                              rec("FREQ=WEEKLY;INTERVAL=2;COUNT=4;BYDAY=TU,SU;WKST=SU", "19970805T090000Z",
                                                  lo=DT(1997, 1, 1), hi=DT(1998, 1, 1))),
          (["08-05 09:00", "08-10 09:00", "08-19 09:00", "08-24 09:00"],
           ["08-05 09:00", "08-17 09:00", "08-19 09:00", "08-31 09:00"]))
    check("monthly by day of month, short months skipped", rec("FREQ=MONTHLY;COUNT=4", "20260131T090000Z"),
          ["01-31 09:00", "03-31 09:00", "05-31 09:00", "07-31 09:00"])
    check("monthly last day", rec("FREQ=MONTHLY;BYMONTHDAY=-1;COUNT=3", "20260131T090000Z"),
          ["01-31 09:00", "02-28 09:00", "03-31 09:00"])
    check("monthly second Tuesday", rec("FREQ=MONTHLY;BYDAY=2TU;COUNT=3", "20260113T090000Z"),
          ["01-13 09:00", "02-10 09:00", "03-10 09:00"])
    check("monthly last Friday", rec("FREQ=MONTHLY;BYDAY=-1FR;COUNT=3", "20260130T090000Z"),
          ["01-30 09:00", "02-27 09:00", "03-27 09:00"])
    check("monthly BYSETPOS (Outlook)", rec("FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1;COUNT=3", "20260130T090000Z"),
          ["01-30 09:00", "02-27 09:00", "03-31 09:00"])
    check("Friday the 13th", rec("FREQ=MONTHLY;BYDAY=FR;BYMONTHDAY=13;COUNT=3", "20260213T090000Z"),
          ["02-13 09:00", "03-13 09:00", "11-13 09:00"])
    check("yearly", rec("FREQ=YEARLY", "20200305T090000Z"), ["03-05 09:00"])
    check("yearly nth weekday", rec("FREQ=YEARLY;BYMONTH=11;BYDAY=4TH", "20251127T090000Z"), ["11-26 09:00"])
    check("yearly 29 February only in leap years",
          starts(vcal(["DTSTART:20240229T090000Z", "RRULE:FREQ=YEARLY;COUNT=2"]), DT(2025, 1, 1), DT(2029, 1, 1)),
          ["02-29 09:00"])
    check("an old series is found without walking all of it", rec("FREQ=DAILY", "19700101T090000Z", lo=DT(2026, 5, 1),
                                                                   hi=DT(2026, 5, 3)), ["05-01 09:00", "05-02 09:00"])
    check("an old weekly series keeps its phase", rec("FREQ=WEEKLY;INTERVAL=3", "20200106T090000Z", lo=DT(2026, 1, 1),
                                                       hi=DT(2026, 2, 15)), ["01-19 09:00", "02-09 09:00"])
    check("COUNT used up long ago", rec("FREQ=DAILY;COUNT=5", "20200101T090000Z"), [])
    check("a rule that can never match ends", rec("FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30"), ["01-05 09:00"])
    check("a daily rule that can never match ends", rec("FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30"), ["01-05 09:00"])
    check("an unsupported rule shows the start only", (rec("FREQ=HOURLY"), rec("FREQ=DAILY;BYHOUR=9,10"),
                                                       rec("FREQ=YEARLY;BYDAY=20MO"), rec("nonsense")),
          (["01-05 09:00"],) * 4)
    check("EXDATE (two lines, a list)", rec("FREQ=DAILY;COUNT=5", "20260105T090000Z", "EXDATE:20260106T090000Z",
                                             "EXDATE:20260108T090000Z,20260109T090000Z"), ["01-05 09:00", "01-07 09:00"])
    check("RDATE adds one", rec("FREQ=DAILY;COUNT=1", "20260105T090000Z", "RDATE:20260110T120000Z"),
          ["01-05 09:00", "01-10 12:00"])
    series = ["UID:s", "DTSTART:20260105T090000Z", "DTEND:20260105T100000Z", "RRULE:FREQ=DAILY;COUNT=4", "SUMMARY:Sync",
              "LOCATION:R1"]
    moved = ["UID:s", "RECURRENCE-ID:20260106T090000Z", "DTSTART:20260106T140000Z", "DTEND:20260106T150000Z"]
    gone = ["UID:s", "RECURRENCE-ID:20260107T090000Z", "DTSTART:20260107T090000Z", "STATUS:CANCELLED"]
    got = expand(parse_ics(vcal(moved, series, gone)), utc, utc.to_epoch(y0), utc.to_epoch(y1), False)
    check("RECURRENCE-ID: one moved, one cancelled, the title inherited",
          [(stamp(o["start"]), o["title"], o["where"]) for o in got],
          [("01-05 09:00", "Sync", "R1"), ("01-06 14:00", "Sync", "R1"), ("01-08 09:00", "Sync", "R1")])
    older = moved + ["SEQUENCE:1", "SUMMARY:old"]
    newer = moved + ["SEQUENCE:2", "SUMMARY:new"]
    got = expand(parse_ics(vcal(series, newer, older)), utc, utc.to_epoch(y0), utc.to_epoch(y1), False)
    check("the higher SEQUENCE wins", [o["title"] for o in got if stamp(o["start"]) == "01-06 14:00"], ["new"])
    check("a moved instance found from outside the window",
          starts(vcal(series, ["UID:s", "RECURRENCE-ID:20260106T090000Z", "DTSTART:20260301T090000Z"]),
                 DT(2026, 3, 1), DT(2026, 3, 2)), ["03-01 09:00"])
    check("a cancelled series", starts(vcal(series + ["STATUS:CANCELLED"]), y0, y1), [])
    check("a running event that started before the window",
          starts(vcal(["DTSTART:20251230T090000Z", "DURATION:P10D"]), y0, y1), ["12-30 09:00"])
    check("one broken event leaves the others", starts(vcal(["DTSTART:20260105T090000Z",
          "RRULE:FREQ=DAILY;INTERVAL=" + "9" * 30], ["DTSTART:20260106T090000Z"]), y0, y1)[-1], "01-06 09:00")
    # all-day: local midnights whatever the zone, exclusive DTEND, EXDATE by date
    days = vcal(["UID:d", "DTSTART;VALUE=DATE:20260105", "DTEND;VALUE=DATE:20260107", "RRULE:FREQ=WEEKLY;COUNT=3",
                 "EXDATE;VALUE=DATE:20260112"])
    got = expand(parse_ics(days), FixedZone(8), utc.to_epoch(y0), utc.to_epoch(y1), False)
    check("all-day", [(stamp(o["start"]), stamp(o["end"]), o["allday"]) for o in got],
          [("01-04 16:00", "01-06 16:00", True), ("01-18 16:00", "01-20 16:00", True)])
    # ---- time zones
    ny = vcal(["UID:n", "DTSTART;TZID=Eastern Standard Time:20260302T090000",
               "DTEND;TZID=Eastern Standard Time:20260302T100000",
               "RRULE:FREQ=WEEKLY;COUNT=3"], zones=EASTERN)
    check("VTIMEZONE: the wall time stays over the clock change", starts(ny, y0, y1),
          ["03-02 14:00", "03-09 13:00", "03-16 13:00"])
    obs = parse_ics(ny)["zones"]["Eastern Standard Time"]
    check("offsets around the spring change", [vtz_offset(obs, DT(2026, 3, 8, h, 30)) // 3600 for h in (1, 2, 3)], [-5, -5, -4])
    check("offsets around the autumn change", [vtz_offset(obs, DT(2026, 11, 1, h, 30)) // 3600 for h in (0, 1, 2)],
          [-4, -4, -5])
    check("before any observance: the earlier offset", vtz_offset([dict(start=DT(2030, 1, 1), rrule="", rdate=[],
                                                                  **{"from": 3600, "to": 7200})], DT(2026, 1, 1)), 3600)
    ended = [dict(start=DT(1990, 3, 25, 2), rrule="FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU;UNTIL=19950326T000000Z", rdate=[],
                  **{"from": 3600, "to": 7200}),
             dict(start=DT(1990, 9, 30, 3), rrule="FREQ=YEARLY;BYMONTH=9;BYDAY=-1SU;UNTIL=19950924T000000Z", rdate=[],
                  **{"from": 7200, "to": 3600})]
    check("a zone that stopped changing clocks keeps its last offset", vtz_offset(ended, DT(2026, 7, 1)), 3600)
    z = Zones({}, FixedZone(8), False)
    check("unknown zone: the PC's zone, and marked", (stamp(z.epoch(("zone", DT(2026, 1, 5, 9), "Nowhere/X"))),
                                                     z.known(("zone", y0, "Nowhere/X")), z.known(("utc", y0, ""))),
          ("01-05 01:00", False, True))
    zi = Zones({}, utc)
    if zi.zoneinfo("America/New_York") is not None:            # tzdata present: the fallback must agree with it
        fallback = Zones({"America/New_York": obs}, utc, False)
        bad = []
        for i in range(0, 3 * 365 * 24, 7):
            t = ("zone", DT(2025, 1, 1) + datetime.timedelta(hours=i, minutes=30), "America/New_York")
            if zi.epoch(t) != fallback.epoch(t):
                bad.append(t[1])
        check("VTIMEZONE fallback agrees with zoneinfo for three years", bad[:3], [])
        check("zoneinfo is used when it has the zone",
              starts(vcal(["DTSTART;TZID=Europe/Berlin:20260706T090000"]), y0, y1, zi=True), ["07-06 07:00"])
    check("UNTIL in UTC against a zoned series", starts(vcal(["DTSTART;TZID=Eastern Standard Time:20260105T090000",
          "RRULE:FREQ=DAILY;UNTIL=20260106T140000Z"], zones=EASTERN), y0, y1), ["01-05 14:00", "01-06 14:00"])
    check("floating time is the PC's", starts(vcal(["DTSTART:20260105T090000"]), y0, y1, local=FixedZone(8)), ["01-05 01:00"])
    # ---- addresses and fetching
    check("sources", [source_of(x) for x in ("", "  ", "webcal://h/x.ics", " https://h/y ", "http://h/x.ics", "ftp://h/x",
                                              "notes.txt", '"cal.ics"', None, 5)],
          [None, None, ("url", "https://h/x.ics"), ("url", "https://h/y"), ("bad", "HTTPS ONLY"), ("bad", "HTTPS ONLY"),
           ("bad", "NOT ICS"), ("file", "cal.ics"), None, None])
    secret = "https://calendar.example/private-SECRET123/basic.ics"
    class Boom:
        def __init__(self, e): self.e = e
        def open(self, req, timeout): raise self.e
    class Body:
        def __init__(self, data): self.data = data
        def open(self, req, timeout): return self
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read1(self, n):
            piece, self.data = self.data[:n], self.data[n:]
            return piece
    def code(kind, value, opener=None, limit=MAX_BYTES):
        try:
            return fetch_source(kind, value, opener, limit)
        except FetchError as e:
            return str(e)
    check("error codes, never the address",
          [code("url", secret, Boom(ValueError("unknown url " + secret))),
           code("url", secret, Boom(urllib.error.HTTPError(secret, 404, secret, None, None))),
           code("url", secret, Boom(urllib.error.URLError(secret))), code("url", secret, Body(b"x" * 11), 10),
           code("url", secret, Body(b"ok"), 10), code("file", "/no/such/dir/x.ics"), code("bad", "HTTPS ONLY")],
          ["OFFLINE", "HTTP 404", "OFFLINE", "TOO LARGE", b"ok", "NO FILE", "HTTPS ONLY"])
    try:
        HttpsOnly().redirect_request(None, None, 302, "", {}, "http://example.org/x.ics")
        check("a redirect to http is refused", "followed", "refused")
    except FetchError:
        pass
    # ---- bounded work: a broken feed cannot freeze the app
    cal = parse_ics(vcal(*[["DTSTART:19700101T090000Z", "DTEND:22000101T090000Z", "RRULE:FREQ=DAILY"]] * 30))
    z = Zones({}, utc, False)
    check("DTEND is clamped like DURATION", (length_of(cal["events"][0], z), length_of(parse_ics(vcal(
        ["DTSTART;VALUE=DATE:19700101", "DTEND;VALUE=DATE:22000101"]))["events"][0], z)), (366 * 86400, 366))
    lo, hi = utc.to_epoch(y0), utc.to_epoch(y0) + HORIZON_S
    budget = Budget()
    got = expand(cal, utc, lo, hi, False, budget)
    check("occurrences are capped, the earliest kept", (len(got), got[0]["start"]),
          (MAX_OCC, utc.to_epoch(DT(2024, 12, 31, 9))))
    old = [["UID:o%d" % i, "DTSTART:16000101T090000Z", "RRULE:FREQ=DAILY;COUNT=999999999"] for i in range(100)]
    fine = [["UID:w", "DTSTART:20250106T090000Z", "RRULE:FREQ=WEEKLY;COUNT=60", "SUMMARY:Weekly"],
            ["UID:x", "DTSTART:20200106T100000Z", "RRULE:FREQ=WEEKLY", "SUMMARY:Forever"],
            ["UID:y", "DTSTART:20260106T110000Z", "SUMMARY:Once"]]
    budget = Budget()
    got = expand(parse_ics(vcal(*(old + fine))), utc, lo, hi, False, budget)
    check("one shared budget stops the walking", -400 < budget.left <= 0, True)
    check("and the good series are expanded first", sorted({o["title"] for o in got}), ["Forever", "Once", "Weekly"])
    check("repeated BY values do not grow a rule", (parse_rrule("FREQ=MONTHLY;BYMONTHDAY=" + "1," * 999)["bymonthday"],
          parse_rrule("FREQ=MONTHLY;BYDAY=" + "1MO," * 999)["byday"], parse_rrule("FREQ=MONTHLY;BYDAY=999MO")),
          ([1], [(1, 0)], None))
    # ---- GDI counts UTF-16 units
    class FakeGdi:
        def __init__(self): self.counts = []
        def SelectObject(self, dc, obj): return 1
        def CreateFontW(self, *a): return 1
        def GetTextExtentPoint32W(self, dc, s, n, size):
            self.counts.append(n)
            size._obj.cx, size._obj.cy = 7 * n, 16
        def TextOutW(self, dc, x, y, s, n): self.counts.append(n)
        def GdiFlush(self): pass
    gdi = GdiText.__new__(GdiText)
    gdi.g, gdi.fonts, gdi.dc = FakeGdi(), {}, 1
    gdi.bits = gdi.buf = (ctypes.c_ubyte * (GdiText.WB * GdiText.HB * 4))()
    title = chr(0x1F4C5) + chr(0x9031) + chr(0x6703) + "ABC"
    gdi.width(title, 12)
    gdi.raster(title, 12)
    check("an emoji counts twice for Windows", (len(title), gdi.g.counts), (6, [7, 7, 7]))
    # ---- hybrid meetings keep the room
    check("a room and a link in LOCATION", [place("LOCATION:" + x) for x in (
          "Room 301\\; https://zoom.us/j/1", "https://zoom.us/j/1\\; Room 301", "Room 3\\, 2F (https://meet.google.com/x)",
          "Room 301; Microsoft Teams Meeting", "Zoom: https://zoom.us/j/1", "Zoom")],
          [("Room 301", "ZOOM"), ("Room 301", "ZOOM"), ("Room 3, 2F", "MEET"), ("Room 301", "TEAMS"), ("", "ZOOM"),
           ("Zoom", "")])
    # ---- a TZID with a comma
    block = ("BEGIN:VTIMEZONE\r\nTZID:(UTC+08:00) Taipei\\, X\r\nBEGIN:STANDARD\r\nDTSTART:19700101T000000\r\n"
             "TZOFFSETFROM:+0800\r\nTZOFFSETTO:+0800\r\nEND:STANDARD\r\nEND:VTIMEZONE\r\n")
    for quoted in ("(UTC+08:00) Taipei, X", "(UTC+08:00) Taipei\\, X"):
        got = expand(parse_ics(vcal(['DTSTART;TZID="%s":20261228T100000' % quoted], zones=block)), utc,
                     utc.to_epoch(DT(2026, 12, 1)), utc.to_epoch(DT(2027, 2, 1)), False)
        check("an escaped VTIMEZONE TZID matches " + quoted, [(stamp(o["start"]), o["tzq"]) for o in got],
              [("12-28 02:00", False)])
    # ---- RECURRENCE-ID;RANGE=THISANDFUTURE
    base = ["UID:t", "DTSTART:20261228T090000Z", "DTEND:20261228T100000Z", "RRULE:FREQ=DAILY;COUNT=4", "SUMMARY:Sync",
            "LOCATION:R1"]
    onward = ["UID:t", "RECURRENCE-ID;RANGE=THISANDFUTURE:20261229T090000Z", "DTSTART:20261229T150000Z",
              "DTEND:20261229T153000Z", "SUMMARY:Late sync"]
    def future(*events, lo=DT(2026, 12, 1), hi=DT(2027, 2, 1), zones=""):
        got = expand(parse_ics(vcal(*events, zones=zones)), utc, utc.to_epoch(lo), utc.to_epoch(hi), False)
        return [(stamp(o["start"]), (o["end"] - o["start"]) // 60, o["title"], o["where"]) for o in got]
    check("this and every later instance", future(base, onward),
          [("12-28 09:00", 60, "Sync", "R1"), ("12-29 15:00", 30, "Late sync", "R1"),
           ("12-30 15:00", 30, "Late sync", "R1"), ("12-31 15:00", 30, "Late sync", "R1")])
    own = ["UID:t", "RECURRENCE-ID:20261230T090000Z", "DTSTART:20261230T120000Z", "DTEND:20261230T130000Z"]
    check("a later instance's own override wins", [x[0] for x in future(base, onward, own)],
          ["12-28 09:00", "12-29 15:00", "12-30 12:00", "12-31 15:00"])
    check("cancelled from there on", [x[0] for x in future(base, onward + ["STATUS:CANCELLED"])], ["12-28 09:00"])
    week = ["UID:t", "RECURRENCE-ID;RANGE=THISANDFUTURE:20261229T090000Z", "DTSTART:20270105T090000Z"]
    check("an instance moved into the window from before it",
          [x[:2] for x in future(base, week, lo=DT(2027, 1, 7), hi=DT(2027, 1, 8))], [("01-07 09:00", 60)])
    ny_base = ["UID:t", "DTSTART;TZID=Eastern Standard Time:20260302T090000", "RRULE:FREQ=WEEKLY;COUNT=3"]
    ny_from = ["UID:t", "RECURRENCE-ID:20260302T140000Z", "DTSTART:20260302T150000Z"]
    ny_from[1] = ny_from[1].replace("RECURRENCE-ID:", "RECURRENCE-ID;RANGE=THISANDFUTURE:")
    check("an override in UTC keeps the series' wall time over the clock change",
          [x[0] for x in future(ny_base, ny_from, lo=DT(2026, 3, 1), zones=EASTERN)],
          ["03-02 15:00", "03-09 14:00", "03-16 14:00"])
    # ---- a download has a total deadline
    class Drip(Body):
        def __init__(self): self.reads = 0
        def read1(self, n):
            self.reads += 1
            return b"x"
    drip, ticks = Drip(), iter(range(0, 10000, 19))
    try:
        fetch_source("url", secret, drip, total=60, clock=lambda: next(ticks))
        check("a dribbling server is given up", "read", "TOO SLOW")
    except FetchError as e:
        check("a dribbling server is given up", (str(e), drip.reads), ("TOO SLOW", 3))
    release = threading.Event()
    class Stuck:
        def open(self, req, timeout):
            release.wait(10)
            raise OSError("closed")
    try:
        fetch_source("url", secret, Stuck(), total=0.05)
        check("headers that never end are given up", "read", "TOO SLOW")
    except FetchError as e:
        check("headers that never end are given up", str(e), "TOO SLOW")
    release.set()
    class Cut(Body):
        length = 5
    check("a download cut short", code("url", secret, Cut(b"ok")), "OFFLINE")
    # ---- the main loop never works out occurrences itself
    a, clock, mono = demo(at(9, 46))
    n = len(a.occ)
    a.occ_key = None
    clock.t += 86400
    a.snapshot(); a.on_key("F13")
    check("snapshot and keys read the last result", (a.occ_key, len(a.occ)), (None, n))
    a.tick()
    check("the background tick works it out", a.occ_key is not None, True)
    a, _, _ = demo(at(9, 46))
    a.shown = False
    check("read but not yet worked out: loading, not empty", a.snapshot()["state"], "loading")
    # ---- the app: refresh, back-off, errors
    calls, fail = [], [True]
    def fetch(kind, value):
        calls.append(value)
        if fail[0]:
            raise FetchError("OFFLINE")
        return sample_calendar()
    clock, mono = FakeClock(at(9, 46)), FakeClock(500.0)
    opts = dict(DEFAULTS)
    a = App(now=clock, mono=mono, persist=False, local=FixedZone(8), options=lambda: opts, fetch=fetch, text=BoxText())
    a.hint_until = 0.0
    check("no calendar yet", (a.tick(), a.snapshot()["state"], calls), (None, "setup", []))
    opts["url2"] = secret
    a.tick()
    s = a.snapshot()
    check("never any data: error with the calendar's number", (s["state"], s["problem"], a.sources[0].next - mono.t),
          ("error", "CAL 2: OFFLINE", 60))
    waits = []
    for _ in range(5):
        mono.t = a.sources[0].next
        a.tick()
        waits.append(a.sources[0].next - mono.t)
    check("back-off up to the normal refresh", waits, [120, 240, 300, 300, 300])
    fail[0] = False
    mono.t = a.sources[0].next
    a.tick(); n = len(calls); mono.t += 299; a.tick()
    check("one request per five minutes", (len(calls), n, a.snapshot()["state"]), (7, 7, "next"))
    fail[0] = True
    mono.t += 2; a.tick()
    s = a.snapshot()
    check("a failed refresh keeps the data", (s["state"], s["problem"], s["old"]), ("next", "CAL 2: OFFLINE", False))
    mono.t += OLD_S
    check("and marks it OLD later", a.snapshot()["old"], True)
    opts["url2"] = ""
    a.tick()
    check("removing the address drops its events", (a.snapshot()["state"], a.sources), ("setup", []))
    check("the address is nowhere in a snapshot", "SECRET123" in repr(s), False)
    a2, _, _ = demo(at(9, 46), data=b"<html>sign in</html>")
    check("a web page instead of a calendar", a2.snapshot()["problem"], "CAL 1: NOT A CALENDAR")
    a3, _, _ = demo(at(9, 46), urls=("one.ics", "two.ics", "three.ics"))
    check("the same meetings in three calendars appear once", len(a3.today_list(a3.now())), 6)
    # ---- what the page shows through the day
    def show(h, m, s=0, **kw):
        a, _, _ = demo(at(h, m, s), text=BoxText(), **kw)
        return a.snapshot()
    s = show(9, 46)
    check("next", (s["state"], s["left"], s["at"], s["day"], s["urgent"], s["title"][0][0], s["place"]),
          ("next", "14 MIN", "10:00", "", False, "R", [("S", "ONLINE: MEET", 7)]))
    last = [(x["left"], x["urgent"], x["flash"]) for x in (show(9, 58, 1), show(9, 58, 2))]
    check("last two minutes: seconds, blinking", last,
          [("1:59", True, False), ("1:58", True, True)])
    s = show(10, 12)
    check("now", (s["state"], s["left"], s["until"], s["after"], s["frac"]), ("now", "48 MIN", "11:00", "11:30", 0.2))
    pair = vcal(["DTSTART:20260310T020000Z", "DTEND:20260310T030000Z", "SUMMARY:A"],
                ["DTSTART:20260310T023200Z", "DTEND:20260310T033000Z", "SUMMARY:B"])
    check("running until the other one is five minutes away", (show(10, 26, data=pair)["state"],
          show(10, 27, data=pair)["state"], show(10, 27, data=pair)["busy"], show(10, 40, data=pair)["until"]),
          ("now", "next", True, "11:30"))
    fresh = App(persist=False, local=FixedZone(8), now=FakeClock(at(9, 0)))
    check("before the options were read: loading", fresh.snapshot()["state"], "loading")
    s = show(16, 45)
    check("running, nothing after", (s["state"], s["after"]), ("now", ""))
    s = show(18, 0)
    check("nothing ahead", (s["state"], s["allday"]), ("none", []))
    s = show(18, 0, data=vcal(["DTSTART:20260311T020000Z", "SUMMARY:Plan", "DTEND:20260311T030000Z"]))
    check("tomorrow", (s["state"], s["day"], s["at"], s["left"]), ("next", "TOMORROW", "10:00", "16H 00M"))
    s = show(18, 0, data=vcal(["DTSTART;VALUE=DATE:20260314", "SUMMARY:Fair"]))
    check("only all-day events ahead", (s["state"], s["allday"], s["allday_day"]), ("none", [("S", "FAIR", 8)], "SAT 14"))
    check("countdown words", [countdown(x) for x in (-3, 0, 59.2, 119, 120, 121, 3540, 3541, 3600, 86400, 93600)],
          ["0:00", "0:00", "1:00", "1:59", "2 MIN", "3 MIN", "59 MIN", "1H 00M", "1H 00M", "1D 0H", "1D 2H"])
    # ---- keys
    check("only chord-only keys, F12 left alone", (sorted(KEYS), QUIT_KEY), ([0x7C, 0x7D, 0x7E], False))
    check("INS table", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+ENTER": "F14", "INS+DOWN": "F15", "INS+ESC": "QUIT"})
    a, clock, mono = demo(at(9, 46), text=BoxText())
    seen = []
    for _ in range(5):
        a.on_key("F13")
        s = a.snapshot()
        seen.append((s["peek"], s["at"]))
    check("INS looks further ahead and wraps", seen, [(1, "11:30"), (2, "14:00"), (3, "16:30"), (0, "10:00"), (1, "11:30")])
    mono.t += PEEK_S + 1
    check("then back to the next one", (a.snapshot()["peek"], a.snapshot()["at"]), (0, "10:00"))
    a, clock, mono = demo(at(10, 12), text=BoxText())
    a.on_key("F13")
    check("while busy, INS shows the next", (a.snapshot()["state"], a.snapshot()["at"], a.snapshot()["busy"]),
          ("next", "11:30", True))
    a.on_key("F14")
    s = a.snapshot()
    check("today's list: all-day first, the running one selected", (s["state"], s["total"], s["index"], s["sel"],
                                                               [r[:2] for r in s["rows"]]),
          ("list", 6, 3, 2, [("ALL", "allday"), ("09:00", "past"), ("10:00", "now"), ("11:30", "next")]))
    check("its detail line", s["detail"], "TO 11:00  MEET")
    a.on_key("F13"); a.on_key("F13")
    s = a.snapshot()
    check("INS steps to the next page", (s["index"], s["sel"], [r[0] for r in s["rows"]]), (5, 0, ["14:00", "16:30"]))
    check("a room in the detail", s["detail"], "TO 15:00")
    mono.t += SEL_S + 1
    check("the selection returns", a.snapshot()["index"], 3)
    a.on_key("F15")
    s = a.snapshot()
    check("privacy: no titles, no rooms", ({repr(r[2]) for r in s["rows"]}, s["note"]),
          ({repr([("S", "PRIVATE", 8)])}, "TITLES HIDDEN"))
    a.on_key("F14")
    s = a.snapshot()
    check("privacy on the main page", (s["title"], "會" in repr(s)), ([("S", "PRIVATE", 10)], False))
    a.on_key("F15")
    check("and shown again", a.snapshot()["title"][0][0], "R")
    a.on_key("F9")
    check("other keys do nothing", a.view_list, False)
    b, _, _ = demo(at(10, 12), allday=False, text=BoxText())
    check("all-day events can be left out", len(b.today_list(b.now())), 5)
    check("INS labels fit the footer", [smooth_width(hint_text(dict(view=v, hint=h)), 7) <= X1 - X0 + 1
                                        for v in ("main", "list") for h in (0, 1, 2)], [True] * 6)
    # ---- drawing: every state stays inside the safe area
    shots = [sn for _, sn in previews()]
    check("sample screens", [sn["state"] for sn in shots], ["next", "now", "list"])
    long = vcal(["DTSTART:20260310T020000Z", "DURATION:PT1H", "SUMMARY:" + "超長會議名稱" * 9,
                 "LOCATION:" + "大樓" * 30],
                ["DTSTART;TZID=No/Zone:20260310T230000", "SUMMARY:" + "A very long meeting title " * 6])
    extra = [dict(shots[0], note="TITLES HIDDEN"), dict(shots[0], hint=0), dict(shots[0], hint=1, flash=True, urgent=True),
             dict(shots[0], old=True, problem="CAL 3: NOT A CALENDAR", day="TOMORROW", left="23H 59M", peek=5),
             dict(shots[0], tzq=True), dict(shots[1], hint=0), dict(shots[1], left="23H 59M", old=True, after="23:00"),
             dict(shots[2], hint=1), dict(shots[2], rows=[], total=0),
             show(9, 0, data=long), show(10, 30, data=long), show(18, 0),
             show(18, 0, data=vcal(["DTSTART;VALUE=DATE:20260314", "SUMMARY:" + "很長的全天活動" * 6]))]
    for k in ("setup", "loading", "error"):
        extra.append(dict(view="main", state=k, hint=-1, note="", clock="09:00", problem="CAL 1: HTTP 404", old=False))
    a, _, _ = demo(at(9, 0), data=long, text=BoxText())
    a.on_key("F14")
    extra.append(a.snapshot())
    for sn in shots + extra:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", (sn["state"], y), True)
                break
    print("nextmeeting sim:", "ok" if ok else "FAILED")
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
