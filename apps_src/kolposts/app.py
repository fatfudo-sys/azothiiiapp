"""ROG AZOTH II new post alerts -- the latest post of each creator you follow, and an alert when one posts.

One creator at a time: the platform, the name, how long ago they posted and the post's title or text. A post that
came after the one you last saw carries a NEW badge; when a creator posts while the app runs, an alert card fills
the screen with a short beep (any INS key closes it, and it closes by itself after a minute and a half).
The creators are set on the store page ("platform:handle", one per line): YouTube, Bluesky, Mastodon and Reddit
work without a key. Instagram, X, Facebook, TikTok and Threads need a login or a paid key and are not supported.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS or INS+RIGHT next creator   INS+LEFT previous   INS+ENTER mark all as seen   INS+ESC quit
  Spare keys: F9 next   F10 previous   F11 mark all as seen   F12 quit
Data: YouTube channel RSS feeds (www.youtube.com/feeds/videos.xml), public.api.bsky.app, the creator's own Mastodon
server and www.reddit.com listings, one request at a time, each creator every 5, 10 or 30 minutes.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, calendar, html, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, unicodedata
import urllib.error, urllib.parse, urllib.request, xml.etree.ElementTree, zlib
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
APP = "kolposts"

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
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
OPTIONS = {"creators": [], "every": 10}
EVERY_CHOICES = (5, 10, 30)                     # minutes, as offered on the store page
MAX_CREATORS = 20
TICK_S, RETRY_S, LIMIT_S, GONE_S = 15, 300, 900, 6 * 3600
ALERT_S, HINT_S = 90, 6
UA = "azoth-kolposts/1.0 (keyboard screen widget; stdlib urllib)"
ACCENT = SYS_PINK
PLATFORMS = {"youtube": ("YOUTUBE", SYS_RED), "bsky": ("BLUESKY", SYS_BLUE), "mastodon": ("MASTODON", SYS_INDIGO),
             "reddit": ("REDDIT", SYS_ORANGE)}
ALIASES = {"youtube": "youtube", "yt": "youtube", "bluesky": "bsky", "bsky": "bsky", "mastodon": "mastodon",
           "masto": "mastodon", "reddit": "reddit"}
LOGIN_ONLY = ("instagram", "ig", "x", "twitter", "facebook", "fb", "tiktok", "threads")
LOGIN_NAMES = {"ig": "instagram", "twitter": "x", "fb": "facebook"}

HOST_RX = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$")
YT_ID_RX = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
YT_HANDLE_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,29}$")
SUB_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_]{1,20}$")
RUSER_RX = re.compile(r"^[A-Za-z0-9_-]{3,20}$")
MASTO_USER_RX = re.compile(r"^[A-Za-z0-9_](?:[A-Za-z0-9_.-]{0,62}[A-Za-z0-9_])?$")
q = lambda s: urllib.parse.quote(s, safe="")

def parse_entry(line):
    """'platform:handle' -> dict(key, plat, kind, a, b, shown, err). `err` is set when the entry cannot be used (the
    screen shows why). Handles are checked character by character before any URL is built from them."""
    raw = line.strip() if isinstance(line, str) else ""
    plat, sep, handle = raw.partition(":")
    plat, handle = plat.strip().lower(), handle.strip()
    out = dict(key=raw.lower()[:120], plat=ALIASES.get(plat, "?"), kind="", a="", b="",
               shown=handle.upper().replace("@", "")[:60], err="")
    if not sep or not plat or not handle:
        return dict(out, shown=raw.upper().replace("@", "")[:60], err="USE PLATFORM:HANDLE")
    if plat in LOGIN_ONLY:
        return dict(out, plat=LOGIN_NAMES.get(plat, plat), err="NOT SUPPORTED")
    p = out["plat"]
    if p == "youtube":
        if YT_ID_RX.match(handle):
            return dict(out, key="youtube:" + handle, kind="id", a=handle, shown=handle.upper())
        h = handle[1:] if handle.startswith("@") else ""
        if YT_HANDLE_RX.match(h):
            return dict(out, key="youtube:@" + h.lower(), kind="handle", a=h, shown=h.upper())
        return dict(out, err="BAD CHANNEL")
    if p == "bsky":
        h = handle.lstrip("@").lower()
        if not HOST_RX.match(h):
            return dict(out, err="BAD HANDLE")
        return dict(out, key="bsky:" + h, kind="actor", a=h, shown=h.upper())
    if p == "mastodon":
        parts = handle.lstrip("@").split("@")
        if len(parts) != 2 or not MASTO_USER_RX.match(parts[0]) or not HOST_RX.match(parts[1].lower()):
            return dict(out, err="BAD ADDRESS")
        user, host = parts[0], parts[1].lower()
        return dict(out, key="mastodon:%s@%s" % (user.lower(), host), kind="acct", a=user, b=host,
                    shown="%s / %s" % (user.upper(), host.upper()))
    if p == "reddit":
        h = handle.strip("/")
        low = h.lower()
        for pre, kind, rx in (("u/", "user", RUSER_RX), ("user/", "user", RUSER_RX), ("r/", "sub", SUB_RX)):
            if low.startswith(pre):
                name = h[len(pre):]
                if not rx.match(name):
                    return dict(out, err="BAD NAME")
                tag = "U/" if kind == "user" else "R/"
                return dict(out, key="reddit:%s%s" % (tag.lower(), name.lower()), kind=kind, a=name, shown=tag + name.upper())
        return dict(out, err="USE U/NAME OR R/NAME")
    return dict(out, err="UNKNOWN PLATFORM")

def creators_of(lines):
    """The store page's lines -> entries (blank lines, comments and repeats left out), at most MAX_CREATORS."""
    out, keys = [], set()
    for ln in lines if isinstance(lines, list) else []:
        if not isinstance(ln, str) or not ln.strip() or ln.strip().startswith("#"):
            continue
        e = parse_entry(ln)
        if e["key"] not in keys:
            keys.add(e["key"]); out.append(e)
    return out[:MAX_CREATORS]

# ---------------------------------------------------------------- text
SWAP = {chr(0x2013): "-", chr(0x2014): "-", chr(0x2018): "'", chr(0x2019): "'", chr(0x201C): "'", chr(0x201D): "'",
        '"': "'", chr(0xA0): " ", chr(0x2026): "...", ";": ",", "[": "(", "]": ")", "|": "/", "@": "",
        chr(0xA3): "GBP ", chr(0x20AC): "EUR ", "*": "", "~": "-", "{": "(", "}": ")"}
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")
URL_RX = re.compile(r"https?://\S+|www\.\S+")

