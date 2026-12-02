"""ROG AZOTH II Link to QR.

Copy a web address (Ctrl+C on the address bar of Chrome or any other browser) and it shows on the keyboard screen
as a QR code, so a phone camera can open the same page. Tracking parameters (utm_*, fbclid, gclid ...) are dropped
first so the code stays small; an address too long for a code the screen can show gives LINK TOO LONG and the site's
name instead. The code hides itself after 3 minutes, because the panel may be OLED.
PRIVACY: copied text that is not one http(s) address is ignored: never shown, kept or written anywhere. The address
lives in memory only, nothing is saved (except the colour setting) and nothing is sent anywhere.
Keys (only these are swallowed, normal typing is untouched):
  INS show the last link again / hide it   INS+ENTER invert the colours (some phones scan that better)
  spare keys: F9 show / hide   F10 invert   F12 quit
The clipboard is read through Windows (user32), and only when its sequence number has changed (looked at every 0.5 s).
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "linkqr"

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
KEYS = {0x78: "F9", 0x79: "F10"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+1": None, "INS+2": None}
POLL_S, SHOW_S = 0.5, 180
MAX_READ = 4096                # characters read from the clipboard at most; a web address is far shorter
MAX_URL = 2048
ACCENT = SYS_BLUE

# ---------------------------------------------------------------- web addresses
TRACKING = {"fbclid", "gclid", "dclid", "gbraid", "wbraid", "gclsrc", "msclkid", "yclid", "twclid", "ttclid", "igshid",
            "igsh", "si", "ref_src", "ref_url", "mc_cid", "mc_eid", "_hsenc", "_hsmi", "mkt_tok", "oly_anon_id",
            "oly_enc_id", "vero_id", "rb_clickid", "s_cid", "spm", "srsltid"}

def find_url(text):
    """The copied text as a web address, or None. Only one http(s) address and nothing else counts: no spaces,
    no line breaks, a host name, and no user name or password in it."""
    if not isinstance(text, str) or len(text) > MAX_URL + 64:
        return None
    t = text.strip()
    if not t or len(t) > MAX_URL or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in t):
        return None
    m = re.match(r"(?i)https?://", t)
    if not m:
        return None
    authority = re.split(r"[/?#]", t[m.end():], maxsplit=1)[0]
    if not authority or "@" in authority or "\\" in authority:
        return None                                            # a login inside the address: not ours to show
    if authority.startswith("["):                              # IPv6 literal
        host, _, port = authority[1:].partition("]")
        if not host or not re.fullmatch(r"[0-9a-fA-F:.]+", host) or (port and not re.fullmatch(r":[0-9]{1,5}", port)):
            return None
        return t
    host, _, port = authority.partition(":")
    if port and not re.fullmatch(r"[0-9]{1,5}", port):
        return None
    if not host or host.startswith(".") or ".." in host or any(c in host for c in "<>\"'`{}|^%"):
        return None
    if "." not in host.strip(".") and host.lower() != "localhost":
        return None
    return t

def tracking_key(part):
    key = part.split("=", 1)[0].lower()
    return key.startswith("utm_") or key in TRACKING

def clean_url(url):
    """(address without tracking parameters and without an empty '#' at the end, how many were removed).
    Everything else stays exactly as copied."""
    rest, hashmark, frag = url.partition("#")
    tail = hashmark + frag if frag else ""
    base, qmark, query = rest.partition("?")
    removed = 0
    if qmark:
        parts = query.split("&")
        kept = [p for p in parts if not tracking_key(p)]
        removed = len(parts) - len(kept)
        query = "&".join(kept)
    return base + ("?" + query if query else "") + tail, removed

def host_of(url):
    """The site's name as the screen can draw it: upper case, without "www.", non-Latin letters as '?'."""
    rest = url.split("://", 1)[-1]
    authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
    host = authority[1:].split("]")[0] if authority.startswith("[") else authority.split(":")[0]
    host = host.lower()
    if host.startswith("www."):
        host = host[4:]
    out = []
    for c in host.upper():
        if c in GLYPHS and c != " ":
            out.append(c)
        elif not out or out[-1] != "?":
            out.append("?")
    return "".join(out) or "?"

# ---------------------------------------------------------------- QR code (ISO/IEC 18004), byte mode, versions 1-6
def _gf_tables():
    exp, log, x = [0] * 512, [0] * 256, 1
    for i in range(255):
        exp[i], log[x] = x, i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D                                         # x^8 + x^4 + x^3 + x^2 + 1
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log

GF_EXP, GF_LOG = _gf_tables()

def gf_mul(a, b):
    return 0 if a == 0 or b == 0 else GF_EXP[GF_LOG[a] + GF_LOG[b]]

def rs_generator(n):
    """Coefficients (highest power first) of (x - a^0)(x - a^1)...(x - a^(n-1)) over GF(256)."""
    g = [1]
    for i in range(n):
        ng = g + [0]
        for j, c in enumerate(g):
            ng[j + 1] ^= gf_mul(c, GF_EXP[i])
        g = ng
    return g

def rs_ecc(data, n):
    """The n error correction codewords of a block: the remainder of data * x^n divided by the generator."""
    gen, rem = rs_generator(n), [0] * n
    for d in data:
        f = d ^ rem[0]
        rem = rem[1:] + [0]
        if f:
            for j in range(n):
                rem[j] ^= gf_mul(gen[j + 1], f)
    return rem

