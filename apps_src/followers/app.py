"""ROG AZOTH II follower count -- followers and subscribers of the accounts you list.

One account at a time: the platform, the handle, the follower count in large print, how much it changed since
yesterday and since this app first saw it, and a small chart of the last 14 days. A list view shows them all.
The accounts are set on the store page ("platform:handle", one per line); Bluesky, Mastodon, GitHub and Reddit
work without a key. YouTube needs a key for subscriber counts and is refused; Instagram, X, Facebook, TikTok and
Threads need a login or a paid key and are not supported.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS or INS+RIGHT next account   INS+LEFT previous   INS+ENTER list view / single view   INS+ESC quit
  Spare keys: F9 next   F10 previous   F11 list view   F12 quit
Data: public.api.bsky.app (Bluesky), the account's own Mastodon server, api.github.com (60 requests an hour without
a key) and www.reddit.com (subreddit subscribers). One request at a time, each account at most every 15 minutes
(GitHub every 30), and the app waits when a site answers "too many requests".
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse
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
APP = "followers"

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
OPTIONS = {"accounts": [], "every": 15}
EVERY_CHOICES = (15, 30, 60)                    # minutes, as offered on the store page
MAX_ACCOUNTS, KEEP_DAYS, CHART_DAYS = 20, 60, 14
TICK_S, RETRY_S, LIMIT_S, GONE_S = 20, 300, 900, 6 * 3600
MIN_EVERY = {"github": 1800}                    # 60 requests an hour per address without a key
UA = "azoth-followers/1.0 (keyboard screen widget; stdlib urllib)"
PLATFORMS = {"bsky": ("BLUESKY", SYS_BLUE, "FOLLOWERS"), "mastodon": ("MASTODON", SYS_INDIGO, "FOLLOWERS"),
             "github": ("GITHUB", SYS_PURPLE, "FOLLOWERS"), "reddit": ("REDDIT", SYS_ORANGE, "MEMBERS")}
ALIASES = {"bluesky": "bsky", "bsky": "bsky", "mastodon": "mastodon", "masto": "mastodon", "github": "github",
           "gh": "github", "reddit": "reddit", "youtube": "youtube", "yt": "youtube"}
LOGIN_ONLY = ("instagram", "ig", "x", "twitter", "facebook", "fb", "tiktok", "threads")
LOGIN_NAMES = {"ig": "instagram", "twitter": "x", "fb": "facebook"}

HOST_RX = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$")
GH_RX = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
SUB_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_]{1,20}$")
MASTO_USER_RX = re.compile(r"^[A-Za-z0-9_](?:[A-Za-z0-9_.-]{0,62}[A-Za-z0-9_])?$")

def parse_entry(line):
    """'platform:handle' -> dict(key, plat, handle, shown, url, err). `err` is set (and url empty) when the entry
    cannot be used: the screen shows why. Handles are checked character by character before any URL is built."""
    raw = line.strip() if isinstance(line, str) else ""
    plat, sep, handle = raw.partition(":")
    plat, handle = plat.strip().lower(), handle.strip()
    out = dict(key=raw.lower()[:120], plat=ALIASES.get(plat, plat), handle=handle, shown=handle.upper().replace("@", "")[:60],
               url="", err="")
    q = lambda s: urllib.parse.quote(s, safe="")
    if not sep or not plat or not handle:
        return dict(out, plat="?", shown=raw.upper()[:60], err="USE PLATFORM:HANDLE")
    if plat in LOGIN_ONLY:
        return dict(out, plat=LOGIN_NAMES.get(plat, plat), err="NOT SUPPORTED")
    p = out["plat"]
    if p == "youtube":
        return dict(out, err="NEEDS KEY")
    if p == "bsky":
        h = handle.lstrip("@").lower()
        if not HOST_RX.match(h):
            return dict(out, err="BAD HANDLE")
        return dict(out, key="bsky:" + h, handle=h, shown=h.upper(),
                    url="https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile?actor=" + q(h))
    if p == "mastodon":
        parts = handle.lstrip("@").split("@")
        if len(parts) != 2 or not MASTO_USER_RX.match(parts[0]) or not HOST_RX.match(parts[1].lower()):
            return dict(out, err="BAD ADDRESS")
        user, host = parts[0], parts[1].lower()
        return dict(out, key="mastodon:%s@%s" % (user.lower(), host), handle=user, shown="%s / %s" % (user.upper(),
                    host.upper()),
                    url="https://%s/api/v1/accounts/lookup?acct=%s" % (host, q(user)))
    if p == "github":
        h = handle.lstrip("@")
        if not GH_RX.match(h):
            return dict(out, err="BAD USER NAME")
        return dict(out, key="github:" + h.lower(), handle=h, shown=h.upper(), url="https://api.github.com/users/" + q(h))
    if p == "reddit":
        h = handle.strip("/")
        if h.lower().startswith(("u/", "user/")):
            return dict(out, err="SUBREDDITS ONLY")
        h = h[2:] if h.lower().startswith("r/") else h
        if not SUB_RX.match(h):
            return dict(out, err="BAD SUBREDDIT")
        return dict(out, key="reddit:" + h.lower(), handle=h, shown="R/" + h.upper(),
                    url="https://www.reddit.com/r/%s/about.json?raw_json=1" % q(h))
    return dict(out, plat="?", err="UNKNOWN PLATFORM")

def accounts_of(lines):
    """The store page's lines -> entries (blank lines and repeats left out), at most MAX_ACCOUNTS."""
    out, keys = [], set()
    for ln in lines if isinstance(lines, list) else []:
        if not isinstance(ln, str) or not ln.strip() or ln.strip().startswith("#"):
            continue
        e = parse_entry(ln)
        if e["key"] not in keys:
            keys.add(e["key"]); out.append(e)
    return out[:MAX_ACCOUNTS]