def clean(s, limit=300):
    """Any text -> upper case in the characters this screen can draw: links removed, accents folded, the rest dropped."""
    if not isinstance(s, str):
        return ""
    s = URL_RX.sub(" ", s[:limit * 3])
    s = unicodedata.normalize("NFKD", "".join(SWAP.get(ch, ch) for ch in s)).upper()
    return " ".join("".join(ch if ch in DRAWABLE else " " if ch.isspace() else "" for ch in s).split())[:limit]

def strip_html(s):
    """Mastodon's HTML content -> plain text: line breaks and paragraphs become spaces, entities are decoded."""
    if not isinstance(s, str):
        return ""
    s = re.sub(r"(?i)<br\s*/?>|</p>", " ", s)
    s = re.sub(r"(?s)<[^>]*>", "", s)
    return html.unescape(s)

def iso_ts(s):
    """'2026-12-02T07:48:10.123Z' / '...+08:00' -> seconds since 1970; None when it is not such a text."""
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)(?:\.\d+)?(Z|[+-]\d\d:?\d\d)?$", str(s).strip())
    if not m:
        return None
    try:
        t = calendar.timegm(tuple(int(x) for x in m.groups()[:6]) + (0, 0, 0))
    except (ValueError, OverflowError):
        return None
    z = m.group(7) or "Z"
    if z != "Z":
        sign = -1 if z[0] == "+" else 1
        t += sign * (int(z[1:3]) * 3600 + int(z[-2:]) * 60)
    return float(t)

# ---------------------------------------------------------------- the sources
def urls(e, known=""):
    """The URL to ask for an entry's posts, or (None, the URL that finds its id) when an id is needed first."""
    if e["plat"] == "youtube":
        cid = e["a"] if e["kind"] == "id" else known
        if not cid:
            return None, "https://www.youtube.com/@" + q(e["a"])
        return "https://www.youtube.com/feeds/videos.xml?channel_id=" + q(cid), None
    if e["plat"] == "bsky":
        return ("https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?actor=%s&limit=5&filter=posts_no_replies"
                % q(e["a"])), None
    if e["plat"] == "mastodon":
        if not known:
            return None, "https://%s/api/v1/accounts/lookup?acct=%s" % (e["b"], q(e["a"]))
        return ("https://%s/api/v1/accounts/%s/statuses?limit=5&exclude_replies=true&exclude_reblogs=true"
                % (e["b"], q(known))), None
    if e["kind"] == "user":
        return "https://www.reddit.com/user/%s/submitted.json?limit=5&raw_json=1" % q(e["a"]), None
    return "https://www.reddit.com/r/%s/new.json?limit=5&raw_json=1" % q(e["a"]), None

class NoChannel(Exception):
    """A YouTube @handle whose page did not name a channel id."""

def find_channel_id(page):
    """The channel id in a YouTube channel page (the canonical link first: other ids appear on the page too)."""
    text = page.decode("utf-8", "replace") if isinstance(page, bytes) else str(page)
    for rx in (r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[A-Za-z0-9_-]{22})"',
               r'"externalId":"(UC[A-Za-z0-9_-]{22})"',
               r'<meta itemprop="(?:channelId|identifier)" content="(UC[A-Za-z0-9_-]{22})"',
               r'"browseId":"(UC[A-Za-z0-9_-]{22})"'):
        m = re.search(rx, text)
        if m:
            return m.group(1)
    raise NoChannel("no channel id")

def masto_id(j):
    v = j.get("id") if isinstance(j, dict) else None
    if not (isinstance(v, str) and v.isdigit() and len(v) < 30):
        raise ValueError("no account id")
    return v

def post(pid, ts, text, who):
    return dict(id=str(pid)[:200], ts=ts, text=clean(text) or "(NO TEXT)", who=clean(who, 60))

def parse_youtube(data):
    """A channel's Atom feed -> its newest video, or None when it has none."""
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    root = xml.etree.ElementTree.fromstring(data)
    who = root.findtext("a:author/a:name", "", ns) or root.findtext("a:title", "", ns)
    best = None
    for en in root.findall("a:entry", ns):
        vid = en.findtext("yt:videoId", "", ns) or en.findtext("a:id", "", ns)
        ts = iso_ts(en.findtext("a:published", "", ns))
        if vid and ts is not None and (best is None or ts > best["ts"]):
            best = post(vid, ts, en.findtext("a:title", "", ns), en.findtext("a:author/a:name", "", ns) or who)
    if best is None and root.tag != "{http://www.w3.org/2005/Atom}feed":
        raise ValueError("not a feed")
    return best

def parse_bsky(j):
    """getAuthorFeed -> the newest own post (reposts and pinned posts are skipped), or None."""
    if not isinstance(j, dict) or not isinstance(j.get("feed"), list):
        raise ValueError("not a feed")
    best = None
    for it in j["feed"]:
        p = it.get("post") if isinstance(it, dict) else None
        if not isinstance(p, dict) or it.get("reason"):
            continue
        rec = p.get("record") if isinstance(p.get("record"), dict) else {}
        ts = iso_ts(rec.get("createdAt")) or iso_ts(p.get("indexedAt"))
        au = p.get("author") if isinstance(p.get("author"), dict) else {}
        if p.get("uri") and ts is not None and (best is None or ts > best["ts"]):
            best = post(p["uri"], ts, rec.get("text"), au.get("displayName") or au.get("handle"))
    return best

def parse_mastodon(j):
    """An account's statuses -> the newest one that is not a boost, or None."""
    if not isinstance(j, list):
        raise ValueError("not a status list")
    best = None
    for st in j:
        if not isinstance(st, dict) or st.get("reblog"):
            continue
        ts = iso_ts(st.get("created_at"))
        acc = st.get("account") if isinstance(st.get("account"), dict) else {}
        text = strip_html(st.get("content"))
        if st.get("spoiler_text"):
            text = "CW: " + str(st["spoiler_text"])
        if not clean(text) and st.get("media_attachments"):
            text = "(MEDIA)"
        if st.get("id") and ts is not None and (best is None or ts > best["ts"]):
            best = post(st["id"], ts, text, acc.get("display_name") or acc.get("username"))
    return best

def parse_reddit(j, sub=False):
    """A listing -> the newest post (pinned ones skipped in a subreddit), or None."""
    d = j.get("data") if isinstance(j, dict) else None
    kids = d.get("children") if isinstance(d, dict) else None
    if not isinstance(kids, list):
        raise ValueError("not a listing")
    best = None
    for k in kids:
        d = k.get("data") if isinstance(k, dict) else None
        if not isinstance(d, dict) or (sub and d.get("stickied")):
            continue
        ts = d.get("created_utc")
        if isinstance(ts, (int, float)) and not isinstance(ts, bool) and d.get("name") and \
                (best is None or ts > best["ts"]):
            who = ("R/" + str(d.get("subreddit") or "")) if not sub else ("U/" + str(d.get("author") or ""))
            best = post(d["name"], float(ts), d.get("title"), who)
    return best