def rs_syndromes(block, n):
    """The block (data then ecc) as a polynomial evaluated at a^0..a^(n-1): all zero for a valid block."""
    out = []
    for i in range(n):
        s = 0
        for c in block:
            s = gf_mul(s, GF_EXP[i]) ^ c
        out.append(s)
    return out

# version: {level: (ecc codewords per block, data codewords of each block)}, from table 9 of the standard
ECC_TABLE = {1: {"L": (7, (19,)), "M": (10, (16,))}, 2: {"L": (10, (34,)), "M": (16, (28,))},
             3: {"L": (15, (55,)), "M": (26, (44,))}, 4: {"L": (20, (80,)), "M": (18, (32, 32))},
             5: {"L": (26, (108,)), "M": (24, (43, 43))}, 6: {"L": (18, (68, 68)), "M": (16, (27, 27, 27, 27))}}
ALIGN = {2: 18, 3: 22, 4: 26, 5: 30, 6: 34}                   # versions 2-6 have one alignment pattern
LEVEL_BITS = {"L": 1, "M": 0}
MAX_VERSION = 6

def capacity(version, level):
    """Bytes that fit: 4 bits of mode and 8 of length come first."""
    return sum(ECC_TABLE[version][level][1]) - 2

def choose_version(n):
    """The smallest version that holds n bytes, level M where it fits, else L; None when nothing up to 6 does."""
    for v in range(1, MAX_VERSION + 1):
        for level in ("M", "L"):
            if n <= capacity(v, level):
                return v, level
    return None

def codewords(data, version, level):
    """Data codewords split into blocks, each followed by its ecc, interleaved as the symbol stores them."""
    ec, blocks = ECC_TABLE[version][level]
    total = sum(blocks)
    bits = [0, 1, 0, 0] + [(len(data) >> i) & 1 for i in range(7, -1, -1)]
    for b in data:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    bits += [0] * min(4, total * 8 - len(bits))               # terminator
    bits += [0] * (-len(bits) % 8)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = (0xEC, 0x11)
    words += [pad[i % 2] for i in range(total - len(words))]
    split, at = [], 0
    for n in blocks:
        split.append(words[at:at + n]); at += n
    eccs = [rs_ecc(b, ec) for b in split]
    out = [b[i] for i in range(max(blocks)) for b in split if i < len(b)]
    out += [e[i] for i in range(ec) for e in eccs]
    return out

def format_bits(level, mask):
    """15 format bits: level and mask, BCH(15,5) protected, XOR 101010000010010."""
    data = LEVEL_BITS[level] << 3 | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return (data << 10 | rem) ^ 0x5412

def function_map(version):
    """(matrix with the function patterns drawn, matrix of which modules belong to them)."""
    size = 17 + 4 * version
    m = [[0] * size for _ in range(size)]
    fn = [[False] * size for _ in range(size)]
    def put(r, c, v):
        m[r][c], fn[r][c] = v, True
    for r0, c0 in ((0, 0), (0, size - 7), (size - 7, 0)):     # finders with their light separators
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if 0 <= r < size and 0 <= c < size:
                    ring = max(abs(dr - 3), abs(dc - 3))
                    put(r, c, 1 if ring in (0, 1, 3) else 0)
    for i in range(8, size - 8):                               # timing patterns
        put(6, i, 1 - i % 2); put(i, 6, 1 - i % 2)
    a = ALIGN.get(version)
    if a:
        for dr in range(-2, 3):
            for dc in range(-2, 3):
                put(a + dr, a + dc, 1 if max(abs(dr), abs(dc)) != 1 else 0)
    for i in range(9):                                         # format information, filled in later
        if not fn[8][i]: put(8, i, 0)
        if not fn[i][8]: put(i, 8, 0)
    for i in range(8):
        put(8, size - 1 - i, 0); put(size - 1 - i, 8, 0)
    put(size - 8, 8, 1)                                        # the dark module
    return m, fn

def data_order(fn):
    """(row, column) of every data module, in the zigzag order of the standard: two columns at a time from the
    bottom right, up then down, skipping the vertical timing column."""
    size, out = len(fn), []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        upward = ((right + 1) & 2) == 0
        for vert in range(size):
            r = size - 1 - vert if upward else vert
            for c in (right, right - 1):
                if not fn[r][c]:
                    out.append((r, c))
        right -= 2
    return out

MASKS = (lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0,
         lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
         lambda r, c: (r * c) % 2 + (r * c) % 3 == 0, lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
         lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0)

def draw_format(m, level, mask):
    size, bits = len(m), format_bits(level, mask)
    bit = lambda i: (bits >> i) & 1
    for i in range(6):
        m[i][8] = bit(i)
    m[7][8], m[8][8], m[8][7] = bit(6), bit(7), bit(8)
    for i in range(9, 15):
        m[8][14 - i] = bit(i)
    for i in range(8):
        m[8][size - 1 - i] = bit(i)
    for i in range(8, 15):
        m[size - 15 + i][8] = bit(i)
    m[size - 8][8] = 1

