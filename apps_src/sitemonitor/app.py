"""ROG AZOTH II site monitor -- are my websites up?

Asks each of your sites for its headers every two minutes and shows a list: a green or red dot, the host name
and the response time in milliseconds, or DOWN. The detail view of one site has its uptime since the page started, a strip of
the last 30 checks (bar height = response time, red = failed), the last status and when the state last changed.
When a site that was up fails twice in a row the page asks for attention for a minute.
Keys (only these are swallowed, normal typing is untouched):
  F9 next site   F10 previous site   F11 list / detail   F12 quit   (any key ends an alert)
Settings in the save file: `sites`, a list of http/https addresses (default example.com and wikipedia.org), and
`interval`, the seconds between rounds (default 120, at least 30).
No service in between: this PC sends a HEAD request (GET when the site refuses HEAD) straight to each site, with
an 8 second limit. A site counts as up when it answers with a status below 400, or with 401/403 (alive, wants
a login). Uptime is only what this PC saw while the page was running.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse
import urllib.request, zlib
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
APP = "sitemonitor"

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
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+DOWN": "F9", "INS+UP": "F10", "INS+RIGHT": "F9", "INS+LEFT": "F10",
            "INS+3": "F11", "INS+ENTER": "F11", "INS+BACKSPACE": None}      # used when it runs on its own
DEFAULT_SITES = ["https://example.com", "https://www.wikipedia.org"]
MAX_SITES, ROWS, KEEP = 10, 5, 30                 # sites kept; rows per list page; results kept per site
TIMEOUT, MIN_EVERY, MAX_EVERY = 8, 30, 3600
FAILS_DOWN, ALERT_S = 2, 60                       # failures in a row that mean DOWN; seconds of attention
DRAWABLE = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:-./_"

def clean_sites(raw):
    """The `sites` setting -> [(url, HOST), ...]. Only http and https, no addresses with a password in them;
    an address without a scheme gets https. Bad entries are dropped, the defaults stand in for none."""
    out, seen = [], set()
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, str):
            continue
        e = e.strip()
        if not e or len(e) > 300 or any(c.isspace() or ord(c) < 33 or ord(c) > 126 for c in e):
            continue
        if "://" not in e:
            e = "https://" + e
        try:
            p = urllib.parse.urlsplit(e)
            host, port = p.hostname, p.port
        except ValueError:
            continue
        if p.scheme.lower() not in ("http", "https") or not host or p.username is not None or p.password is not None:
            continue
        name = "".join(c for c in host.upper() if c in DRAWABLE)
        if name.startswith("WWW.") and len(name) > 4:
            name = name[4:]
        if port:
            name += ":%d" % port
        if not name or e in seen:
            continue
        seen.add(e)
        out.append((e, name))
        if len(out) == MAX_SITES:
            break
    return out or clean_sites(DEFAULT_SITES)

def is_up(code):
    """A status that means the site is alive: success, a redirect, or a request for a login."""
    return isinstance(code, int) and (200 <= code < 400 or code in (401, 403))

def error_word(e):
    """A failed request in one short word for the screen."""
    r = getattr(e, "reason", None)
    low = (type(e).__name__ + " " + (r if isinstance(r, str) else type(r).__name__ + " " + str(r))).lower()
    for key, word in (("timeout", "TIMEOUT"), ("timed out", "TIMEOUT"), ("gaierror", "NO DNS"), ("getaddrinfo", "NO DNS"),
                      ("cert", "BAD TLS"), ("ssl", "BAD TLS"), ("refused", "REFUSED"), ("reset", "RESET")):
        if key in low:
            return word
    return "ERROR"

class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects to http and https only (never to a file or another scheme)."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not str(newurl).lower().startswith(("http://", "https://")):
            return None
        return urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, code, msg, headers, newurl)

def probe(url, timeout=TIMEOUT):
    """One check -> (ok, status code or 0, milliseconds, error word). Runs on the checking thread only; never raises."""
    code, err, ms = 0, "ERROR", 0
    try:
        opener = urllib.request.build_opener(_Redirects)
        for method in ("HEAD", "GET"):
            t0 = time.monotonic()
            try:
                req = urllib.request.Request(url, method=method, headers={"User-Agent": "Mozilla/5.0 (azoth-sitemonitor)",
                                                                           "Accept": "*/*"})
                with opener.open(req, timeout=timeout) as r:
                    code, err = int(r.status), ""
                    if method == "GET":
                        r.read(1)
            except urllib.error.HTTPError as e:
                code, err = int(e.code), ""
            ms = int((time.monotonic() - t0) * 1000)
            if is_up(code) or method == "GET":                 # a site that refuses HEAD gets one GET
                break
    except Exception as e:
        code, err = 0, error_word(e)
    return is_up(code), code, max(0, min(ms, 99999)), err

def new_track():
    """What is known about one site. state: None until the first verdict, then True (up) or False (down)."""
    return dict(res=[], total=0, good=0, state=None, fails=0, code=0, err="", ms=0, changed=0.0)

def record(t, ok, code, ms, err, now):
    """Add one check to a site's record. Returns True when a site that was up has just been found down:
    that takes FAILS_DOWN failures in a row, so a single blip changes nothing."""
    t["res"] = (t["res"] + [ms if ok else -1])[-KEEP:]
    t["total"] += 1
    t["code"], t["err"], t["ms"] = code, err, ms
    if ok:
        t["good"] += 1
        t["fails"] = 0
        if t["state"] is not True:
            t["state"], t["changed"] = True, now
        return False
    t["fails"] += 1
    if t["state"] is not False and t["fails"] >= FAILS_DOWN:
        was_up = t["state"] is True
        t["state"], t["changed"] = False, now
        return was_up
    return False

class Monitor:
    """The records of all sites, and the thread that checks them in turn every `every` seconds."""
    def __init__(self, sites, every):
        self.sites, self.every = sites, every
        self.lock, self.halt = threading.Lock(), threading.Event()
        self.tracks = [new_track() for _ in sites]
        self.alert_until, self.alert_site = 0.0, 0
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def note(self, i, result, now, mono):
        ok, code, ms, err = result
        with self.lock:
            if record(self.tracks[i], ok, code, ms, err, now):
                self.alert_until, self.alert_site = mono + ALERT_S, i
            elif ok and self.alert_site == i:
                self.alert_until = 0.0                         # it came back: nothing to look at any more
    def cancel(self):
        with self.lock:
            was = self.alert_until
            self.alert_until = 0.0
        return was
    def _run(self):
        while not self.halt.is_set():
            for i, (url, _) in enumerate(self.sites):
                if self.halt.is_set():
                    return
                try:
                    self.note(i, probe(url), time.time(), time.monotonic())
                except Exception:
                    pass
            self.halt.wait(self.every)
    def get(self):
        with self.lock:
            return [dict(t) for t in self.tracks], self.alert_until, self.alert_site

def uptime(good, total):
    if not total:
        return "--"
    if good == total:
        return "100%"
    return "%.1f%%" % min(99.9, 100.0 * good / total)

def clamp_every(sec):
    """The `interval` setting within its limits (at least 30 seconds, at most an hour)."""
    return max(MIN_EVERY, min(MAX_EVERY, int(sec)))

def every_text(sec):
    return "EVERY %d MIN" % (sec // 60) if sec % 60 == 0 else "EVERY %d S" % sec

def status_of(t):
    """(kind, text) for a list row: up with its time, down, warn after a single failure, wait before the first check."""
    if not t["total"]:
        return "wait", "--"
    if t["res"][-1] >= 0:
        return "up", "%d" % t["ms"]
    return ("down", "DOWN") if t["state"] is False else ("warn", "CHECK")

def why(t):
    return "HTTP %d" % t["code"] if t["code"] else (t["err"] or "ERROR") if t["total"] else "--"

def bars(res):
    """The last results as bar heights 3..12 by response time, -1 for a failure."""
    top = max([r for r in res if r >= 0] + [1])
    return [-1 if r < 0 else 3 + int(round(9.0 * r / top)) for r in res]

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, local=time.localtime):
        self.persist, self.now, self.mono, self.local = persist, now, mono, local
        d = {"sel": 0, "detail": False, "sites": DEFAULT_SITES, "interval": 120}
        self.s = load_settings(d) if persist else dict(d)
        self.sites = clean_sites(self.s["sites"])
        self.every = clamp_every(self.s["interval"])
        self.s["sel"] %= len(self.sites)
        self.mon = Monitor(self.sites, self.every)
        self.hint_until = mono() + 8
    def start(self):
        self.mon.start()
    def stop(self):
        self.mon.halt.set()
    def on_key(self, key):
        self.hint_until = self.mono() + 5
        if self.mon.cancel() > self.mono():                    # the key that ends an alert does nothing else
            return
        if key in ("F9", "F10"):
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(self.sites)
        elif key == "F11":
            self.s["detail"] = not self.s["detail"]
        else:
            return
        if self.persist:
            save_settings(self.s)
    def clock(self, t):
        try:
            return time.strftime("%H:%M", self.local(t))
        except (ValueError, OSError, OverflowError):
            return "--:--"
    def view(self, tracks, alert_until, alert_site):
        sel, n, mono = self.s["sel"], len(self.sites), self.mono()
        hint = mono < self.hint_until
        if mono < alert_until and alert_site < n:
            t = tracks[alert_site]
            return dict(alert=True, host=self.sites[alert_site][1], why=why(t), since=self.clock(t["changed"]))
        if self.s["detail"]:
            t = tracks[sel]
            kind, text = status_of(t)
            since = "" if t["state"] is None else ("UP" if t["state"] else "DOWN") + " SINCE " + self.clock(t["changed"])
            return dict(alert=False, detail=True, host=self.sites[sel][1], kind=kind, uptime=uptime(t["good"], t["total"]),
                        total=t["total"], bars=bars(t["res"]), why=why(t), ms=text + " MS" if kind == "up" else "", since=since,
                        pos="%d/%d" % (sel + 1, n), hint=hint)
        first = sel // ROWS * ROWS
        rows = [(self.sites[i][1],) + status_of(tracks[i]) + (i == sel,) for i in range(first, min(first + ROWS, n))]
        checked = [t for t in tracks if t["total"]]
        return dict(alert=False, detail=False, rows=rows, page=sel // ROWS + 1, pages=-(-n // ROWS), n=n,
                    up=sum(1 for t in checked if t["state"] is not False and t["res"][-1] >= 0),
                    down=sum(1 for t in checked if t["state"] is False), every=every_text(self.every), hint=hint)
    def snapshot(self):
        tracks, alert_until, alert_site = self.mon.get()
        return self.view(tracks, alert_until, alert_site)

def attention(s):
    """Inside the carousel: come to the front for a minute when a site that was up has gone down."""
    return bool(s.get("alert"))

ACCENT = SYS_MINT
COLOURS = {"up": SYS_GREEN, "down": SYS_RED, "warn": SYS_ORANGE, "wait": GRAY2}

def short(s, width, size, weight=0.15):
    """The text cut to at most `width` pixels."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
    """Text at the largest of `sizes` that fits `width` (cut when even the smallest does not), bottom at y."""
    size = fit_size(s, width, sizes, weight)
    draw_smooth(cv, short(s, width, size, weight), x, y - size, size, color, weight)

