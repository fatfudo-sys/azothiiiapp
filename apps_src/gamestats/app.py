"""ROG AZOTH II Live Game Stats -- your own numbers, from the games' official local interfaces only.

CS2 and Dota 2 Game State Integration (GSI): the game POSTs JSON to a small http server in this app, bound to
127.0.0.1 only; a request is accepted only with the auth token written in the cfg file, and only up to a size limit.
League of Legends Live Client Data API: https://127.0.0.1:2999 (activeplayer, playerscores, gamestats). It uses a
self-signed certificate, so certificate verification is switched off for that one hard-coded loopback address only.

Only your own stats are read: a GSI message about another player (spectating) is not shown, the League player list
and events are never requested. No input is sent, no game memory is read, nothing is injected. The app only writes a
cfg file when you give it the game's cfg folder, and never overwrites a file it did not write. Unofficial: Valve's
and Riot's terms still apply. No keys: quit with Ctrl+Alt+Q or the store's stop button (F12 is not taken).
"""
import argparse, hashlib, hmac, http.client, http.server, json, math, os, queue, re, secrets, socketserver, ssl, struct, subprocess
import sys, tempfile, threading, time, urllib.parse, zlib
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
APP = "gamestats"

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
KEYS = {}                      # nothing to control: no key is ever swallowed
QUIT_KEY = False               # F12 stays with the game and other programs
REPEAT = ()

DEFAULTS = {"cs2_dir": "", "dota_dir": "", "token": "", "port": 32147, "steamid": "", "lol": True}
CFG_NAME = "gamestate_integration_azoth.cfg"
MAX_BODY = 131072              # a GSI message with the parts asked for here is a few KB
MAX_REPLY = 524288             # League's activeplayer answer
GSI_STALE = 30.0               # the cfg asks for a heartbeat every 10 s
LOL_STALE = 10.0
LOL_HOST, LOL_PORT = "127.0.0.1", 2999
CS2_PARTS = ("provider", "map", "round", "player_id", "player_state", "player_weapons", "player_match_stats")
DOTA_PARTS = ("provider", "map", "player", "hero")

# ---------------------------------------------------------------- the cfg file
def valid_token(t):
    return isinstance(t, str) and re.match(r"^[A-Za-z0-9_-]{8,64}\Z", t) is not None

def build_cfg(game, port, token):
    parts = CS2_PARTS if game == "cs2" else DOTA_PARTS
    lines = ['// Written by the AZOTH keyboard app "Live Game Stats". Safe to delete.',
             '"AZOTH Game Stats"', "{",
             '    "uri" "http://127.0.0.1:%d/"' % port,
             '    "timeout" "2.0"', '    "buffer" "0.2"', '    "throttle" "0.5"', '    "heartbeat" "10.0"',
             '    "auth"', "    {", '        "token" "%s"' % token, "    }",
             '    "data"', "    {"]
    lines += ['        "%s" "1"' % p for p in parts]
    lines += ["    }", "}", ""]
    return "\n".join(lines)

def cfg_folder(game, raw):
    """(folder the cfg goes in, "") or (None, why not). Dota 2 reads cfg/gamestate_integration, not cfg itself."""
    p = raw.strip().strip('"').strip()
    if not p:
        return None, "none"
    if p.startswith(("\\\\", "//")) or not os.path.isabs(p) or "\0" in p:
        return None, "badpath"
    p = os.path.normpath(p)
    if not os.path.isdir(p):
        return None, "nofolder"
    if game == "dota" and os.path.basename(p).lower() == "cfg":
        p = os.path.join(p, "gamestate_integration")
    return p, ""

def write_cfg(game, raw, text, written):
    """Put the cfg into the folder the user gave. `written` (path -> sha256 of what this app wrote) decides whether an
    existing file may be replaced: a file that is not exactly what the app last wrote there is left alone."""
    try:
        folder, why = cfg_folder(game, raw)
        if folder is None:
            return why
        if not os.path.isdir(folder):
            os.mkdir(folder)                          # only Dota's gamestate_integration inside the user's cfg folder
        path = os.path.join(folder, CFG_NAME)
        data = text.encode("utf-8")
        if os.path.lexists(path):
            if os.path.islink(path) or not os.path.isfile(path):
                return "foreign"
            with open(path, "rb") as f:
                old = f.read(16384)
            if old.replace(b"\r\n", b"\n") == data:
                return "ready"
            if written.get(path) != hashlib.sha256(old).hexdigest():
                return "foreign"
            fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                os.replace(tmp, path)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
        else:
            with open(path, "xb") as f:               # "x": never over a file that appeared meanwhile
                f.write(data)
        written[path] = hashlib.sha256(data).hexdigest()
        return "ready"
    except (OSError, ValueError):
        return "error"