def finder_like(line):
    """Rule 3: dark-light-dark-dark-dark-light-dark with 4 light modules before or after it; the area outside the
    symbol counts as light. One count per pattern, as ISO/IEC 18004:2015 7.8.3.1 reads."""
    p, score, i = [0] * 4 + list(line) + [0] * 4, 0, 4
    core = [1, 0, 1, 1, 1, 0, 1]
    while i <= len(p) - 11:
        if p[i:i + 7] == core:
            if not any(p[i - 4:i]) or not any(p[i + 7:i + 11]):
                score += 40; i += 7
            else:
                i += 4
        else:
            i += 1
    return score

def penalty(m):
    """The four penalty rules of the standard: runs, 2x2 blocks, finder-like patterns, dark/light balance."""
    size, score = len(m), 0
    lines = [row for row in m] + [[m[r][c] for r in range(size)] for c in range(size)]
    for line in lines:
        run, prev = 0, None
        for v in line:
            if v == prev:
                run += 1
            else:
                if run >= 5: score += run - 2
                run, prev = 1, v
        if run >= 5: score += run - 2
        score += finder_like(line)
    for r in range(size - 1):
        for c in range(size - 1):
            v = m[r][c]
            if v == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]:
                score += 3
    dark, total = sum(map(sum, m)), size * size
    score += 10 * (abs(dark * 20 - total * 10) // total)      # 10 points per full 5 % away from half dark
    return score

def qr_matrix(data, version, level, mask):
    base, fn = function_map(version)
    words = codewords(data, version, level)
    bits = [(w >> i) & 1 for w in words for i in range(7, -1, -1)]
    m = [row[:] for row in base]
    for k, (r, c) in enumerate(data_order(fn)):
        v = bits[k] if k < len(bits) else 0                    # remainder bits are 0
        m[r][c] = v ^ (1 if MASKS[mask](r, c) else 0)
    draw_format(m, level, mask)
    return m

def qr_encode(text, mask=None):
    """{"version", "level", "mask", "rows": tuple of "0"/"1" strings (1 = dark)} for the text in UTF-8, or None when it
    needs a version above 6. The mask with the lowest penalty is used unless one is given."""
    data = text.encode("utf-8")
    vl = choose_version(len(data))
    if vl is None:
        return None
    v, level = vl
    best = None
    for k in (range(8) if mask is None else (mask,)):
        m = qr_matrix(data, v, level, k)
        p = penalty(m)
        if best is None or p < best[0]:
            best = (p, k, m)
    return dict(version=v, level=level, mask=best[1], rows=tuple("".join(map(str, row)) for row in best[2]))

def qr_decode(rows):
    """Read a symbol back (used by the checks): format bits, unmask, codewords, Reed-Solomon syndromes, byte data.
    Returns (text, version, level, mask) or raises ValueError."""
    m = [[int(ch) for ch in row] for row in rows]
    size = len(m)
    version = (size - 17) // 4
    if size != 17 + 4 * version or version not in ECC_TABLE or any(len(r) != size for r in m):
        raise ValueError("size")
    copy1 = sum(m[i][8] << i for i in range(6)) | m[7][8] << 6 | m[8][8] << 7 | m[8][7] << 8
    copy1 |= sum(m[8][14 - i] << i for i in range(9, 15))
    copy2 = sum(m[8][size - 1 - i] << i for i in range(8)) | sum(m[size - 15 + i][8] << i for i in range(8, 15))
    if copy1 != copy2:
        raise ValueError("format copies differ")
    found = [(lv, k) for lv in LEVEL_BITS for k in range(8) if format_bits(lv, k) == copy1]
    if not found:
        raise ValueError("format bits")
    level, mask = found[0]
    base, fn = function_map(version)
    for r in range(size):
        for c in range(size):
            if fn[r][c] and (r, c) not in format_cells(size) and m[r][c] != base[r][c]:
                raise ValueError("function pattern at %d,%d" % (r, c))
    bits = [m[r][c] ^ (1 if MASKS[mask](r, c) else 0) for r, c in data_order(fn)]
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) - 7, 8)]
    ec, blocks = ECC_TABLE[version][level]
    split = [[] for _ in blocks]
    at = 0
    for i in range(max(blocks)):
        for j, n in enumerate(blocks):
            if i < n:
                split[j].append(words[at]); at += 1
    for j in range(len(blocks)):
        split[j] += words[at + j::len(blocks)][:ec]
        if any(rs_syndromes(split[j], ec)):
            raise ValueError("Reed-Solomon check of block %d" % j)
    data = [w for j, n in enumerate(blocks) for w in split[j][:n]]
    bits = [(w >> i) & 1 for w in data for i in range(7, -1, -1)]
    if bits[:4] != [0, 1, 0, 0]:
        raise ValueError("not byte mode")
    n = int("".join(map(str, bits[4:12])), 2)
    body = bytes(int("".join(map(str, bits[12 + 8 * i:20 + 8 * i])), 2) for i in range(n))
    return body.decode("utf-8"), version, level, mask

def format_cells(size):
    cells = {(i, 8) for i in range(9)} | {(8, i) for i in range(9)}
    cells |= {(8, size - 1 - i) for i in range(8)} | {(size - 1 - i, 8) for i in range(8)}
    return cells