def page_dots(cv, page, pages, x, y):
    for i in range(pages):
        cv.dot(x + 6 * i, y, 1.6, LABEL if i == page - 1 else GRAY3)

def render(s):
    cv = Canvas()
    if s["alert"]:                                             # the minute of attention: red fills the page
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, SYS_RED)
        csmooth(cv, "SITE DOWN", 8, 12, BLACK, 0.19)
        size = fit_size(s["host"], R - L - 6, (14, 12, 10, 9, 8, 7), 0.18)
        csmooth(cv, short(s["host"], R - L - 6, size, 0.18), 40 - size // 2 - 4, size, BLACK, 0.18)
        csmooth(cv, s["why"], 51, 9, BLACK, 0.18)
        csmooth(cv, "SINCE " + s["since"] + "  ANY KEY", 69, 7, BLACK, 0.17)
        return cv
    if s["detail"]:
        label = {"up": "UP", "down": "DOWN", "warn": "CHECK", "wait": "WAIT"}[s["kind"]]
        wl = smooth_width(label, 8, 0.17)
        fitted(cv, s["host"], L, 10, R - L - wl - 5, (8, 7), ACCENT, 0.17)
        rsmooth(cv, label, R, 2, 8, COLOURS[s["kind"]], 0.17)
        draw_smooth(cv, s["uptime"], L, 14, 16, LABEL if s["total"] else GRAY2, 0.17)
        rsmooth(cv, "UPTIME", R, 15, 7, GRAY1)
        rsmooth(cv, "%d CHECK%s" % (s["total"], "" if s["total"] == 1 else "S"), R, 24, 7, LABEL2)
        blank = KEEP - len(s["bars"])                          # the newest check is the bar at the right end
        for i in range(KEEP):
            h = 2 if i < blank else s["bars"][i - blank]
            col = GRAY5 if i < blank else SYS_RED if h < 0 else SYS_GREEN
            h = 12 if h < 0 else h
            cv.rect(X0 + 4 * i, 48 - h, 3, h, col)
        draw_smooth(cv, s["why"], L, 53, 8, LABEL2 if s["kind"] in ("up", "wait") else COLOURS[s["kind"]], 0.16)
        rsmooth(cv, s["ms"], R, 53, 8, LABEL, 0.16)
        draw_smooth(cv, s["since"] or "FIRST CHECK COMING", L, 65, 7, GRAY1)
        if s["hint"]:
            footer(cv, "%s SITE  %s LIST" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)))
        else:
            footer(cv, "LAST %d CHECKS   %s" % (KEEP, s["pos"]), GRAY2)
        return cv
    right = "%d DOWN" % s["down"] if s["down"] else "%d/%d UP" % (s["up"], s["n"])
    header(cv, "SITES", ACCENT, right, SYS_RED if s["down"] else SYS_GREEN if s["up"] == s["n"] else LABEL2)
    for i, (host, kind, text, sel) in enumerate(s["rows"]):
        y, weight = 13 + i * 12, 0.17 if sel else 0.15
        cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY4 if sel else GRAY6)
        cv.dot(L + 6, y + 5.5, 2.6, COLOURS[kind])
        wt = smooth_width(text, 7, 0.16)
        fitted(cv, host, L + 12, y + 10, R - L - 19 - wt, (8, 7), LABEL if sel else LABEL2, weight)
        rsmooth(cv, text, R - 3, y + 3, 7, COLOURS[kind] if kind != "up" else LABEL if sel else LABEL2, 0.16)
    if s["hint"]:
        footer(cv, "%s SITE %s DETAIL" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)))
    elif s["pages"] > 1:
        page_dots(cv, s["page"], s["pages"], CX + 0.5 - 3 * (s["pages"] - 1), 80.5)
    else:
        footer(cv, "MS  -  " + s["every"], GRAY2)
    return cv