def _count(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v < 1e12 else None

def parse_count(plat, j):
    """A profile answer -> the follower / subscriber count; ValueError when the answer has none."""
    if not isinstance(j, dict):
        raise ValueError("not a profile")
    if plat == "reddit":
        j = j.get("data") if isinstance(j.get("data"), dict) else {}
    n = _count(j.get({"bsky": "followersCount", "mastodon": "followers_count", "github": "followers",
                      "reddit": "subscribers"}.get(plat, "")))
    if n is None:
        raise ValueError("no count")
    return n

def get_json(url, timeout=15, limit=500_000):
    """GET a JSON answer over https only, with a User-Agent that says what is asking (Reddit wants one)."""
    if not url.startswith("https://"):
        raise ValueError("https only")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too large")
    return json.loads(data.decode("utf-8"))

def limit_wait(e, now):
    """Seconds to stay away from a site after a 403/429: what it asks for, between one minute and one hour."""
    try:
        h = e.headers or {}
        wait = float(h.get("Retry-After") or 0) or float(h.get("X-RateLimit-Reset") or 0) - now
    except (TypeError, ValueError, AttributeError):
        wait = 0
    return min(3600.0, max(60.0, wait)) if wait > 0 else float(LIMIT_S)

def host_of(url):
    return urllib.parse.urlsplit(url).hostname or ""

class Feed:
    """Reads the accounts one request at a time, each when it is due, the one on screen first."""
    def __init__(self, fetch=None):
        self.fetch = fetch or get_json
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.accts, self.every, self.sel = [], 900, 0
        self.data, self.tried, self.gone, self.err, self.limited = {}, {}, {}, {}, {}
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def setup(self, accts, every, sel):
        with self.lock:
            self.accts, self.every, self.sel = list(accts), every, sel
    def target(self, now):
        """The account to read now, or None: never one whose site asked us to wait, failed lately or was not found."""
        def due(a):
            k = a["key"]
            if not a["url"] or now < self.limited.get(host_of(a["url"]), 0):
                return False
            if now - self.tried.get(k, -1e9) < RETRY_S or now - self.gone.get(k, -1e9) < GONE_S:
                return False
            return k not in self.data or now - self.data[k][1] >= max(self.every, MIN_EVERY.get(a["plat"], 0))
        todo = [a for a in self.accts if due(a)]
        if not todo:
            return None
        shown = self.accts[self.sel % len(self.accts)]
        if shown in todo and shown["key"] not in self.data:
            return shown
        return min(todo, key=lambda a: self.data[a["key"]][1] if a["key"] in self.data else 0.0)
    def step(self, now):
        """At most one request. Returns the account asked for, or None."""
        with self.lock:
            a = self.target(now)
        if a is None:
            return None
        k = a["key"]
        try:
            n = parse_count(a["plat"], self.fetch(a["url"]))
            with self.lock:
                self.data[k] = (n, now)
                self.err.pop(k, None); self.gone.pop(k, None)
        except urllib.error.HTTPError as e:
            with self.lock:
                if e.code in (403, 429):
                    self.limited[host_of(a["url"])] = now + limit_wait(e, now)
                    self.err[k] = "RATE"
                elif e.code in (404, 410):
                    self.gone[k], self.err[k] = now, "NOT FOUND"
                else:
                    self.tried[k], self.err[k] = now, "HTTP %d" % e.code
        except Exception as e:
            with self.lock:
                self.tried[k], self.err[k] = now, type(e).__name__
        return a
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
            return dict(data=dict(self.data), err=dict(self.err), limited=dict(self.limited))

def day_of(ts):
    """The local calendar day of a time, as 'YYYY-MM-DD' (the key of the daily history)."""
    return time.strftime("%Y-%m-%d", time.localtime(ts))

def record(hist, first, key, n, now):
    """Note a count: the day's entry keeps the latest count of that day, `first` the first count ever seen.
    Days beyond KEEP_DAYS are dropped. Returns True when something changed (worth saving)."""
    h = hist.setdefault(key, {})
    day = day_of(now)
    changed = h.get(day) != n
    h[day] = n
    for old in sorted(h)[:-KEEP_DAYS]:
        del h[old]
    if key not in first:
        first[key] = [day, n]; changed = True
    return changed

def changes(hist, first, key, now):
    """(change since yesterday, change since first seen, the last CHART_DAYS daily counts oldest first).
    'Since yesterday' compares with the last count of the most recent earlier day that has one; None without one."""
    h = hist.get(key) or {}
    today = day_of(now)
    if today not in h:
        return None, None, []
    n = h[today]
    before = [d for d in sorted(h) if d < today]
    d1 = n - h[before[-1]] if before else None
    f = first.get(key)
    d0 = n - f[1] if isinstance(f, list) and len(f) == 2 and _count(f[1]) is not None else None
    return d1, d0, [h[d] for d in sorted(h)[-CHART_DAYS:]]

def compact(n):
    """1234 -> 1,234; 12345 -> 12.3K; 1234567 -> 1.23M; None -> --."""
    if n is None: return "--"
    n = int(n)
    if n < 0: return "-" + compact(-n)
    if n < 10000: return "{:,}".format(n)
    if n < 999950: return "%.1fK" % (n / 1e3)
    if n < 9995000: return "%.2fM" % (n / 1e6)
    if n < 999500000: return "%.1fM" % (n / 1e6) if n < 99950000 else "%dM" % round(n / 1e6)
    return "%.1fB" % (n / 1e9)

def signed(n):
    return "--" if n is None else "+0" if n == 0 else ("+" if n > 0 else "-") + compact(abs(n))

def clean_hist(v):
    """The saved history, keeping only well-formed days and counts."""
    out = {}
    for k, h in (v.items() if isinstance(v, dict) else ()):
        if isinstance(k, str) and isinstance(h, dict):
            days = {d: n for d, n in h.items() if isinstance(d, str) and re.match(r"^\d{4}-\d\d-\d\d$", d)
                    and _count(n) is not None}
            if days:
                out[k] = dict(sorted(days.items())[-KEEP_DAYS:])
    return out

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None, options=None):
        self.persist, self.now, self.mono = persist, now, mono
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        d = {"hist": {}, "first": {}, "sel": 0, "list": False}
        self.s = load_settings(d) if persist else d
        self.s["hist"] = clean_hist(self.s["hist"])
        self.s["first"] = {k: v for k, v in self.s["first"].items() if isinstance(v, list) and len(v) == 2}
        self.feed = Feed(fetch)
        self.accts, self.every, self.opt_at, self.seen_ver = [], 900, -1e9, {}
        self.reload(mono())
        self.hint_until = mono() + 8
    def reload(self, m):
        """Read the store page's settings (every few seconds, so a change applies while the app runs)."""
        self.opt_at = m
        o = self.options()
        self.accts = accounts_of(o.get("accounts"))
        ev = o.get("every")
        self.every = 60 * (int(ev) if isinstance(ev, (int, float)) and int(ev) in EVERY_CHOICES else OPTIONS["every"])
        if not 0 <= self.s["sel"] < max(1, len(self.accts)):
            self.s["sel"] = 0
        self.feed.setup(self.accts, self.every, self.s["sel"])
    def start(self):
        self.feed.start()
    def stop(self): pass
    def save(self):
        if self.persist:
            save_settings(self.s)
    def on_key(self, key):
        self.hint_until = self.mono() + 5
        n = len(self.accts)
        if key in ("F9", "F10") and n:
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % n
            self.feed.setup(self.accts, self.every, self.s["sel"])
            self.feed.wake.set()
        elif key == "F11":
            self.s["list"] = not self.s["list"]
        else:
            return
        self.save()
    def card(self, a, st, now):
        """What one account shows: its count and changes, or why there is none."""
        k = a["key"]
        name, col, unit = PLATFORMS.get(a["plat"], (a["plat"].upper()[:10] or "?", LABEL2, ""))
        c = dict(plat=name, color=col, unit=unit, handle=a["shown"], short=a["shown"].split(" / ")[0].replace(
            ".BSKY.SOCIAL", ""), count=None, d1=None, d0=None, chart=[],
                 note="", old=False)
        if a["err"]:
            return dict(c, note=a["err"])
        got = st["data"].get(k)
        if got:
            n, at = got
            if record(self.s["hist"], self.s["first"], k, n, now):
                self.save()
            d1, d0, chart = changes(self.s["hist"], self.s["first"], k, now)
            c.update(count=n, d1=d1, d0=d0, chart=chart, old=now - at > 3 * max(self.every, MIN_EVERY.get(a["plat"], 0)))
        err = st["err"].get(k, "")
        left = st["limited"].get(host_of(a["url"]), 0) - now
        if not got:
            c["note"] = "WAIT %dM" % -(-left // 60) if left > 0 else err or "LOADING"
        elif err and err != "RATE":
            c["note"] = err
        return c
    def view(self, st, now, mono):
        """The snapshot for the given feed state (kept separate so previews and checks can call it)."""
        if mono - self.opt_at >= 5:
            self.reload(mono)
        base = dict(hint=mono < self.hint_until, hint2=0 < self.hint_until - mono < 2.5, n=len(self.accts))
        if not self.accts:
            return dict(base, mode="empty")
        cards = [self.card(a, st, now) for a in self.accts]
        sel = self.s["sel"] % len(cards)
        if self.s["list"]:
            return dict(base, mode="list", sel=sel, rows=[(c["plat"], c["color"], c["short"], c["count"], c["note"])
                                                         for c in cards])
        return dict(base, mode="card", pos=sel + 1, **cards[sel])
    def snapshot(self):
        return self.view(self.feed.get(), self.now(), self.mono())

# ---------------------------------------------------------------- drawing
def clip(s, width, size, weight=0.15):
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
    """Left-aligned text at the largest of the sizes that fits (cut when even the smallest is too wide); y is its top
    at the largest size, smaller sizes sit on the same base line."""
    size = fit_size(s, width, sizes, weight)
    draw_smooth(cv, clip(s, width, size, weight), x, y + sizes[0] - size, size, color, weight)

def err_words(err):
    """'URLError' -> 'URL ERROR'; a long name loses its 'Error' ('ConnectionRefusedError' -> 'CONNECTION REFUSED')."""
    if len(err) > 14 and err.endswith("Error"):
        err = err[:-5]
    return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                   for i, c in enumerate(err)).upper()