# ---------------------------------------------------------------- clipboard
class Clip:
    """The Windows clipboard, text only. Every method answers None when it cannot (not Windows, or busy)."""
    def __init__(self):
        self.u = self.k = None
        self.tried = False
    def _load(self):
        self.tried = True
        if os.name != "nt":
            return
        try:
            u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
            V, I, U = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32   # handles and pointers are 64 bits wide: c_void_p
            for fn, args, res in ((u.GetClipboardSequenceNumber, [], U), (u.OpenClipboard, [V], I),
                                  (u.CloseClipboard, [], I), (u.IsClipboardFormatAvailable, [U], I),
                                  (u.GetClipboardData, [U], V), (k.GlobalLock, [V], V), (k.GlobalUnlock, [V], I),
                                  (k.GlobalSize, [V], ctypes.c_size_t)):
                fn.argtypes, fn.restype = args, res
            self.u, self.k = u, k
        except Exception:
            pass
    def _ready(self):
        if not self.tried:
            self._load()
        return self.u is not None
    def seq(self):
        """A number that changes whenever the clipboard does."""
        try:
            return int(self.u.GetClipboardSequenceNumber()) if self._ready() else None
        except Exception:
            return None
    def read(self):
        """The copied text ("" when it is not text), at most MAX_READ + 1 characters; None when busy."""
        if not self._ready():
            return None
        try:
            if not self.u.OpenClipboard(None):
                return None                                    # another program has it open
            try:
                if not self.u.IsClipboardFormatAvailable(13):  # CF_UNICODETEXT
                    return ""
                h = self.u.GetClipboardData(13)                # owned by the clipboard: never freed here
                p = self.k.GlobalLock(h) if h else None
                if not p:
                    return ""
                try:
                    n = min(self.k.GlobalSize(h) // 2, MAX_READ + 1)    # never read past the block
                    return ctypes.wstring_at(p, n).split("\0", 1)[0]
                finally:
                    self.k.GlobalUnlock(h)
            finally:
                self.u.CloseClipboard()
        except Exception:
            return None

# ---------------------------------------------------------------- the app
def make_link(url):
    """Everything shown for a copied address: the cleaned address, its site, and its QR code (None: too long)."""
    clean, removed = clean_url(url)
    return dict(url=clean, host=host_of(clean), removed=removed, qr=qr_encode(clean), n=len(clean.encode("utf-8")))

class App:
    def __init__(self, clip=None, mono=time.monotonic, persist=True, saved=None):
        self.clip, self.mono, self.persist = clip or Clip(), mono, persist
        d = saved if saved is not None else load_settings({"invert": False}) if persist else {}
        self.invert = isinstance(d, dict) and d.get("invert") is True
        self.link = None                       # the last address, in memory only
        self.shown, self.show_until = False, 0.0
        self.seq, self.next_poll, self.na = None, 0.0, False
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self):
        self.link = None
    def poll(self, force=False):
        m = self.mono()
        if m < self.next_poll and not force:
            return
        self.next_poll = m + POLL_S
        try:
            seq = self.clip.seq()
        except Exception:
            seq = None
        self.na = seq is None
        if seq is None or seq == self.seq:
            return
        if self.seq is None:                   # what was copied before the app started is left alone
            self.seq = seq
            return
        try:
            text = self.clip.read()
        except Exception:
            text = None
        if text is None:
            return                             # busy: the next poll tries again
        self.seq = seq
        url = find_url(text)
        text = None                            # anything else is dropped here, unseen
        if url:
            self.take(url)
    def take(self, url):
        try:
            self.link = make_link(url)
        except Exception:
            self.link = None
            return
        self.shown, self.show_until = True, self.mono() + SHOW_S
    def on_key(self, key):
        m = self.mono()
        if key == "F9":
            if self.shown:
                self.shown = False
            elif self.link:
                self.shown, self.show_until = True, m + SHOW_S
        elif key == "F10":
            self.invert = not self.invert
            if self.persist:
                save_settings({"invert": self.invert})
            if self.link:
                self.shown, self.show_until = True, m + SHOW_S
        self.hint_until = m + 5
    def snapshot(self):
        self.poll()
        m = self.mono()
        if self.shown and m >= self.show_until:
            self.shown = False
        hint = m < self.hint_until
        k = self.link
        if k and self.shown:
            q = k["qr"]
            if q is None:
                return dict(mode="long", host=k["host"], n=k["n"], hint=hint)
            return dict(mode="qr", rows=q["rows"], ver="V%d-%s" % (q["version"], q["level"]), host=k["host"], n=k["n"],
                        removed=k["removed"], invert=self.invert)
        if k:
            return dict(mode="hidden", host=k["host"], n=k["n"], hint=hint, invert=self.invert)
        return dict(mode="idle", na=self.na, hint=hint, invert=self.invert)

# ---------------------------------------------------------------- drawing
def qr_layout(size):
    """(module pixels, quiet zone in modules, total pixels): 3 px modules when they fit, a 2-module quiet zone where
    it fits the 86 px screen (version 6 gets a 1-module zone)."""
    k = 3 if (size + 4) * 3 <= H else 2
    qz = 2 if (size + 4) * k <= H else 1
    return k, qz, (size + 2 * qz) * k

def draw_qr(cv, rows, x, y, invert):
    size = len(rows)
    k, qz, total = qr_layout(size)
    dark, light = ((255, 255, 255), (0, 0, 0)) if invert else ((0, 0, 0), (255, 255, 255))
    cv.rect(x, y, total, total, light)
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if v == "1":
                cv.rect(x + (qz + c) * k, y + (qz + r) * k, k, k, dark)
    return total