T0 = 1796169600.0                                              # a fixed moment for the previews and the checks

class _Fake:
    """A clock the checks can move."""
    def __init__(self):
        self.t = 0.0
    def now(self): return T0 + self.t
    def mono(self): return 1000.0 + self.t

def _app(sites=None, **kw):
    f = _Fake()
    a = App(persist=False, now=f.now, mono=f.mono, local=time.gmtime)
    if sites is not None:
        a.sites = clean_sites(sites)
        a.mon = Monitor(a.sites, a.every)
    a.s.update(kw)
    a.hint_until = 0
    return a, f

def _feed(a, f, i, results, step=120):
    """Feed check results to site i, one per interval. A number is a response time, a tuple (code, error) a failure."""
    for r in results:
        f.t += step
        a.mon.note(i, (True, 200, r, "") if isinstance(r, int) else (False, r[0], 0, r[1]), f.now(), f.mono())

def _canned(**kw):
    a, f = _app(["https://example.com", "https://www.wikipedia.org", "https://shop.test", "blog.test",
                 "http://nas.local"], **kw)
    for i, base in enumerate((88, 142, 310, 61)):
        f.t = 0.0
        _feed(a, f, i, [base + (k * 37 + i * 11) % 60 for k in range(34)])
    f.t = 0.0
    _feed(a, f, 2, [(503, "")] * 2 + [301, 296, 344])
    f.t = 34 * 120
    _feed(a, f, 4, [(0, "NO DNS")] * 2, 0)
    return a, f