def hint_text(mode, second=False):
    """The key hint: next / back first, then (second half of the time it shows) how to switch the view."""
    a, b, c = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS)
    word = "SINGLE VIEW" if mode == "list" else "LIST VIEW"
    if second:
        return "%s %s" % (c, word)
    for h in ("%s NEXT  %s %s" % (a, c, word), "%s NEXT %s %s" % (a, c, word), "%s NEXT  %s BACK" % (a, b), a + " NEXT"):
        if smooth_width(h, 7) <= R - L + 1:
            return h
    return a

def sparkline(cv, vals, x, y, w, h, color):
    """The daily counts as a smooth line over a faint base line; a single day is a dot."""
    cv.rect(x, y + h, w, 1, GRAY5)
    if not vals:
        return
    lo, hi = min(vals), max(vals)
    span = hi - lo
    def py(v):
        return y + h - 1 - ((v - lo) / span * (h - 2) if span else (h - 2) / 2.0)
    if len(vals) == 1:
        cv.dot(x + w - 2, py(vals[0]), 1.6, color)
        return
    step = (w - 3) / float(CHART_DAYS - 1)
    x0 = x + w - 2 - step * (len(vals) - 1)
    pts = [(x0 + i * step, py(v)) for i, v in enumerate(vals)]
    cv.polyline(pts, 1.5, color)
    cv.dot(pts[-1][0], pts[-1][1], 1.8, color)