def host_lines(host, width, size=7, most=3):
    """The site's name in lines of at most `width` pixels, broken after dots, the last cut with ".." if needed."""
    lines, cur = [], ""
    for part in re.findall(r"[^.]+\.?|\.", host):
        if cur and smooth_width(cur + part, size) > width:
            lines.append(cur); cur = part
        else:
            cur += part
    if cur:
        lines.append(cur)
    out = []
    for ln in lines:
        while ln and smooth_width(ln, size) > width:
            ln = ln[:-1]
        out.append(ln)
    if len(lines) > most or any(a != b for a, b in zip(out, lines)):
        out = out[:most]
        last = out[-1]
        while last and smooth_width(last + "..", size) > width:
            last = last[:-1]
        out[-1] = last + ".."
    return out

def vtext(cv, s, x, y_bottom, size, color, weight=0.15):
    """Text turned a quarter left (read from bottom to top), its letters' tops facing left, starting at y_bottom."""
    tmp = Canvas()
    draw_smooth(tmp, s, 0, 1, size, color, weight)
    w = min(W, int(smooth_width(s, size, weight)) + 2)
    for tx in range(w):
        for ty in range(size + 4):
            i = (ty * W + tx) * 3
            px = tmp.px[i:i + 3]
            if any(px):
                cv.blend(x + ty, y_bottom - tx, (px[2], px[1], px[0]), 1.0)

def size_text(n):
    return "%d CHARS" % n if n < 1000 else "%d CH" % n

def render(s):
    cv = Canvas()
    mode = s["mode"]
    show, invert = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)
    if mode == "qr":
        rows = s["rows"]
        total = qr_layout(len(rows))[2]
        y = (H - total) // 2
        draw_qr(cv, rows, X0, y, s["invert"])
        x = X0 + total + 4
        col = R - x + 1
        if col >= 36:                                         # a wide column: name, size and what was cleaned
            n = size_text(s["n"])
            n = n if smooth_width(n, 7) <= col else "%d CH" % s["n"]
            extra = [(n, LABEL2), (s["ver"], GRAY2)]
            if s["removed"]:
                extra.append(("CLEANED" if smooth_width("CLEANED", 7) <= col else "-%d" % s["removed"], SYS_GREEN))
            lines = host_lines(s["host"], col, 7, 3)
            ty = (H - (len(lines) + len(extra)) * 11 - 4) // 2 + 1
            for ln in lines:
                draw_smooth(cv, ln, x, ty, 7, LABEL, 0.16); ty += 11
            ty += 4
            for t, colr in extra:
                draw_smooth(cv, t, x, ty, 7, colr); ty += 11
        else:                                                  # a narrow column: the name read sideways
            host = s["host"]
            while host and smooth_width(host, 8) > H - 6:
                host = host[:-1]
            vtext(cv, host if host == s["host"] else host[:-2] + "..", x, H - 4, 8, LABEL, 0.16)
            vtext(cv, size_text(s["n"]), x + 13, H - 4, 7, SYS_GREEN if s["removed"] else LABEL2)
        return cv
    if mode == "long":
        header(cv, "LINK TOO LONG", SYS_ORANGE)
        lines = host_lines(s["host"], R - L + 1, 9, 2)
        for i, ln in enumerate(lines):
            csmooth(cv, ln, 22 + i * 14, 9, LABEL, 0.16)
        csmooth(cv, "%s, MAX %d" % (size_text(s["n"]), capacity(MAX_VERSION, "L")), 52, 7, LABEL2)
        footer(cv, "%s HIDE" % show if s["hint"] else "COPY A SHORTER LINK", GRAY1 if s["hint"] else GRAY2)
        return cv
    header(cv, "LINK TO QR", ACCENT, "INVERT" if s["invert"] else "")
    icon(cv, L + 13, 38)
    x = L + 33
    if mode == "hidden":
        draw_smooth(cv, "HIDDEN", x, 20, 9, LABEL, 0.17)
        for i, ln in enumerate(host_lines(s["host"], R - x + 1, 7, 2)):
            draw_smooth(cv, ln, x, 36 + i * 11, 7, LABEL2)
        footer(cv, "%s SHOWS IT AGAIN" % show)
        return cv
    if s["na"]:
        draw_smooth(cv, "CLIPBOARD --", x, 22, 8, LABEL, 0.16)
        draw_smooth(cv, "NEEDS WINDOWS", x, 38, 7, LABEL2)
    else:
        draw_smooth(cv, "COPY A", x, 18, 9, LABEL, 0.17)
        draw_smooth(cv, "WEB LINK", x, 31, 9, LABEL, 0.17)
        draw_smooth(cv, "IN ANY BROWSER", x, 47, 7, LABEL2)
    footer(cv, "%s INVERTS" % invert if s["hint"] else "ONLY LINKS ARE USED", GRAY1 if s["hint"] else GRAY2)
    return cv

def icon(cv, cx, cy):
    """A small QR-like sign: three finder squares and a few dots, in the page's colour."""
    for dx, dy in ((-11, -11), (5, -11), (-11, 5)):
        cv.rframe(cx + dx, cy + dy, 7, 7, 1.5, ACCENT, 1.5)
        cv.rect(cx + dx + 2, cy + dy + 2, 3, 3, ACCENT)
    for dx, dy in ((5, 5), (9, 7), (7, 10), (11, 11), (1, 1), (-2, 8), (9, -2)):
        cv.rect(cx + dx, cy + dy, 2, 2, LABEL2)