def get_bytes(url, timeout=15, limit=600_000):
    """GET over https only, with a User-Agent that says what is asking (Reddit wants one)."""
    if not url.startswith("https://"):
        raise ValueError("https only")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too large")
    return data

def fetch_latest(e, known, get=get_bytes):
    """(newest post or None, the resolved id to remember). At most two requests (the id lookup, then the posts)."""
    url, find = urls(e, known)
    if find:
        if e["plat"] == "youtube":
            known = find_channel_id(get(find, limit=3_000_000))
        else:
            known = masto_id(json.loads(get(find).decode("utf-8")))
        url, _ = urls(e, known)
    data = get(url)
    if e["plat"] == "youtube":
        return parse_youtube(data), known
    j = json.loads(data.decode("utf-8"))
    if e["plat"] == "bsky":
        return parse_bsky(j), known
    if e["plat"] == "mastodon":
        return parse_mastodon(j), known
    return parse_reddit(j, e["kind"] == "sub"), known

def limit_wait(e, now):
    """Seconds to stay away from a site after a 403/429: what it asks for, between one minute and one hour."""
    try:
        h = e.headers or {}
        wait = float(h.get("Retry-After") or 0) or float(h.get("X-RateLimit-Reset") or 0) - now
    except (TypeError, ValueError, AttributeError):
        wait = 0
    return min(3600.0, max(60.0, wait)) if wait > 0 else float(LIMIT_S)

def site(e):
    return {"youtube": "www.youtube.com", "bsky": "public.api.bsky.app", "reddit": "www.reddit.com"}.get(e["plat"], e["b"])

class Feed:
    """Reads the creators one at a time, each when it is due, the one on screen first."""
    def __init__(self, get=None):
        self.get_url = get or get_bytes
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.ents, self.every, self.sel = [], 600, 0
        self.data, self.tried, self.gone, self.err, self.limited, self.ids = {}, {}, {}, {}, {}, {}
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def setup(self, ents, every, sel):
        with self.lock:
            self.ents, self.every, self.sel = list(ents), every, sel
    def target(self, now):
        def due(e):
            k = e["key"]
            if e["err"] or now < self.limited.get(site(e), 0):
                return False
            if now - self.tried.get(k, -1e9) < RETRY_S or now - self.gone.get(k, -1e9) < GONE_S:
                return False
            return k not in self.data or now - self.data[k][1] >= self.every
        todo = [e for e in self.ents if due(e)]
        if not todo:
            return None
        shown = self.ents[self.sel % len(self.ents)]
        if shown in todo and shown["key"] not in self.data:
            return shown
        return min(todo, key=lambda e: self.data[e["key"]][1] if e["key"] in self.data else 0.0)
    def step(self, now):
        """One creator's turn (one request, two when an id must be found first). Returns the entry or None."""
        with self.lock:
            e = self.target(now)
            known = self.ids.get(e["key"], "") if e else ""
        if e is None:
            return None
        k = e["key"]
        try:
            p, rid = fetch_latest(e, known, self.get_url)
            with self.lock:
                self.data[k] = (p, now)
                if rid:
                    self.ids[k] = rid
                self.err.pop(k, None); self.gone.pop(k, None)
        except urllib.error.HTTPError as x:
            with self.lock:
                if x.code in (403, 429):
                    self.limited[site(e)] = now + limit_wait(x, now)
                    self.err[k] = "RATE"
                elif x.code in (404, 410):
                    self.gone[k], self.err[k] = now, "NOT FOUND"
                    self.ids.pop(k, None)
                else:
                    self.tried[k], self.err[k] = now, "HTTP %d" % x.code
        except NoChannel:
            with self.lock:
                self.gone[k], self.err[k] = now, "USE CHANNEL ID"
        except Exception as x:
            with self.lock:
                self.tried[k], self.err[k] = now, type(x).__name__
        return e
    def _run(self):
        while True:
            self.wake.clear()
            try:
                self.step(time.time())
            except Exception:
                pass
            self.wake.wait(TICK_S)
    def get(self):
        with self.lock:
            return dict(data=dict(self.data), err=dict(self.err), limited=dict(self.limited), ids=dict(self.ids))