NOTE_HELP = {"NEEDS KEY": "API KEY REQUIRED", "NOT SUPPORTED": "LOGIN OR PAID KEY",
             "SUBREDDITS ONLY": "USE REDDIT:R/NAME", "NOT FOUND": "CHECK THE NAME", "LOADING": "",
             "BAD ADDRESS": "USER AND SERVER", "RATE": "TOO MANY REQUESTS"}
INPUT_ERRORS = ("USE PLATFORM:HANDLE", "BAD HANDLE", "BAD USER NAME", "BAD SUBREDDIT", "UNKNOWN PLATFORM")

def render(s):
    cv = Canvas()
    if s["mode"] == "empty":
        header(cv, "FOLLOWERS", SYS_BLUE)
        for i, ln in enumerate(("ADD ACCOUNTS", "ON THE STORE PAGE")):
            csmooth(cv, ln, 16 + i * 13, 9, LABEL, 0.16)
        for i, ln in enumerate(("BSKY:NAME.BSKY.SOCIAL", "GITHUB:NAME", "REDDIT:R/NAME")):
            csmooth(cv, ln, 44 + i * 10, 7, LABEL2)
        footer(cv, "MASTODON TOO", GRAY2)
        return cv
    if s["mode"] == "list":
        header(cv, "FOLLOWERS", SYS_BLUE, "%d/%d" % (s["sel"] + 1, s["n"]))
        rows = s["rows"]
        top = max(0, min(s["sel"] - 2, len(rows) - 5))
        for i, (plat, col, handle, count, note) in enumerate(rows[top:top + 5]):
            y = 13 + i * 12
            if top + i == s["sel"]:
                cv.rrect(X0 + 1, y - 1, X1 - X0 - 1, 12, 4, GRAY6)
            cv.dot(L + 3, y + 5, 2.5, col)
            val = compact(count) if count is not None else (note or "--")
            vcol = LABEL if count is not None else SYS_ORANGE if note not in ("", "LOADING") else GRAY2
            vsize = 8 if count is not None else 7
            vw = smooth_width(clip(val, 52, vsize), vsize, 0.15)
            rsmooth(cv, clip(val, 52, vsize), R - 1, y + 2 + (8 - vsize), vsize, vcol)
            draw_smooth(cv, clip(handle, R - 1 - vw - 6 - (L + 9), 7), L + 9, y + 3, 7,
                        LABEL if top + i == s["sel"] else LABEL2)
        footer(cv, hint_text("list", s["hint2"]) if s["hint"] else "%d ACCOUNTS" % s["n"], GRAY1)
        return cv
    col = s["color"]
    header(cv, s["plat"], col, "OLD" if s["old"] else "%d/%d" % (s["pos"], s["n"]), SYS_ORANGE if s["old"] else LABEL2)
    fitted(cv, s["handle"], L, 13, R - L + 1, (9, 8, 7), LABEL2)
    if s["count"] is None:
        note = s["note"]
        good = note in ("LOADING",) or note.startswith("WAIT")
        size = fit_size(err_words(note), R - L + 1, (14, 12, 10, 9, 8, 7), 0.17)
        csmooth(cv, clip(err_words(note), R - L + 1, size, 0.17), 34, size, LABEL2 if good else SYS_ORANGE, 0.17)
        sub = NOTE_HELP.get(note, "TOO MANY REQUESTS" if note.startswith("WAIT") else
                            "CHECK THE STORE PAGE" if note in INPUT_ERRORS else "RETRYING")
        if sub:
            csmooth(cv, clip(sub, R - L + 1, 7), 54, 7, GRAY1)
        footer(cv, hint_text("card", s["hint2"]) if s["hint"] else s["unit"] or "FOLLOWERS", GRAY1)
        return cv
    big = compact(s["count"])
    size = fit_size(big, R - L + 1, range(22, 11, -1), 0.17)
    draw_smooth(cv, big, L, 25 + 22 - size, size, LABEL, 0.17)
    # change since yesterday on the left, since the first count on the right
    t1, t0 = signed(s["d1"]), signed(s["d0"])
    room = R - L + 1 - smooth_width("1D", 7) - smooth_width("ALL", 7) - 16
    dsize = next((z for z in (9, 8, 7) if smooth_width(t1 + t0, z, 0.16) <= room), 7)
    for val, txt, cap, right in ((s["d1"], t1, "1D", False), (s["d0"], t0, "ALL", True)):
        c2 = GRAY2 if not val else SYS_GREEN if val > 0 else SYS_RED
        if right:
            rsmooth(cv, cap, R, 53, 7, GRAY1)
            rsmooth(cv, txt, R - smooth_width(cap, 7) - 4, 51 + 9 - dsize, dsize, c2, 0.16)
        else:
            draw_smooth(cv, txt, L, 51 + 9 - dsize, dsize, c2, 0.16)
            draw_smooth(cv, cap, L + smooth_width(txt, dsize, 0.16) + 4, 53, 7, GRAY1)
    sparkline(cv, s["chart"], L, 63, R - L + 1, 10, col)
    if s["hint"]:
        footer(cv, hint_text("card", s["hint2"]))
    else:
        foot = s["unit"] + ("  " + err_words(s["note"]) if s["note"] else "")
        footer(cv, clip(foot, R - L + 1, 7), SYS_ORANGE if s["note"] else GRAY1)
    return cv