# ---------------------------------------------------------------- previews and checks
class FakeClip:
    """A clipboard for the checks: set() copies something new."""
    def __init__(self, text="", seq=1):
        self.text, self.n, self.busy, self.reads = text, seq, False, 0
    def set(self, text):
        self.text, self.n = text, self.n + 1
    def seq(self):
        return self.n
    def read(self):
        if self.busy:
            return None
        self.reads += 1
        return self.text

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

SAMPLE_LINKS = ("https://www.youtube.com/watch?v=aqz-KE-bpKQ&si=Xy12AbCdEfGh34Ij",
                "https://rog.asus.com/keyboards/keyboards/full-size/rog-azoth-extreme/?utm_source=newsletter"
                "&utm_medium=email&utm_campaign=launch",
                "https://en.wikipedia.org/wiki/QR_code#Standards")

def _app(link=None, invert=False):
    c, clip = FakeClock(), FakeClip()
    a = App(clip, c, persist=False, saved={"invert": invert})
    a.snapshot()
    if link:
        clip.set(link); c.t += POLL_S
        a.snapshot()
    a.hint_until = 0
    return a, c, clip

def previews():
    one = _app(SAMPLE_LINKS[0])[0].snapshot()
    two = _app(SAMPLE_LINKS[1])[0].snapshot()
    a, c, clip = _app()
    a.hint_until = c.t + 5
    return [("1_youtube.png", one), ("2_cleaned.png", two), ("3_waiting.png", a.snapshot())]