def ago(secs):
    """How long ago, in the shortest form: JUST NOW, 12M AGO, 3H AGO, 2D AGO."""
    secs = max(0, int(secs))
    if secs < 60: return "JUST NOW"
    if secs < 3600: return "%dM AGO" % (secs // 60)
    if secs < 86400: return "%dH AGO" % (secs // 3600)
    if secs < 365 * 86400: return "%dD AGO" % (secs // 86400)
    return "%dY AGO" % (secs // (365 * 86400))

def good_post(p):
    return isinstance(p, dict) and isinstance(p.get("id"), str) and isinstance(p.get("ts"), (int, float)) and \
        isinstance(p.get("text"), str) and isinstance(p.get("who"), str)

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, get=None, options=None, sound=beep):
        self.persist, self.now, self.mono, self.sound = persist, now, mono, sound
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        d = {"seen": {}, "latest": {}, "ids": {}, "sel": 0}
        self.s = load_settings(d) if persist else d
        self.s["seen"] = {k: v for k, v in self.s["seen"].items() if isinstance(v, list) and len(v) == 2
                          and isinstance(v[0], str) and isinstance(v[1], (int, float))}
        self.s["latest"] = {k: v for k, v in self.s["latest"].items() if good_post(v)}
        self.s["ids"] = {k: v for k, v in self.s["ids"].items() if isinstance(v, str) and len(v) < 40}
        self.feed = Feed(get)
        self.feed.ids = dict(self.s["ids"])
        self.ents, self.every, self.opt_at, self.at = [], 600, -1e9, {}
        self.alert, self.alert_until = [], 0.0
        self.reload(mono())
        self.hint_until = mono() + 8
    def reload(self, m):
        """Read the store page's settings (every few seconds, so a change applies while the app runs)."""
        self.opt_at = m
        o = self.options()
        self.ents = creators_of(o.get("creators"))
        ev = o.get("every")
        self.every = 60 * (int(ev) if isinstance(ev, (int, float)) and int(ev) in EVERY_CHOICES else OPTIONS["every"])
        if not 0 <= self.s["sel"] < max(1, len(self.ents)):
            self.s["sel"] = 0
        self.feed.setup(self.ents, self.every, self.s["sel"])
    def start(self):
        self.feed.start()
    def stop(self): pass
    def save(self):
        if self.persist:
            save_settings(self.s)
    def is_new(self, k):
        p, seen = self.s["latest"].get(k), self.s["seen"].get(k)
        return bool(p and seen and p["id"] != seen[0] and p["ts"] >= seen[1])
    def take(self, k, p):
        """A creator's newest post from the feed: remember it; note it as NEW (and alert) when it came after the one
        last seen. The first post ever seen of a creator is the base line, not news."""
        old = self.s["latest"].get(k)
        if p is None or (old and old["id"] == p["id"] and old["text"] == p["text"]):
            return False
        self.s["latest"][k] = p
        seen = self.s["seen"].get(k)
        if seen is None or p["ts"] < seen[1]:                  # first sight, or the newer one was deleted
            self.s["seen"][k] = [p["id"], p["ts"]]
        elif p["id"] != seen[0] and (old is None or old["id"] != p["id"]):
            if k in self.alert:
                self.alert.remove(k)
            self.alert.insert(0, k)
            del self.alert[5:]
            self.alert_until = self.mono() + ALERT_S
            self.sound((988, 80), (1319, 160))
        return True
    def mark(self, k):
        p = self.s["latest"].get(k)
        if p:
            self.s["seen"][k] = [p["id"], p["ts"]]
    def on_key(self, key):
        m = self.mono()
        self.hint_until = m + HINT_S
        if self.alert and m < self.alert_until:                # any INS key closes the alert, on its creator
            keys = [e["key"] for e in self.ents]
            if self.alert[0] in keys:
                self.s["sel"] = keys.index(self.alert[0])
                self.feed.setup(self.ents, self.every, self.s["sel"])
            self.alert = []
            self.save()
            return
        n = len(self.ents)
        if key in ("F9", "F10") and n:
            self.mark(self.ents[self.s["sel"] % n]["key"])     # looked at: no longer NEW
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % n
            self.feed.setup(self.ents, self.every, self.s["sel"])
            self.feed.wake.set()
        elif key == "F11":
            for e in self.ents:
                self.mark(e["key"])
        else:
            return
        self.save()
    def view(self, st, now, mono):
        """The snapshot for the given feed state (kept separate so previews and checks can call it)."""
        if mono - self.opt_at >= 5:
            self.reload(mono)
        changed = False
        for e in self.ents:
            got = st["data"].get(e["key"])
            if got and self.at.get(e["key"]) != got[1]:
                self.at[e["key"]] = got[1]
                changed = self.take(e["key"], got[0]) or changed
        if st["ids"] != self.s["ids"]:
            self.s["ids"] = dict(st["ids"]); changed = True
        if changed:
            self.save()
        hint = mono < self.hint_until
        base = dict(hint=hint, hint2=hint and self.hint_until - mono < HINT_S / 2.0, n=len(self.ents),
                    fresh=sum(1 for e in self.ents if self.is_new(e["key"])))
        if not self.ents:
            return dict(base, mode="empty")
        keys = [e["key"] for e in self.ents]
        self.alert = [k for k in self.alert if k in keys]
        if self.alert and mono < self.alert_until:
            k = self.alert[0]
            e, p = self.ents[keys.index(k)], self.s["latest"][k]
            return dict(base, mode="alert", plat=PLATFORMS[e["plat"]][0], color=PLATFORMS[e["plat"]][1],
                        who=p["who"] or e["shown"], text=p["text"], more=len(self.alert) - 1)
        self.alert = []
        sel = self.s["sel"] % len(self.ents)
        e = self.ents[sel]
        k = e["key"]
        name, col = PLATFORMS.get(e["plat"], (e["plat"].upper()[:10] if e["plat"] != "?" else "?", LABEL2))
        c = dict(base, mode="card", pos=sel + 1, plat=name, color=col, handle=e["shown"], note="", old=False,
                 who="", age="", text="", new=False)
        if e["err"]:
            return dict(c, note=e["err"])
        got, p = st["data"].get(k), self.s["latest"].get(k)
        err = st["err"].get(k, "")
        if p:
            c.update(who=p["who"] or e["shown"], age=ago(now // 60 * 60 - p["ts"] // 60 * 60), text=p["text"],
                     new=self.is_new(k), old=(not got and bool(err)) or bool(got and now - got[1] > 3 * self.every))
            if err and err != "RATE":
                c["note"] = err
            return c
        left = st["limited"].get(site(e), 0) - now
        if got:
            return dict(c, note="NO POSTS YET")
        return dict(c, note="WAIT %dM" % -(-left // 60) if left > 0 else err or "LOADING")
    def snapshot(self):
        return self.view(self.feed.get(), self.now(), self.mono())

# ---------------------------------------------------------------- drawing
TYPE = (11, 10, 9, 8, 7)
BOX_TOP, BOX_H, BOX_W = 26, 47, R - L + 1

def wrap_px(text, width, size, weight=0.15, cut=False):
    """Words wrapped into lines of at most `width` pixels. A word wider than a line: None, or cut in pieces if `cut`."""
    lines, cur = [], ""
    for word in text.split():
        while smooth_width(word, size, weight) > width:
            if not cut:
                return None
            n = len(word) - 1
            while n > 1 and smooth_width(word[:n], size, weight) > width:
                n -= 1
            if cur:
                lines.append(cur); cur = ""
            lines.append(word[:n]); word = word[n:]
        if cur and smooth_width(cur + " " + word, size, weight) > width:
            lines.append(cur); cur = word
        else:
            cur = cur + " " + word if cur else word
    return lines + [cur] if cur else lines

def pitch_of(size):
    return size + max(2, int(size * 0.3 + 0.5))

def fit_block(text, width, height, sizes, weight=0.15):
    """(size, lines): the largest size at which the wrapped text fits the box, else the smallest size cut with '...'."""
    for size in sizes:
        lines = wrap_px(text, width, size, weight)
        if lines is not None and len(lines) * pitch_of(size) - (pitch_of(size) - size) <= height:
            return size, lines
    size = sizes[-1]
    lines = wrap_px(text, width, size, weight, cut=True) or [""]
    rows = max(1, (height + pitch_of(size) - size) // pitch_of(size))
    if len(lines) > rows:
        lines = lines[:rows]
        last = lines[-1]
        while last and smooth_width(last + "...", size, weight) > width:
            last = last[:-1]
        lines[-1] = last.rstrip(" ,.:-") + "..."
    return size, lines

def clip(s, width, size, weight=0.15):
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
    size = fit_size(s, width, sizes, weight)
    draw_smooth(cv, clip(s, width, size, weight), x, y + sizes[0] - size, size, color, weight)

def err_words(err):
    """'URLError' -> 'URL ERROR'; a long name loses its 'Error' ('ConnectionRefusedError' -> 'CONNECTION REFUSED')."""
    if len(err) > 14 and err.endswith("Error"):
        err = err[:-5]
    return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                   for i, c in enumerate(err)).upper()

def hint_text(second):
    if second:
        return "%s ALL SEEN" % ins_label("F11", INS_KEYS)
    return "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

NOTE_HELP = {"NOT SUPPORTED": "LOGIN OR PAID KEY", "USE CHANNEL ID": "YOUTUBE:UC... WORKS", "NOT FOUND": "CHECK THE NAME",
             "BAD ADDRESS": "USER AND SERVER", "LOADING": "", "NO POSTS YET": "", "RATE": "TOO MANY REQUESTS"}
INPUT_ERRORS = ("USE PLATFORM:HANDLE", "BAD CHANNEL", "BAD HANDLE", "BAD NAME", "USE U/NAME OR R/NAME",
                "UNKNOWN PLATFORM")

def render(s):
    cv = Canvas()
    if s["mode"] == "empty":
        header(cv, "NEW POSTS", ACCENT)
        for i, ln in enumerate(("ADD ACCOUNTS", "ON THE STORE PAGE")):
            csmooth(cv, ln, 16 + i * 13, 9, LABEL, 0.16)
        for i, ln in enumerate(("YOUTUBE:UC...", "BSKY:NAME.BSKY.SOCIAL", "REDDIT:U/NAME  R/NAME")):
            csmooth(cv, ln, 44 + i * 10, 7, LABEL2)
        footer(cv, "MASTODON TOO", GRAY2)
        return cv
    if s["mode"] == "alert":
        col = s["color"]
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, col)
        csmooth(cv, "NEW POST", 5, 8, BLACK, 0.19)
        size = fit_size(s["who"], R - L - 3, (12, 11, 10, 9, 8), 0.18)
        csmooth(cv, clip(s["who"], R - L - 3, size, 0.18), 17 + 12 - size, size, BLACK, 0.18)
        tsize, lines = fit_block(s["text"], R - L - 3, 38, (9, 8, 7), 0.16)
        y, pitch = 34, pitch_of(tsize)
        for ln in lines:
            csmooth(cv, ln, y, tsize, BLACK, 0.16)
            y += pitch
        csmooth(cv, ("+%d MORE  " % s["more"] if s["more"] else "") + "INS CLOSES", 76, 7, BLACK, 0.17)
        return cv
    col = s["color"]
    header(cv, s["plat"], col, "OLD" if s["old"] else "%d/%d" % (s["pos"], s["n"]), SYS_ORANGE if s["old"] else LABEL2)
    if s["new"]:
        x = L + smooth_width(s["plat"], 8, 0.17) + 5
        cv.rrect(x, 1, smooth_width("NEW", 7) + 8, 11, 5.5, SYS_RED)
        draw_smooth(cv, "NEW", x + 4, 3, 7, BLACK, 0.16)
    if not s["text"]:
        fitted(cv, s["handle"], L, 13, R - L + 1, (9, 8, 7), LABEL2)
        note = s["note"]
        good = note in ("LOADING", "NO POSTS YET") or note.startswith("WAIT")
        size = fit_size(err_words(note), R - L + 1, (14, 12, 10, 9, 8, 7), 0.17)
        csmooth(cv, clip(err_words(note), R - L + 1, size, 0.17), 34, size, LABEL2 if good else SYS_ORANGE, 0.17)
        sub = NOTE_HELP.get(note, "TOO MANY REQUESTS" if note.startswith("WAIT") else
                            "CHECK THE STORE PAGE" if note in INPUT_ERRORS else "RETRYING")
        if sub:
            csmooth(cv, clip(sub, R - L + 1, 7), 54, 7, GRAY1)
        footer(cv, hint_text(s["hint2"]) if s["hint"] else "%d NEW POSTS" % s["fresh"] if s["fresh"] else "",
               GRAY1 if s["hint"] else ACCENT)
        return cv
    aw = smooth_width(s["age"], 7)
    fitted(cv, s["who"], L, 13, R - L + 1 - aw - 5, (9, 8, 7), LABEL, 0.16)
    rsmooth(cv, s["age"], R, 15, 7, SYS_ORANGE if s["new"] else LABEL2)
    size, lines = fit_block(s["text"], BOX_W, BOX_H, TYPE, 0.15)
    pitch = pitch_of(size)
    y = BOX_TOP + (BOX_H - (len(lines) * pitch - (pitch - size))) // 2 if len(lines) < 3 else BOX_TOP
    for ln in lines:
        draw_smooth(cv, ln, L, y, size, LABEL2 if not s["new"] else LABEL, 0.15)
        y += pitch
    if s["hint"]:
        footer(cv, hint_text(s["hint2"]))
    elif s["note"]:
        footer(cv, clip(err_words(s["note"]), R - L + 1, 7), SYS_ORANGE)
    elif s["fresh"]:
        footer(cv, "%d NEW POST%s" % (s["fresh"], "" if s["fresh"] == 1 else "S"), ACCENT)
    return cv

# ---------------------------------------------------------------- samples and checks
T0 = 1796198400.0                              # 2026-12-02 08:00 UTC

def _iso(secs):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(T0 + secs)) + ".000Z"

def _yt(videos, who="Pixel Lab"):
    """A channel feed in YouTube's Atom shape: videos = [(video id, title, seconds from T0)]."""
    ents = "".join('<entry><id>yt:video:%s</id><yt:videoId>%s</yt:videoId><title>%s</title>'
                   '<author><name>%s</name></author><published>%s</published></entry>'
                   % (v, v, html.escape(t), who, time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(T0 + s)))
                   for v, t, s in videos)
    return ('<?xml version="1.0" encoding="UTF-8"?><feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" '
            'xmlns="http://www.w3.org/2005/Atom"><title>%s</title><author><name>%s</name></author>%s</feed>'
            % (who, who, ents)).encode()

def _bsky(posts, who="Pixel Fox"):
    """posts = [(rkey, text, seconds from T0, reason or None)]."""
    return {"feed": [dict({"post": {"uri": "at://did:plc:abc/app.bsky.feed.post/" + r, "cid": "c",
                                    "author": {"did": "did:plc:abc", "handle": "pixelfox.bsky.social", "displayName": who},
                                    "record": {"$type": "app.bsky.feed.post", "text": t, "createdAt": _iso(s)},
                                    "indexedAt": _iso(s)}}, **({"reason": {"$type": rs}} if rs else {}))
                      for r, t, s, rs in posts], "cursor": "x"}

def _masto(statuses, who="Eugen"):
    """statuses = [(id, html, seconds from T0, boosted?)]."""
    return [{"id": i, "created_at": _iso(s), "content": c, "spoiler_text": "", "media_attachments": [],
             "reblog": {"id": "1"} if b else None, "account": {"id": "13179", "username": "Gargron", "display_name": who}}
            for i, c, s, b in statuses]

def _reddit(posts, sub="MechanicalKeyboards"):
    """posts = [(name, title, seconds from T0, author, stickied)]."""
    return {"kind": "Listing", "data": {"after": None, "children": [
        {"kind": "t3", "data": {"name": n, "id": n[3:], "title": t, "created_utc": T0 + s, "author": a,
                                "subreddit": sub, "stickied": st}} for n, t, s, a, st in posts]}}

YT_ID = "UC_x5XG1OV2P6uZZ5FSM9Ttw"
SAMPLE_LINES = ["youtube:@PixelLab", "bsky:pixelfox.bsky.social", "mastodon:@Gargron\x40mastodon.social",
                "reddit:r/MechanicalKeyboards", "instagram:someone"]

def _web(over=None):
    """A stand-in for the network: URL -> bytes (or an exception to raise), and the list of URLs asked."""
    pages = {
        "https://www.youtube.com/@PixelLab": ('<html><link rel="canonical" href="https://www.youtube.com/channel/%s">'
                                              '"channelId":"UCzzzzzzzzzzzzzzzzzzzzzz"</html>' % YT_ID).encode(),
        "https://www.youtube.com/feeds/videos.xml?channel_id=" + YT_ID:
            _yt([("vid002", "I built a split keyboard from scratch (it took 3 months)", -12 * 60),
                 ("vid001", "Lubing switches: what actually matters", -3 * 86400)]),
        urls(parse_entry("bsky:pixelfox.bsky.social"))[0]:
            json.dumps(_bsky([("p9", "Pinned: welcome!", -40 * 86400, "app.bsky.feed.defs#reasonPin"),
                              ("p3", "New keycaps arrived \U0001F389 the purple is even better in person", -3 * 3600, None),
                              ("p1", "old", -5 * 86400, None)])).encode(),
        "https://mastodon.social/api/v1/accounts/lookup?acct=Gargron": b'{"id": "13179", "username": "Gargron"}',
        urls(parse_entry("mastodon:@Gargron\x40mastodon.social"), "13179")[0]:
            json.dumps(_masto([("1135", "<p>Boosted</p>", -60, True),
                               ("1134", "<p>We just shipped 4.5 &amp; it is <a href=\"https://x\">great</a>.</p>"
                                        "<p>Thanks all!</p>", -2 * 86400, False)])).encode(),
        urls(parse_entry("reddit:r/MechanicalKeyboards"))[0]:
            json.dumps(_reddit([("t3_aaa", "Weekly help thread", -90 * 86400, "AutoModerator", True),
                                ("t3_bbb", "My first build: 65% with brass plate", -25 * 60, "keebfan", False)])).encode(),
    }
    pages.update(over or {})
    asked = []
    def get(url, timeout=15, limit=600_000):
        asked.append(url)
        v = pages.get(url)
        if v is None:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        if isinstance(v, Exception):
            raise v
        return v
    return get, asked, pages

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(lines=SAMPLE_LINES, every=10, over=None, **kw):
    f, beeps = FakeTime(), []
    get, asked, pages = _web(over)
    opts = {"creators": list(lines), "every": every}
    a = App(persist=False, now=f.now, mono=f.mono, get=get, options=lambda: opts, sound=lambda *t: beeps.append(t))
    a.s.update(kw)
    a.hint_until = 0
    a.reload(f.mono())
    return a, f, asked, pages, opts, beeps

def _steps(a, f, n, gap=TICK_S):
    for _ in range(n):
        a.feed.step(f.now()); f.go(gap)
        a.snapshot()

def previews():
    a, f, _, pages, _, _ = _app(seen={"youtube:@pixellab": ["vid001", T0 - 3 * 86400]})
    _steps(a, f, 4, 1)
    a.alert = []                                     # the alert card is the second screenshot
    one = a.snapshot()
    b, f, _, pages, _, _ = _app(lines=SAMPLE_LINES[1:2])
    _steps(b, f, 1, 1)
    pages[urls(parse_entry("bsky:pixelfox.bsky.social"))[0]] = json.dumps(
        _bsky([("p4", "Giveaway time! Reply with your dream layout, winner picked Friday", 300, None)])).encode()
    f.go(600)
    _steps(b, f, 1, 1)
    two = b.snapshot()
    c, f, _, _, _, _ = _app(sel=3)
    _steps(c, f, 5, 1)
    three = c.snapshot()
    return [("1_new_video.png", one), ("2_alert.png", two), ("3_reddit.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # input checking and URLs
    e = [parse_entry(x) for x in ("youtube:" + YT_ID, "youtube:@Pixel.Lab", "bsky:@PixelFox.bsky.social",
                                  "mastodon:Gargron\x40Mastodon.Social", "reddit:u/keebfan", "reddit:r/MechanicalKeyboards",
                                  "reddit:/user/keeb_fan/")]
    check("urls", [urls(x, "42") for x in e],
          [("https://www.youtube.com/feeds/videos.xml?channel_id=" + YT_ID, None),
           ("https://www.youtube.com/feeds/videos.xml?channel_id=42", None),
           ("https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?actor=pixelfox.bsky.social&limit=5"
            "&filter=posts_no_replies", None),
           ("https://mastodon.social/api/v1/accounts/42/statuses?limit=5&exclude_replies=true&exclude_reblogs=true", None),
           ("https://www.reddit.com/user/keebfan/submitted.json?limit=5&raw_json=1", None),
           ("https://www.reddit.com/r/MechanicalKeyboards/new.json?limit=5&raw_json=1", None),
           ("https://www.reddit.com/user/keeb_fan/submitted.json?limit=5&raw_json=1", None)])
    check("lookups first", [urls(e[1])[1], urls(e[3])[1]],
          ["https://www.youtube.com/@Pixel.Lab", "https://mastodon.social/api/v1/accounts/lookup?acct=Gargron"])
    check("keys", [x["key"] for x in e], ["youtube:" + YT_ID, "youtube:@pixel.lab", "bsky:pixelfox.bsky.social",
                                          "mastodon:gargron\x40mastodon.social", "reddit:u/keebfan",
                                          "reddit:r/mechanicalkeyboards", "reddit:u/keeb_fan"])
    bad = {"youtube:PixelLab": "BAD CHANNEL", "youtube:@a/b": "BAD CHANNEL", "youtube:UCshort": "BAD CHANNEL",
           "youtube:@ab": "BAD CHANNEL", "instagram:x": "NOT SUPPORTED", "x:y": "NOT SUPPORTED",
           "twitter:y": "NOT SUPPORTED", "threads:y": "NOT SUPPORTED", "tiktok:y": "NOT SUPPORTED",
           "facebook:y": "NOT SUPPORTED", "myspace:y": "UNKNOWN PLATFORM", "pixellab": "USE PLATFORM:HANDLE",
           "bsky:a.b/../c": "BAD HANDLE", "bsky:nodot": "BAD HANDLE", "mastodon:@a@localhost": "BAD ADDRESS",
           "mastodon:@a\x40b.com:443": "BAD ADDRESS", "mastodon:@a\x40b.com/x": "BAD ADDRESS",
           "reddit:keebfan": "USE U/NAME OR R/NAME",
           "reddit:u/ab": "BAD NAME", "reddit:u/a b c": "BAD NAME", "reddit:r/a?b": "BAD NAME", "reddit:r/x": "BAD NAME"}
    check("refused entries", {k: parse_entry(k)["err"] for k in bad}, bad)
    check("creator list", [x["key"] for x in creators_of(["bsky:a.bc", "", "# x", "BSKY:A.BC", None, "reddit:r/xyz"])],
          ["bsky:a.bc", "reddit:r/xyz"])
    check("creator list bounded", (len(creators_of(["reddit:r/s%d" % i for i in range(40)])), creators_of("x")),
          (MAX_CREATORS, []))
    # text and times
    check("clean", clean("Café “new” drop \U0001F389 see https://t.co/x?y=1 @bob\nok; [1]"),
          "CAFE 'NEW' DROP SEE BOB OK, (1)")
    check("strip html", clean(strip_html("<p>A &amp; B<br/>C</p><p>D <a href='x'>link</a></p>")), "A & B C D LINK")
    check("iso", [iso_ts(x) for x in ("1970-01-01T00:01:00Z", "1970-01-01T00:01:00.123Z", "1970-01-01T08:01:00+08:00",
                                      "1970-01-01T00:01:00-0100", "1970-01-01 00:01:00", "junk", None, "2026-13-01T00:00:00Z")],
          [60.0, 60.0, 60.0, 3660.0, 60.0, None, None, None])
    check("ago", [ago(x) for x in (-5, 59, 60, 12 * 60 + 59, 3600, 86399, 86400, 400 * 86400)],
          ["JUST NOW", "JUST NOW", "1M AGO", "12M AGO", "1H AGO", "23H AGO", "1D AGO", "1Y AGO"])
    # parsing, with odd and missing fields
    get, _, pages = _web()
    p = parse_youtube(pages["https://www.youtube.com/feeds/videos.xml?channel_id=" + YT_ID])
    check("youtube", (p["id"], p["who"], p["text"], p["ts"]),
          ("vid002", "PIXEL LAB", "I BUILT A SPLIT KEYBOARD FROM SCRATCH (IT TOOK 3 MONTHS)", T0 - 720))
    check("youtube without videos", parse_youtube(_yt([])), None)
    for junk in (b"<rss/>", b"not xml"):
        try:
            parse_youtube(junk); check("bad feed raises", junk, "error")
        except (ValueError, xml.etree.ElementTree.ParseError):
            pass
    p = parse_bsky(json.loads(pages[urls(parse_entry("bsky:pixelfox.bsky.social"))[0]]))
    check("bluesky skips pinned and reposts", (p["id"][-2:], p["who"], p["text"][:20]),
          ("p3", "PIXEL FOX", "NEW KEYCAPS ARRIVED "))
    odd = {"feed": [None, {"post": 5}, {"post": {"uri": "x"}}, {"post": {"uri": "u", "indexedAt": _iso(0)}}]}
    check("bluesky odd", (parse_bsky({"feed": []}), parse_bsky(odd)["text"]),
          (None, "(NO TEXT)"))
    p = parse_mastodon(_masto([("9", "<p>Boost</p>", 0, True), ("8", "<p>Hi &lt;3</p>", -60, False),
                               ("7", "<p>x</p>", -999, False)]))
    check("mastodon skips boosts", (p["id"], p["text"], p["who"]), ("8", "HI <3", "EUGEN"))
    cw = _masto([("5", "<p>secret</p>", 0, False)]); cw[0]["spoiler_text"] = "Spoilers"
    md = _masto([("6", "", 0, False)]); md[0]["media_attachments"] = [{"type": "image"}]
    check("mastodon cw and media", (parse_mastodon(cw)["text"], parse_mastodon(md)["text"], parse_mastodon([])),
          ("CW: SPOILERS", "(MEDIA)", None))
    p = parse_reddit(json.loads(pages[urls(parse_entry("reddit:r/MechanicalKeyboards"))[0]]), True)
    check("reddit skips pinned", (p["id"], p["who"], p["text"]),
          ("t3_bbb", "U/KEEBFAN", "MY FIRST BUILD: 65% WITH BRASS PLATE"))
    check("reddit user", parse_reddit(_reddit([("t3_c", "Hi", 0, "me", True)]))["who"], "R/MECHANICALKEYBOARDS")
    check("reddit odd", (parse_reddit({"data": {"children": [None, {"data": {"name": "x", "created_utc": "1"}}]}}),
                         parse_reddit({"data": {"children": []}})), (None, None))
    for f_, junk in ((parse_bsky, []), (parse_bsky, {"x": 1}), (parse_mastodon, {}), (parse_reddit, {"data": 5}),
                     (parse_reddit, None), (masto_id, {"id": 5}), (masto_id, {"id": "1/../2"})):
        try:
            f_(junk); check("junk raises", (f_.__name__, junk), "ValueError")
        except ValueError:
            pass
    check("channel id", (find_channel_id(pages["https://www.youtube.com/@PixelLab"]),
                         find_channel_id(b'..."externalId":"' + YT_ID.encode() + b'"...')), (YT_ID, YT_ID))
    try:
        find_channel_id(b"<html>consent page</html>"); check("no channel id raises", 1, 0)
    except NoChannel:
        pass
    try:
        get_bytes("http://example.org/"); check("plain http refused", 1, 0)
    except ValueError:
        pass
    # the feed: one creator per tick, the one on screen first, ids resolved once and remembered
    a, f, asked, pages, opts, beeps = _app(sel=1)
    w = a.snapshot()
    check("nothing yet", (w["mode"], w["note"], w["plat"], w["handle"], w["pos"], w["n"]),
          ("card", "LOADING", "BLUESKY", "PIXELFOX.BSKY.SOCIAL", 2, 5))
    _steps(a, f, 6)
    check("on-screen first, one creator per tick, instagram never", [u.split("/")[2] for u in asked],
          ["public.api.bsky.app", "www.youtube.com", "www.youtube.com", "mastodon.social", "mastodon.social",
           "www.reddit.com"])
    check("ids remembered", a.s["ids"], {"youtube:@pixellab": YT_ID, "mastodon:gargron\x40mastodon.social": "13179"})
    check("first sight is not news", (a.snapshot()["fresh"], beeps, a.snapshot()["mode"]), (0, [], "card"))
    v = a.snapshot()
    check("card", (v["who"], v["age"], v["new"], v["text"][:11]), ("PIXEL FOX", "3H AGO", False, "NEW KEYCAPS"))
    n = len(asked)
    f.go(600 - 6 * TICK_S - 1); _steps(a, f, 1, 0)
    check("not before the refresh time", len(asked), n)
    _steps(a, f, 8)
    check("again, without the id lookups", [u.split("/")[2] for u in asked[n:]],
          ["public.api.bsky.app", "www.youtube.com", "mastodon.social", "www.reddit.com"])
    # a new post: NEW badge, one alert card with a beep, any key closes it on that creator
    pages["https://www.youtube.com/feeds/videos.xml?channel_id=" + YT_ID] = _yt(
        [("vid003", "Live: building a keyboard", 1500), ("vid002", "x", -720)])
    f.go(600); _steps(a, f, 4)
    al = a.snapshot()
    check("alert", (al["mode"], al["plat"], al["who"], al["more"], len(beeps)), ("alert", "YOUTUBE", "PIXEL LAB", 0, 1))
    a.on_key("F9"); c1 = a.snapshot()
    check("a key closes it, on that creator", (c1["mode"], c1["pos"], c1["new"], c1["fresh"]), ("card", 1, True, 1))
    a.on_key("F9"); c2 = a.snapshot()
    check("moving on marks it seen", (c2["pos"], c2["fresh"], a.is_new("youtube:@pixellab")), (2, 0, False))
    # two creators post: one card that says +1 MORE, gone by itself after ALERT_S
    pages[urls(parse_entry("bsky:pixelfox.bsky.social"))[0]] = json.dumps(_bsky([("p5", "Hello", 2000, None)])).encode()
    pages[urls(parse_entry("reddit:r/MechanicalKeyboards"))[0]] = json.dumps(
        _reddit([("t3_ccc", "Look at this", 2100, "x", False)])).encode()
    f.go(600); _steps(a, f, 4)
    al = a.snapshot()
    check("two alerts", (al["mode"], al["more"], len(beeps)), ("alert", 1, 3))
    f.go(ALERT_S); s2 = a.snapshot()
    check("the alert ends by itself", (s2["mode"], s2["fresh"]), ("card", 2))
    bk = "bsky:pixelfox.bsky.social"
    check("the same post does not alert twice", (a.take(bk, a.s["latest"][bk]),
                                                 len(beeps)), (False, 3))
    a.on_key("F11"); check("all seen", a.snapshot()["fresh"], 0)
    # a deleted newest post: the older one comes back without any alert
    pages[urls(parse_entry("reddit:r/MechanicalKeyboards"))[0]] = json.dumps(
        _reddit([("t3_bbb", "My first build", -25 * 60, "keebfan", False)])).encode()
    f.go(600); _steps(a, f, 4)
    rk = "reddit:r/mechanicalkeyboards"
    check("older post: quiet", (a.snapshot()["mode"], a.snapshot()["fresh"], len(beeps), a.s["seen"][rk][0]),
          ("card", 0, 3, "t3_bbb"))
    # alerts are bounded
    for i in range(9):
        a.s["seen"]["k%d" % i] = ["old", T0]
        a.take("k%d" % i, post("v%d" % i, T0 + 5000 + i, "x", "y"))
    check("alert list bounded", (len(a.alert), a.alert[0], len(beeps)), (5, "k8", 12))
    check("alerts of unknown creators dropped", (a.snapshot()["mode"], a.alert), ("card", []))
    check("refresh option", (opts.update(every=30), f.go(5), a.snapshot(), a.feed.every)[3], 1800)
    check("odd refresh option", (opts.update(every="5"), f.go(5), a.snapshot(), a.feed.every)[3], 600)
    # keys
    a.on_key("F10"); a.on_key("F10"); check("previous wraps", a.snapshot()["pos"], 5)
    ig = a.snapshot()
    check("instagram refused", (ig["note"], ig["plat"], ig["text"]), ("NOT SUPPORTED", "INSTAGRAM", ""))
    check("hint", (ig["hint"], ig["hint2"]), (True, False))
    f.go(4); check("second hint", a.snapshot()["hint2"], True)
    f.go(3); check("hint goes", a.snapshot()["hint"], False)
    a.on_key("F7"); check("other keys change nothing", a.snapshot()["pos"], 5)
    opts["creators"] = []; f.go(5); check("empty", a.snapshot()["mode"], "empty")
    a.on_key("F9"); a.on_key("F11"); check("keys on empty", a.snapshot()["mode"], "empty")
    # failures
    b, f, asked, pages, opts, beeps = _app(lines=["youtube:@NoSuchOne", "youtube:@Consent", "bsky:a.bc", "reddit:u/xyz"],
                                           over={"https://www.youtube.com/@Consent": b"<html>before you continue</html>",
                                                 urls(parse_entry("bsky:a.bc"))[0]: OSError("down"),
                                                 urls(parse_entry("reddit:u/xyz"))[0]: urllib.error.HTTPError(
                                                     "u", 429, "x", {"Retry-After": "600"}, None)})
    _steps(b, f, 4)
    notes = []
    for _ in range(4):
        notes.append(b.snapshot()["note"]); b.on_key("F9")
    check("failures", notes, ["NOT FOUND", "USE CHANNEL ID", "OSError", "WAIT 10M"])
    n = len(asked); _steps(b, f, 5)
    check("nothing asked again soon", len(asked), n)
    c, f, asked, pages, opts, beeps = _app(lines=["reddit:u/quiet"], over={
        urls(parse_entry("reddit:u/quiet"))[0]: json.dumps(_reddit([])).encode()})
    _steps(c, f, 1)
    check("no posts yet", c.snapshot()["note"], "NO POSTS YET")
    d, f, asked, pages, opts, beeps = _app(lines=SAMPLE_LINES[1:2])
    _steps(d, f, 1)
    pages[urls(parse_entry("bsky:pixelfox.bsky.social"))[0]] = urllib.error.HTTPError("u", 500, "x", {}, None)
    f.go(600); _steps(d, f, 1)
    o = d.snapshot()
    check("old post stays with a note", (o["text"][:3], o["note"], o["old"]), ("NEW", "HTTP 500", False))
    f.go(1800); check("and turns old", d.snapshot()["old"], True)
    longp = dict(v, who="A VERY LONG DISPLAY NAME THAT GOES ON", text="WORD " * 80, new=True, age="12M AGO")
    for sn in [x[1] for x in previews()] + [w, v, c1, c2, s2, ig, o, longp, dict(longp, hint=True),
                                           dict(longp, hint=True, hint2=True), dict(al, more=4, text="X " * 90),
                                           dict(w, note="ConnectionResetError"), dict(w, note="WAIT 12M", fresh=3),
                                           dict(w, note="USE U/NAME OR R/NAME", hint=True), b.snapshot(), c.snapshot()]:
        render(sn)
    print("kolposts sim:", "ok" if ok else "FAILED")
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