# ---------------------------------------------------------------- samples and checks
T0 = 1796198400.0                              # 2026-12-02 08:00 UTC
DAY = 86400

def _answer(plat, n):
    """A trimmed answer in each site's documented shape."""
    if plat == "bsky":
        return {"did": "did:plc:abc", "handle": "x.bsky.social", "displayName": "X", "followersCount": n,
                "followsCount": 12, "postsCount": 345}
    if plat == "mastodon":
        return {"id": "109", "username": "x", "acct": "x", "followers_count": n, "following_count": 3}
    if plat == "github":
        return {"login": "x", "id": 1, "followers": n, "following": 0, "public_repos": 7}
    return {"kind": "t5", "data": {"display_name": "x", "subscribers": n, "active_user_count": 10}}

SAMPLE_LINES = ["bsky:pixelfox.bsky.social", "github:torvalds", "reddit:r/MechanicalKeyboards",
                "mastodon:@Gargron\x40mastodon.social", "youtube:@SomeChannel"]
SAMPLE_COUNTS = {"bsky:pixelfox.bsky.social": 12345, "github:torvalds": 231870, "reddit:mechanicalkeyboards": 1408211,
                 "mastodon:gargron\x40mastodon.social": 380122}

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(lines=SAMPLE_LINES, every=15, counts=None, **kw):
    """An app whose requests are answered from `counts` (account key -> number, or an exception to raise)."""
    f, asked = FakeTime(), []
    counts = dict(SAMPLE_COUNTS if counts is None else counts)
    by_url = {}
    def fetch(url):
        asked.append(url)
        a = by_url[url]
        v = counts.get(a["key"])
        if isinstance(v, Exception):
            raise v
        return _answer(a["plat"], v) if isinstance(v, int) else v
    opts = {"accounts": list(lines), "every": every}
    a = App(persist=False, now=f.now, mono=f.mono, fetch=fetch, options=lambda: opts)
    for e in a.accts:
        by_url[e["url"]] = e
    a.s.update(kw)
    a.hint_until = 0
    a.reload(f.mono())
    return a, f, asked, counts, opts