# reference symbols made independently with another QR library (segno 1.6.6, its spec-exact padding), same mask
REF_SYMBOLS = (("https://example.com", 2, "M", 1, (
    "1FD547F", "104DD41", "175C95D", "1749C5D", "174A45D", "105B441", "1FD557F", "0009700", "1467D25", "1B9FAEB",
    "12EE29D", "099F928", "03F5B61", "0D1D363", "1DD1FCD", "002B5B8", "1968DF2", "0010D11", "1FD6151", "1040B13",
    "174BBF3", "1749096", "1759FBB", "104B7F0", "1FDCD49")),
    ("https://www.youtube.com/watch?v=aqz-KE-bpKQ", 3, "L", 6, (
    "1FDE647F", "10435241", "174AE15D", "17463F5D", "1747465D", "104A5141", "1FD5557F", "0019A100", "1B490A41",
    "0214E2B6", "0AF931E4", "06B05BC9", "005C2161", "090DF55F", "0EC42725", "1D0150B5", "14EFA108", "1D226B96",
    "1869EB49", "1802D5BC", "1F42CBFE", "0019F518", "1FC2E758", "104F6B12", "1757A3FA", "1754BDA1", "174BA437",
    "105E26ED", "1FD15798")))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # -- Reed-Solomon against the worked example of the standard (Annex I: "01234567", version 1-M)
    data = [0x10, 0x20, 0x0C, 0x56, 0x61, 0x80, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11]
    check("RS codewords of the standard's example", rs_ecc(data, 10),
          [0xA5, 0x24, 0xD4, 0xC1, 0xED, 0x36, 0xC7, 0x87, 0x2C, 0x55])
    check("syndromes of a valid block are zero", rs_syndromes(data + rs_ecc(data, 10), 10), [0] * 10)
    check("a changed codeword is caught", any(rs_syndromes([data[0] ^ 1] + data[1:] + rs_ecc(data, 10), 10)), True)
    check("generator of degree 7 (table A.1)", [GF_LOG[c] for c in rs_generator(7)], [0, 87, 229, 146, 149, 238, 102, 21])
    # -- format information (table C.1)
    want = {("L", 0): "111011111000100", ("L", 1): "111001011110011", ("L", 2): "111110110101010",
            ("L", 3): "111100010011101", ("L", 4): "110011000101111", ("L", 5): "110001100011000",
            ("L", 6): "110110001000001", ("L", 7): "110100101110110", ("M", 0): "101010000010010",
            ("M", 1): "101000100100101", ("M", 2): "101111001111100", ("M", 3): "101101101001011",
            ("M", 4): "100010111111001", ("M", 5): "100000011001110", ("M", 6): "100111110010111",
            ("M", 7): "100101010100000"}
    check("format bits", {k: format(format_bits(*k), "015b") for k in want}, want)
    # -- capacities (table 7, byte mode) and version choice
    check("byte capacities L", [capacity(v, "L") for v in range(1, 7)], [17, 32, 53, 78, 106, 134])
    check("byte capacities M", [capacity(v, "M") for v in range(1, 7)], [14, 26, 42, 62, 84, 106])
    check("codewords per version", [sum(ECC_TABLE[v][lv][1]) + ECC_TABLE[v][lv][0] * len(ECC_TABLE[v][lv][1])
                                    for v in range(1, 7) for lv in "LM"],
          [26, 26, 44, 44, 70, 70, 100, 100, 134, 134, 172, 172])
    check("version choice", [choose_version(n) for n in (14, 15, 17, 18, 106, 107, 134, 135)],
          [(1, "M"), (1, "L"), (1, "L"), (2, "M"), (5, "L"), (6, "L"), (6, "L"), None])
    # -- the standard's example, fully: data codewords of "01234567" in byte mode differ, so build them from bits
    check("data codewords + pad", codewords(b"AB", 1, "M")[:5], [0x40, 0x24, 0x14, 0x20, 0xEC])
    # -- the whole symbol against a reference made by another library
    for text, v, level, mask, hexrows in REF_SYMBOLS:
        size = 17 + 4 * v
        q = qr_encode(text)
        check("reference %s: version, level, mask" % text, (q["version"], q["level"], q["mask"]), (v, level, mask))
        check("reference %s: every module" % text, q["rows"], tuple(format(int(h, 16), "0%db" % size) for h in hexrows))
    # -- structure of every version: finders, timing, alignment, dark module, format copies; and read back
    for v in range(1, 7):
        n = capacity(v, "L")
        text = ("https://example.org/" + "abcdefghij" * 14)[:n]
        q = qr_encode(text)
        rows, size = q["rows"], 17 + 4 * v
        check("v%d size" % v, (q["version"], len(rows), {len(r) for r in rows}), (v, size, {size}))
        finder = ["1111111", "1000001", "1011101", "1011101", "1011101", "1000001", "1111111"]
        for r0, c0 in ((0, 0), (0, size - 7), (size - 7, 0)):
            check("v%d finder %d,%d" % (v, r0, c0), [rows[r0 + i][c0:c0 + 7] for i in range(7)], finder)
        check("v%d timing" % v, (rows[6][8:size - 8], "".join(rows[i][6] for i in range(8, size - 8))),
              (("10" * size)[:size - 16],) * 2)
        check("v%d dark module" % v, rows[size - 8][8], "1")
        if v > 1:
            a = ALIGN[v]
            check("v%d alignment" % v, [rows[a + i][a - 2:a + 3] for i in range(-2, 3)],
                  ["11111", "10001", "10101", "10001", "11111"])
        check("v%d reads back" % v, qr_decode(rows), (text, v, "L", q["mask"]))
        check("v%d best mask has the lowest penalty" % v,
              min(penalty([[int(ch) for ch in r] for r in qr_encode(text, k)["rows"]]) for k in range(8)),
              penalty([[int(ch) for ch in r] for r in rows]))
    for k in range(8):
        q = qr_encode("https://example.com/path?q=1", k)
        check("mask %d reads back" % k, qr_decode(q["rows"])[0::3], ("https://example.com/path?q=1", k))
    check("UTF-8 address", qr_decode(qr_encode("https://zh.wikipedia.org/wiki/二維碼")["rows"])[0],
          "https://zh.wikipedia.org/wiki/二維碼")
    check("too long for version 6", qr_encode("https://a.co/" + "x" * 122), None)
    check("just fits version 6", qr_encode("https://a.co/" + "x" * 121)["version"], 6)
    bad = list(qr_encode("https://example.com")["rows"])
    bad[12] = bad[12][:12] + ("0" if bad[12][12] == "1" else "1") + bad[12][13:]
    try:
        qr_decode(bad); check("a damaged symbol is caught", "read", "error")
    except ValueError:
        pass
    # -- web addresses: what counts, what is cleaned
    at = chr(64)
    for t in ("https://example.com", "  https://example.com/a?b=c#d \r\n", "HTTP://EXAMPLE.COM", "http://localhost:8080/x",
              "https://192.168.1.10/admin", "https://[2001:db8::1]:8443/", "https://zh.wikipedia.org/wiki/貓"):
        check("is a link: " + t.strip(), find_url(t), t.strip())
    for t in ("", "   ", "hello world", "example.com", "ftp://example.com/file", "https://", "https:///path",
              "https://example.com and more", "https://a.com\nhttps://b.com", "javascript:alert(1)",
              "https://bob:secret" + at + "example.com/", "https://bob" + at + "example.com", "https://intranet/",
              "https://exa mple.com", "https://example..com", "https://example.com:http/", "file:///C:/x.txt",
              "https://" + "a" * 3000 + ".com", "mailto:" + "x" + at + "example.com", "https://ex<am>ple.com"):
        check("not a link: " + t[:40], find_url(t), None)
    check("tracking removed", clean_url("https://site.com/p?id=7&utm_source=x&UTM_Medium=y&fbclid=Ab_1#top"),
          ("https://site.com/p?id=7#top", 3))
    check("all of the query was tracking", clean_url("https://site.com/p?gclid=1&si=2"), ("https://site.com/p", 2))
    check("empty # removed", clean_url("https://site.com/p?a=1#"), ("https://site.com/p?a=1", 0))
    check("everything else kept", clean_url("https://site.com/A%20b?x=1&&y=&ref=z;q#s=1&utm_x=2"),
          ("https://site.com/A%20b?x=1&&y=&ref=z;q#s=1&utm_x=2", 0))
    check("a key that only starts like one is kept", clean_url("https://s.com/?sid=1&simple=2&utm=3"),
          ("https://s.com/?sid=1&simple=2&utm=3", 0))
    check("host names", [host_of(u) for u in ("https://www.YouTube.com/watch", "http://localhost:8080",
                                              "https://[2001:db8::1]:8443/", "https://貓.tw/x")],
          ["YOUTUBE.COM", "LOCALHOST", "2001:DB8::1", "?.TW"])
    # -- the app: clipboard handling and privacy
    c, clip = FakeClock(), FakeClip("https://was-copied-before.com")
    a = App(clip, c, persist=False)
    check("what was copied before the start is ignored", (a.snapshot()["mode"], clip.reads), ("idle", 0))
    clip.set("my password is hunter2")
    c.t += POLL_S
    s = a.snapshot()
    check("plain text: ignored and not kept", (s["mode"], a.link, "hunter2" in repr(vars(a))), ("idle", None, False))
    clip.set(SAMPLE_LINKS[0]); c.t += 0.1
    check("polled only every 0.5 s", a.snapshot()["mode"], "idle")
    c.t += POLL_S
    s = a.snapshot()
    check("a link becomes a code", (s["mode"], s["host"], s["removed"], s["ver"]), ("qr", "YOUTUBE.COM", 1, "V3-L"))
    check("the tracking part is gone", a.link["url"], "https://www.youtube.com/watch?v=aqz-KE-bpKQ")
    reads = clip.reads
    c.t += POLL_S; a.snapshot()
    check("unchanged clipboard is not read again", clip.reads, reads)
    clip.set("some secret notes"); c.t += POLL_S
    s = a.snapshot()
    check("other text keeps the last link, unseen", (s["mode"], s["host"], "secret" in repr(vars(a))),
          ("qr", "YOUTUBE.COM", False))
    clip.busy = True; clip.set("https://busy.example.com"); c.t += POLL_S
    check("busy clipboard: tried again later", a.snapshot()["host"], "YOUTUBE.COM")
    clip.busy = False; c.t += POLL_S
    check("and read when free", a.snapshot()["host"], "BUSY.EXAMPLE.COM")
    a.on_key("F9")
    check("INS hides", a.snapshot()["mode"], "hidden")
    a.on_key("F9")
    check("INS shows it again", a.snapshot()["mode"], "qr")
    a.on_key("F10")
    check("INS+ENTER inverts", (a.snapshot()["invert"], a.invert), (True, True))
    c.t += SHOW_S + 1
    check("hidden after 3 minutes", a.snapshot()["mode"], "hidden")
    clip.set("https://" + "long.example.com/" + "p" * 150); c.t += POLL_S
    s = a.snapshot()
    check("too long", (s["mode"], s["host"], s["n"]), ("long", "LONG.EXAMPLE.COM", 175))
    a.stop()
    check("stop forgets the link", a.link, None)
    b = App(FakeClip(), c, persist=False, saved={"invert": "yes"})
    check("bad saved setting", b.invert, False)
    class NoClip:
        def seq(self): return None
        def read(self): return None
    s = App(NoClip(), c, persist=False).snapshot()
    check("no clipboard here", (s["mode"], s["na"]), ("idle", True))
    class Broken:
        def seq(self): raise OSError("x")
        def read(self): raise OSError("x")
    check("a failing clipboard does not crash", App(Broken(), c, persist=False).snapshot()["mode"], "idle")
    check("off Windows the real clipboard answers None", Clip().seq() is None or os.name == "nt", True)
    check("INS chords", ins_table(KEYS, INS_KEYS), {"INS": "F9", "INS+ENTER": "F10", "INS+ESC": "QUIT"})
    # -- drawing: the code is drawn module by module and fits the screen
    for v in range(1, 7):
        size = 17 + 4 * v
        k, qz, total = qr_layout(size)
        check("v%d fits the screen" % v, (k >= 2, total <= H, X0 + total <= X1 + 1, qz >= (1 if v == 6 else 2)),
              (True, True, True, True))
    q = qr_encode(SAMPLE_LINKS[2])
    cv = render(dict(mode="qr", rows=q["rows"], ver="V3-L", host="EN.WIKIPEDIA.ORG", n=47, removed=0, invert=False))
    k, qz, total = qr_layout(len(q["rows"]))
    y0 = (H - total) // 2
    got = tuple("".join("1" if cv.px[((y0 + (qz + r) * k + 1) * W + X0 + (qz + c) * k + 1) * 3] < 128 else "0"
                        for c in range(len(q["rows"]))) for r in range(len(q["rows"])))
    check("the screen shows exactly the symbol", got, q["rows"])
    check("host lines fit", [smooth_width(ln, 7) <= 50 for ln in host_lines("VERY-LONG-SUBDOMAIN.EXAMPLE-SITE.CO.UK", 50)],
          [True] * 3)
    check("footers fit", [smooth_width(t, 7) <= R - L + 1 for t in ("INS+ENTER INVERTS", "ONLY LINKS ARE USED",
                                                                   "INS SHOWS IT AGAIN", "COPY A SHORTER LINK")], [True] * 4)
    for _, sn in previews():
        render(sn)
    for v in range(1, 7):
        q = qr_encode(("https://example.org/" + "abcdefghij" * 14)[:capacity(v, "L")])
        for inv in (False, True):
            render(dict(mode="qr", rows=q["rows"], ver="V", host="A" * 40, n=134, removed=2, invert=inv))
    for sn in (dict(mode="long", host="X" * 60, n=3000, hint=True), dict(mode="hidden", host="A.B.C", n=5, hint=False,
               invert=True), dict(mode="idle", na=True, hint=False, invert=False), dict(mode="idle", na=False, hint=True,
               invert=True)):
        render(sn)
    print("linkqr sim:", "ok" if ok else "FAILED")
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