def write_copy(data_dir, game, text):
    """A ready-made cfg in the app's own data folder, for people who would rather copy the file themselves."""
    try:
        d = os.path.join(data_dir, "cfg_copy", game)
        path = os.path.join(d, CFG_NAME)
        data = text.encode("utf-8")
        if os.path.isfile(path):
            with open(path, "rb") as f:
                if f.read(16384) == data:
                    return
        os.makedirs(d, exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    except OSError:
        pass

# ---------------------------------------------------------------- reading what the games send
def dct(v):
    return v if isinstance(v, dict) else {}

def num(v, lo=0, hi=9999999):
    return int(v) if type(v) in (int, float) and lo <= v <= hi else None      # NaN fails the comparison

def txt(v):
    return v if isinstance(v, str) else ""

def handle_post(raw, token):
    """One GSI request body -> (HTTP status, message or None)."""
    try:
        d = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return 400, None
    if not isinstance(d, dict):
        return 400, None
    got = txt(dct(d.get("auth")).get("token"))
    if not got or not hmac.compare_digest(got.encode("utf-8", "replace"), token.encode("utf-8")):
        return 401, None
    return 200, d

def weapon_name(name):
    n = txt(name)
    n = n[7:] if n.startswith("weapon_") else n
    return n.replace("_silencer", " S").replace("_", " ").upper()[:14]

def parse_cs2(d, own_id=""):
    """A CS2 message -> plain data. Anything about the player is taken only when it is the provider (you)."""
    prov, pl, mp = dct(d.get("provider")), dct(d.get("player")), dct(d.get("map"))
    own, sid = txt(prov.get("steamid")), txt(pl.get("steamid"))
    mine = bool(own) and sid == own and (not own_id or sid == own_id)
    if not mp:
        return {"mode": "menu", "owner": own}
    phase = txt(mp.get("phase"))
    label = {"warmup": "WARMUP", "intermission": "HALF TIME", "gameover": "GAME OVER"}.get(phase)
    if not label:
        label = {"freezetime": "FREEZE", "live": "LIVE", "over": "ROUND END"}.get(txt(dct(d.get("round")).get("phase")), "")
    out = {"mode": "play" if mine else "watch", "owner": own, "map": txt(mp.get("name")), "phase": label,
           "warmup": phase == "warmup", "ct": num(dct(mp.get("team_ct")).get("score"), 0, 999),
           "tt": num(dct(mp.get("team_t")).get("score"), 0, 999), "team": ""}
    if not mine:
        return out
    st, ms = dct(pl.get("state")), dct(pl.get("match_stats"))
    out.update(team=pl.get("team") if pl.get("team") in ("CT", "T") else "",
               hp=num(st.get("health"), 0, 999), armor=num(st.get("armor"), 0, 999), helmet=st.get("helmet") is True,
               money=num(st.get("money"), 0, 999999), k=num(ms.get("kills"), 0, 999), a=num(ms.get("assists"), 0, 999),
               d=num(ms.get("deaths"), 0, 999), pts=num(ms.get("score"), -999, 9999), weapon="", clip=None, reserve=None)
    for w in dct(pl.get("weapons")).values():
        w = dct(w)
        if w.get("state") in ("active", "reloading"):
            out.update(weapon=weapon_name(w.get("name")), clip=num(w.get("ammo_clip"), 0, 999),
                       reserve=num(w.get("ammo_reserve"), 0, 9999))
    return out

def parse_dota(d, own_id=""):
    """A Dota 2 message -> plain data. A spectator gets players nested by team (team2/team3): never read those."""
    prov, pl, mp, hero = dct(d.get("provider")), dct(d.get("player")), dct(d.get("map")), dct(d.get("hero"))
    if not mp:
        return {"mode": "menu"}
    own, sid = txt(prov.get("steamid")), txt(pl.get("steamid"))
    nested = any(k.startswith("team") and isinstance(v, dict) for part in (pl, hero) for k, v in part.items())
    mine = (not nested and bool(sid) and pl.get("activity") == "playing" and (not own or sid == own)
            and (not own_id or sid == own_id))
    state = txt(mp.get("game_state")).replace("DOTA_GAMERULES_STATE_", "")
    label = {"HERO_SELECTION": "PICK", "STRATEGY_TIME": "STRATEGY", "PRE_GAME": "PRE-GAME", "POST_GAME": "ENDED",
             "GAME_IN_PROGRESS": "LIVE"}.get(state, "LOADING")
    out = {"mode": "play" if mine else "watch", "phase": label, "paused": mp.get("paused") is True,
           "clock": num(mp.get("clock_time"), -3600, 86400)}
    if not mine:
        return out
    out.update(k=num(pl.get("kills"), 0, 999), d=num(pl.get("deaths"), 0, 999), a=num(pl.get("assists"), 0, 999),
               lh=num(pl.get("last_hits"), 0, 9999), dn=num(pl.get("denies"), 0, 9999), gold=num(pl.get("gold")),
               gpm=num(pl.get("gpm"), 0, 99999), level=num(hero.get("level"), 1, 99), respawn=None)
    if hero.get("alive") is False:
        out["respawn"] = num(hero.get("respawn_seconds"), 0, 999)
    return out

# ---------------------------------------------------------------- League: Live Client Data on this PC
def lol_get(path):
    """GET from the League client on 127.0.0.1:2999. Its certificate is self-signed, so verification is off for this
    connection, whose address is fixed here; http.client follows no redirect and uses no proxy."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    c = http.client.HTTPSConnection(LOL_HOST, LOL_PORT, timeout=4, context=ctx)
    try:
        c.request("GET", path, headers={"Accept": "application/json"})
        r = c.getresponse()
        data = r.read(MAX_REPLY + 1)
        if r.status != 200 or len(data) > MAX_REPLY:
            raise ValueError("no data")
        return json.loads(data.decode("utf-8"))
    finally:
        c.close()

def lol_scores(get, player):
    """Your own scores. The query needs your own name (riotId, older clients: summonerName); it is not kept."""
    for field in ("riotId", "summonerName"):
        name = txt(player.get(field))
        if name:
            try:
                sc = get("/liveclientdata/playerscores?%s=%s" % (field, urllib.parse.quote(name, safe="")))
                if isinstance(sc, dict) and "kills" in sc:
                    return sc
            except ValueError:
                pass
    return {}

def poll_lol(get):
    """-> {"mode": "off"} (no game), {"mode": "nodata"} (loading or spectating) or your own live numbers."""
    try:
        ap = get("/liveclientdata/activeplayer")
        if not isinstance(ap, dict) or num(ap.get("currentGold"), -100, 9999999) is None:
            return {"mode": "nodata"}
        sc = lol_scores(get, ap)
        gs = dct(get("/liveclientdata/gamestats"))
    except (ValueError, RecursionError, http.client.HTTPException):
        return {"mode": "nodata"}
    except OSError:                                        # nothing there, or not speaking TLS
        return {"mode": "off"}
    t = num(gs.get("gameTime"), 0, 86400)
    return {"mode": "play", "k": num(sc.get("kills"), 0, 999), "d": num(sc.get("deaths"), 0, 999),
            "a": num(sc.get("assists"), 0, 999), "cs": num(sc.get("creepScore"), 0, 9999),
            "gold": num(ap.get("currentGold"), 0, 9999999), "level": num(ap.get("level"), 1, 99), "time": t}

# ---------------------------------------------------------------- the local GSI server
class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 5
    server_version, sys_version = "azoth", ""

    def log_message(self, *a):                 # never log requests: they carry the token and game data
        pass

    def answer(self, code):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self.answer(411)
        if not 0 < n <= MAX_BODY:
            return self.answer(413 if n > 0 else 400)
        self.answer(self.server.app.receive(self.rfile.read(n)))

class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"      # on Windows "reuse" would let a second program share the port

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)          # without HTTPServer's host name lookup
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        pass

def make_server(port, app):
    s = Server(("127.0.0.1", port), Handler)
    s.app = app
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, now=time.monotonic, get=lol_get, persist=True):     # ages only: a clock change must not count
        self.now, self.get, self.persist = now, get, persist
        self.lock, self.quit = threading.Lock(), threading.Event()
        self.opt = dict(DEFAULTS)
        self.save = {"token": "", "written": {}}
        if persist:
            self.opt = load_options(DEFAULTS)
            self.save = load_settings(self.save)
        if not valid_token(self.save["token"]):
            self.save["token"] = secrets.token_hex(16)
            if persist:
                save_settings(self.save)
        self.games = {}                        # game -> (time received, parsed data)
        self.seen = None                       # CS2: your own last numbers, kept while you spectate
        self.bad_at = -1e9
        self.cfg = {"cs2": "none", "dota": "none"}
        self.server, self.busy = None, False
        self.apply(self.opt)

    def apply(self, opt):
        with self.lock:
            self.opt = opt
            self.token = opt["token"].strip() if valid_token(opt["token"].strip()) else self.save["token"]
            self.bad_option = bool(opt["token"].strip()) and not valid_token(opt["token"].strip())
            self.port = int(opt["port"]) if 1024 <= opt["port"] <= 65535 else DEFAULTS["port"]

    def receive(self, raw):
        """Called by the server thread with a request body; returns the HTTP status."""
        code, d = handle_post(raw, self.token)
        if code == 401:
            with self.lock:
                self.bad_at = self.now()
        if d is not None:
            try:
                self.feed(d)
            except Exception:                  # an unexpected shape must not take the server down
                pass
        return code

    def feed(self, d):
        appid = dct(d.get("provider")).get("appid")
        own_id = self.opt["steamid"].strip()
        if appid == 730:
            g = parse_cs2(d, own_id)
            with self.lock:
                self.games["cs2"] = (self.now(), self.remember(g))
        elif appid == 570:
            g = parse_dota(d, own_id)
            with self.lock:
                self.games["dota"] = (self.now(), g)

    def remember(self, g):
        """While you spectate after dying, show your own last K/A/D, only for the same account and map."""
        key = (g.get("owner"), g.get("map"))
        if g["mode"] == "menu" or (g.get("warmup") and g["mode"] != "play"):
            self.seen = None
        elif g["mode"] == "play":
            self.seen = {"key": key, "k": g.get("k"), "a": g.get("a"), "d": g.get("d"), "team": g.get("team")}
        elif self.seen and self.seen["key"] == key:
            g = dict(g, k=self.seen["k"], a=self.seen["a"], d=self.seen["d"], team=self.seen["team"])
        else:
            self.seen = None
        return g

    def service(self):
        """Re-read the store options, keep the cfg files and the server in step with them."""
        if self.persist:
            self.apply(load_options(DEFAULTS))
        before = dict(self.save["written"])
        folders = {g: cfg_folder(g, self.opt[g + "_dir"])[0] for g in ("cs2", "dota")}
        for game in ("cs2", "dota"):
            text = build_cfg(game, self.port, self.token)
            if game == "dota" and folders["dota"] and folders["dota"] == folders["cs2"]:
                status = "same"
            else:
                status = write_cfg(game, self.opt[game + "_dir"], text, self.save["written"])
            if self.persist:
                write_copy(os.path.dirname(SAVE), game, text)
            with self.lock:
                self.cfg[game] = status
        if self.persist and before != self.save["written"]:
            save_settings(self.save)
        if self.server is None or self.server.server_port != self.port:
            self.stop_server()
            try:
                self.server, self.busy = make_server(self.port, self), False
            except OSError:
                self.busy = True

    def stop_server(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def lol_step(self):
        d = poll_lol(self.get) if self.opt["lol"] else {"mode": "off"}
        with self.lock:
            self.games["lol"] = (self.now(), d)
        return 2.0 if d["mode"] != "off" else 5.0

    def start(self):
        def services():
            while not self.quit.is_set():
                try:
                    self.service()
                except Exception:
                    pass
                self.quit.wait(5)
        def league():
            while not self.quit.is_set():
                try:
                    wait = self.lol_step()
                except Exception:
                    wait = 5.0
                self.quit.wait(wait)
        for f in (services, league):
            threading.Thread(target=f, daemon=True).start()

    def stop(self):
        self.quit.set()
        self.stop_server()

    def on_key(self, key):
        pass

    def snapshot(self):
        """The game being played; else one you watch; else a menu; else the waiting page."""
        with self.lock:
            now = self.now()
            best = None
            for game, (t, g) in self.games.items():
                if g["mode"] == "off" or now - t > (LOL_STALE if game == "lol" else GSI_STALE):
                    continue
                rank = ({"play": 3, "watch": 2, "nodata": 2, "menu": 1}[g["mode"]], t)
                if best is None or rank > best[0]:
                    best = (rank, game, g)
            if best:
                skip = ("owner", "map", "warmup")
                return dict({k: v for k, v in best[2].items() if k not in skip}, view=best[1])
            warn = ("PORT %d BUSY" % self.port if self.busy else "WRONG TOKEN IN CFG" if now - self.bad_at < GSI_STALE
                    else "TOKEN OPTION INVALID" if self.bad_option else "")
            return {"view": "wait", "cs2": self.cfg["cs2"], "dota": self.cfg["dota"], "lol": self.opt["lol"],
                    "port": self.port, "warn": warn}

# ---------------------------------------------------------------- drawing
CFG_TEXT = {"none": ("NO FOLDER", GRAY1), "ready": ("CFG READY", SYS_GREEN), "foreign": ("NOT OURS", SYS_ORANGE),
            "nofolder": ("NOT FOUND", SYS_ORANGE), "badpath": ("BAD PATH", SYS_ORANGE),
            "error": ("CAN'T WRITE", SYS_ORANGE), "same": ("SAME FOLDER", SYS_ORANGE)}

def fmt(v):
    return "--" if v is None else str(v)

def clock_text(t):
    if t is None:
        return ""
    m, s = divmod(abs(t), 60)
    h, m = divmod(m, 60)
    return ("-" if t < 0 else "") + ("%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s))

def cs_per_min(cs, t):
    """Computed here from creep score and game time; too early in a game it means nothing."""
    return None if cs is None or t is None or t < 60 else "%.1f" % (cs * 60.0 / t)

def big(cv, s, y, sizes, color, width=112, cx=CX):
    csmooth(cv, s, y, fit_size(s, width, sizes, 0.17), color, 0.17, cx)

def card(cv, x, y, w, h, title, value, color, sub="", sizes=(13, 11, 9, 7), drop=13):
    cv.rrect(x, y, w, h, 5, GRAY6)
    cx = x + w // 2
    csmooth(cv, title, y + 3, 7, LABEL2, 0.15, cx)
    big(cv, value, y + drop, sizes, color, w - 6, cx)
    if sub:
        csmooth(cv, sub, y + h - 9, 7, LABEL2, 0.15, cx)

def team_score(s):
    ct, tt = fmt(s.get("ct")), fmt(s.get("tt"))
    return "T %s:%s CT" % (tt, ct) if s.get("team") == "T" else "CT %s:%s T" % (ct, tt)

def kad(s, first, second, third):
    return "%s/%s/%s" % (fmt(s.get(first)), fmt(s.get(second)), fmt(s.get(third)))

def draw_menu(cv):
    big(cv, "IN MENU", 30, (13, 11), LABEL)
    csmooth(cv, "CONNECTED", 52, 8, SYS_GREEN)

def draw_cs2(cv, s):
    header(cv, "CS2", SYS_ORANGE, s.get("phase", ""))
    if s["mode"] == "menu":
        return draw_menu(cv)
    if s["mode"] == "watch":
        csmooth(cv, "SPECTATING", 18, 10, LABEL2)
        if "k" in s:
            csmooth(cv, "YOUR K/A/D", 38, 7, LABEL2)
            big(cv, kad(s, "k", "a", "d"), 50, (16, 13, 10), LABEL)
        else:
            csmooth(cv, "YOUR STATS ONLY", 44, 8, GRAY2)
        footer(cv, team_score(s))
        return
    hp = s.get("hp")
    color = LABEL if hp is None or hp > 50 else SYS_ORANGE if hp > 25 else SYS_RED
    card(cv, 22, 13, 57, 30, "HEALTH", fmt(hp), color)
    cv.rrect(81, 13, 57, 30, 5, GRAY6)
    name = s.get("weapon") or "AMMO"
    while smooth_width(name, 7) > 53:                      # a long weapon name is cut to the card
        name = name[:-1]
    csmooth(cv, name, 16, 7, LABEL2, 0.15, 109)
    clip, res = s.get("clip"), s.get("reserve")
    if clip is None:
        csmooth(cv, "--", 25, 14, GRAY2, 0.17, 109)
    else:
        a, b = str(clip), "/" + fmt(res)
        for size, small in ((13, 8), (11, 7), (8, 7)):       # M249 / Negev hold three-digit clips and reserves
            w = smooth_width(a, size, 0.17) + 2 + smooth_width(b, small)
            if w <= 55:
                break
        x = 109 - w // 2
        draw_smooth(cv, a, x, 39 - size, size, SYS_RED if clip == 0 else LABEL, 0.17)
        draw_smooth(cv, b, x + smooth_width(a, size, 0.17) + 2, 39 - small, small, LABEL2)
    draw_smooth(cv, "AR " + fmt(s.get("armor")) + (" +H" if s.get("helmet") else ""), L, 47, 8, SYS_CYAN)
    money = s.get("money")
    rsmooth(cv, "$" + fmt(money), R, 47, 8, SYS_GREEN)
    draw_smooth(cv, "K/A/D", L, 63, 7, LABEL2)
    line = kad(s, "k", "a", "d")
    rsmooth(cv, line, R, 60, fit_size(line, 80, (11, 9, 8)), LABEL, 0.17)
    line = team_score(s) + "  PTS " + fmt(s.get("pts"))
    csmooth(cv, line, 76, fit_size(line, 115, (8, 7)), GRAY1)

def dota_right(s):
    """The header's right side: the game clock (or the phase), marked when paused."""
    clock = clock_text(s.get("clock")) or s.get("phase", "")
    if not s.get("paused"):
        return clock
    room = R - L - smooth_width("DOTA 2", 8, 0.17) - 4
    long = "PAUSE " + clock
    return long if smooth_width(long, 8, 0.14) <= room else "II " + clock     # hours or a phase name: the short mark

def draw_dota(cv, s):
    header(cv, "DOTA 2", SYS_RED, dota_right(s))
    if s["mode"] == "menu":
        return draw_menu(cv)
    if s["mode"] == "watch":
        csmooth(cv, "SPECTATING", 30, 11, LABEL2)
        csmooth(cv, "YOUR STATS ONLY", 52, 8, GRAY2)
        return
    big(cv, kad(s, "k", "d", "a"), 14, (16, 13, 10), LABEL)
    csmooth(cv, "K / D / A", 33, 7, LABEL2)
    gold, lv = "GOLD " + fmt(s.get("gold")), "LV " + fmt(s.get("level"))
    if s.get("respawn"):
        cv.rrect(22, 43, 116, 30, 6, (84, 20, 16))
        csmooth(cv, "RESPAWN IN", 46, 7, LABEL)
        csmooth(cv, str(s["respawn"]), 56, 14, LABEL, 0.17)
        line = "LH %s  %s" % (fmt(s.get("lh")), gold)
    else:
        card(cv, 22, 43, 57, 30, "LH / DN", "%s/%s" % (fmt(s.get("lh")), fmt(s.get("dn"))), LABEL, "", (13, 11, 9, 7), 14)
        card(cv, 81, 43, 57, 30, "GPM", fmt(s.get("gpm")), SYS_YELLOW, "", (13, 11, 9), 14)
        line = "%s   %s" % (gold, lv)
    csmooth(cv, line, 76, fit_size(line, 115, (8, 7)), GRAY1)

def draw_lol(cv, s):
    header(cv, "LOL", SYS_YELLOW, clock_text(s.get("time")))
    if s["mode"] == "nodata":
        csmooth(cv, "NO PLAYER DATA", 29, 9, LABEL)
        csmooth(cv, "LOADING OR", 48, 8, LABEL2)
        csmooth(cv, "SPECTATING", 60, 8, LABEL2)
        return
    big(cv, kad(s, "k", "d", "a"), 14, (16, 13, 10), LABEL)
    csmooth(cv, "K / D / A", 33, 7, LABEL2)
    cs = s.get("cs")
    card(cv, 22, 42, 57, 33, "CS / MIN", cs_per_min(cs, s.get("time")) or "--", SYS_TEAL, "CS " + fmt(cs), (10, 8), 12)
    card(cv, 81, 42, 57, 33, "GOLD", fmt(s.get("gold")), SYS_YELLOW, "IN HAND", (10, 9, 8, 7), 12)
    footer(cv, "LEVEL " + fmt(s.get("level")))

def draw_wait(cv, s):
    header(cv, "GAME STATS", SYS_CYAN)
    csmooth(cv, "WAITING FOR A GAME", 15, 8, LABEL)
    cv.rrect(22, 27, 116, 45, 6, GRAY6)
    rows = [("CS2",) + CFG_TEXT[s["cs2"]], ("DOTA 2",) + CFG_TEXT[s["dota"]],
            ("LOL",) + (("AUTO", SYS_GREEN) if s["lol"] else ("OFF", GRAY1))]
    for i, (name, state, color) in enumerate(rows):
        y = 33 + i * 14
        draw_smooth(cv, name, 27, y, 7, LABEL)
        rsmooth(cv, state, 132, y, 7, color)
    if s["warn"]:
        csmooth(cv, s["warn"], 76, 7, SYS_ORANGE)
    else:
        footer(cv, "LOCAL PORT %d" % s["port"])

def render(s):
    cv = Canvas()
    {"wait": draw_wait, "cs2": draw_cs2, "dota": draw_dota, "lol": draw_lol}[s["view"]](cv, s)
    return cv

# ---------------------------------------------------------------- sample data (also used by sim)
ME, OTHER = "7656000000000001", "7656000000000002"
TOKEN = "sample-token-0001"

def sample_cs2(sid=ME, map_name="de_mirage", phase="live", **player):
    pl = {"steamid": sid, "name": "someone", "team": "CT", "activity": "playing",
          "state": {"health": 87, "armor": 92, "helmet": True, "money": 4150},
          "weapons": {"weapon_0": {"name": "weapon_knife", "state": "holstered"},
                      "weapon_1": {"name": "weapon_m4a1_silencer", "ammo_clip": 17, "ammo_clip_max": 20,
                                   "ammo_reserve": 80, "state": "active"}},
          "match_stats": {"kills": 14, "assists": 3, "deaths": 9, "mvps": 2, "score": 33}}
    pl.update(player)
    return {"provider": {"appid": 730, "steamid": ME}, "player": pl, "auth": {"token": TOKEN},
            "map": {"name": map_name, "phase": phase, "team_ct": {"score": 8}, "team_t": {"score": 5}},
            "round": {"phase": "live"}}

def sample_dota(alive=True, sid=ME):
    return {"provider": {"name": "Dota 2", "appid": 570}, "auth": {"token": TOKEN},
            "map": {"clock_time": 1472, "game_state": "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS", "paused": False},
            "player": {"steamid": sid, "activity": "playing", "kills": 6, "deaths": 2, "assists": 11, "last_hits": 184,
                       "denies": 12, "gold": 2350, "gpm": 547},
            "hero": {"level": 17, "alive": alive, "respawn_seconds": 0 if alive else 38}}

def sample_lol(path):
    if path == "/liveclientdata/activeplayer":
        return {"currentGold": 1284.6, "level": 13, "riotId": "Some One#TW2"}
    if path.startswith("/liveclientdata/playerscores?"):
        return {"kills": 7, "deaths": 2, "assists": 9, "creepScore": 180, "wardScore": 12.0}
    if path == "/liveclientdata/gamestats":
        return {"gameMode": "CLASSIC", "gameTime": 1421.7, "mapName": "Map11"}
    raise ValueError("no data")

def sample_app(clock=None, get=sample_lol):
    a = App(now=clock or (lambda: 1000.0), get=get, persist=False)
    a.save["token"] = TOKEN
    a.apply(dict(DEFAULTS))
    return a

def previews():
    a, b, c = sample_app(), sample_app(), sample_app()
    a.feed(sample_cs2())
    b.feed(sample_dota(alive=False))
    c.lol_step()
    return [("1_cs2.png", a.snapshot()), ("2_dota.png", b.snapshot()), ("3_lol.png", c.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    check("no keys are swallowed", (KEYS, QUIT_KEY, "INS_KEYS" in globals()), ({}, False, False))

    # the token and the request body
    post = lambda o, t=TOKEN: handle_post(json.dumps(o).encode(), t)[0]
    check("right token", post(sample_cs2()), 200)
    check("wrong token", post(sample_cs2(), "another-token"), 401)
    check("no token", post({"provider": {}}), 401)
    check("odd token", post({"auth": {"token": "\ud800"}}), 401)
    check("not an object", post([1]), 400)
    check("not json", handle_post(b"{", TOKEN)[0], 400)
    check("deeply nested", handle_post(b"[" * 100000, TOKEN)[0], 400)
    check("tokens", [valid_token(t) for t in ("abcd1234", "short", 'bad"quote-1', "abcd1234\n", "x" * 65)],
          [True, False, False, False, False])
    cfg = build_cfg("cs2", 32147, TOKEN)
    check("cfg", ('"http://127.0.0.1:32147/"' in cfg, '"%s"' % TOKEN in cfg, '"player_weapons" "1"' in cfg,
                  '"hero"' in build_cfg("dota", 32147, TOKEN)), (True, True, True, True))

    # CS2: your own numbers, nothing of the player you spectate
    g = parse_cs2(sample_cs2())
    check("cs2 own", [g[k] for k in ("mode", "hp", "armor", "money", "clip", "reserve", "weapon", "k", "a", "d", "pts")],
          ["play", 87, 92, 4150, 17, 80, "M4A1 S", 14, 3, 9, 33])
    g = parse_cs2(sample_cs2(sid=OTHER))
    check("spectating", (g["mode"], sorted(set(g) & {"hp", "money", "k", "weapon", "clip"}), g["team"]), ("watch", [], ""))
    check("own id option", parse_cs2(sample_cs2(), OTHER)["mode"], "watch")
    check("menu", parse_cs2({"provider": {"steamid": ME}, "player": {"steamid": ME, "activity": "menu"}})["mode"], "menu")
    junk = {"provider": 1, "player": [], "map": {"team_ct": 3}, "round": "x"}
    check("junk", parse_cs2(junk)["mode"], "watch")
    check("junk numbers", (num("5"), num(True), num(float("nan")), num(float("inf")), num(-1)), (None,) * 5)

    clock = [1000.0]
    a = sample_app(lambda: clock[0], get=lambda p: (_ for _ in ()).throw(ConnectionRefusedError()))
    check("waiting", a.snapshot()["view"], "wait")
    a.feed(sample_cs2())
    a.feed(sample_cs2(sid=OTHER, state={"health": 1}, match_stats={"kills": 99}))
    s = a.snapshot()
    check("spectating keeps your K/A/D", (s["mode"], s["k"], s["a"], s["d"], "hp" in s), ("watch", 14, 3, 9, False))
    check("team score order", (team_score(s), team_score(dict(s, team="T"))), ("CT 8:5 T", "T 5:8 CT"))
    a.feed(sample_cs2(sid=OTHER, map_name="de_nuke"))
    check("another map forgets", "k" in a.snapshot(), False)
    clock[0] += GSI_STALE + 1
    check("silence means waiting", a.snapshot()["view"], "wait")
    check("setting the PC clock does not age data", App(persist=False).now is time.monotonic, True)
    check("wrong token is told", (a.receive(json.dumps(sample_cs2()).encode().replace(TOKEN.encode(), b"nope")),
                                  a.snapshot()["warn"]), (401, "WRONG TOKEN IN CFG"))

    # Dota 2
    g = parse_dota(sample_dota(alive=False))
    check("dota own", [g[k] for k in ("mode", "k", "d", "a", "lh", "gold", "gpm", "clock", "respawn")],
          ["play", 6, 2, 11, 184, 2350, 547, 1472, 38])
    check("dota alive", parse_dota(sample_dota())["respawn"], None)
    spec = sample_dota()
    spec["player"] = {"team2": {"player0": dict(sample_dota()["player"], steamid=OTHER)}}
    g = parse_dota(spec)
    check("dota spectator", (g["mode"], "gold" in g), ("watch", False))
    other = sample_dota()
    other["provider"]["steamid"] = OTHER
    check("dota other id", (parse_dota(other)["mode"], parse_dota(sample_dota(), OTHER)["mode"]), ("watch", "watch"))
    check("dota menu", parse_dota({"provider": {"appid": 570}})["mode"], "menu")
    check("clock", [clock_text(t) for t in (-45, 0, 1472, 3725, None)], ["-0:45", "0:00", "24:32", "1:02:05", ""])
    pause = lambda t, phase="LIVE": dota_right({"paused": True, "clock": t, "phase": phase})
    check("pause mark", [pause(1472), pause(3725), pause(None, "STRATEGY")], ["PAUSE 24:32", "II 1:02:05", "II STRATEGY"])
    free = L + smooth_width("DOTA 2", 8, 0.17) + 3          # where the header's right side may start
    texts = [pause(t) for t in (-3600, -45, 3599, 35999, 86400)] + [pause(None, "PRE-GAME"), pause(None, "STRATEGY")]
    check("pause clear of the title", [t for t in texts if R - smooth_width(t, 8, 0.14) + 1 < free], [])

    # League
    asked = []
    def get(p):
        asked.append(p)
        return sample_lol(p)
    g = poll_lol(get)
    check("lol", [g[k] for k in ("mode", "k", "d", "a", "cs", "gold", "level", "time")],
          ["play", 7, 2, 9, 180, 1284, 13, 1421])
    check("only own data is asked for", asked, ["/liveclientdata/activeplayer",
          "/liveclientdata/playerscores?riotId=Some%20One%23TW2", "/liveclientdata/gamestats"])
    check("cs per minute", (cs_per_min(180, 1421), cs_per_min(3, 30), cs_per_min(None, 600)), ("7.6", None, None))
    def raising(e):
        def f(p):
            raise e
        return f
    check("lol states", [poll_lol(raising(e))["mode"] for e in (ConnectionRefusedError(), TimeoutError(),
          ValueError(), ssl.SSLError(), http.client.BadStatusLine("x"))], ["off", "off", "nodata", "off", "nodata"])
    check("lol odd answer", poll_lol(lambda p: {"error": "spectator"})["mode"], "nodata")
    b = sample_app(lambda: clock[0])
    b.feed({"provider": {"appid": 730, "steamid": ME}, "player": {"steamid": ME, "activity": "menu"}})
    b.lol_step()
    check("a game beats a menu", b.snapshot()["view"], "lol")
    b.apply(dict(DEFAULTS, lol=False))
    b.lol_step()
    check("lol off", b.snapshot()["view"], "cs2")

    # options
    b.apply(dict(DEFAULTS, port=80, token="short"))
    check("bad options", (b.port, b.token, b.bad_option), (32147, TOKEN, True))
    b.apply(dict(DEFAULTS, port=40000.0, token="  my-own-token  "))
    check("own options", (b.port, b.token, b.bad_option), (40000, "my-own-token", False))

    # writing the cfg: only where told, never over a file the app did not write
    tmp = tempfile.mkdtemp(prefix="azoth_gs_")
    made = []
    try:
        written = {}
        path = os.path.join(tmp, CFG_NAME)
        check("not set", write_cfg("cs2", "  ", cfg, written), "none")
        check("relative", write_cfg("cs2", "cfg", cfg, written), "badpath")
        check("network share", write_cfg("cs2", "\\\\host\\share", cfg, written), "badpath")
        check("missing", write_cfg("cs2", os.path.join(tmp, "nothing"), cfg, written), "nofolder")
        check("new file", write_cfg("cs2", '"%s"' % tmp, cfg, written), "ready")
        made.append(path)
        cfg2 = build_cfg("cs2", 40000, TOKEN)
        check("own file is updated", write_cfg("cs2", tmp, cfg2, written), "ready")
        with open(path, "rb") as f:
            check("content", f.read(), cfg2.encode())
        with open(path, "wb") as f:
            f.write(b"the user's own file")
        check("edited file is left alone", write_cfg("cs2", tmp, cfg, written), "foreign")
        check("unknown file is left alone", write_cfg("cs2", tmp, cfg, {}), "foreign")
        with open(path, "rb") as f:
            check("untouched", f.read(), b"the user's own file")
        game_cfg = os.path.join(tmp, "cfg")
        os.mkdir(game_cfg)
        sub = os.path.join(game_cfg, "gamestate_integration")
        made += [os.path.join(sub, CFG_NAME), sub, game_cfg]
        check("dota subfolder", (write_cfg("dota", game_cfg, cfg, written), os.path.isfile(os.path.join(sub, CFG_NAME))),
              ("ready", True))
    finally:
        for p in made:
            try:
                os.rmdir(p) if os.path.isdir(p) else os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass

    # the server, on a port the system picks
    c = sample_app(lambda: clock[0])
    try:
        srv = make_server(0, c)
    except OSError:
        srv = None
    if srv:
        def send(method, body, headers=None):
            h = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
            try:
                h.request(method, "/", body, headers or {})
                return h.getresponse().status
            finally:
                h.close()
        check("bound to loopback", srv.server_address[0], "127.0.0.1")
        check("post", send("POST", json.dumps(sample_cs2())), 200)
        check("received", c.snapshot()["view"], "cs2")
        check("get refused", send("GET", None), 501)
        check("too large", send("POST", None, {"Content-Length": str(MAX_BODY + 1)}), 413)
        check("negative length", send("POST", None, {"Content-Length": "-1"}), 400)
        srv.shutdown()
        srv.server_close()

    # every state is drawn inside the safe area
    base = {"view": "wait", "cs2": "none", "dota": "foreign", "lol": True, "port": 65535, "warn": ""}
    worst = dict(parse_cs2(sample_cs2()), view="cs2", hp=999, armor=999, money=999999, clip=999, reserve=9999,
                 k=999, a=999, d=999, pts=9999, ct=999, tt=999, weapon="W" * 14, phase="GAME OVER")
    dota = dict(parse_dota(sample_dota(alive=False)), view="dota", k=999, d=999, a=999, lh=9999, dn=9999, gold=9999999,
                gpm=99999, clock=-3600, paused=True)
    lol = dict(poll_lol(sample_lol), view="lol", k=999, d=999, a=999, cs=9999, gold=9999999, time=86400)
    shots = [s for _, s in previews()]
    shots += [base, dict(base, cs2="same", dota="badpath", lol=False, warn="TOKEN OPTION INVALID"),
              dict(base, cs2="ready", dota="nofolder", warn="PORT 65535 BUSY"),
              dict(base, cs2="error", warn="WRONG TOKEN IN CFG"),
              worst, dict(worst, mode="watch"), {"view": "cs2", "mode": "watch", "phase": "", "ct": None, "tt": None},
              {"view": "cs2", "mode": "menu"}, dict(worst, clip=None, hp=None, money=None),
              dota, dict(dota, respawn=None), dict(dota, mode="watch"), {"view": "dota", "mode": "menu"},
              lol, dict(lol, k=None, cs=None, time=None), {"view": "lol", "mode": "nodata"}]
    for sn in shots:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", (sn["view"], sn.get("mode"), y), None)
                break
    print("gamestats sim:", "ok" if ok else "FAILED")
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