def _history(a, key, vals, now=T0):
    """Fill `vals` as the counts of the days before today (oldest first)."""
    for i, v in enumerate(vals):
        record(a.s["hist"], a.s["first"], key, v, now - (len(vals) - i) * DAY)

def previews():
    a, f, _, _, _ = _app()
    _history(a, "bsky:pixelfox.bsky.social", [11020, 11102, 11180, 11290, 11420, 11515, 11600, 11702, 11850, 11990,
                                              12101, 12188, 12260])
    for _ in range(4):
        a.feed.step(f.now())
    one = a.snapshot()
    a.on_key("F11"); a.hint_until = 0
    two = a.snapshot()
    b, f, _, _, _ = _app(lines=[], every=30)
    three = b.snapshot()
    return [("1_account.png", one), ("2_list.png", two), ("3_empty.png", three)]

def _http(code, headers=None):
    return urllib.error.HTTPError("https://example.org/", code, "x", headers or {}, None)

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # input checking: allowed characters per platform, https only, quoted URLs
    e = [parse_entry(x) for x in ("bsky:@Pixel.Fox.bsky.social", "mastodon:@Gargron\x40Mastodon.Social",
                                  "github:torvalds", "reddit:r/Python", "reddit:python", " Bluesky : ab.cd ")]
    check("urls", [x["url"] for x in e],
          ["https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile?actor=pixel.fox.bsky.social",
           "https://mastodon.social/api/v1/accounts/lookup?acct=Gargron",
           "https://api.github.com/users/torvalds", "https://www.reddit.com/r/Python/about.json?raw_json=1",
           "https://www.reddit.com/r/python/about.json?raw_json=1",
           "https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile?actor=ab.cd"])
    check("keys", [x["key"] for x in e], ["bsky:pixel.fox.bsky.social", "mastodon:gargron\x40mastodon.social",
                                          "github:torvalds", "reddit:python", "reddit:python", "bsky:ab.cd"])
    bad = {"youtube:@x": "NEEDS KEY", "instagram:x": "NOT SUPPORTED", "x:elon": "NOT SUPPORTED",
           "threads:a": "NOT SUPPORTED", "tiktok:a": "NOT SUPPORTED", "facebook:a": "NOT SUPPORTED",
           "myspace:a": "UNKNOWN PLATFORM", "torvalds": "USE PLATFORM:HANDLE", "github:": "USE PLATFORM:HANDLE",
           "github:-bad": "BAD USER NAME", "github:a--b/../x": "BAD USER NAME", "github:" + "a" * 40: "BAD USER NAME",
           "bsky:nodot": "BAD HANDLE", "bsky:a.b/../c": "BAD HANDLE", "bsky:a.b?x=1": "BAD HANDLE",
           "bsky:127.0.0.1": "BAD HANDLE", "mastodon:user": "BAD ADDRESS",
           "mastodon:@a@localhost": "BAD ADDRESS", "mastodon:@a\x40evil.com/x": "BAD ADDRESS",
           "mastodon:@a\x40b.com:8080": "BAD ADDRESS", "mastodon:@a b\x40c.com": "BAD ADDRESS",
           "mastodon:@a@b\x40c.com": "BAD ADDRESS", "reddit:u/spez": "SUBREDDITS ONLY",
           "reddit:r/a": "BAD SUBREDDIT", "reddit:r/a-b": "BAD SUBREDDIT", "reddit:r/" + "a" * 22: "BAD SUBREDDIT"}
    check("refused entries", {k: (parse_entry(k)["err"], parse_entry(k)["url"]) for k in bad},
          {k: (v, "") for k, v in bad.items()})
    check("account list", [x["key"] for x in accounts_of(["github:a", "", "  ", "# note", "GitHub:A", 5, "bsky:b.c"])],
          ["github:a", "bsky:b.c"])
    check("account list bounded", (len(accounts_of(["github:u%d" % i for i in range(50)])), accounts_of("github:a")),
          (MAX_ACCOUNTS, []))
    # parsing
    check("counts", [parse_count(p, _answer(p, 7)) for p in ("bsky", "mastodon", "github", "reddit")], [7, 7, 7, 7])
    for p, j in (("bsky", {}), ("github", {"message": "Not Found"}), ("reddit", {"data": None}), ("reddit", []),
                 ("mastodon", {"followers_count": "12"}), ("github", {"followers": -3}), ("bsky", {"followersCount": True}),
                 ("github", None)):
        try:
            parse_count(p, j); check("bad answer raises", (p, j), "ValueError")
        except ValueError:
            pass
    try:
        get_json("http://example.org/"); check("plain http refused", True, False)
    except ValueError:
        pass
    check("compact", [compact(n) for n in (None, 0, 999, 9999, 10000, 12345, 999949, 999950, 1234567, 12345678,
                                           123456789, 2345678901, -1500)],
          ["--", "0", "999", "9,999", "10.0K", "12.3K", "999.9K", "1.00M", "1.23M", "12.3M", "123M", "2.3B", "-1,500"])
    check("signed", [signed(n) for n in (None, 0, 5, -12, 15000)], ["--", "+0", "+5", "-12", "+15.0K"])
    # day-change maths: today's latest against the last count of the previous day that has one, and the first one
    h, first = {}, {}
    record(h, first, "k", 100, T0 - 3 * DAY)
    record(h, first, "k", 110, T0 - 2 * DAY)
    record(h, first, "k", 120, T0 - 2 * DAY + 600)
    check("no today yet", changes(h, first, "k", T0), (None, None, []))
    record(h, first, "k", 125, T0)
    check("changes", changes(h, first, "k", T0), (5, 25, [100, 120, 125]))
    record(h, first, "k", 118, T0 + 60)
    check("a loss", changes(h, first, "k", T0 + 60)[:2], (-2, 18))
    check("first day only", (record({}, {}, "n", 5, T0), changes({"n": {day_of(T0): 5}}, {"n": [day_of(T0), 5]}, "n", T0)),
          (True, (None, 0, [5])))
    for i in range(80):
        record(h, first, "k", 200 + i, T0 + i * DAY)
    check("history bounded, first kept", (len(h["k"]), first["k"][1], len(changes(h, first, "k", T0 + 79 * DAY)[2])),
          (KEEP_DAYS, 100, CHART_DAYS))
    check("saved history checked", clean_hist({"a": {"2026-12-01": 5, "bad": 3, "2026-12-02": "x"}, "b": 4, 5: {}}),
          {"a": {"2026-12-01": 5}})
    # the feed: one request per step, the account on screen first, then each one when it is due, staggered
    a, f, asked, counts, opts = _app(sel=2)
    w = a.snapshot()
    check("nothing yet", (w["mode"], w["count"], w["note"], w["handle"], w["pos"], w["n"]),
          ("card", None, "LOADING", "R/MECHANICALKEYBOARDS", 3, 5))
    for _ in range(6):
        a.feed.step(f.now()); f.go(TICK_S)
    check("on-screen first, one each, youtube never",
          [x.split("/")[2] for x in asked], ["www.reddit.com", "public.api.bsky.app", "api.github.com", "mastodon.social"])
    f.go(900 - 6 * TICK_S - 1); a.feed.step(f.now())
    check("not before 15 minutes", len(asked), 4)
    for _ in range(4):
        f.go(TICK_S); a.feed.step(f.now())
    check("then the others, github waits 30 minutes", [x.split("/")[2] for x in asked[4:]],
          ["www.reddit.com", "public.api.bsky.app", "mastodon.social"])
    asked[:] = []
    for _ in range(180):                                    # an hour
        f.go(TICK_S); a.feed.step(f.now())
    check("an hour: github twice, the others four times",
          sorted((h, [x.split("/")[2] for x in asked].count(h)) for h in set(x.split("/")[2] for x in asked)),
          [("api.github.com", 2), ("mastodon.social", 4), ("public.api.bsky.app", 4), ("www.reddit.com", 4)])
    v = a.snapshot()
    check("card", (v["count"], v["d1"], v["d0"], v["chart"], v["unit"], v["old"]),
          (1408211, None, 0, [1408211], "MEMBERS", False))
    counts["reddit:mechanicalkeyboards"] = 1408300
    f.go(DAY)
    for _ in range(50):
        a.feed.step(f.now()); f.go(TICK_S)
    v = a.snapshot()
    check("next day", (v["count"], v["d1"], v["d0"], len(v["chart"])), (1408300, 89, 89, 2))
    opts["every"] = 60; f.go(5); a.snapshot()
    check("refresh option", a.feed.every, 3600)
    opts["every"] = 7; f.go(5); a.snapshot()
    check("odd refresh option", a.feed.every, 900)
    # keys
    a.on_key("F9"); check("next", (a.s["sel"], a.feed.sel, a.snapshot()["pos"], a.snapshot()["hint"]), (3, 3, 4, True))
    a.on_key("F9"); a.on_key("F9"); check("wraps", a.s["sel"], 0)
    a.on_key("F10"); y = a.snapshot()
    check("previous: youtube refused", (y["pos"], y["note"], y["count"], y["plat"]), (5, "NEEDS KEY", None, "YOUTUBE"))
    tw = parse_entry("twitter:someone")
    check("unsupported platforms are named", (tw["plat"], tw["err"], tw["url"], parse_entry("ig:a")["plat"]),
          ("x", "NOT SUPPORTED", "", "instagram"))
    a.on_key("F11"); l = a.snapshot()
    check("list view", (l["mode"], l["sel"], [r[3] for r in l["rows"]][:3]), ("list", 4, [12345, 231870, 1408300]))
    a.on_key("F9"); a.on_key("F11"); check("list toggles back", (a.snapshot()["mode"], a.snapshot()["pos"]), ("card", 1))
    a.on_key("F7"); check("other keys change nothing", a.s["sel"], 0)
    f.go(3); check("second hint", (a.snapshot()["hint"], a.snapshot()["hint2"]), (True, True))
    f.go(3); check("hint goes", (a.snapshot()["hint"], a.snapshot()["hint2"]), (False, False))
    # accounts changed on the store page while running
    opts["accounts"] = ["github:torvalds"]; f.go(5); s1 = a.snapshot()
    check("fewer accounts", (s1["n"], s1["pos"], s1["handle"]), (1, 1, "TORVALDS"))
    opts["accounts"] = []; f.go(5)
    check("empty", a.snapshot()["mode"], "empty")
    a.on_key("F9"); a.on_key("F10"); a.on_key("F11"); a.on_key("F11")
    check("keys on empty", a.snapshot()["mode"], "empty")
    # rate limits and failures
    b, f, asked, counts, _ = _app(lines=["github:a", "github:b", "reddit:r/xx"],
                                  counts={"github:a": _http(403, {"X-RateLimit-Reset": str(int(T0 + 1200))}),
                                          "github:b": 5, "reddit:xx": _http(429, {"Retry-After": "600"})})
    b.feed.step(f.now()); r = b.snapshot()
    check("github limited", (r["count"], r["note"]), (None, "WAIT 20M"))
    for _ in range(10):
        f.go(TICK_S); b.feed.step(f.now())
    check("no github request while limited", [x.split("/")[2] for x in asked], ["api.github.com", "www.reddit.com"])
    f.go(1200); counts["github:a"] = 9; counts["reddit:xx"] = 77
    for _ in range(4):
        b.feed.step(f.now()); f.go(TICK_S)
    check("asks again later", b.snapshot()["count"], 9)
    check("waits", (limit_wait(_http(429, {"Retry-After": "30"}), T0), limit_wait(_http(403), T0),
                    limit_wait(_http(403, {"X-RateLimit-Reset": "junk"}), T0)), (60.0, 900.0, 900.0))
    c, f, asked, counts, _ = _app(lines=["bsky:gone.bsky.social", "bsky:down.example.com", "github:odd"],
                                  counts={"bsky:gone.bsky.social": _http(404), "bsky:down.example.com": OSError("x"),
                                          "github:odd": {"followers": None}})
    for _ in range(3):
        c.feed.step(f.now()); f.go(1)
    notes = []
    for _ in range(3):
        notes.append(c.snapshot()["note"]); c.on_key("F9")
    check("failures", notes, ["NOT FOUND", "OSError", "ValueError"])
    f.go(RETRY_S - 10); n0 = len(asked); c.feed.step(f.now())
    check("a failed one rests", len(asked), n0)
    counts["bsky:down.example.com"] = 3
    f.go(20); c.feed.step(f.now()); c.on_key("F9"); c.hint_until = 0
    check("recovers", c.snapshot()["count"], 3)
    counts["bsky:down.example.com"] = _http(500)
    f.go(901); c.feed.step(f.now()); c.feed.step(f.now()); o = c.snapshot()
    check("old count stays with a note", (o["count"], o["note"]), (3, "HTTP 500"))
    f.go(3 * 900); check("and turns old", c.snapshot()["old"], True)
    for sn in [x[1] for x in previews()] + [w, v, y, l, s1, r, o, dict(o, hint=True), dict(l, hint=True),
                                           dict(v, count=1234567890, d1=-123456, d0=98765432),
                                           dict(v, handle="@A-VERY-LONG-HANDLE-NAME.EXAMPLE.SOCIAL", count=7, d1=0)]:
        render(sn)
    for note in ("NEEDS KEY", "NOT SUPPORTED", "BAD ADDRESS", "WAIT 12M", "ConnectionRefusedError", "RATE"):
        render(dict(y, note=note))
    print("followers sim:", "ok" if ok else "FAILED")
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