def previews():
    a, f = _canned()
    one = a.snapshot()
    b, g = _canned(detail=True, sel=2)
    two = b.snapshot()
    c, h = _canned()
    h.t = 34 * 120
    _feed(c, h, 1, [(503, ""), (503, "")])
    three = c.snapshot()
    return [("1_list.png", one), ("2_detail.png", two), ("3_alert.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("sites setting", clean_sites(["https://example.com", " http://www.Example.org/path?q=1 ", "example.net:8080",
                                        "ftp://example.com", "file:///etc/passwd", "javascript:alert(1)", "https://",
                                        "https://user:pw" + "@example.com", "http://[::1", "https://a b.com", 7, None, "",
                                        "https://example.com", "http://exa\tmple.com", "https://ex.com:99999",
                                        "https://b\u00fccher.example", "HTTPS://UPPER.EXAMPLE", "www.", "x" * 400]),
          [("https://example.com", "EXAMPLE.COM"), ("http://www.Example.org/path?q=1", "EXAMPLE.ORG"),
           ("https://example.net:8080", "EXAMPLE.NET:8080"), ("HTTPS://UPPER.EXAMPLE", "UPPER.EXAMPLE"),
           ("https://www.", "WWW.")])
    check("bad setting falls back to the defaults", (clean_sites("https://x.com"), clean_sites([]) == clean_sites(None),
                                                     len(clean_sites(["https://s%d.example" % i for i in range(40)]))),
          ([("https://example.com", "EXAMPLE.COM"), ("https://www.wikipedia.org", "WIKIPEDIA.ORG")], True, MAX_SITES))
    check("what counts as up", [is_up(c) for c in (200, 204, 301, 399, 400, 401, 403, 404, 500, 503, 0, None, "200")],
          [True, True, True, True, False, True, True, False, False, False, False, False, False])
    class Fail(Exception):
        def __init__(self, reason=None):
            self.reason = reason
    check("error words", [error_word(TimeoutError()), error_word(Fail(TimeoutError("timed out"))),
                          error_word(Fail("[Errno 11001] getaddrinfo failed")), error_word(ConnectionRefusedError()),
                          error_word(Fail("CERTIFICATE_VERIFY_FAILED")), error_word(ConnectionResetError()),
                          error_word(ValueError("odd")), error_word(Fail())],
          ["TIMEOUT", "TIMEOUT", "NO DNS", "REFUSED", "BAD TLS", "RESET", "ERROR", "ERROR"])
    for bad in ("", "nonsense", "http://", "file:///etc/hosts", "http://[::1", "https://exa mple.com", "mailto:a" + "@b.c"):
        r = probe(bad, 0.01)
        check("probe never raises: %r" % bad, (r[0], r[1], isinstance(r[3], str) and r[3] != ""), (False, 0, True))
    check("uptime text", [uptime(0, 0), uptime(5, 5), uptime(199, 200), uptime(9999, 10000), uptime(1, 3), uptime(0, 4)],
          ["--", "100%", "99.5%", "99.9%", "33.3%", "0.0%"])
    check("interval text", [every_text(120), every_text(30), every_text(90), every_text(3600)],
          ["EVERY 2 MIN", "EVERY 30 S", "EVERY 90 S", "EVERY 60 MIN"])
    check("bar heights", bars([100, 50, -1, 0]), [12, 7, -1, 3])
    check("no bars yet", (bars([]), bars([-1, -1])), ([], [-1, -1]))
    # the rule for going down
    t = new_track()
    check("first failure: no verdict", (record(t, False, 0, 0, "TIMEOUT", 1.0), t["state"], status_of(t)),
          (False, None, ("warn", "CHECK")))
    check("second failure: down, but it was never up, so no alert", (record(t, False, 0, 0, "TIMEOUT", 2.0), t["state"],
                                                                      t["changed"], status_of(t)),
          (False, False, 2.0, ("down", "DOWN")))
    check("it comes up", (record(t, True, 200, 87, "", 3.0), t["state"], t["changed"], status_of(t)),
          (False, True, 3.0, ("up", "87")))
    check("a single blip does not alert", (record(t, False, 502, 0, "", 4.0), t["state"], t["changed"], status_of(t), why(t)),
          (False, True, 3.0, ("warn", "CHECK"), "HTTP 502"))
    check("and is forgotten", (record(t, True, 200, 90, "", 5.0), t["fails"], t["changed"]), (False, 0, 3.0))
    record(t, False, 0, 0, "NO DNS", 6.0)
    check("two failures in a row alert", (record(t, False, 0, 0, "NO DNS", 7.0), t["state"], t["changed"], why(t)),
          (True, False, 7.0, "NO DNS"))
    check("staying down does not alert again", (record(t, False, 0, 0, "NO DNS", 8.0), t["changed"]), (False, 7.0))
    check("counts", (t["total"], t["good"], t["res"], uptime(t["good"], t["total"])),
          (8, 2, [-1, -1, 87, -1, 90, -1, -1, -1], "25.0%"))
    for i in range(50):
        record(t, True, 200, i, "", 9.0 + i)
    check("only the last 30 results are kept", (len(t["res"]), t["res"][-1], t["total"]), (KEEP, 49, 58))
    check("nothing checked yet", (status_of(new_track()), why(new_track())), (("wait", "--"), "--"))
    # the app: list, selection, detail
    a, f = _canned()
    v = a.snapshot()
    check("list", (v["detail"], v["alert"], len(v["rows"]), v["rows"][0], v["rows"][4], v["up"], v["down"], v["n"], v["every"],
                   v["pages"]),
          (False, False, 5, ("EXAMPLE.COM", "up", "109", True), ("NAS.LOCAL", "down", "DOWN", False), 4, 1, 5,
           "EVERY 2 MIN", 1))
    check("never up, so no attention", attention(v), False)
    a.on_key("F10")
    check("F10 wraps to the last site", a.s["sel"], 4)
    a.on_key("F9"); a.on_key("F9"); a.on_key("F9"); a.on_key("F11")
    d = a.snapshot()
    check("F11 detail", (d["detail"], d["host"], d["kind"], d["uptime"], d["total"], len(d["bars"]), d["bars"][-5:-3],
                         d["why"], d["ms"], d["since"], d["pos"]),
          (True, "SHOP.TEST", "up", "94.9%", 39, 30, [-1, -1], "HTTP 200", "344 MS", "UP SINCE 00:06", "3/5"))
    a.on_key("F8")
    check("other keys change nothing", (a.s["sel"], a.s["detail"]), (2, True))
    # attention
    f.t = 5000
    _feed(a, f, 1, [(503, "")])
    check("one failure: no attention", (attention(a.snapshot()), a.snapshot()["detail"]), (False, True))
    _feed(a, f, 1, [(503, "")])
    al = a.snapshot()
    check("second failure: attention", (attention(al), al["host"], al["why"], al["since"]),
          (True, "WIKIPEDIA.ORG", "HTTP 503", "01:27"))
    f.t += ALERT_S - 1
    check("still there just under a minute later", attention(a.snapshot()), True)
    f.t += 2
    check("gone after a minute", attention(a.snapshot()), False)
    _feed(a, f, 1, [(503, "")])
    check("no second alert while it stays down", attention(a.snapshot()), False)
    _feed(a, f, 1, [150, (0, "TIMEOUT"), (0, "TIMEOUT")])
    check("up and down again alerts again", (attention(a.snapshot()), a.snapshot()["why"]), (True, "TIMEOUT"))
    a.on_key("F9")
    check("any key cancels and does nothing else", (attention(a.snapshot()), a.s["sel"], a.s["detail"]), (False, 2, True))
    a.on_key("F9")
    check("the next key works again", a.s["sel"], 3)
    _feed(a, f, 0, [(500, ""), (500, "")])
    check("another site alerts", (attention(a.snapshot()), a.snapshot()["host"]), (True, "EXAMPLE.COM"))
    _feed(a, f, 0, [95])
    check("recovery ends the alert", attention(a.snapshot()), False)
    b, g = _app(["https://s%d.example" % i for i in range(7)], sel=6)
    m = b.snapshot()
    check("second list page, nothing checked", (m["page"], m["pages"], m["rows"], m["up"], m["down"]),
          (2, 2, [("S5.EXAMPLE", "wait", "--", False), ("S6.EXAMPLE", "wait", "--", True)], 0, 0))
    check("interval limits", (App(persist=False).every, clamp_every(5), clamp_every(10 ** 6), clamp_every(300)),
          (120, 30, 3600, 300))
    b.s["detail"] = True
    w = b.snapshot()
    check("detail before the first check", (w["kind"], w["uptime"], w["bars"], w["since"], w["why"]),
          ("wait", "--", [], "", "--"))
    check("odd times do not crash the clock", a.clock(1e30), "--:--")
    long, _ = _app(["https://a-very-long-subdomain.of-a-very-long-domain-name.example.com:8443"])
    for _, sn in previews() + [("", v), ("", d), ("", al), ("", m), ("", w), ("", dict(v, hint=True)), ("", dict(d, hint=True)),
                               ("", dict(m, hint=True)), ("", dict(d, kind="down", why="BAD TLS", ms="")),
                               ("", dict(d, kind="warn")), ("", long.snapshot()), ("", dict(al, host=long.sites[0][1])),
                               ("", dict(long.snapshot(), up=1))]:
        render(sn)
    long.s["detail"] = True
    render(long.snapshot())
    print("sitemonitor sim:", "ok" if ok else "FAILED")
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
