"""ROG AZOTH II Now Playing.

The song playing on this PC: album art, title, artist and album, how far into the track it is, and which player
plays it (Spotify, Windows Media Player, a browser playing YouTube or Spotify web, VLC ... anything that reports to
the Windows media controls). INS plays / pauses, INS+LEFT / RIGHT skip back / forward; INS+ENTER shows the title in
big letters. Titles in Chinese, Japanese or Korean are drawn with a Windows font (GDI).
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS play / pause   INS+LEFT previous track   INS+RIGHT next track   INS+ENTER big text   INS+ESC quit
  Spare keys: F9 play / pause   F10 previous   F11 next   F8 big text   F12 quit
Where the track comes from: Windows 10+ "Global System Media Transport Controls", read by one hidden PowerShell helper
(Windows PowerShell 5.1, no network) that prints one JSON line every 2 seconds and saves the album art to a temporary
file. When PowerShell is blocked or fails, Spotify's window title ("Artist - Title") is read instead. Nothing is sent
anywhere. The media keys are the ordinary Windows media keys.
Needs Windows 10 or later + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, zlib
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
APP = "nowplaying"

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

# ---------------------------------------------------------------- images (parts/image.py)
# load_image(src, w, h, fit) -> rows of (red, green, blue), or None. On Windows GDI+ reads the file (JPEG, PNG, GIF,
# BMP, TIFF); elsewhere, and whenever GDI+ fails, the standard library reads PNG, BMP and baseline JPEG.
import itertools as _itertools
IMG_MAX_SIDE, IMG_MAX_PIXELS, IMG_MAX_BYTES = 16384, 80000000, 40 << 20
IMG_SAMPLES = 4                        # at most 4 x 4 pixels of a picture are averaged for one pixel of the result
PNG_MAGIC = bytes((137, 80, 78, 71, 13, 10, 26, 10))
PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}                  # colour type -> values per pixel
PNG_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}

# A reader returns (width, height, rows, pick): `rows` yields the lines of the picture from the top, in the file's
# own pixel format, and pick(row, x) gives (red, green, blue) of one pixel. Only the pixels that are needed for the
# small screen are ever picked. Anything wrong with a file raises an exception.
def check_size(w, h, side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    if w < 1 or h < 1:
        raise ValueError("no pixels")
    if w > side or h > side or w * h > pixels:
        raise ValueError("too large")

def add_bytes(a, b):
    """Two byte strings of the same length added byte by byte (modulo 256), all at once as two huge numbers."""
    n = len(a)
    low, high = int.from_bytes(bytes((127,)) * n, "little"), int.from_bytes(bytes((128,)) * n, "little")
    x, y = int.from_bytes(a, "little"), int.from_bytes(b, "little")
    return (((x & low) + (y & low)) ^ ((x ^ y) & high)).to_bytes(n, "little")

def unfilter(kind, row, prev, bpp):
    """One line of a PNG without its filter. prev is the line above (already restored), bpp the bytes per pixel."""
    if kind == 0:
        return bytes(row)
    if kind == 2:                                              # Up
        return add_bytes(row, prev)
    n = len(row)
    out = bytearray(row)
    if kind == 1:                                              # Sub: a running sum along the line, channel by channel
        for c in range(bpp):
            out[c::bpp] = bytes(map((255).__and__, _itertools.accumulate(row[c::bpp])))
    elif kind == 3:                                            # Average
        for i in range(min(bpp, n)):
            out[i] = (row[i] + (prev[i] >> 1)) & 255
        for i in range(bpp, n):
            out[i] = (row[i] + ((out[i - bpp] + prev[i]) >> 1)) & 255
    elif kind == 4:                                            # Paeth
        for i in range(min(bpp, n)):
            out[i] = (row[i] + prev[i]) & 255
        for i in range(bpp, n):
            a, b, c = out[i - bpp], prev[i], prev[i - bpp]
            pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - c - c)
            out[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
    else:
        raise ValueError("unknown filter")
    return bytes(out)

def png_head(data, side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    """The first bytes of a PNG file -> (width, height, bit depth, colour type), or ValueError if it cannot be shown."""
    if data[:8] != PNG_MAGIC or data[12:16] != b"IHDR" or len(data) < 33:
        raise ValueError("not a PNG")
    w, h, depth, ctype, comp, filt, lace = struct.unpack(">IIBBBBB", data[16:29])
    check_size(w, h, side, pixels)
    if depth not in PNG_DEPTHS.get(ctype, ()) or comp or filt:
        raise ValueError("unknown kind of PNG")
    if lace:
        raise ValueError("interlaced")
    return w, h, depth, ctype

def png_open(data, side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    w, h, depth, ctype = png_head(data, side, pixels)
    chunks, pos = [], 8
    while pos + 12 <= len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        chunks.append((kind, pos + 8, n))
        pos += 12 + n
    part = {kind: data[at:at + n] for kind, at, n in chunks if kind in (b"PLTE", b"tRNS")}
    step = max(1, depth // 8)                                  # bytes per value (of 16 bits the high byte is used)
    bpp = max(1, PNG_CHANNELS[ctype] * depth // 8)
    stride = (w * PNG_CHANNELS[ctype] * depth + 7) // 8
    def rows():
        z, buf, prev = zlib.decompressobj(), bytearray(), bytes(stride)
        for kind, at, n in chunks:
            if kind != b"IDAT":
                continue
            piece = data[at:at + n]
            while piece:                                       # a little at a time: a large picture never unpacks at once
                buf += z.decompress(piece, 1 << 16)
                piece = z.unconsumed_tail
                o = 0
                while len(buf) - o > stride:
                    prev = unfilter(buf[o], buf[o + 1:o + 1 + stride], prev, bpp)
                    o += stride + 1
                    yield prev
                del buf[:o]
    if ctype in (0, 3):                                        # one value per pixel: grey, or a number in the palette
        top = (1 << min(depth, 8)) - 1
        if ctype == 0:
            table = [(v * 255 // top,) * 3 for v in range(top + 1)]
        else:
            pal, alpha = part.get(b"PLTE", b""), part.get(b"tRNS", b"")
            table = [tuple(pal[i * 3:i * 3 + 3]) for i in range(len(pal) // 3)]
            table = [tuple(v * alpha[i] // 255 for v in c) if i < len(alpha) else c for i, c in enumerate(table)]
            table += [(0, 0, 0)] * (256 - len(table))
        if depth >= 8:
            pick = lambda row, x: table[row[x * step]]
        else:
            pick = lambda row, x: table[row[x * depth >> 3] >> (8 - depth - (x * depth & 7)) & top]
    elif ctype == 2:
        pick = lambda row, x: (row[x * 3 * step], row[x * 3 * step + step], row[x * 3 * step + 2 * step])
    elif ctype == 4:                                           # grey with alpha: over black
        def pick(row, x):
            v = row[x * 2 * step] * row[x * 2 * step + step] // 255
            return v, v, v
    else:                                                      # red, green, blue, alpha: over black
        def pick(row, x):
            i = x * 4 * step
            a = row[i + 3 * step]
            return row[i] * a // 255, row[i + step] * a // 255, row[i + 2 * step] * a // 255
    return w, h, rows(), pick

def bmp_head(data, size, side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    """The first bytes of a BMP file of `size` bytes -> (width, height, bottom-up?, bytes per pixel, offset, stride)."""
    if data[:2] != b"BM" or len(data) < 54:
        raise ValueError("not a BMP")
    off, hsize, w, h, planes, bits, comp = struct.unpack("<IIiiHHI", data[10:34])
    if hsize < 40:
        raise ValueError("old kind of BMP")
    check_size(w, abs(h), side, pixels)
    if bits not in (24, 32) or comp not in (0, 3) or (comp == 3 and bits != 32):
        raise ValueError("unknown kind of BMP")
    if comp == 3 and struct.unpack("<III", data[54:66].ljust(12, bytes(1))) != (0xFF0000, 0xFF00, 0xFF):
        raise ValueError("unusual colour order")
    step = bits // 8
    stride = (w * step + 3) & ~3
    if off < 54 or off + stride * (abs(h) - 1) + w * step > size:
        raise ValueError("cut short")
    return w, abs(h), h > 0, step, off, stride

def bmp_open(data, side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    w, h, flip, step, off, stride = bmp_head(data, len(data), side, pixels)
    def rows():
        for y in range(h):
            at = off + (h - 1 - y if flip else y) * stride
            yield data[at:at + w * step]
    return w, h, rows(), lambda row, x: (row[x * step + 2], row[x * step + 1], row[x * step])

# ---- JPEG (baseline): Huffman decoding, and an inverse DCT that only makes as many pixels as the screen needs
_ZZ = (0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
       35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55,
       62, 63)                                                 # zig-zag position -> place in the 8 x 8 block

def exif_tags(t):
    """The TIFF data of an EXIF block -> {"orientation": 1-8, "date": "YYYY:MM:DD HH:MM:SS"} (keys only when found).
    The date is DateTimeOriginal, else DateTimeDigitized, else DateTime. Never raises on odd data."""
    out = {}
    try:
        e = "<" if t[:2] == b"II" else ">" if t[:2] == b"MM" else ""
        if not e or struct.unpack(e + "H", t[2:4])[0] != 42:
            return out
        def entries(off):
            if off < 8 or off + 2 > len(t):
                return []
            n = min(struct.unpack(e + "H", t[off:off + 2])[0], 400)
            got = []
            for i in range(n):
                p = off + 2 + 12 * i
                if p + 12 > len(t):
                    break
                tag, typ, cnt = struct.unpack(e + "HHI", t[p:p + 8])
                got.append((tag, typ, cnt, t[p + 8:p + 12]))
            return got
        def text(typ, cnt, val):
            if typ != 2 or cnt < 19:
                return None
            at = struct.unpack(e + "I", val)[0]
            s = t[at:at + min(cnt, 40)] if cnt > 4 else val
            return s.split(b"\x00")[0].decode("latin-1").strip() or None
        dates = {}
        for tag, typ, cnt, val in entries(struct.unpack(e + "I", t[4:8])[0]):
            if tag == 0x0112 and typ == 3:
                v = struct.unpack(e + "H", val[:2])[0]
                if 1 <= v <= 8:
                    out["orientation"] = v
            elif tag == 0x0132:
                dates[3] = text(typ, cnt, val)
            elif tag == 0x8769 and typ in (4, 13):
                for tag2, typ2, cnt2, val2 in entries(struct.unpack(e + "I", val)[0]):
                    if tag2 in (0x9003, 0x9004):
                        dates[1 if tag2 == 0x9003 else 2] = text(typ2, cnt2, val2)
        best = [dates[k] for k in sorted(dates) if dates[k]]
        if best:
            out["date"] = best[0]
    except (struct.error, ValueError, IndexError):
        pass
    return out

def read_exif(data):
    """EXIF of a picture from the first bytes of its file (64 KB is plenty): JPEG APP1, or a PNG eXIf chunk. {} if none."""
    try:
        if data[:2] == b"\xff\xd8":
            i = 2
            while i + 4 <= len(data) and data[i] == 0xFF:
                m = data[i + 1]
                if m == 0xFF:
                    i += 1; continue
                if m == 0xDA or m == 0xD9:
                    break
                n = struct.unpack(">H", data[i + 2:i + 4])[0]
                if m == 0xE1 and data[i + 4:i + 10] == b"Exif\x00\x00":
                    return exif_tags(data[i + 10:i + 2 + n])
                i += 2 + n
        elif data[:8] == PNG_MAGIC:
            pos = 8
            while pos + 12 <= len(data):
                n, kind = struct.unpack(">I4s", data[pos:pos + 8])
                if kind == b"eXIf":
                    return exif_tags(data[pos + 8:pos + 8 + n])
                if kind == b"IDAT":
                    break
                pos += 12 + n
    except (struct.error, IndexError):
        pass
    return {}

def _jpg_huff(counts, symbols):
    """A Huffman table as a list of 65536: the next 16 bits -> (code length << 8) | symbol; 0 is not a code."""
    tab, code, k = [0] * 65536, 0, 0
    for size in range(1, 17):
        for _ in range(counts[size - 1]):
            span, start = 1 << (16 - size), code << (16 - size)
            if k >= len(symbols) or start + span > 65536:
                raise ValueError("bad Huffman table")
            tab[start:start + span] = [(size << 8) | symbols[k]] * span
            code += 1; k += 1
        code <<= 1
    return tab

def _jpg_basis(n):
    """n x n weights of the inverse DCT that give n pixels per block side (the centres of 8 / n pixel groups)."""
    d = 8 // n
    return [[(0.5 ** 0.5 if u == 0 else 1.0) * math.cos((2 * (x * d + (d - 1) / 2.0) + 1) * u * math.pi / 16) / 2
             for u in range(n)] for x in range(n)]

def _jpg_scan(segs, comps, mcux, mcuy, ri, n):
    """Decode the entropy-coded data (one piece per restart interval) of an interleaved baseline scan into one plane of
    n x n pixels per block for each component. comps: [H, V, quant (zig-zag order), DC table, AC table, plane, width]."""
    keep = [-1] * 64                                           # zig-zag position -> index among the n x n kept ones
    for k in range(64):
        r, c = divmod(_ZZ[k], 8)
        if r < n and c < n:
            keep[k] = r * n + c
    basis = _jpg_basis(n)
    nn = n * n
    preds = [0] * len(comps)
    si, left = -1, 0
    data, pos, acc, nb, end = b"", 0, 0, 0, 0
    for my in range(mcuy):
        for mx in range(mcux):
            if left == 0:                                      # the next restart interval (or the only one)
                si += 1
                if si >= len(segs):
                    raise ValueError("data ends early")
                data, pos, acc, nb = segs[si] + bytes(8), 0, 0, 0
                end = len(data) - 4
                preds = [0] * len(comps)
                left = ri or (1 << 62)
            left -= 1
            for ci, (ch, cv, q, dct, act, plane, pw) in enumerate(comps):
                for by in range(cv):
                    for bx in range(ch):
                        if nb < 32:
                            if pos > end:
                                raise ValueError("data ends early")
                            acc = (acc << 32) | int.from_bytes(data[pos:pos + 4], "big"); pos += 4; nb += 32
                        e = dct[(acc >> (nb - 16)) & 0xFFFF]
                        if not e:
                            raise ValueError("bad code")
                        nb -= e >> 8
                        s = e & 255
                        if s:
                            v = (acc >> (nb - s)) & ((1 << s) - 1); nb -= s
                            if v < (1 << (s - 1)):
                                v -= (1 << s) - 1
                            preds[ci] += v
                        coef = None
                        k = 1
                        while k < 64:
                            if nb < 32:
                                if pos > end:
                                    raise ValueError("data ends early")
                                acc = (acc << 32) | int.from_bytes(data[pos:pos + 4], "big"); pos += 4; nb += 32
                            e = act[(acc >> (nb - 16)) & 0xFFFF]
                            if not e:
                                raise ValueError("bad code")
                            nb -= e >> 8
                            s = e & 15
                            if not s:
                                if e & 0xF0 != 0xF0:
                                    break                      # end of block
                                k += 16
                                continue
                            k += (e >> 4) & 15
                            if k < 64 and keep[k] >= 0:
                                v = (acc >> (nb - s)) & ((1 << s) - 1)
                                if v < (1 << (s - 1)):
                                    v -= (1 << s) - 1
                                if coef is None:
                                    coef = [0.0] * nn
                                coef[keep[k]] = v * q[k]
                            nb -= s
                            k += 1
                        acc &= (1 << nb) - 1
                        x0, y0 = (mx * ch + bx) * n, (my * cv + by) * n
                        dc = preds[ci] * q[0]
                        if coef is None:                       # a flat block: one value
                            val = int(dc / 8.0 + 128.5)
                            val = 0 if val < 0 else 255 if val > 255 else val
                            row = bytes((val,)) * n
                            for y in range(n):
                                at = (y0 + y) * pw + x0
                                plane[at:at + n] = row
                            continue
                        coef[0] = dc
                        tmp = [[sum(coef[v * n + u] * bx_[u] for u in range(n)) for bx_ in basis] for v in range(n)]
                        for y in range(n):
                            by_ = basis[y]
                            at = (y0 + y) * pw + x0
                            for x in range(n):
                                val = int(sum(by_[v] * tmp[v][x] for v in range(n)) + 128.5)
                                plane[at + x] = 0 if val < 0 else 255 if val > 255 else val

def jpeg_open(data, tw=0, th=0, side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    """A baseline JPEG -> (width, height, rows, pick) at the smallest of 1/8, 1/4, 1/2 or full size that still has at
    least tw x th pixels, already turned upright by its EXIF orientation. Progressive JPEG raises ValueError."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    qt, hts, comps, ri, orient, adobe = {}, {}, [], 0, 1, None
    w = h = 0
    i = 2
    while True:
        if i + 4 > len(data):
            raise ValueError("no picture data")
        if data[i] != 0xFF:
            raise ValueError("bad marker")
        m = data[i + 1]
        if m == 0xFF or m == 0x01 or 0xD0 <= m <= 0xD8:
            i += 1 if m == 0xFF else 2
            continue
        if m == 0xD9:
            raise ValueError("no picture data")
        n = struct.unpack(">H", data[i + 2:i + 4])[0]
        seg = data[i + 4:i + 2 + n]
        if len(seg) != n - 2:
            raise ValueError("cut short")
        if m == 0xDB:                                          # quantisation tables
            p = 0
            while p < len(seg):
                prec, tq = seg[p] >> 4, seg[p] & 15
                if prec:
                    qt[tq] = list(struct.unpack(">64H", seg[p + 1:p + 129])); p += 129
                else:
                    qt[tq] = list(seg[p + 1:p + 65]); p += 65
                if len(qt[tq]) != 64:
                    raise ValueError("bad table")
        elif m == 0xC4:                                        # Huffman tables
            p = 0
            while p < len(seg):
                tc_th, counts = seg[p], seg[p + 1:p + 17]
                total = sum(counts)
                hts[tc_th >> 4, tc_th & 15] = _jpg_huff(counts, seg[p + 17:p + 17 + total])
                p += 17 + total
        elif m in (0xC0, 0xC1):                                # baseline / extended, 8 bits
            prec, h, w, nc = struct.unpack(">BHHB", seg[:6])
            if prec != 8 or nc not in (1, 3):
                raise ValueError("unsupported JPEG")
            check_size(w, h, side, pixels)
            comps = [list(seg[6 + 3 * k:9 + 3 * k]) for k in range(nc)]     # id, sampling, table
            if nc == 1:
                comps[0][1] = 0x11                             # one component: never sub-sampled
        elif 0xC2 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            raise ValueError("progressive or other unsupported JPEG")
        elif m == 0xDD:
            ri = struct.unpack(">H", seg[:2])[0]
        elif m == 0xE1 and seg[:6] == b"Exif\x00\x00":
            orient = exif_tags(seg[6:]).get("orientation", 1)
        elif m == 0xEE and seg[:5] == b"Adobe" and len(seg) >= 12:
            adobe = seg[11]
        elif m == 0xDA:
            break
        i += 2 + n
    if not comps:
        raise ValueError("no frame header")
    ns = seg[0]
    if ns != len(comps):
        raise ValueError("non-interleaved scan")
    sel = {seg[1 + 2 * k]: seg[2 + 2 * k] for k in range(ns)}
    hmax = max(c[1] >> 4 for c in comps)
    vmax = max(c[1] & 15 for c in comps)
    if not (1 <= hmax <= 4 and 1 <= vmax <= 4):
        raise ValueError("bad sampling")
    d = 1
    for dd in (8, 4, 2):
        if -(-w // dd) >= tw and -(-h // dd) >= th:
            d = dd
            break
    nb = 8 // d
    mcux, mcuy = -(-w // (8 * hmax)), -(-h // (8 * vmax))
    planes = []
    for cid, samp, tq in comps:
        ch, cv = samp >> 4, samp & 15
        if not (1 <= ch <= 4 and 1 <= cv <= 4) or cid not in sel or tq not in qt:
            raise ValueError("bad component")
        dc, ac = (0, sel[cid] >> 4), (1, sel[cid] & 15)
        if dc not in hts or ac not in hts:
            raise ValueError("missing Huffman table")
        pw = mcux * ch * nb
        planes.append([ch, cv, qt[tq], hts[dc], hts[ac], bytearray(pw * mcuy * cv * nb), pw])
    start = i + 2 + n
    segs, j, piece = [], start, start
    while True:                                                # cut the data at restart markers and at its end
        k = data.find(b"\xff", j)
        if k < 0 or k + 1 >= len(data):
            segs.append(data[piece:]); break
        nxt = data[k + 1]
        if nxt == 0 or nxt == 0xFF:
            j = k + (2 if nxt == 0 else 1)
        elif 0xD0 <= nxt <= 0xD7:
            segs.append(data[piece:k]); piece = j = k + 2
        else:
            segs.append(data[piece:k]); break
    segs = [s.replace(b"\xff\x00", b"\xff") for s in segs]
    _jpg_scan(segs, planes, mcux, mcuy, ri, nb)
    rw, rh = -(-w // d), -(-h // d)
    ycc = len(planes) == 3 and adobe != 0 and not (adobe is None and [c[0] for c in comps] == [82, 71, 66])
    lines = []
    for y in range(rh):
        if len(planes) == 1:
            p = planes[0]
            at = y * p[6]
            lines.append([(v, v, v) for v in p[5][at:at + rw]])
            continue
        rows3 = []
        for ch, cv, _, _, _, plane, pw in planes:
            at = (y * cv // vmax) * pw
            rows3.append([plane[at + x * ch // hmax] for x in range(rw)] if (ch, cv) != (hmax, vmax)
                         else plane[at:at + rw])
        if not ycc:                                            # Adobe transform 0: the three are red, green, blue
            lines.append(list(zip(*rows3)))
            continue
        line = []
        for yy, cb, cr in zip(*rows3):
            cb -= 128; cr -= 128
            r, g, b = int(yy + 1.402 * cr + 0.5), int(yy - 0.344136 * cb - 0.714136 * cr + 0.5), int(yy + 1.772 * cb + 0.5)
            line.append((0 if r < 0 else 255 if r > 255 else r, 0 if g < 0 else 255 if g > 255 else g,
                         0 if b < 0 else 255 if b > 255 else b))
        lines.append(line)
    lines = img_orient(lines, orient)
    return len(lines[0]), len(lines), iter(lines), lambda row, x: row[x]

def img_orient(rows, orient):
    """Rows of pixels turned upright for an EXIF orientation (1 upright, 3 upside down, 6 and 8 turned, 2/4/5/7 mirrored)."""
    if orient == 2:
        return [r[::-1] for r in rows]
    if orient == 3:
        return [r[::-1] for r in rows[::-1]]
    if orient == 4:
        return rows[::-1]
    if orient == 5:
        return [list(c) for c in zip(*rows)]
    if orient == 6:
        return [list(c) for c in zip(*rows[::-1])]
    if orient == 7:
        return [list(c)[::-1] for c in zip(*rows)][::-1]
    if orient == 8:
        return [list(c) for c in zip(*rows)][::-1]
    return rows

# ---- scaling: box averaging, at most IMG_SAMPLES x IMG_SAMPLES pixels of the picture per pixel of the result
def img_place(w, h, tw, th, mode):
    """Where a picture of w x h goes on tw x th: (the part of it that is used: x, y, w, h), (where: x, y, w, h).
    "fill" cuts off what does not fit the shape of the target, "fit" keeps everything and leaves black bars."""
    wide = w * th >= h * tw
    if mode == "fit":
        dw, dh = (tw, max(1, (h * tw + w // 2) // w)) if wide else (max(1, (w * th + h // 2) // h), th)
        return (0, 0, w, h), ((tw - dw) // 2, (th - dh) // 2, dw, dh)
    if wide:
        cw = max(1, (h * tw + th // 2) // th)
        return ((w - cw) // 2, 0, cw, h), (0, 0, tw, th)
    ch = max(1, (w * th + tw // 2) // tw)
    return (0, (h - ch) // 2, w, ch), (0, 0, tw, th)

def img_spans(start, length, n):
    """`length` picture pixels from `start` on, shared out over n target pixels: for each, the positions to average.
    A target pixel covers a box of the picture; of a box wider than IMG_SAMPLES only that many positions are taken."""
    out = []
    for i in range(n):
        lo = start + i * length // n
        hi = max(lo, start + ((i + 1) * length + n - 1) // n - 1)
        k = hi - lo + 1
        out.append(tuple(lo + (2 * j + 1) * k // (2 * IMG_SAMPLES) for j in range(IMG_SAMPLES)) if k > IMG_SAMPLES
                   else tuple(range(lo, hi + 1)))
    return out

def img_scale(w, h, rows, pick, tw, th, mode="fill"):
    """A picture from a reader -> tw x th pixels of 3 bytes in the canvas's order (blue, green, red)."""
    (sx, sy, sw, sh), (dx, dy, dw, dh) = img_place(w, h, tw, th, mode)
    cols, lines = img_spans(sx, sw, dw), img_spans(sy, sh, dh)
    need = {}                                                  # line of the picture -> lines of the result it goes into
    for oy, ys in enumerate(lines):
        for y in ys:
            need.setdefault(y, []).append(oy)
    last, got, sums = max(need), 0, [None] * dh
    for y, row in enumerate(rows):
        if y in need:
            line = []
            for xs in cols:
                r = g = b = 0
                for x in xs:
                    p = pick(row, x)
                    r += p[0]; g += p[1]; b += p[2]
                line += (b, g, r)
            for oy in need[y]:
                sums[oy] = line if sums[oy] is None else [u + v for u, v in zip(sums[oy], line)]
            got += 1
        if y >= last:
            break
    if got < len(need):
        raise ValueError("the picture ends early")
    out = bytearray(tw * th * 3)
    for oy in range(dh):
        at, k, ny, acc = ((dy + oy) * tw + dx) * 3, 0, len(lines[oy]), sums[oy]
        for xs in cols:
            dd = ny * len(xs)
            half = dd // 2
            out[at], out[at + 1], out[at + 2] = (acc[k] + half) // dd, (acc[k + 1] + half) // dd, (acc[k + 2] + half) // dd
            at += 3; k += 3
    return bytes(out)

def img_kind(data):
    """"png", "bmp", "jpeg" or "" from the first bytes of a file (never from its name)."""
    return "png" if data[:8] == PNG_MAGIC else "bmp" if data[:2] == b"BM" else "jpeg" if data[:3] == b"\xff\xd8\xff" else ""

def img_frame(data, tw, th, mode="fill", side=IMG_MAX_SIDE, pixels=IMG_MAX_PIXELS):
    """The bytes of a PNG, BMP or baseline JPEG file -> tw x th pixels as blue, green, red bytes. Raises when unreadable."""
    kind = img_kind(data)
    if kind == "png":
        w, h, rows, pick = png_open(data, side, pixels)
    elif kind == "bmp":
        w, h, rows, pick = bmp_open(data, side, pixels)
    elif kind == "jpeg":
        w, h, rows, pick = jpeg_open(data, tw, th, side, pixels)
    else:
        raise ValueError("unknown kind of picture")
    return img_scale(w, h, rows, pick, tw, th, mode)

def img_rows(frame, tw, th):
    """Blue, green, red bytes -> rows of (red, green, blue)."""
    return [[(frame[i + 2], frame[i + 1], frame[i]) for i in range((y * tw) * 3, (y + 1) * tw * 3, 3)] for y in range(th)]

# ---- Windows: GDI+ reads every common format (JPEG of any kind, PNG, GIF, BMP, TIFF) quickly and scales it well
_IMG_GDIP = {}
_GDIP_FLIP = {2: 4, 3: 2, 4: 6, 5: 5, 6: 1, 7: 7, 8: 3}         # EXIF orientation -> GDI+ RotateFlipType

def _gdip():
    """(gdiplus, shlwapi) with every function used declared, GDI+ started once; None away from Windows or on failure."""
    if "dll" in _IMG_GDIP:
        return _IMG_GDIP["dll"]
    _IMG_GDIP["dll"] = None
    if os.name != "nt":
        return None
    try:
        g, shl = ctypes.WinDLL("gdiplus"), ctypes.WinDLL("shlwapi")
        P, U, I = ctypes.c_void_p, ctypes.c_uint, ctypes.c_int
        PP, PU = ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint)
        for name, args in (("GdiplusStartup", [ctypes.POINTER(ctypes.c_size_t), P, P]),
                           ("GdipCreateBitmapFromFile", [ctypes.c_wchar_p, PP]),
                           ("GdipCreateBitmapFromStream", [P, PP]),
                           ("GdipGetImageWidth", [P, PU]), ("GdipGetImageHeight", [P, PU]),
                           ("GdipGetPropertyItemSize", [P, ctypes.c_ulong, PU]),
                           ("GdipGetPropertyItem", [P, ctypes.c_ulong, U, P]),
                           ("GdipImageRotateFlip", [P, I]),
                           ("GdipCreateBitmapFromScan0", [I, I, I, I, P, PP]),
                           ("GdipGetImageGraphicsContext", [P, PP]),
                           ("GdipSetInterpolationMode", [P, I]), ("GdipSetPixelOffsetMode", [P, I]),
                           ("GdipGraphicsClear", [P, ctypes.c_uint32]),
                           ("GdipCreateImageAttributes", [PP]),
                           ("GdipSetImageAttributesWrapMode", [P, I, ctypes.c_uint32, I]),
                           ("GdipDisposeImageAttributes", [P]),
                           ("GdipDrawImageRectRectI", [P, P, I, I, I, I, I, I, I, I, I, P, P, P]),
                           ("GdipBitmapLockBits", [P, P, U, I, P]), ("GdipBitmapUnlockBits", [P, P]),
                           ("GdipDeleteGraphics", [P]), ("GdipDisposeImage", [P])):
            f = getattr(g, name)
            f.argtypes, f.restype = args, ctypes.c_int
        shl.SHCreateMemStream.argtypes, shl.SHCreateMemStream.restype = [ctypes.c_char_p, ctypes.c_uint], ctypes.c_void_p
        class StartupInput(ctypes.Structure):
            _fields_ = [("version", ctypes.c_uint32), ("callback", ctypes.c_void_p),
                        ("no_thread", ctypes.c_int), ("no_codecs", ctypes.c_int)]
        token, inp = ctypes.c_size_t(0), StartupInput(1, None, 0, 0)
        if g.GdiplusStartup(ctypes.byref(token), ctypes.byref(inp), None) == 0:
            _IMG_GDIP["dll"] = (g, shl)
    except Exception:
        pass
    return _IMG_GDIP["dll"]

def _gdip_orientation(g, img):
    """EXIF orientation (PropertyTagOrientation 0x0112) of a GDI+ image, 1 when it has none."""
    class PropItem(ctypes.Structure):
        _fields_ = [("id", ctypes.c_ulong), ("length", ctypes.c_ulong), ("type", ctypes.c_ushort), ("value", ctypes.c_void_p)]
    size = ctypes.c_uint(0)
    if g.GdipGetPropertyItemSize(img, 0x0112, ctypes.byref(size)) != 0 or size.value < ctypes.sizeof(PropItem):
        return 1
    buf = ctypes.create_string_buffer(size.value)
    if g.GdipGetPropertyItem(img, 0x0112, size.value, ctypes.byref(buf)) != 0:
        return 1
    item = ctypes.cast(buf, ctypes.POINTER(PropItem)).contents
    if item.type != 3 or item.length < 2 or not item.value:
        return 1
    return ctypes.cast(item.value, ctypes.POINTER(ctypes.c_ushort))[0]

def _com_release(p):
    """IUnknown::Release of a COM object (the third entry of its table of functions)."""
    table = ctypes.cast(p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(p)

def _gdip_load(src, tw, th, mode):
    """A picture file or its bytes -> tw x th pixels as blue, green, red bytes, through GDI+; None if it cannot."""
    dll = _gdip()
    if dll is None:
        return None
    g, shl = dll
    class BitmapData(ctypes.Structure):
        _fields_ = [("w", ctypes.c_uint), ("h", ctypes.c_uint), ("stride", ctypes.c_int), ("fmt", ctypes.c_int),
                    ("scan0", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]
    img, out, gr, attr = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    stream, locked, bd = None, False, BitmapData()
    try:
        if isinstance(src, (bytes, bytearray)):
            stream = shl.SHCreateMemStream(bytes(src), len(src))
            if not stream or g.GdipCreateBitmapFromStream(stream, ctypes.byref(img)) != 0:
                return None
        elif g.GdipCreateBitmapFromFile(str(src), ctypes.byref(img)) != 0:
            return None
        if not img.value:
            return None
        turn = _GDIP_FLIP.get(_gdip_orientation(g, img))
        if turn is not None:
            g.GdipImageRotateFlip(img, turn)
        w, h = ctypes.c_uint(0), ctypes.c_uint(0)
        g.GdipGetImageWidth(img, ctypes.byref(w)); g.GdipGetImageHeight(img, ctypes.byref(h))
        if not w.value or not h.value:
            return None
        (sx, sy, sw, sh), (dx, dy, dw, dh) = img_place(w.value, h.value, tw, th, mode)
        if g.GdipCreateBitmapFromScan0(tw, th, 0, 0x26200A, None, ctypes.byref(out)) != 0 or not out.value:
            return None                                        # 0x26200A: 32 bits per pixel, ARGB
        if g.GdipGetImageGraphicsContext(out, ctypes.byref(gr)) != 0 or not gr.value:
            return None
        g.GdipGraphicsClear(gr, 0xFF000000)
        g.GdipSetInterpolationMode(gr, 7)                      # high quality bicubic
        g.GdipSetPixelOffsetMode(gr, 4)                        # half: no half-pixel shift
        if g.GdipCreateImageAttributes(ctypes.byref(attr)) == 0 and attr.value:
            g.GdipSetImageAttributesWrapMode(attr, 3, 0, 0)    # mirror at the edges: no dark border from the filter
        if g.GdipDrawImageRectRectI(gr, img, dx, dy, dw, dh, sx, sy, sw, sh, 2, attr, None, None) != 0:
            return None
        g.GdipDeleteGraphics(gr)
        gr = ctypes.c_void_p()
        rect = (ctypes.c_int * 4)(0, 0, tw, th)
        if g.GdipBitmapLockBits(out, ctypes.byref(rect), 1, 0x26200A, ctypes.byref(bd)) != 0 or not bd.scan0:
            return None
        locked = True
        frame = bytearray()
        for y in range(th):
            line = ctypes.string_at(bd.scan0 + y * bd.stride, tw * 4)
            row = bytearray(tw * 3)
            row[0::3], row[1::3], row[2::3] = line[0::4], line[1::4], line[2::4]
            frame += row
        return bytes(frame)
    except Exception:
        return None
    finally:
        try:
            if locked:
                g.GdipBitmapUnlockBits(out, ctypes.byref(bd))
            if gr.value:
                g.GdipDeleteGraphics(gr)
            if attr.value:
                g.GdipDisposeImageAttributes(attr)
            if out.value:
                g.GdipDisposeImage(out)
            if img.value:
                g.GdipDisposeImage(img)
            if stream:
                _com_release(stream)
        except Exception:
            pass

def load_frame(src, w, h, fit="fill"):
    """A picture (a file's path, or its bytes) scaled to w x h as blue, green, red bytes (the canvas's order), or None.
    fit: "fill" crops to fill, "fit" shows all of it on black. Turned upright by EXIF orientation. Never raises."""
    try:
        fit = fit if fit in ("fill", "fit") else "fill"
        if os.name == "nt":
            frame = _gdip_load(src, w, h, fit)
            if frame is not None:
                return frame
        if isinstance(src, (bytes, bytearray)):
            data = bytes(src)
        else:
            with open(src, "rb") as f:
                data = f.read(IMG_MAX_BYTES + 1)
        if len(data) > IMG_MAX_BYTES:
            return None
        return img_frame(data, w, h, fit)
    except Exception:
        return None

def load_image(src, w, h, fit="fill"):
    """A picture (a file's path, or its bytes) scaled to w x h as rows of (red, green, blue), or None. Never raises."""
    frame = load_frame(src, w, h, fit)
    return None if frame is None else img_rows(frame, w, h)

# ---------------------------------------------------------------- the app
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+LEFT": "F10", "INS+RIGHT": "F11", "INS+ENTER": "F8", "INS+SPACE": "F9",
            "INS+BACKSPACE": None}
# key -> (virtual-key code, what the footer says); F8 is not a media key: it switches the view
MEDIA = {"F9": (0xB3, "PLAY / PAUSE"), "F10": (0xB1, "PREVIOUS TRACK"), "F11": (0xB0, "NEXT TRACK")}
ACCENT = SYS_GREEN
ART = 46                               # album art: ART x ART pixels at the top left
AX, AY = X0 + 1, 14
TX = AX + ART + 5                      # the text column right of the art
TW = R - TX + 1
LIVE_S = 8                             # helper data older than this: the helper is not answering
WINDOW_S = 2                           # Spotify's window title is read this often (only while the helper is not live)
HINT_S, NOTE_S = 6, 2.5
MAX_TEXT = 200
STATUS = {0: "stopped", 1: "stopped", 2: "changing", 3: "stopped", 4: "playing", 5: "paused"}   # the WinRT enum
PLACEHOLDER = (SYS_PINK, SYS_PURPLE, SYS_BLUE, SYS_TEAL, SYS_ORANGE, SYS_INDIGO)

# ---------------------------------------------------------------- the PowerShell helper (Windows PowerShell 5.1)
# Loads the WinRT media-control types, waits on their async calls through the generic AsTask(IAsyncOperation<T>)
# found by reflection, and prints one JSON line every 2 seconds. Non-ASCII is escaped as \uXXXX so the console's
# code page cannot spoil Chinese titles. The album art is written to %TEMP% only when the track changes.
# No double quotes anywhere: the whole script travels as one -Command argument.
PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Wait-Op($op, [Type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
  if (-not $task.Wait(5000)) { throw 'timeout' }
  $task.Result
}
function Emit($o) {
  $j = $o | ConvertTo-Json -Compress
  $j = [regex]::Replace($j, '[^\x00-\x7f]', { param($m) '\u{0:x4}' -f [int][char]$m.Value })
  try { [Console]::Out.WriteLine($j); [Console]::Out.Flush() } catch { exit 0 }
}
$M = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
$P = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties]   # loaded with $M
try { $S = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType=WindowsRuntime] }
catch { $S = $null }   # no album art then, the rest still works
$mgr = Wait-Op ($M::RequestAsync()) $M
$last = ''; $thumb = ''; $n = 0
while ($true) {
  try {
    $s = $null
    foreach ($x in $mgr.GetSessions()) {
      if ($x.GetPlaybackInfo().PlaybackStatus.ToString() -eq 'Playing') { $s = $x; break } }
    if ($null -eq $s) { $s = $mgr.GetCurrentSession() }
    if ($null -eq $s) { Emit @{ none = 1 } }
    else {
      $p = Wait-Op ($s.TryGetMediaPropertiesAsync()) $P
      $key = $s.SourceAppUserModelId + '|' + $p.Title + '|' + $p.Artist + '|' + $p.AlbumTitle
      if ($key -ne $last) {
        $thumb = ''
        if ($null -ne $p.Thumbnail -and $null -ne $S) {
          try {
            $n++; $f = Join-Path $env:TEMP ('azoth_nowplaying_' + ($n % 3) + '.img')
            $st = Wait-Op ($p.Thumbnail.OpenReadAsync()) $S
            $in = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($st)
            $out = [System.IO.File]::Create($f); $in.CopyTo($out); $out.Close(); $in.Close()
            $thumb = $f; $last = $key
          } catch { $thumb = '' }
        }
      }
      $tl = $s.GetTimelineProperties()
      Emit @{ app = $s.SourceAppUserModelId; title = $p.Title; artist = $p.Artist; album = $p.AlbumTitle;
        status = $s.GetPlaybackInfo().PlaybackStatus.ToString(); pos = $tl.Position.TotalSeconds;
        start = $tl.StartTime.TotalSeconds; end = $tl.EndTime.TotalSeconds;
        age = ([DateTimeOffset]::Now - $tl.LastUpdatedTime).TotalSeconds; thumb = $thumb }
    }
  } catch { Emit @{ err = $_.Exception.Message } }
  Start-Sleep -Seconds 2
}
"""

def spawn_helper():
    """Start the hidden PowerShell helper; its stdout gives one JSON line every 2 seconds. Raises away from Windows."""
    if os.name != "nt":
        raise OSError("needs Windows")
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    exe = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    if not os.path.exists(exe):
        exe = "powershell.exe"
    return subprocess.Popen([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", PS_SCRIPT],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=0x08000000)              # CREATE_NO_WINDOW

def send_media(vk):
    """Press and release one media key for the whole system. True when it was sent, False away from Windows."""
    if os.name != "nt":
        return False
    try:
        u = ctypes.WinDLL("user32")
        u.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_uint32, ctypes.c_size_t]
        u.keybd_event.restype = None
        u.keybd_event(vk, 0, 0x1, 0)                           # KEYEVENTF_EXTENDEDKEY: key down
        u.keybd_event(vk, 0, 0x1 | 0x2, 0)                     # ... | KEYEVENTF_KEYUP
        return True
    except Exception:
        return False

def spotify_titles():
    """Titles of the visible windows of Spotify.exe, or None when windows cannot be read (not Windows)."""
    if os.name != "nt":
        return None
    try:
        u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        u.EnumWindows.argtypes = [proc, wt.LPARAM]
        u.EnumWindows.restype = wt.BOOL
        u.IsWindowVisible.argtypes = [wt.HWND]
        u.GetWindowTextLengthW.argtypes = [wt.HWND]
        u.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        u.GetWindowThreadProcessId.restype = wt.DWORD
        k.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k.OpenProcess.restype = wt.HANDLE
        k.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
        k.QueryFullProcessImageNameW.restype = wt.BOOL
        k.CloseHandle.argtypes = [wt.HANDLE]
        names, out = {}, []
        def exe_of(pid):
            if pid not in names:
                names[pid] = ""
                h = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
                if h:
                    try:
                        buf, size = ctypes.create_unicode_buffer(520), wt.DWORD(520)
                        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                            names[pid] = os.path.basename(buf.value).lower()
                    finally:
                        k.CloseHandle(h)
            return names[pid]
        def each(hwnd, _):
            try:
                n = u.GetWindowTextLengthW(hwnd)
                if n and u.IsWindowVisible(hwnd):
                    pid = wt.DWORD()
                    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if exe_of(pid.value) == "spotify.exe":
                        buf = ctypes.create_unicode_buffer(n + 1)
                        u.GetWindowTextW(hwnd, buf, n + 1)
                        out.append(buf.value)
            except Exception:
                pass
            return True
        u.EnumWindows(proc(each), 0)
        return out
    except Exception:
        return None

# ---------------------------------------------------------------- parsing
def text_of(v):
    """A string field from the helper: None, numbers and odd values become text or ""; control characters go."""
    if v is None or isinstance(v, (dict, list)):
        return ""
    s = "".join(c if c >= " " and c != "\x7f" else " " for c in str(v))
    return " ".join(s.split())[:MAX_TEXT]

def num_of(v):
    """A number field: a float, or None when missing or not a finite number."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None

def status_of(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return STATUS.get(int(v), "stopped")
    s = text_of(v).lower()
    return s if s in ("playing", "paused", "changing") else "stopped"

def parse_line(line):
    """One line from the helper -> {"none": True}, {"err": text}, a track dict, or None for anything unusable."""
    if isinstance(line, bytes):
        line = line.decode("utf-8", "replace")
    try:
        d = json.loads(line.strip().lstrip("\ufeff"))
    except (ValueError, AttributeError):
        return None
    if not isinstance(d, dict):
        return None
    if d.get("none"):
        return {"none": True}
    if "err" in d:
        return {"err": text_of(d.get("err"))[:60] or "error"}
    start, end, pos = num_of(d.get("start")) or 0.0, num_of(d.get("end")), num_of(d.get("pos"))
    dur = (end - start) if end is not None and end > start else 0.0
    t = dict(app=text_of(d.get("app")), title=text_of(d.get("title")), artist=text_of(d.get("artist")),
             album=text_of(d.get("album")), status=status_of(d.get("status")),
             pos=max(0.0, (pos or 0.0) - start) if pos is not None else None, dur=dur,
             age=num_of(d.get("age")), thumb=text_of(d.get("thumb")))
    if not t["title"] and not t["artist"]:
        return {"none": True}
    return t

def track_key(t):
    return (t.get("app", ""), t.get("title", ""), t.get("artist", ""), t.get("album", ""))

def app_label(aumid):
    """The player's name from its AppUserModelId: "Spotify.exe" -> SPOTIFY, "MSEdge" -> EDGE ..."""
    a = (aumid or "").strip()
    low = a.lower()
    for part, name in (("spotify", "SPOTIFY"), ("zunemusic", "MEDIA PLAYER"), ("zunevideo", "MOVIES & TV"),
                       ("msedge", "EDGE"), ("chrome", "CHROME"), ("firefox", "FIREFOX"), ("308046b0af4a39cb", "FIREFOX"),
                       ("vlc", "VLC"), ("opera", "OPERA"), ("brave", "BRAVE"), ("itunes", "ITUNES"),
                       ("applemusic", "APPLE MUSIC"), ("foobar", "FOOBAR2000"), ("tidal", "TIDAL"), ("deezer", "DEEZER"),
                       ("youtube", "YT MUSIC"), ("windowsmediaplayer", "MEDIA PLAYER"), ("wmplayer", "MEDIA PLAYER")):
        if part in low:
            return name
    a = a.split("!")[-1]
    a = a[:-4] if a.lower().endswith(".exe") else a
    a = a.split("_")[0].split("\\")[-1].split(".")[-1]
    return ascii_only(a)[:12] or "MEDIA"

def parse_spotify_title(t):
    """A Spotify window title -> ("playing", artist, title), ("paused", "", ""), or None (not the main window).
    The main window says "Artist - Title" while a song plays (the title itself may contain " - ") and "Spotify",
    "Spotify Premium" or "Spotify Free" while paused."""
    t = " ".join((t or "").split())
    if not t or "GDI+" in t or t in ("Default IME", "MSCTFIME UI"):
        return None
    if t.lower() in ("spotify", "spotify premium", "spotify free"):
        return ("paused", "", "")
    artist, sep, title = t.partition(" - ")
    if sep and artist and title:
        return ("playing", artist, title)
    return ("playing", "", t)

def best_spotify(titles):
    """The most telling of Spotify's window titles: a playing song first, then the paused main window."""
    found = [p for p in (parse_spotify_title(t) for t in titles or []) if p]
    for p in found:
        if p[0] == "playing" and p[1]:
            return p
    for p in found:
        if p[0] == "paused":
            return p
    return found[0] if found else None

def position(t, since):
    """(seconds into the track, its length) `since` seconds after the helper's line; the length is 0 when unknown.
    The timeline is as of LastUpdatedTime (`age` seconds before the line); while playing it moves on with the clock."""
    if t.get("pos") is None:
        return None, t.get("dur") or 0.0
    pos, dur = t["pos"], t.get("dur") or 0.0
    if t.get("status") == "playing":
        age = t.get("age")
        pos += (age if age is not None and 0 <= age <= 6 * 3600 else 0.0) + max(0.0, since)
    if dur > 0:
        pos = min(pos, dur)
    return max(0.0, pos), dur

def fmt_time(s):
    s = int(max(0, s or 0))
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)

class Backoff:
    """When to (re)start the helper: soon after a long healthy run, later and later after quick failures."""
    def __init__(self):
        self.fails, self.next_at, self.started, self.got = 0, 0.0, 0.0, False
    def due(self, now):
        return now >= self.next_at
    def start(self, now):
        self.started, self.got = now, False
    def data(self):
        self.got = True
    def exited(self, now):
        if self.got and now - self.started >= 30:
            self.fails = 0
            self.next_at = now + 2
        else:
            self.fails += 1
            self.next_at = now + min(300, 5 * 2 ** (self.fails - 1))
    def broken(self):
        """True after three failures in a row: Spotify's window is read meanwhile."""
        return self.fails >= 3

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
    """A Windows font with glyphs for the text: Malgun Gothic for Hangul, Microsoft JhengHei (it has kana too) else."""
    if any(0xAC00 <= ord(c) <= 0xD7A3 or 0x1100 <= ord(c) <= 0x11FF or 0x3130 <= ord(c) <= 0x318F for c in s):
        return "Malgun Gothic"
    return "Microsoft JhengHei"

def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with the kit typeface (as in news)."""
    WB, HB = 256, 28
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
    """Break text into lines of at most `width` pixels, character by character (CJK has no spaces); the last line
    ends with an ellipsis when it does not all fit."""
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
    """Kit-typeface text in at most `maxlines` lines, broken at spaces, the last one trimmed."""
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

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, mono=time.monotonic, spawn=None, titles=None, send=None, decode=None, text=None):
        """mono: clock; spawn() -> a process whose stdout yields the helper's lines; titles() -> Spotify's window
        titles or None; send(vk) -> True when the media key went out; decode(path) -> art frame or None;
        text: a GdiText-like object for non-Latin titles (None: made on Windows when first needed)."""
        self.persist, self.mono = persist, mono
        self.spawn, self.titles, self.send = spawn or spawn_helper, titles or spotify_titles, send or send_media
        self.decode = decode or (lambda path: load_frame(path, ART, ART, "fill"))
        self.text, self.text_ready, self.cache = text, text is not None, {}
        self.lock, self.stopping, self.threads, self.proc = threading.Lock(), threading.Event(), [], None
        self.backoff = Backoff()
        self.g, self.g_at, self.g_err = None, -1e9, ""               # the helper's last good line and when it came
        self.w, self.w_at, self.w_track, self.w_none = None, -1e9, None, False   # Spotify's window (the fallback)
        self.key, self.changes, self.thumb, self.art = None, 0, "", None
        self.big = load_settings({"big": False})["big"] if persist else False
        now = mono()
        self.hint_until, self.note, self.note_until, self.started = now + HINT_S, "", 0.0, now
    def start(self):
        if not self.threads:
            for fn in (self._helper_loop, self._window_loop):
                th = threading.Thread(target=fn, daemon=True)
                th.start()
                self.threads.append(th)
    def stop(self):
        self.stopping.set()
        p = self.proc
        if p is not None:
            try:
                p.kill()
            except Exception:
                pass
    # ---- the helper
    def _helper_loop(self):
        while not self.stopping.is_set():
            now = self.mono()
            if not self.backoff.due(now):
                self.stopping.wait(min(1.0, max(0.05, self.backoff.next_at - now)))
                continue
            self.run_helper_once()
    def run_helper_once(self):
        """Start the helper, read its lines until it ends (or the app stops), then plan the next start."""
        self.backoff.start(self.mono())
        try:
            p = self.spawn()
        except Exception:
            self.backoff.exited(self.mono())
            return
        self.proc = p
        try:
            for raw in p.stdout:
                if self.stopping.is_set():
                    break
                self.feed(raw)
        except Exception:
            pass
        try:
            if p.poll() is None:
                p.kill()
            p.wait(timeout=3)
        except Exception:
            pass
        self.proc = None
        self.backoff.exited(self.mono())
    def feed(self, raw):
        """One line from the helper: keep the track, notice a new one, decode new album art."""
        d = parse_line(raw)
        if d is None:
            return
        self.backoff.data()
        if "err" in d:
            with self.lock:
                self.g_err = d["err"]
            return
        art, key = None, None
        if "none" not in d:
            key = track_key(d)
            path = d.get("thumb") or ""
            with self.lock:
                same, have = key == self.key, path and path == self.thumb
            if path and not have:
                try:
                    art = self.decode(path)
                except Exception:
                    art = None
        with self.lock:
            self.g, self.g_at, self.g_err = d, self.mono(), ""
            if key is None:
                return
            if key != self.key:
                self.key, self.changes = key, self.changes + 1
                self.thumb, self.art = "", None
            path = d.get("thumb") or ""
            if path and path != self.thumb:
                self.thumb, self.art = path, art
    def helper_live(self, now):
        return self.g is not None and now - self.g_at < LIVE_S
    # ---- Spotify's window title, while the helper does not answer
    def _window_loop(self):
        while not self.stopping.is_set():
            if not self.helper_live(self.mono()):
                self.poll_window()
            self.stopping.wait(WINDOW_S)
    def poll_window(self):
        try:
            titles = self.titles()
        except Exception:
            titles = None
        p = best_spotify(titles) if titles is not None else None
        with self.lock:
            self.w_none = titles is None
            self.w, self.w_at = p, self.mono()
            if p and p[0] == "playing":
                self.w_track = p
            elif p is None:
                self.w_track = None
    # ---- keys
    def on_key(self, key):
        now = self.mono()
        if key == "F8":
            self.big = not self.big
            if self.persist:
                save_settings({"big": self.big})
            self.note, self.note_until = ("BIG TEXT" if self.big else "WITH COVER"), now + NOTE_S
        elif key in MEDIA:
            vk, what = MEDIA[key]
            try:
                ok = bool(self.send(vk))
            except Exception:
                ok = False
            self.note, self.note_until = (what if ok else "COULD NOT SEND KEY"), now + NOTE_S
        self.hint_until = 0.0
    # ---- what to show
    def current(self, now):
        """(track dict or None, where from: "gsmtc" / "window" / "" , seconds since it came)."""
        with self.lock:
            if self.helper_live(now):
                g = self.g
                if "none" in g:
                    return None, "gsmtc", 0.0
                return dict(g, art=self.art), "gsmtc", now - self.g_at
            w, wt_, fresh = self.w, self.w_track, now - self.w_at < 3 * WINDOW_S + 2
            if fresh and w is not None:
                if w[0] == "playing":
                    return dict(app="Spotify.exe", title=w[2], artist=w[1], album="", status="playing", pos=None,
                                dur=0.0, age=None, art=None), "window", 0.0
                if wt_ is not None:                            # paused: the song last seen in the title
                    return dict(app="Spotify.exe", title=wt_[2], artist=wt_[1], album="", status="paused", pos=None,
                                dur=0.0, age=None, art=None), "window", 0.0
            return None, "", 0.0
    def no_source(self, now):
        """True when neither way of knowing can work: not Windows, or the helper keeps failing and windows can't be read."""
        with self.lock:
            return self.backoff.broken() and self.w_none and not self.helper_live(now)
    def _raster(self, s, px):
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 300:
                self.cache.clear()
            self.cache[key] = self.text.raster(s, px)
        return self.cache[key]
    def lines(self, s, px, size, width, maxlines, weight=0.15):
        """Text as drawable lines: ("R", raster) through the Windows font when the kit typeface lacks its letters,
        else ("S", text, size) in the kit typeface (capitals)."""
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
            return [("S", trim(a, width, size, weight), size)]
        if smooth_width(a, size, weight) <= width:
            return [("S", a, size)]
        small = max(7, size - 1)
        return [("S", ln, small) for ln in wrap_words(a, width, small, maxlines)]
    def snapshot(self):
        now = self.mono()
        t, via, since = self.current(now)
        hint = now < self.hint_until
        note = self.note if now < self.note_until else ""
        if t is None:
            state = "nosource" if self.no_source(now) else "idle"
            return dict(state=state, big=self.big, hint=hint, note=note, phase=int(now - self.started) // 3 % 2)
        pos, dur = position(t, since)
        big = self.big
        title_w = R - L + 1 if big else TW
        title = self.lines(t["title"], 16 if big else 12, 12 if big else 9, title_w, 2)
        artist = self.lines(t["artist"], 12 if big else 12, 9 if big else 8, title_w, 1)
        album = self.lines(t["album"], 11, 7, R - L + 1, 1, 0.15)
        name = t.get("title") or ""
        colour = PLACEHOLDER[sum(map(ord, (t.get("album") or name)[:40])) % len(PLACEHOLDER)]
        return dict(state="track", big=big, hint=hint, note=note, phase=int(now - self.started) // 3 % 2,
                    app=app_label(t.get("app")), status=t.get("status", "stopped"), via=via,
                    title=title, artist=artist, album=album, art=t.get("art"), colour=colour,
                    el=fmt_time(pos) if pos is not None else "", tot=fmt_time(dur) if dur > 0 else "",
                    frac=round(pos / dur, 3) if pos is not None and dur > 0 else -1.0)

# ---------------------------------------------------------------- drawing
def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    lim = X1 + 1 - x
    for dy, row in enumerate(r[1]):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

def draw_line(cv, item, x, y, color, weight=0.15, centre=False):
    """One line from App.lines(): a raster at (x, y - 3) (its glyphs sit lower in their box), or kit text at (x, y)."""
    if item[0] == "R":
        w = item[1]
        blit(cv, (w, item[2]), int(CX - w / 2) if centre else x, y - 3, color)
    elif centre:
        csmooth(cv, item[1], y, item[2], color, weight)
    else:
        draw_smooth(cv, item[1], x, y, item[2], color, weight)

def line_h(item):
    return item[3] + 1 if item[0] == "R" else item[2] + 4

def round_corners(cv, x, y, w, h, r):
    """Blacken the corners of a w x h block outside a radius r, with soft edges."""
    for cy in range(r):
        for cx in range(r):
            d = math.hypot(r - cx - 0.5, r - cy - 0.5)
            a = max(0.0, min(1.0, d - r + 0.5))
            if a > 0:
                for px, py in ((x + cx, y + cy), (x + w - 1 - cx, y + cy), (x + cx, y + h - 1 - cy),
                               (x + w - 1 - cx, y + h - 1 - cy)):
                    cv.blend(px, py, BLACK, a)

def note_icon(cv, cx, cy, s, c):
    """A pair of beamed quavers about 2s pixels wide, centred on (cx, cy)."""
    cv.dot(cx - s * 0.55, cy + s * 0.55, s * 0.32, c)
    cv.dot(cx + s * 0.55, cy + s * 0.4, s * 0.32, c)
    cv.polyline([(cx - s * 0.27, cy + s * 0.55), (cx - s * 0.27, cy - s * 0.6)], s * 0.14, c)
    cv.polyline([(cx + s * 0.83, cy + s * 0.4), (cx + s * 0.83, cy - s * 0.75)], s * 0.14, c)
    cv.polyline([(cx - s * 0.27, cy - s * 0.6), (cx + s * 0.83, cy - s * 0.75)], s * 0.26, c)

def status_glyph(cv, x, y, status, c):
    """Play triangle, pause bars or a stop square, 7 x 7 at (x, y)."""
    if status == "playing":
        for r in range(7):
            n = max(1, int(6 * (1 - abs((r + 0.5) / 7 * 2 - 1)) + 0.5))
            cv.rect(x, y + r, n, 1, c)
    elif status == "paused":
        cv.rrect(x, y, 2, 7, 1, c); cv.rrect(x + 4, y, 2, 7, 1, c)
    else:
        cv.rrect(x, y, 6, 6, 1.5, c)

def keys_hint(phase):
    if phase:
        return "%s BIG TEXT" % ins_label("F8", INS_KEYS)
    a, b = ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS)
    return "%s PLAY  %s %s SKIP" % (ins_label("F9", INS_KEYS), a, b[4:] if b.startswith("INS+") else b)

def draw_art(cv, s):
    if s["art"] is not None and len(s["art"]) == ART * ART * 3:
        n = ART * 3
        for y in range(ART):
            i = ((AY + y) * W + AX) * 3
            cv.px[i:i + n] = s["art"][y * n:(y + 1) * n]
        round_corners(cv, AX, AY, ART, ART, 5)
    else:
        c = s["colour"]
        cv.rrect(AX, AY, ART, ART, 5, tuple(v // 4 for v in c))
        note_icon(cv, AX + ART / 2 - 2, AY + ART / 2, 11, c)

def draw_progress(cv, s, y, big):
    playing = s["status"] == "playing"
    col = ACCENT if playing else GRAY2
    if s["frac"] >= 0:
        if big:
            bar(cv, L, y, R - L + 1, 4, s["frac"], col, GRAY5)
        else:
            draw_smooth(cv, s["el"], L + 10, y - 1, 7, LABEL2, 0.15)
            rsmooth(cv, s["tot"], R, y - 1, 7, LABEL2, 0.15)
            x0, x1 = int(L + 10 + smooth_width(s["el"], 7) + 5), int(R - smooth_width(s["tot"], 7) - 5)
            bar(cv, x0, y + 1, x1 - x0, 4, s["frac"], col, GRAY5)
    elif not big:                                              # no timeline (from the window title): just the track
        cv.rrect(L + 11, y + 1, R - L - 10, 4, 2, GRAY6)
    if not big:
        status_glyph(cv, L, y, s["status"], LABEL if playing else SYS_ORANGE)

def render(s):
    cv = Canvas()
    if s["state"] != "track":
        nosrc = s["state"] == "nosource"
        cv.ring(CX, 30, 17, 1.6, GRAY5)
        note_icon(cv, CX - 1, 30, 8, GRAY2 if not nosrc else SYS_ORANGE)
        csmooth(cv, "NO MEDIA INFO" if nosrc else "NOTHING PLAYING", 54, 8, LABEL2, 0.16)
        csmooth(cv, "NEEDS WINDOWS 10+" if nosrc else "SPOTIFY OR A BROWSER", 66, 7, GRAY2, 0.15)
        if s["note"]:
            footer(cv, s["note"], LABEL2 if s["note"] != "COULD NOT SEND KEY" else SYS_ORANGE)
        elif s["hint"]:
            footer(cv, keys_hint(s["phase"]), GRAY1)
        return cv
    playing = s["status"] == "playing"
    if s["big"]:
        draw_smooth(cv, s["app"], L, 3, 7, ACCENT, 0.17)
        status_glyph(cv, R - 6, 3, s["status"], LABEL if playing else SYS_ORANGE)
        title, artist = s["title"], s["artist"]
        h = sum(line_h(i) for i in title) + (3 + line_h(artist[0]) if artist else 0)
        y = 14 + max(0, (52 - h) // 2)
        for item in title:
            draw_line(cv, item, L, y, LABEL, 0.17, True)
            y += line_h(item)
        if artist:
            draw_line(cv, artist[0], L, y + 3, LABEL2, 0.15, True)
        draw_progress(cv, s, 68, True)
        if s["note"] or s["hint"]:
            footer(cv, s["note"] or keys_hint(s["phase"]), SYS_ORANGE if s["note"] == "COULD NOT SEND KEY" else GRAY1)
        elif s["frac"] >= 0:
            draw_smooth(cv, s["el"], L, 77, 7, LABEL2, 0.15)
            rsmooth(cv, s["tot"], R, 77, 7, LABEL2, 0.15)
        return cv
    draw_art(cv, s)
    draw_smooth(cv, trim(s["app"], TW + 2, 7), TX, AY, 7, ACCENT, 0.15)
    y = AY + 11
    for item in s["title"]:
        draw_line(cv, item, TX, y, LABEL, 0.17)
        y += line_h(item)
    if s["artist"]:
        draw_line(cv, s["artist"][0], TX, max(y + 2, AY + 34), LABEL2, 0.15)
    draw_progress(cv, s, 65, False)
    if s["note"] or s["hint"]:
        footer(cv, s["note"] or keys_hint(s["phase"]), SYS_ORANGE if s["note"] == "COULD NOT SEND KEY" else GRAY1)
    elif s["album"]:
        item = s["album"][0]
        if item[0] == "R":
            blit(cv, (item[1], item[2]), L, 72, GRAY1)
        else:
            footer(cv, item[1], GRAY2)
    return cv

# ---------------------------------------------------------------- sample screens and checks
# glyphs of the sample's Chinese title (WenQuanYi Zen Hei, 12 and 11 px, anti-aliased), so that the previews can
# show Chinese without Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "eNqdl7uuHDcMht9laxek7vKrGC4kUvMShpvAKYIUKRMbroIEcJU0qfM0sY28RUhdZnbsE589O4u9fCtplr9IkdxXFzSX568u//z94+X5CzTPXlzg6ro8ewD9"
    "AHQdbUm11iTvHaOHauVbM5AAmszlgYHANmoTLVUoBepEb6pjirQmQ00OWz5Q7iO3vsIgT9wxEgIsM8gktTGwe1DCgS9fPrt8fP/LzeJP2EiuTZ8dyTrn2DlL"
    "A4F1tMFC8p497Vh1tOLEVHKsKdHEKJsqE9KaDOwh2H0toOwwTFQL+rXdYPNX4n/76S7xTu1ramW1wwPTiDmZY7944Rjc0fZrx7xdT/at76zraHINNVjy43eN"
    "RJdrXNzAWEqJBkwi9veIf3+7eGSz0KtsZn01fVS8GOIxOUYg0lMx5YErGW0eWDYjji1yUoYAZuuT4ykP9EOtAfa1AGmzB5qakOLElqtuROThA/Mk8X+8+5Z4"
    "c8aaduxOV/G5I6+V3DEtjB37Vm09RexG8HFnV06YBHXyUtvs1WiJrsUdo0zFRI2ZzdM9/+ntuxs9L+cZoBxnPjCgnLjhPbGOIQVoZkdsEBPsWDfNENtc27wu"
    "mDulH/kY5fHY5qhmDrnTJp5QjPKQ/ClI00jZ/n7o7hD/4bsbxWuSkVjzM96KNXmTDGawn4KSMkvmSiX00HVdjgkzBZQgX2jWsz1fcGQOnGoufTKCgwzy5hWD"
    "RknPJjTNwMpklhkoiTwjzUMRWkZZK1HfQ0zT/ihKeIv4z+/ePCnh4Y66GdBwj1U5eUYT2XCXRDmkHEJbh4KlDhyuBuYcFupk1HxyjMpRSCc8rb3C/kP6y/WO"
    "bP/5zzf3lTpgSbSmH03F7FPGYtM4Bd5BQk0YoSOSHHhCrfQjIwQOSSNhVc2N+ECWkingZvKXoiA7StZ2Z7peX2UcVlxQT49UJpqniP/rXvFVdBa70JfrHGYr"
    "pOTlFIxaXaQuYD3chSLHZ7uwuiy90koBhXOWtiWGgTIL4+Hq4Bv2cBtIst3uGK3TQNPyLeL//fXDneJne9GOgmRcMnud97E5i3vGduows2OQdJntjr7jWktj"
    "8vS83oPBomSXvstZmqlIJdSs+YKtpH+U/ePcE9My0Tze4b2WkETtcj9+/4PuAZ73YC1wJzrKjuuNlvaeKxYI4qzlgAW62u6v1Q5SmJ1y7OE67xn9NVVUcsN6"
    "CQClqGRZq0eWDceT0C+EfUFXrdz/yIMjYKV609G7dFuOc37q4ijoRQ+OcUo96AdlrcRzDGOJ2eQ4WxrZ2NhoNmy+lOwlzInsNwV9Le/Tz7/fIk9SdG9QtiVh"
    "ufNRunfddlrHp7Hb5c269Lg8DTeX9lYz9MianZn0zUCltPU3gVyG408D0U4ycUOfrsbEhSeCB6l3K5qBry3DR+W9fv0fowI9fQ=="
)

def painted_art():
    """Sample album art made in code: a sunset over the sea with a big sun and stripes."""
    out = bytearray()
    for y in range(ART):
        for x in range(ART):
            u, v = x / (ART - 1.0), y / (ART - 1.0)
            if v < 0.62:
                f = v / 0.62
                c = (int(255 - 60 * f), int(90 + 40 * (1 - f)), int(140 + 60 * f))
                d = math.hypot(u - 0.5, (v - 0.5) * 1.1)
                if d < 0.24 and not (v > 0.42 and int(v * 40) % 3 == 0):
                    c = (255, int(214 - 120 * v), 90)
            else:
                f = (v - 0.62) / 0.38
                ripple = 0.5 + 0.5 * math.sin(u * 30 + v * 60)
                c = (int(40 + 30 * ripple * (1 - f)), int(30 + 20 * ripple), int(90 + 50 * (1 - f)))
            out += bytes((c[2], c[1], c[0]))
    return bytes(out)

def sample_line(**kw):
    d = dict(app="Spotify.exe", title="Neon Harbour", artist="The Sample Band", album="Night Drive",
             status="Playing", pos=84.2, start=0, end=231.0, age=0.4, thumb="C:\\Temp\\azoth_nowplaying_1.img")
    d.update(kw)
    return json.dumps(d)

class FakeMono:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

def _app(text=None, decode=None):
    c = FakeMono()
    a = App(persist=False, mono=c, spawn=lambda: None, titles=lambda: None, send=lambda vk: True,
            decode=decode or (lambda path: painted_art()), text=text)
    a.hint_until = 0.0
    return a, c

def previews():
    a, c = _app()
    a.feed(sample_line())
    one = a.snapshot()
    glyphs = GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    b, c2 = _app(text=glyphs)
    b.feed(sample_line(app="Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic", title="夏夜晚風的約定",
                       artist="範例樂團", album="夏日的光", status="Paused", pos=152.0, end=268.0, thumb=""))
    two = b.snapshot()
    d, c3 = _app()
    d.feed(sample_line(title="Long Way Home (Live at the Harbour)", artist="Sample Artist", album="Live", pos=31.0,
                       end=305.0, app="chrome"))
    d.on_key("F8")
    d.note_until, d.hint_until = 0.0, c3.t + 5
    three = d.snapshot()
    return [("1_playing.png", one), ("2_chinese_paused.png", two), ("3_big_text.png", three)]

class BoxText:
    """For the checks: every character a full box, 13 px wide (CJK) or 7 px (anything else)."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 7 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

class FakeProc:
    """A stand-in for the helper process: its stdout yields the given lines, then it ends."""
    def __init__(self, lines, on_line=None):
        self.lines, self.on_line, self.killed, self.done = list(lines), on_line, False, False
        self.stdout = self._out()
    def _out(self):
        for ln in self.lines:
            if self.on_line:
                self.on_line()
            yield ln.encode("utf-8") + b"\r\n"
        self.done = True
    def poll(self):
        return 0 if self.done or self.killed else None
    def kill(self):
        self.killed = True
    def wait(self, timeout=None):
        return 0

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # the helper's lines
    t = parse_line(sample_line())
    check("a full line", (t["title"], t["artist"], t["album"], t["status"], t["pos"], t["dur"], t["app"]),
          ("Neon Harbour", "The Sample Band", "Night Drive", "playing", 84.2, 231.0, "Spotify.exe"))
    t = parse_line(b'{"title":"\\u590f\\u591c","artist":null,"status":5,"pos":"12.5","end":"x","start":2,"age":null}')
    check("escaped CJK, null, numbers as text, enum status", (t["title"], t["artist"], t["status"], t["pos"], t["dur"],
                                                               t["age"], t["thumb"], t["app"]),
          ("夏夜", "", "paused", 10.5, 0.0, None, "", ""))
    t = parse_line('\ufeff{"title":"  A\\n\\tB  ","artist":["x"],"album":42,"status":"Changing","pos":1e999,"end":60}')
    check("odd fields", (t["title"], t["artist"], t["album"], t["status"], t["pos"], t["dur"]),
          ("A B", "", "42", "changing", None, 60.0))
    check("unusable lines", [parse_line(x) for x in ("", "not json", "[1,2]", "42", '"x"', b"\xff\xfe")], [None] * 6)
    check("nothing playing", [parse_line(x) for x in ('{"none":1}', '{"title":"","artist":""}', '{"app":"vlc"}')],
          [{"none": True}] * 3)
    check("an error line", parse_line('{"err":"Exception calling RequestAsync"}'), {"err": "Exception calling RequestAsync"})
    check("long text is cut", len(parse_line(json.dumps({"title": "x" * 999}))["title"]), MAX_TEXT)
    check("player names", [app_label(x) for x in ("Spotify.exe", "Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic",
                                                  "MSEdge", "Chrome", "308046B0AF4A39CB", "VLC.exe", "", "foo.bar.Baz.exe",
                                                  "C:\\x\\winamp.exe", "播放器")],
          ["SPOTIFY", "MEDIA PLAYER", "EDGE", "CHROME", "FIREFOX", "VLC", "MEDIA", "BAZ", "WINAMP", "MEDIA"])
    # progress maths
    base = dict(status="playing", pos=60.0, dur=200.0, age=1.5)
    check("playing moves on", position(base, 2.0), (63.5, 200.0))
    check("paused stays", position(dict(base, status="paused"), 30.0), (60.0, 200.0))
    check("never past the end", position(base, 500.0), (200.0, 200.0))
    check("an absurd age is ignored", position(dict(base, age=1e9), 1.0), (61.0, 200.0))
    check("a negative age is ignored", position(dict(base, age=-5), 0.0), (60.0, 200.0))
    check("no length", position(dict(base, dur=0.0), 1.0), (62.5, 0.0))
    check("no position", position(dict(base, pos=None), 1.0), (None, 200.0))
    check("times", [fmt_time(x) for x in (0, 59.9, 61, 3599, 3661, None, -3)],
          ["0:00", "0:59", "1:01", "59:59", "1:01:01", "0:00", "0:00"])
    # track changes and album art
    decoded = []
    def decode(path):
        decoded.append(path); return painted_art()
    a, c = _app(decode=decode)
    a.feed(sample_line()); c.t += 2; a.feed(sample_line(pos=86.2))
    check("same track twice: one change, art decoded once", (a.changes, decoded), (1, ["C:\\Temp\\azoth_nowplaying_1.img"]))
    s = a.snapshot()
    check("the snapshot", (s["state"], s["app"], s["status"], s["el"], s["tot"], s["frac"], s["art"] is not None, s["via"]),
          ("track", "SPOTIFY", "playing", "1:26", "3:51", 0.375, True, "gsmtc"))
    c.t += 1
    check("a second later, the clock moves the bar", a.snapshot()["el"], "1:27")
    a.feed(sample_line(title="Next One", thumb=""))
    check("new track without art yet: placeholder", (a.changes, a.snapshot()["art"]), (2, None))
    a.feed(sample_line(title="Next One", thumb="C:\\Temp\\azoth_nowplaying_2.img"))
    check("its art arrives later", (a.changes, a.snapshot()["art"] is not None, len(decoded)), (2, True, 2))
    a.feed('{"err":"boom"}')
    check("an error line keeps the track", (a.snapshot()["state"], a.g_err), ("track", "boom"))
    a.feed('{"none":1}')
    check("nothing playing now", a.snapshot()["state"], "idle")
    c.t += LIVE_S + 1
    check("helper silent: idle (window not readable yet)", a.snapshot()["state"], "idle")
    bad, cb = _app(decode=lambda p: 1 / 0)
    bad.feed(sample_line())
    check("art that cannot be read: placeholder", (bad.snapshot()["state"], bad.snapshot()["art"]), ("track", None))
    # restart and back-off
    b = Backoff()
    delays = []
    for i in range(8):
        b.start(100.0 * i); b.exited(100.0 * i + 1); delays.append(b.next_at - (100.0 * i + 1))
    check("quick deaths wait longer and longer", delays, [5, 10, 20, 40, 80, 160, 300, 300])
    check("broken after three", b.broken(), True)
    b.start(0.0); b.data(); b.exited(45.0)
    check("a long healthy run resets", (b.fails, b.next_at, b.broken()), (0, 47.0, False))
    b.start(0.0); b.data(); b.exited(5.0)
    check("data but died at once still counts as a failure", b.fails, 1)
    procs = []
    def spawn():
        p = FakeProc([sample_line(), "garbage", sample_line(pos=90)], on_line=lambda: setattr(c, "t", c.t + 20))
        procs.append(p); return p
    a, c = _app()
    a.spawn = spawn
    a.run_helper_once()
    check("helper run: lines read, process reaped, restart soon", (a.changes, procs[0].done, a.backoff.fails,
                                                                    a.backoff.next_at - c.t), (1, True, 0, 2))
    def refuse():
        raise OSError("blocked by policy")
    a.spawn = refuse
    for _ in range(3):
        c.t = a.backoff.next_at
        a.run_helper_once()
    check("a blocked PowerShell: three failures, longer waits", (a.backoff.fails, a.backoff.next_at - c.t, a.backoff.broken()),
          (3, 20, True))
    stuck = FakeProc([sample_line()] * 5)
    a.spawn = lambda: stuck
    a.stopping.set()
    a.run_helper_once()
    check("stopping: the helper is killed", stuck.killed, True)
    a2, _ = _app()
    a2.proc = FakeProc([])
    a2.stop()
    check("stop() kills a running helper", a2.proc.killed, True)
    check("the script travels as one argument", ('"' in PS_SCRIPT, all(ord(ch) < 128 for ch in PS_SCRIPT),
                                                 len(PS_SCRIPT) < 4000, "AsTask" in PS_SCRIPT), (False, True, True, True))
    # Spotify's window title
    check("Spotify titles", [parse_spotify_title(x) for x in ("Daft Punk - One More Time", "Queen - Bohemian Rhapsody - "
                             "Remastered 2011", "Spotify Premium", "Spotify", "spotify free", "", "GDI+ Window (Spotify.exe)",
                             "Advertisement", "  A  -  B ")],
          [("playing", "Daft Punk", "One More Time"), ("playing", "Queen", "Bohemian Rhapsody - Remastered 2011"),
           ("paused", "", ""), ("paused", "", ""), ("paused", "", ""), None, None, ("playing", "", "Advertisement"),
           ("playing", "A", "B")])
    check("best of several windows", (best_spotify(["Default IME", "Spotify Premium", "A - B"]),
                                      best_spotify(["MSCTFIME UI", "Spotify Premium"]), best_spotify([]), best_spotify(None)),
          (("playing", "A", "B"), ("paused", "", ""), None, None))
    win = ["Spotify Premium", "Muse - Uprising"]
    a, c = _app()
    a.titles = lambda: list(win)
    a.poll_window()
    s = a.snapshot()
    check("window fallback", (s["state"], s["app"], s["via"], s["status"], s["title"], s["artist"], s["frac"]),
          ("track", "SPOTIFY", "window", "playing", [("S", "UPRISING", 9)], [("S", "MUSE", 8)], -1.0))
    win[:] = ["Spotify Premium"]
    c.t += 2; a.poll_window()
    check("paused: the last song stays, paused", (a.snapshot()["status"], a.snapshot()["title"]),
          ("paused", [("S", "UPRISING", 9)]))
    win[:] = []
    c.t += 2; a.poll_window()
    check("Spotify closed: idle", a.snapshot()["state"], "idle")
    c.t += 30
    check("old window data is not shown", (a.poll_window(), a.snapshot()["state"]), (None, "idle"))
    a.titles = lambda: None
    a.poll_window()
    a.backoff.fails = 3
    check("no way to know: says so", a.snapshot()["state"], "nosource")
    a.feed(sample_line())
    check("the helper wins over the window", a.snapshot()["via"], "gsmtc")
    # keys
    sent = []
    a, c = _app()
    a.send = lambda vk: sent.append(vk) or True
    for k in ("F9", "F10", "F11", "F7"):
        a.on_key(k)
    check("media keys", sent, [0xB3, 0xB1, 0xB0])
    check("the footer names the last one", a.snapshot()["note"], "NEXT TRACK")
    c.t += NOTE_S + 0.1
    check("then it goes", a.snapshot()["note"], "")
    a.on_key("F8")
    check("big text", (a.big, a.snapshot()["note"]), (True, "BIG TEXT"))
    a.on_key("F8")
    check("and back", a.big, False)
    a.send = lambda vk: 1 / 0
    a.on_key("F9")
    check("a key that cannot be sent", a.snapshot()["note"], "COULD NOT SEND KEY")
    check("INS chords", ({k: v for k, v in INS_KEYS.items() if v}, keys_hint(0), keys_hint(1)),
          ({"INS": "F9", "INS+LEFT": "F10", "INS+RIGHT": "F11", "INS+ENTER": "F8", "INS+SPACE": "F9"},
           "INS PLAY  INS+< > SKIP", "INS+ENTER BIG TEXT"))
    check("hints fit", [smooth_width(keys_hint(p), 7) <= X1 - X0 - 4 for p in (0, 1)], [True, True])
    # text: the kit typeface for Latin, the Windows font for the rest
    check("which text needs a font", [needs_font(x) for x in ("Beyoncé", "Ünïcödé", "夏夜", "さくら", "사랑", "Привет", "")],
          [False, False, True, True, True, True, False])
    check("fonts", [face_for(x) for x in ("夏夜", "さくら", "사랑")], ["Microsoft JhengHei", "Microsoft JhengHei", "Malgun Gothic"])
    check("accents dropped for the kit typeface", ascii_only("Beyoncé – Halo"), "BEYONCE HALO")
    a, c = _app(text=BoxText())
    lines = a.lines("夏夜晚風的約定夏夜晚風的約定", 13, 9, TW, 2)
    check("CJK wraps into two lines, the second cut", ([ln[0] for ln in lines], lines[1][1] <= TW), (["R", "R"], True))
    check("Latin stays in the kit typeface", a.lines("Hello Sun", 13, 9, TW, 2), [("S", "HELLO SUN", 9)])
    long = a.lines("A Very Long Song Title That Goes On And On", 13, 9, TW, 2)
    check("long Latin: two smaller lines, trimmed", (len(long), long[0][2], all(smooth_width(x[1], x[2]) <= TW for x in long),
                                                     long[1][1].endswith("..")), (2, 8, True, True))
    check("nothing drawable", a.lines("★★★", 13, 9, TW, 1), [("S", "?", 9)])
    check("words", wrap_words("ONE TWO THREE", 300, 8, 2), ["ONE TWO THREE"])
    class Broken:
        def width(self, s, px): raise OSError("gdi")
        def raster(self, s, px): raise OSError("gdi")
    a, c = _app(text=Broken())
    check("a failing GDI falls back", (a.lines("夏夜", 13, 9, TW, 2), a.text), ([("S", "?", 9)], None))
    # drawing: every kind of screen stays inside the safe area
    shots = previews()
    check("sample screens", [(sn["state"], sn["big"], sn["status"], sn["app"]) for _, sn in shots],
          [("track", False, "playing", "SPOTIFY"), ("track", False, "paused", "MEDIA PLAYER"),
           ("track", True, "playing", "CHROME")])
    check("the sample's Chinese is drawn with glyphs", [x[0] for x in shots[1][1]["title"]], ["R", "R"])
    one = shots[0][1]
    extra = [dict(state="idle", big=False, hint=True, note="", phase=0), dict(state="idle", big=False, hint=False,
             note="PLAY / PAUSE", phase=0), dict(state="nosource", big=False, hint=False, note="", phase=0),
             dict(one, hint=True), dict(one, note="COULD NOT SEND KEY"), dict(one, frac=-1.0, el="", tot="", art=None,
             status="paused", album=[]), dict(one, big=True, frac=-1.0), dict(shots[1][1], big=True),
             dict(one, status="stopped", frac=1.0, el="1:00:00", tot="1:00:00", app="X" * 30),
             dict(shots[2][1], hint=True, phase=1)]
    for _, sn in shots + [("", x) for x in extra]:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", (sn["state"], sn["big"], sn.get("app"), y), True)
                break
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
    print("nowplaying sim:", "ok" if ok else "FAILED")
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
