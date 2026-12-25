"""ROG AZOTH II Sweet Girlfriend.

A girlfriend simulator that is nothing but kind. Xiao Qing (24, runs a little cafe; an original character) sits on the
keyboard's screen as a 3D half body: she praises you, reminds you to drink water and rest, says good morning and good
night, cheers when you have typed a lot, and every few minutes asks for a hug, a kiss or a head pat. Her affection
meter only ever goes up: ignoring her costs nothing.
Keys: typing is not swallowed, the app only counts that a key went down (never which one). The exception is INS, which
the app takes: the Insert key itself (so it no longer toggles overwrite mode), and letters, digits, arrows, ENTER, ESC,
SPACE, BACKSPACE, DEL and TAB pressed while it is held. Shift+Insert and Ctrl+Insert still reach other programs.
  INS give what she asks for (or wave back)   INS+1 hug   INS+2 kiss   INS+3 head pat
  INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
Saved on this PC: affection, the date, today's key count and a few totals. No network. The pictures were rendered from
a 3D model at build time (render3d.py) and are embedded. Chinese text is drawn with a Windows font (GDI); where that is
not possible the screen is labelled in English.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, datetime, json, lzma, math, os, queue, random, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "sweetgf"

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
# Chinese text for apps: Windows' own font when running, a small embedded glyph table for previews and demo.
# A body that says `# uses: cjk` must also list base64 in `# imports:` (ctypes is already imported by the parts).
# ---------------------------------------------------------------- Chinese text (GDI)
def units(s):
    """The length GDI wants: UTF-16 units, so an emoji counts as two."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with English labels."""
    WB, HB = 192, 32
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
                                                                 ctypes.POINTER(wt.SIZE)]),
                              ("GdiFlush", wt.BOOL, [])):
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
    def raster(self, s, px):
        """(width, rows) of the text, `px` pixels to the em."""
        if px not in self.fonts:                       # weight 400, DEFAULT_CHARSET (1), ANTIALIASED_QUALITY (4)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, units(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, units(s))
        self.g.GdiFlush()                              # required before reading a DIB section's bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: previews and demo use it (no Windows).
    tools/appkit/glyphs.py writes the table into the body."""
    def __init__(self, table):
        self.t = table
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows, width = [""] * h, 0
        for ch in s:
            adv, rr = g.get(ch, (px // 2, ()))
            width += adv
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return width, tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                  # not Windows, or GDI refused: English labels
        return None

class Words:
    """Turns a (Chinese, English) pair into something render() can draw: ("R", width, rows, px) from the Windows
    font, cut to the height of a Chinese character, or ("S", english, px) for the kit typeface."""
    def __init__(self, text=None):
        self.text, self.ready = text, text is not None
        self.cache, self.boxes = {}, {}
    def _box(self, px):
        if px not in self.boxes:
            rows = self.text.raster("功", px)[1]
            ink = [i for i, r in enumerate(rows) if r.strip("0")]
            self.boxes[px] = (ink[0], ink[-1] + 2) if ink else (0, px + 2)
        return self.boxes[px]
    def __call__(self, zh, en, px):
        if not self.ready:
            self.text, self.ready = windows_text(), True
        if self.text is not None:
            try:
                if (zh, px) not in self.cache:
                    if len(self.cache) > 200:                # dialog lines and numbers come and go
                        self.cache.clear()
                    top, bottom = self._box(px)
                    w, rows = self.text.raster(zh, px)
                    self.cache[(zh, px)] = ("R", w, rows[top:bottom], px)
                return self.cache[(zh, px)]
            except Exception:
                self.text = None                             # GDI failed: English from now on
        return ("S", en, px)

def cjk_wrap(s, cols):
    """Split a Chinese line into pieces of at most `cols` full-width characters ("\n" forces a break).
    A closing mark never starts a piece."""
    out = []
    for part in s.split("\n"):
        line = ""
        for ch in part:
            if len(line) >= cols and ch not in "\uff0c\u3002\uff01\uff1f\u3001\uff1a\uff1b\uff09\u300d\u2026\uff5e~!?,.":
                out.append(line)
                line = ""
            line += ch
        out.append(line)
    return out

def cjk_draw(cv, item, x, y, color, align="c", a=1.0):
    """Draw what Words() returned: x is the centre ("c"), left ("l") or right ("r") edge, y the top."""
    if item[0] == "R":
        w, rows = item[1], item[2]
        x = x - w // 2 if align == "c" else x - w if align == "r" else x
        for j, row in enumerate(rows):
            for i, d in enumerate(row):
                if d != "0" and X0 <= x + i <= X1:
                    cv.blend(x + i, y + j, color, a * int(d, 16) / 15.0)
    else:
        size = max(7, item[2] - 4)
        w = smooth_width(item[1], size)
        x = x - w // 2 if align == "c" else x - w if align == "r" else x
        draw_smooth(cv, item[1], int(x), y, size, color)

def cjk_table(packed):
    """A GlyphText from the packed CJK_GLYPHS block of a body."""
    return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(packed))).decode("utf-8")))

# ---------------------------------------------------------------- the app
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}    # chord-only names: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                               # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+1": "F14", "INS+2": "F15", "INS+3": "F16", "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
ACTION_KEYS = {"F14": "hug", "F15": "kiss", "F16": "pat"}

COUNT = [0]                      # key presses since the start: a number only, only the hook writes it

def watch_key(vk):
    """Runs inside the keyboard hook for every key press (never auto-repeat): counts it and forgets which it was.
    The chord-only codes are how the kit reports an INS chord, which is not typing."""
    if not 0x7C <= vk <= 0x7F:
        COUNT[0] += 1

# ---------------------------------------------------------------- what she says: (Chinese, English), "\n" = two lines
# Lines shown with a gesture (asking, being hugged ..., waving) are one line, so that the gesture stays in view.
LINES = {
    "intro": (
        ("嗨～我是小晴！\n24歲，開咖啡店", "HI! I'M XIAO QING\n24, I RUN A CAFE"),
        ("按住INS再按\n1抱 2親 3摸頭", "HOLD INS AND PRESS\n1 HUG 2 KISS 3 PAT"),
        ("從今天起\n我會一直挺你！", "FROM TODAY ON\nI'M ON YOUR SIDE!"),
    ),
    "morning": (
        ("早安！今天的你\n也超棒的喔", "GOOD MORNING!\nYOU'RE GREAT"),
        ("起床啦～\n先喝一杯溫水", "UP ALREADY?\nDRINK SOME WATER"),
        ("早餐吃了嗎？\n不可以跳過喔", "HAD BREAKFAST?\nDON'T SKIP IT"),
        ("幫你泡好咖啡了\n加滿滿的愛！", "YOUR COFFEE IS\nFULL OF LOVE!"),
        ("今天也請多指教\n我的最愛", "ANOTHER DAY\nWITH MY FAVORITE"),
        ("看到你上線\n整天都亮起來了", "YOU'RE HERE!\nMY DAY LIT UP"),
        ("早起的你好厲害\n給你一百分！", "UP SO EARLY!\n100 POINTS!"),
        ("慢慢來就好\n你一定沒問題", "TAKE IT EASY\nYOU'VE GOT THIS"),
        ("今天想喝什麼？\n老闆娘請客！", "WHAT TO DRINK?\nIT'S ON ME!"),
        ("出門記得看天氣\n別淋雨了喔", "CHECK THE WEATHER\nSTAY DRY, OK?"),
    ),
    "noon": (
        ("中午了！\n要好好吃飯喔", "LUNCH TIME!\nEAT WELL, OK?"),
        ("今天便當吃什麼？\n記得配青菜", "WHAT'S FOR LUNCH?\nEAT YOUR GREENS"),
        ("先去吃飯嘛\n工作我幫你顧著", "GO AND EAT\nI'LL WATCH THINGS"),
        ("上午辛苦了\n你超認真的！", "GOOD WORK THIS\nMORNING!"),
        ("午休瞇一下吧\n下午更有精神", "TAKE A SHORT NAP\nFEEL FRESH LATER"),
        ("飯後走一走\n肚子才舒服", "A SHORT WALK\nAFTER LUNCH?"),
        ("要是我在旁邊\n就餵你一口了", "IF I WERE THERE\nI'D FEED YOU"),
        ("手搖飲少糖喔\n為了健康嘛", "LESS SUGAR IN\nYOUR DRINK, OK?"),
        ("我幫你留了位子\n快來吃飯吧", "I SAVED YOU A\nSEAT, COME EAT"),
        ("慢慢吃別急\n我陪你聊天", "NO RUSH, EAT\nAND CHAT WITH ME"),
        ("吃到好吃的嗎？\n下次也帶我去", "SOMETHING TASTY?\nTAKE ME NEXT TIME"),
        ("吃飽飽才有力氣\n繼續帥下去", "EAT UP AND STAY\nAWESOME"),
    ),
    "afternoon": (
        ("下午茶時間到！\n休息五分鐘吧", "TEA TIME!\nTAKE FIVE"),
        ("有點睏了嗎？\n站起來伸展一下", "SLEEPY?\nSTAND AND STRETCH"),
        ("剩下半天囉\n我陪你衝刺！", "HALF A DAY LEFT\nLET'S GO!"),
        ("店裡烤了餅乾\n最好的留給你", "I BAKED COOKIES\nSAVED YOU ONE"),
        ("你專心的樣子\n真的很迷人", "YOU LOOK SO GOOD\nWHEN YOU FOCUS"),
        ("卡住了沒關係\n深呼吸再想想", "STUCK? THAT'S OK\nBREATHE AND RETRY"),
        ("今天的進度\n已經很漂亮了", "YOUR PROGRESS IS\nLOOKING GREAT"),
        ("偷偷看你一眼\n又喜歡多一點", "I PEEKED AT YOU\nAND FELL MORE"),
        ("來杯拿鐵如何？\n拉花是愛心喔", "A LATTE? WITH\nA HEART ON TOP"),
        ("再撐一下下\n快下班囉！", "HANG IN THERE\nALMOST DONE!"),
        ("忙到忘記喝水？\n我來提醒你", "BUSY DAY? DON'T\nFORGET TO DRINK"),
        ("下午的陽光很好\n跟你一樣暖", "NICE SUNSHINE\nWARM LIKE YOU"),
    ),
    "evening": (
        ("下班了嗎？\n今天辛苦你了", "DONE FOR TODAY?\nYOU DID WELL"),
        ("晚餐想吃熱的\n還是我煮的？", "SOMETHING WARM\nFOR DINNER?"),
        ("今天發生什麼事\n都可以跟我說", "TELL ME ABOUT\nYOUR DAY"),
        ("你已經很努力了\n不用再逞強", "YOU TRIED HARD\nYOU CAN REST NOW"),
        ("洗個熱水澡吧\n疲勞全部沖走", "A HOT SHOWER\nWASHES IT AWAY"),
        ("晚上是我們的\n悠閒時光喔", "THE EVENING IS\nOUR QUIET TIME"),
        ("不管結果如何\n我都以你為榮", "WHATEVER HAPPENS\nI'M PROUD OF YOU"),
        ("打烊啦！\n現在只陪你一個", "CAFE IS CLOSED\nI'M ALL YOURS"),
        ("回家路上小心\n到了跟我說", "GET HOME SAFE\nAND TELL ME"),
        ("今天的煩心事\n交給我保管", "HAND ME TODAY'S\nWORRIES"),
        ("追劇還是散步？\n我都奉陪", "A SHOW OR A WALK?\nI'M IN"),
        ("今天很拼喔\n要好好犒賞自己", "YOU EARNED\nA TREAT TODAY"),
    ),
    "night": (
        ("這麼晚還沒睡？\n我心疼你啦", "STILL UP?\nI CARE ABOUT YOU"),
        ("早點休息好嗎\n夢裡也陪你", "SLEEP SOON, OK?\nSEE YOU IN DREAMS"),
        ("熬夜辛苦了\n喝口溫水吧", "UP LATE, HUH?\nSIP SOME WATER"),
        ("做完這個就睡\n打勾勾約好囉", "FINISH THIS ONE\nTHEN BED, PROMISE?"),
        ("眼睛痠了吧\n閉上休息一下", "TIRED EYES?\nCLOSE THEM A BIT"),
        ("今晚的你\n也值得好好睡覺", "YOU DESERVE A\nGOOD NIGHT SLEEP"),
        ("明天的事\n交給明天的我們", "LEAVE TOMORROW\nTO TOMORROW"),
        ("晚安之前\n先說我喜歡你", "BEFORE GOODNIGHT:\nI LIKE YOU A LOT"),
        ("燈留一盞給你\n忙完就睡喔", "I LEFT A LIGHT ON\nTHEN SLEEP, OK?"),
        ("夜深了\n有我在不孤單", "IT'S LATE BUT\nYOU'RE NOT ALONE"),
    ),
    "support": (
        ("你今天也\n超級棒！", "YOU ARE SUPER\nTODAY TOO!"),
        ("不管怎樣\n我都站你這邊", "NO MATTER WHAT\nI'M WITH YOU"),
        ("你的努力\n我全部都看到了", "I SEE ALL YOUR\nHARD WORK"),
        ("能遇見你\n是我最幸運的事", "MEETING YOU WAS\nMY BEST LUCK"),
        ("做不好也沒關係\n你已經很好了", "IT'S OK TO SLIP\nYOU'RE ENOUGH"),
        ("世界第一喜歡\n就是在說你", "MY NUMBER ONE\nIS YOU"),
        ("你笑一下嘛\n超好看的", "SMILE FOR ME?\nIT SUITS YOU"),
        ("累了就靠著我\n我借你肩膀", "LEAN ON ME WHEN\nYOU'RE TIRED"),
        ("今天的你\n比昨天更厲害", "BETTER TODAY\nTHAN YESTERDAY"),
        ("相信自己\n就像我相信你", "BELIEVE IN YOU\nLIKE I DO"),
        ("有你在的日子\n每天都很甜", "EVERY DAY WITH\nYOU IS SWEET"),
        ("你認真起來\n沒有人比得上", "NOBODY BEATS YOU\nIN FOCUS MODE"),
        ("一步一步來\n我幫你加油！", "ONE STEP A TIME\nI'M CHEERING!"),
        ("謝謝你\n一直這麼努力", "THANK YOU FOR\nTRYING SO HARD"),
        ("你值得\n所有的好事情", "YOU DESERVE ALL\nTHE GOOD THINGS"),
        ("跟你一起的時間\n我最喜歡了", "TIME WITH YOU IS\nMY FAVORITE"),
        ("慢一點也沒關係\n我等你", "GO SLOW IF YOU\nLIKE, I'LL WAIT"),
        ("偷偷告訴你\n你是我的驕傲", "A SECRET: YOU\nMAKE ME PROUD"),
        ("今天也辛苦啦\n最愛你了！", "GOOD WORK TODAY\nLOVE YOU LOTS!"),
        ("遇到難題了嗎？\n你一定解得開", "A HARD PROBLEM?\nYOU'LL SOLVE IT"),
        ("光是看著你\n我就很開心", "JUST SEEING YOU\nMAKES ME HAPPY"),
        ("你做的決定\n我都支持", "I BACK YOUR\nCHOICES"),
        ("不用什麼都完美\n你就很好了", "NO NEED TO BE\nPERFECT"),
        ("今天的小進步\n也要算分喔", "SMALL STEPS\nCOUNT TOO"),
        ("有人在挺你喔\n就是我啦！", "SOMEONE HAS YOUR\nBACK: ME!"),
        ("覺得很難的時候\n我陪你一起", "WHEN IT'S HARD\nI'M RIGHT HERE"),
    ),
    "care": (
        ("喝水時間到！\n現在就喝一口", "WATER TIME!\nTAKE A SIP NOW"),
        ("肩膀放鬆一下\n轉個兩圈吧", "RELAX YOUR\nSHOULDERS"),
        ("看遠方二十秒\n讓眼睛休息", "LOOK FAR AWAY\nFOR 20 SECONDS"),
        ("坐很久了喔\n起來走一走嘛", "SITTING TOO LONG\nWALK A LITTLE"),
        ("背挺直一點\n帥氣度加倍！", "SIT UP STRAIGHT\nLOOK TWICE AS COOL"),
        ("手腕轉一轉\n我幫你數拍子", "ROLL YOUR WRISTS\nI'LL COUNT"),
        ("深呼吸～吸氣\n再慢慢吐氣", "BREATHE IN SLOWLY\nAND OUT AGAIN"),
        ("冷氣別太強\n小心著涼喔", "NOT TOO COLD\nDON'T CATCH A CHILL"),
        ("肚子餓了嗎？\n吃點水果好了", "HUNGRY?\nHAVE SOME FRUIT"),
        ("眨眨眼睛\n不然會乾喔", "BLINK A FEW TIMES\nFOR YOUR EYES"),
        ("壓力大的話\n先休息也可以", "TOO MUCH STRESS?\nIT'S OK TO PAUSE"),
        ("脖子伸一伸\n跟我一起做", "STRETCH YOUR NECK\nALONG WITH ME"),
        ("身體最重要喔\n我要你健健康康", "HEALTH COMES FIRST\nSTAY WELL FOR ME"),
        ("腳也動一動\n血液循環才好", "MOVE YOUR FEET\nA LITTLE TOO"),
        ("螢幕太亮了嗎？\n調暗一點喔", "SCREEN TOO BRIGHT?\nDIM IT A LITTLE"),
        ("手會不會冰冰的？\n記得保暖喔", "COLD HANDS?\nKEEP WARM"),
    ),
    "rest": (
        ("忙好久了耶\n休息五分鐘嘛", "YOU'VE WORKED\nLONG, TAKE FIVE"),
        ("超過45分鐘啦\n起來喝水！", "45 MINUTES!\nGET SOME WATER"),
        ("認真的人最帥\n但也要休息喔", "HARD WORKERS\nNEED BREAKS TOO"),
        ("暫停一下下\n我陪你伸懶腰", "PAUSE A MOMENT\nSTRETCH WITH ME"),
    ),
    "typing": (
        ("今天打了{n}下\n超認真的！", "{n} KEYS TODAY\nSO DEDICATED!"),
        ("已經{n}下了\n手指辛苦啦", "ALREADY {n}!\nGOOD JOB, FINGERS"),
        ("打字聲好好聽\n累積{n}下囉", "I LOVE THAT SOUND\n{n} KEYS SO FAR"),
        ("{n}下達成！\n你是我的英雄", "{n} REACHED!\nYOU'RE MY HERO"),
        ("哇！{n}下\n要幫你拍拍手", "WOW! {n} KEYS\nA ROUND OF CLAPS"),
        ("一口氣{n}下\n記得甩甩手", "{n} KEYS IN ALL\nSHAKE YOUR HANDS"),
    ),
    "comeback": (
        ("你回來啦！\n好想你喔", "YOU'RE BACK!\nI MISSED YOU"),
        ("歡迎回來～\n剛剛辛苦了", "WELCOME BACK!\nYOU DID GREAT"),
        ("等到你了！\n今天繼續陪你", "THERE YOU ARE!\nLET'S CARRY ON"),
        ("回來就好\n先喝口水吧", "GLAD YOU'RE BACK\nHAVE SOME WATER"),
        ("打了個小盹\n夢到你了耶", "I DOZED OFF AND\nDREAMED OF YOU"),
        ("看到你回來\n心情馬上變好", "YOU'RE HERE AND\nI FEEL GREAT"),
    ),
    "newday": (
        ("認識第{d}天啦\n每天都喜歡你", "DAY {d} TOGETHER\nI LIKE YOU DAILY"),
        ("第{d}天見面！\n今天也請多抱抱", "DAY {d}!\nMORE HUGS TODAY"),
        ("又是新的一天\n第{d}天，愛你", "A NEW DAY\nDAY {d}, LOVE YOU"),
        ("我們第{d}天了\n好幸福喔", "OUR DAY {d}\nI'M SO HAPPY"),
    ),
    "levelup": (
        ("好感度升級了！", "AFFECTION UP!"),
        ("更喜歡你了！", "I LIKE YOU MORE!"),
        ("心裡滿滿都是你", "MY HEART IS FULL"),
        ("我們更親近了！", "WE GOT CLOSER!"),
        ("愛心又變多啦", "MORE HEARTS NOW"),
    ),
    "ask_hug": (
        ("抱一個好不好？", "CAN I GET A HUG?"),
        ("要抱抱～", "HUG ME, PLEASE"),
        ("快讓我抱一下", "QUICK, A HUG!"),
        ("充電時間！抱抱", "HUG TO RECHARGE!"),
        ("手張好了喔～", "ARMS ARE OPEN!"),
        ("想抱著你一下下", "JUST ONE SQUEEZE?"),
        ("今天的抱抱呢？", "TODAY'S HUG?"),
    ),
    "ask_kiss": (
        ("親一個嘛～", "A KISS, PLEASE?"),
        ("嗯～親親", "MWAH... KISS ME"),
        ("臉靠近一點點", "COME CLOSER..."),
        ("想要一個親親", "I WANT A KISS"),
        ("閉上眼睛了喔", "MY EYES ARE SHUT"),
        ("親一下充滿電", "ONE KISS CHARGE?"),
        ("只要一下下嘛", "JUST A TINY ONE?"),
    ),
    "ask_pat": (
        ("摸摸我的頭嘛", "PAT MY HEAD?"),
        ("想要摸頭～", "HEAD PAT, PLEASE"),
        ("我今天很乖喔", "I WAS SO GOOD!"),
        ("獎勵我摸一下", "REWARD ME A PAT"),
        ("頭借你，快摸", "HERE'S MY HEAD!"),
        ("可以摸摸嗎？", "A LITTLE PAT?"),
        ("蹭一下你的手", "LET ME NUZZLE"),
    ),
    "got_hug": (
        ("抱緊緊！", "SQUEEZE!"),
        ("好溫暖喔～", "SO WARM..."),
        ("最喜歡你的抱抱", "BEST HUG EVER"),
        ("充電完成！", "FULLY CHARGED!"),
        ("再抱久一點點", "A BIT LONGER..."),
        ("煩惱都抱走囉", "WORRIES, BE GONE"),
        ("嘿嘿，好幸福", "HEHE, SO HAPPY"),
    ),
    "got_kiss": (
        ("啾～", "MWAH!"),
        ("臉好燙喔…", "MY FACE IS HOT"),
        ("嘿嘿，再一個？", "HEHE, ONE MORE?"),
        ("心跳好快！", "MY HEART RACES!"),
        ("我也愛你喔", "LOVE YOU TOO"),
        ("今天贏了！", "BEST DAY EVER!"),
        ("甜到融化了～", "I'M MELTING..."),
    ),
    "got_pat": (
        ("嘿嘿～好舒服", "HEHE, SO NICE"),
        ("再摸一下嘛", "ONE MORE PAT?"),
        ("被稱讚的感覺！", "FEELS LIKE PRAISE"),
        ("喜歡你的手", "I LIKE YOUR HAND"),
        ("瀏海亂掉啦～", "MY BANGS! HEHE"),
        ("像小貓一樣～", "PURR... LIKE A CAT"),
        ("也想摸摸你的頭", "YOUR TURN NEXT!"),
    ),
    "wave": (
        ("嗨嗨～！", "HI HI!"),
        ("我在這裡喔！", "RIGHT HERE!"),
        ("叫我嗎？", "DID YOU CALL?"),
        ("你好呀！", "HELLO YOU!"),
        ("一直看著你喔", "WATCHING OVER YOU"),
        ("加油加油！", "GO GO GO!"),
        ("今天也愛你！", "LOVE YOU TODAY!"),
    ),
    "later": (
        ("沒關係，你先忙", "NO RUSH, CARRY ON"),
        ("我在旁邊陪你", "I'M BY YOUR SIDE"),
        ("下次再討抱抱～", "NEXT TIME, THEN!"),
        ("專心的你最棒", "FOCUS LOOKS GOOD"),
        ("先幫你加油！", "GO, YOU'VE GOT IT"),
    ),
}

ASKS = ("hug", "kiss", "pat")
ONE_LINE = ("ask_hug", "ask_kiss", "ask_pat", "got_hug", "got_kiss", "got_pat", "wave", "later", "levelup")
MILESTONES = (500, 1000, 2000, 3000, 5000, 8000, 10000, 15000, 20000, 30000, 50000)
GAIN = {"hug": 3, "kiss": 3, "pat": 2}
BONUS = 3                        # for giving what she asked for
REPEAT_S = 20.0                  # the same thing again within this: still welcome, but it counts 1
ACT_S = 7.0
ASK_S = 60.0
LINE_S = (6.0, 8.0)              # how long a one-line / two-line bubble stays
CHAT_S = (35.0, 80.0)            # quiet time between remarks
ASK_EVERY = (240.0, 480.0)
FIRST_ASK_S = 40.0
SLEEP_AFTER = 600.0              # no typing and no INS this long: she dozes, dimmed (kind to an OLED panel)
REST_AFTER = 45 * 60.0           # typing this long with no break of 5 minutes: she suggests one
BREAK_S = 300.0
SAVE_EVERY = 60.0                # saves are at least this far apart (and one on exit)
YAWS = "cccdddeedcccbbaabccc"    # idle head angles, one step every IDLE_STEP seconds
IDLE_STEP = 3

def day_part(hour):
    if 5 <= hour < 11:
        return "morning"
    if 11 <= hour < 14:
        return "noon"
    if 14 <= hour < 18:
        return "afternoon"
    return "evening" if 18 <= hour < 23 else "night"

def backdrop(hour):
    return "dawn" if 5 <= hour < 11 else "day" if 11 <= hour < 17 else "dusk" if 17 <= hour < 20 else "night"

def level_of(love):
    """(level, share of the way to the next). Level n starts at 4 * (n - 1) * (n + 2) points; it stops at 99."""
    n = 1
    while n < 99 and love >= 4 * n * (n + 3):
        n += 1
    lo, hi = 4 * (n - 1) * (n + 2), 4 * n * (n + 3)
    return n, min(1.0, (love - lo) / float(hi - lo))

# ---------------------------------------------------------------- the app
DEFAULTS = {"love": 0, "day": "", "keys": 0, "days": 0, "met": False, "hugs": 0, "kisses": 0, "pats": 0}
TOTALS = {"hug": "hugs", "kiss": "kisses", "pat": "pats"}
CAPS = {"love": 10 ** 6, "days": 9999}            # a hand-edited save must not break the sums or the bubble
INTRO = frozenset(zh for zh, _ in LINES["intro"])

def a_date(text):
    try:
        return datetime.datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None

class App:
    def __init__(self, persist=True, count=lambda: COUNT[0], mono=time.monotonic, now=datetime.datetime.now,
                 rng=None, load=None, save=None, text=None):
        """count() -> key presses since the start; now() -> local time; load/save: the save file."""
        self.count, self.now = count, now
        self.mono = lambda: float(int(mono()))        # whole seconds: the picture changes at most once a second
        self.load = load or (load_settings if persist else dict)
        self.save = save or (save_settings if persist else lambda d: None)
        self.rng = rng or random.Random()
        self.words = Words(text)
        try:
            d = self.load(DEFAULTS)
        except (RecursionError, MemoryError):          # a nonsense file the loader could not parse: start over
            d = {}
        self.d = {k: d[k] if type(d.get(k)) is type(v) else v for k, v in DEFAULTS.items()}
        for k, v in self.d.items():
            if type(v) is int:
                self.d[k] = min(CAPS.get(k, 10 ** 9), max(0, v))
        t = mono()
        self.seen = count()
        self.act, self.line, self.queue, self.plus = None, None, [], None
        self.asleep, self.dirty, self.saved_at = False, False, t - SAVE_EVERY      # the first change is kept at once
        self.newday, self.milestone = False, None          # things to say when there is a quiet moment
        self.active_at, self.typed_at, self.streak_at = t, t - BREAK_S, t
        self.done_at, self.recent, self.last_ask = {}, {}, None
        self.ask_at = t + FIRST_ASK_S
        self.chat_at = t + self.rng.uniform(*CHAT_S)
        self.greeted = False
    def start(self):
        pass
    def stop(self):
        self.tick()
        self.write()
    # ---- speaking
    def pick(self, cat):
        """A line of the category that was not used lately."""
        n = len(LINES[cat])
        keep = n - max(2, n // 4)                     # nearly the whole category goes by before a line can return
        used = self.recent.setdefault(cat, [])
        i = self.rng.choice([i for i in range(n) if i not in used] or list(range(n)))
        used.append(i)
        del used[:max(0, len(used) - keep)]
        return i
    def say(self, cat, i=None, now=True, **values):
        """Show a line (now, or after what is being said)."""
        if i is None:
            i = self.pick(cat)
        zh, en = LINES[cat][i]
        item = (zh.format(**values), en.format(**values))
        t = self.mono()
        if now or self.line is None:
            self.line = (item, t, t + LINE_S["\n" in item[0]])
        else:
            self.queue.append(item)
    def perform(self, kind, seconds=ACT_S):
        self.act = (kind, self.mono(), self.mono() + seconds)
    def greet(self):
        """The first words after start."""
        self.greeted = True
        self.roll()
        if not self.d["met"]:
            self.say("intro", 0)
            for i in (1, 2):
                self.say("intro", i, now=False)
            self.d["met"], self.dirty = True, True
        else:
            self.say(day_part(self.now().hour), now=False)
        self.perform("wave", 5.0)
    def roll(self):
        today = self.now().date()
        last = a_date(self.d["day"])
        if last == today:
            return
        if last is not None and today < last:
            if (last - today).days > 2:          # the clock had been far ahead: follow it, without a reward
                self.d["day"], self.dirty = today.isoformat(), True
            return                               # a nudge back (time zone, clock fix) is still the same day
        self.d.update(day=today.isoformat(), keys=0, days=min(CAPS["days"], self.d["days"] + 1))
        self.milestone, self.dirty = None, True
        if last is not None:
            self.newday = True                   # announced at the next quiet moment, when she is awake
            if self.asleep:
                self.d["love"] += 5
            else:
                self.gain(5)
    def hush(self):
        """Drop what was waiting to be said, except the rest of her introduction (it says how to play)."""
        self.queue = [item for item in self.queue if item[0] in INTRO]
    def gain(self, n):
        before = level_of(self.d["love"])[0]
        self.d["love"] += n
        self.dirty = True
        self.plus = (n, self.mono() + 3.0)
        if level_of(self.d["love"])[0] > before:
            self.say("levelup", now=False)
    # ---- what she and the player do
    def ask(self, kind):
        self.last_ask = kind
        self.hush()
        self.say("ask_" + kind)
        self.perform("ask_" + kind, ASK_S)
        self.line = (self.line[0], self.line[1], self.line[1] + ASK_S)       # the question stays while she waits
    def asking(self):
        return self.act[0][4:] if self.act and self.act[0].startswith("ask_") else None
    def give(self, kind):
        t = self.mono()
        wanted = self.asking() == kind
        points = GAIN[kind] + (BONUS if wanted else 0)
        if not wanted and t - self.done_at.get(kind, -REPEAT_S) < REPEAT_S:
            points = 1
        self.done_at[kind] = t
        self.d[TOTALS[kind]] += 1
        self.hush()
        self.say("got_" + kind)
        self.gain(points)
        self.perform(kind)
        self.ask_at = t + self.rng.uniform(*ASK_EVERY)
        self.chat_at = t + self.rng.uniform(*CHAT_S)
    def wave(self):
        t = self.mono()
        self.hush()
        self.say("wave")
        if t - self.done_at.get("wave", -REPEAT_S) >= REPEAT_S:
            self.done_at["wave"] = t
            self.gain(1)
        self.perform("wave", 5.0)
    def chat(self):
        """An unasked remark, with a gesture that fits."""
        r = self.rng.random()
        cat = day_part(self.now().hour) if r < 0.25 else "support" if r < 0.75 else "care"
        self.say(cat)
        if cat == "care":
            self.perform("care", LINE_S[1])
        elif cat == "support":
            kind = self.rng.choice(("happy", "wink", "shy", "talk", "talk"))
            if kind != "talk":
                self.perform(kind, 5.0)
    def on_key(self, key):
        if key not in KEYS.values():
            return
        self.tick()
        self.active_at = self.mono()
        if self.asleep:
            self.asleep = False
            self.ask_at = max(self.ask_at, self.mono() + FIRST_ASK_S)
        if key in ACTION_KEYS:
            self.give(ACTION_KEYS[key])
        elif self.asking():
            self.give(self.asking())
        else:
            self.wave()
    def typed(self, n, t):
        before = self.d["keys"]
        self.d["keys"] += n
        self.dirty = True
        if t - self.typed_at >= BREAK_S:
            self.streak_at = t
        self.typed_at = self.active_at = t
        if self.asleep:
            self.asleep = False
            self.say("comeback")
            self.perform("wave", 5.0)
            self.ask_at = max(self.ask_at, t + FIRST_ASK_S)
            return
        passed = [m for m in MILESTONES if before < m <= self.d["keys"]]
        if passed:
            self.milestone = passed[-1]
        if self.milestone and not self.act:          # never cut a gesture short: it waits for the next key
            self.say("typing", n=self.milestone)
            self.milestone = None
            self.gain(2)
            self.perform("cheer")
        elif t - self.streak_at >= REST_AFTER and not self.act:
            self.streak_at = t
            self.say("rest")
            self.perform("care", LINE_S[1])
    def tick(self):
        if not self.greeted:
            self.greet()
        t = self.mono()
        self.roll()
        if self.act and t >= self.act[2]:
            expired = self.asking()
            self.act = None
            if expired:
                self.say("later")
                self.perform("happy", 5.0)
                self.ask_at = t + self.rng.uniform(*ASK_EVERY)
        now = self.count()                # after the gesture's end, so a finished one does not hold a cheer back
        n, self.seen = now - self.seen, now
        if n > 0:
            self.typed(n, t)
        if self.line and t >= self.line[2]:
            self.line = None
            if self.queue:
                item = self.queue.pop(0)
                self.line = (item, t, t + LINE_S["\n" in item[0]])
        if not self.asleep and t - self.active_at >= SLEEP_AFTER and not self.act:
            self.asleep, self.line, self.queue = True, None, []
        if not self.asleep and not self.act and not self.line:
            if self.newday:
                self.newday = False
                self.say("newday", d=self.d["days"])
            elif t >= self.ask_at:
                self.ask(self.rng.choice([k for k in ASKS if k != self.last_ask]))
            elif t >= self.chat_at:
                self.chat()
                self.chat_at = t + self.rng.uniform(*CHAT_S)
    def write(self):
        if self.dirty:
            self.saved_at = self.mono()
            self.save(dict(self.d))
            self.dirty = False
    # ---- the picture
    def pose(self, t):
        """(frame name, hearts, hand) for this whole second."""
        T = int(t)
        yaw = YAWS[(T // IDLE_STEP) % len(YAWS)]
        if self.asleep:
            return "sleep", None, None
        if self.act:
            kind, since, _ = self.act
            k = max(0, T - int(since))
            if kind == "ask_hug":
                return ("hugask_1", "hugask_2")[(k // 2) % 2], None, None
            if kind == "ask_kiss":
                return ("kissask_1", "kissask_2")[(k // 2) % 2], None, None
            if kind == "ask_pat":
                return ("patask_1", "patask_2")[(k // 2) % 2], None, None
            if kind == "hug":
                return ("hug_1", "hug_2", "hug_2", "hug_1", "hug_2", "smile_c", "happy_c", "smile_c")[min(k, 7)], k % 3, None
            if kind == "kiss":
                return ("kissask_2", "kissask_2", "kiss_shy", "kiss_happy", "kiss_happy", "kiss_shy", "kiss_happy",
                        "kiss_happy")[min(k, 7)], k % 3, None
            if kind == "pat":
                if k >= 6:
                    return "shy_2", k % 3, None
                return ("pat_1", "pat_2")[k % 2], k % 3, ((-6, 0), (5, 1))[k % 2]
            if kind == "wave":
                return ("wave_1", "wave_2")[k % 2], None, None
            if kind == "cheer":
                return ("cheer_1", "cheer_2")[k % 2], k % 3, None
            if kind == "care":
                return ("care_2" if k < 4 and k % 2 else "care_1"), None, None
            if kind == "shy":
                return ("shy_1", "shy_2")[(k // 2) % 2], None, None
            if kind == "happy":
                return "happy_" + "cbd"[(k // 2) % 3], None, None
            if kind == "wink":
                return "wink", None, None
        if self.line and T - int(self.line[1]) < 4 and (T - int(self.line[1])) % 2 == 0:
            return "talk_" + yaw, None, None
        return ("blink_" if T % 7 == 3 else "idle_") + yaw, None, None
    def snapshot(self):
        self.tick()
        t = self.mono()
        if self.dirty and t - self.saved_at >= SAVE_EVERY:
            self.write()
        pic, hearts, hand = self.pose(t)
        level, frac = level_of(self.d["love"])
        text = []
        if self.line:
            zh, en = self.line[0]
            en_parts = en.split("\n")
            for i, part in enumerate(zh.split("\n")):
                text.append(self.words(part, en_parts[min(i, len(en_parts) - 1)], 12))
        plus = self.plus[0] if self.plus and t < self.plus[1] else 0
        return dict(pic=pic, bg=backdrop(self.now().hour), dim=self.asleep, text=text, level=level, frac=int(frac * 18),
                    ins=(int(t) - int(self.act[1])) % 2 + 1 if self.asking() else 0, hearts=hearts, hand=hand, plus=plus,
                    zzz=int(t) // 2 % 3 + 1 if self.asleep else 0)

# ---------------------------------------------------------------- the pictures
PW, PH = X1 - X0 + 1, 86
_art = {}

def art():
    """The embedded renders, decoded on first use: {"frames": {name: indices}, "hand": (w, h, indices), tables}."""
    if not _art:
        raw = lzma.decompress(base64.b85decode("".join(PICS)))
        cut = raw.index(b"\n")
        head = json.loads(raw[:cut])
        n, p = raw[cut + 1] + 1, cut + 2
        pal = raw[p:p + n * 4]
        p += n * 4
        size = head["w"] * head["h"]
        frames, done = {}, []
        for name, ref in head["frames"]:
            a = raw[p:p + size]
            p += size
            if ref >= 0:                                       # stored as the difference from an earlier frame
                a = (int.from_bytes(a, "little") ^ int.from_bytes(done[ref], "little")).to_bytes(size, "little")
            done.append(a)
            frames[name] = a
        w, h = head["hand"]
        table = lambda c: (pal[c::4] + bytes(256))[:256]
        _art.update(frames=frames, hand=(w, h, raw[p:p + w * h]), r=table(0), g=table(1), b=table(2), a=table(3))
    return _art

BACKDROPS = {   # top colour, bottom colour, glow behind her
    "dawn": ((66, 44, 70), (150, 86, 78), (255, 180, 130)),
    "day": ((24, 52, 76), (50, 100, 116), (150, 220, 220)),
    "dusk": ((48, 28, 70), (134, 62, 72), (255, 140, 100)),
    "night": ((8, 10, 30), (30, 26, 62), (110, 100, 210)),
}
_bg, _shots = {}, {}

def background(name):
    """The room behind her as BGR bytes, the size of the safe area."""
    if name not in _bg:
        top, bottom, glow = BACKDROPS[name]
        rng = random.Random(name)
        dots = [(rng.uniform(2, PW - 2), rng.uniform(2, 62), rng.uniform(2.0, 6.0)) for _ in range(9)]
        out = bytearray()
        for y in range(PH):
            for x in range(PW):
                v = y / (PH - 1.0)
                g = max(0.0, 1.0 - math.hypot((x - 59) / 56.0, (y - 34) / 50.0)) * 0.42
                c = [a + (b - a) * v for a, b in zip(top, bottom)]
                if name != "night":                            # soft out-of-focus lights of the cafe
                    for dx, dy, r in dots:
                        if abs(x - dx) < r and abs(y - dy) < r:
                            g += 0.10 * _cov(r - math.hypot(x - dx, y - dy))
                c = [int(a + (b - a) * min(1.0, g)) for a, b in zip(c, glow)]
                out += bytes((c[2], c[1], c[0]))
        if name == "night":
            for _ in range(26):
                x, y = rng.randrange(PW), rng.randrange(60)
                i, lum = (y * PW + x) * 3, rng.randrange(90, 200)
                out[i:i + 3] = bytes((lum, lum, lum))
        _bg[name] = bytes(out)
    return _bg[name]

def picture(name, bg):
    """A frame over its background, as BGR bytes."""
    key = (name, bg)
    if key not in _shots:
        a = art()
        idx = a["frames"][name]
        out = bytearray(len(idx) * 3)
        out[0::3], out[1::3], out[2::3] = idx.translate(a["b"]), idx.translate(a["g"]), idx.translate(a["r"])
        back = background(bg)
        for i, al in enumerate(idx.translate(a["a"])):           # the colours are premultiplied: add what shows through
            if al < 255:
                j, k = i * 3, 255 - al
                out[j] = min(255, out[j] + back[j] * k // 255)
                out[j + 1] = min(255, out[j + 1] + back[j + 1] * k // 255)
                out[j + 2] = min(255, out[j + 2] + back[j + 2] * k // 255)
        _shots[key] = bytes(out)
    return _shots[key]

def draw_hand(cv, x, y):
    """Your hand, at (x, y) of the safe area."""
    a = art()
    w, h, idx = a["hand"]
    for j in range(h):
        for i in range(w):
            v = idx[j * w + i]
            al = a["a"][v]
            px, py = X0 + x + i, y + j
            if al and X0 <= px <= X1 and 0 <= py < H:
                k = (py * W + px) * 3
                for c, t in enumerate("bgr"):
                    cv.px[k + c] = min(255, a[t][v] + cv.px[k + c] * (255 - al) // 255)

# ---------------------------------------------------------------- drawing
PINK, ROSE, CREAM, PLUM = (255, 110, 150), (232, 66, 112), (255, 246, 240), (78, 30, 58)
_hearts = {}

def heart(cv, cx, cy, size, color, a=1.0):
    """A smooth heart about `size` pixels wide, centred on (cx, cy)."""
    if size not in _hearts:
        r = size / 2.0
        cells = []
        for y in range(-int(r) - 1, int(r) + 2):
            for x in range(-int(r) - 1, int(r) + 2):
                n = 0
                for sy in (-0.33, 0.0, 0.33):
                    for sx in (-0.33, 0.0, 0.33):
                        u, v = (x + sx) / r * 1.18, -(y + sy) / r * 1.18 + 0.12
                        n += (u * u + v * v - 1) ** 3 - u * u * v ** 3 <= 0
                if n:
                    cells.append((x, y, n / 9.0))
        _hearts[size] = cells
    for x, y, v in _hearts[size]:
        if X0 <= cx + x <= X1:
            cv.blend(cx + x, cy + y, color, a * v)

HEART_SPOTS = (((31, 42, 9), (128, 22, 11), (124, 45, 7)), ((35, 35, 11), (130, 36, 7), (119, 10, 9)),
               ((29, 42, 7), (129, 28, 9), (41, 33, 7)))

def render(s):
    cv = Canvas()
    shot, row = picture(s["pic"], s["bg"]), PW * 3
    for y in range(H):
        i = (y * W + X0) * 3
        cv.px[i:i + row] = shot[y * row:(y + 1) * row]
    if s["hearts"] is not None:
        for x, y, size in HEART_SPOTS[s["hearts"]]:
            heart(cv, x, y, size + 2, (255, 255, 255), 0.85)
            heart(cv, x, y, size, ROSE)
    if s["hand"]:
        draw_hand(cv, 40 + s["hand"][0], -13 + s["hand"][1])
    # the affection meter, top left
    cv.rrect(22, 1, 27, 14, 5, (20, 12, 28), 0.66)
    heart(cv, 27, 6, 7, PINK)
    draw_text(cv, str(s["level"]), 33, 3, 1, LABEL)
    cv.rect(25, 12, 20, 1, (96, 66, 90))
    cv.rect(25, 12, 1 + s["frac"], 1, PINK)
    if s["plus"]:
        cv.rrect(22, 17, 20, 11, 5, ROSE)
        draw_text(cv, "+%d" % s["plus"], 26, 19, 1, LABEL)
    if s["ins"]:                                               # she is waiting: the key to press
        on = s["ins"] == 1
        cv.rrect(112, 2, 26, 13, 6, ROSE if on else CREAM)
        ctext(cv, "INS", 5, 1, CREAM if on else ROSE, 125)
    if s["zzz"]:
        for i in range(s["zzz"]):
            draw_text(cv, "Z", 113 + i * 8, 22 - i * 8, 1, (200, 200, 255))
    if s["text"]:
        h = 12 * len(s["text"]) + 2                            # as low as it goes: her face stays clear
        y = H - h
        cv.rrect(22, y - 1, 117, h + 2, 7, PINK)
        cv.rrect(23, y, 115, h, 6, CREAM)
        for i, item in enumerate(s["text"]):
            cjk_draw(cv, item, CX, y + 1 + i * 12 + (1 if item[0] == "S" else 0), PLUM)
    if s["dim"]:
        cv.px = bytearray(v * 2 // 5 for v in cv.px)
    return cv

# ---------------------------------------------------------------- sample screens, the store's animation, checks
def glyph_texts():
    """Every Chinese string the app can show (the sample screens' table also covers the checks)."""
    out = [(12, "0123456789")]
    for lines in LINES.values():
        out += [(12, zh.replace("{n}", "").replace("{d}", "")) for zh, _ in lines]
    return out

class Fake:
    """A fake timer, clock and key counter."""
    def __init__(self, hour=9, day=18):
        self.t, self.n = 1000.0, 0
        self.date = datetime.datetime(2026, 9, day, hour, 30)
    def mono(self):
        return self.t
    def count(self):
        return self.n
    def now(self):
        return self.date

def sample_app(f, text=None, saved=None, writes=None):
    def load(defaults):
        return dict(defaults, **(saved or {}))
    a = App(persist=False, count=f.count, mono=f.mono, now=f.now, rng=random.Random(5), load=load,
            save=(writes.append if writes is not None else None), text=text)
    if text is None:
        a.words.ready = True
    return a

SAMPLE = {"love": 130, "day": "2026-09-18", "keys": 420, "days": 12, "met": True}

def previews():
    text = cjk_table(CJK_GLYPHS)
    def app(hour):
        f = Fake(hour)
        a = sample_app(f, text, SAMPLE)
        a.greeted = True
        return f, a
    f, a = app(9)
    a.say("morning", 0)
    f.t += 5.0
    one = dict(a.snapshot(), pic="idle_c")
    f, a = app(18)
    a.ask("hug")
    two = a.snapshot()
    f, a = app(22)
    a.ask("pat")
    a.on_key("F16")
    f.t += 1.0
    three = a.snapshot()
    return [("1_morning.png", one), ("2_hug.png", two), ("3_pat.png", three)]

def demo():
    """Morning: she waves, asks for a hug and gets it, cheers the typing, asks for a kiss, then a head pat."""
    f = Fake(9)
    a = sample_app(f, cjk_table(CJK_GLYPHS), SAMPLE)
    a.greeted = True
    a.ask_at = a.chat_at = 1e9
    frames = []

    def shoot(n, pics=None):
        for i in range(n):
            s = a.snapshot()
            if pics:
                s = dict(s, pic=pics[i])
            frames.append(s)
            f.t += 1.0
    a.say("morning", 0)
    a.perform("wave", 3.0)
    shoot(3)
    shoot(2, ("talk_c", "idle_d"))
    a.ask("hug")
    shoot(3)
    a.on_key("F13")
    shoot(3)
    f.t += ACT_S                      # the hug ends, then the typing is noticed
    f.n += 600
    shoot(3)
    a.ask("kiss")
    shoot(3)
    a.on_key("F15")
    f.t += 1.0
    shoot(3)
    a.ask("pat")
    shoot(2)
    a.on_key("F16")
    shoot(4)
    a.perform("wink", 5.0)
    a.say("support", 19)
    shoot(2)
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("keys are chord-only", sorted(KEYS), [0x7C, 0x7D, 0x7E, 0x7F])
    check("F12 is not the quit key", QUIT_KEY, False)
    check("INS table", ins_table(KEYS, INS_KEYS),
          {"INS": "F13", "INS+1": "F14", "INS+2": "F15", "INS+3": "F16", "INS+ESC": "QUIT"})
    before = COUNT[0]
    for vk in (0x41, 0x20, 0x0D, 0x7C, 0x7D, 0x7E, 0x7F):
        watch_key(vk)
    check("three keys, three presses (chords are not typing)", COUNT[0] - before, 3)
    # ---- the pictures
    a = art()
    check("every frame has the right size", sorted(set(map(len, a["frames"].values()))), [PW * PH])
    f = Fake()
    app = sample_app(f, saved=SAMPLE)
    app.greeted = True
    used = set()
    for kind in ("ask_hug", "ask_kiss", "ask_pat", "hug", "kiss", "pat", "wave", "cheer", "care", "shy", "happy", "wink"):
        app.perform(kind, 100.0)
        for i in range(12):
            used.add(app.pose(f.t + i)[0])
    app.act = None
    for i in range(IDLE_STEP * len(YAWS) * 7):
        used.add(app.pose(f.t + i)[0])
    for k in range(len(YAWS)):
        f.t = 1000.0 + IDLE_STEP * k
        app.say("support", 0)
        used.update(app.pose(f.t + i)[0] for i in range(4))
    f.t, app.line = 1000.0, None
    app.asleep = True
    used.add(app.pose(f.t)[0])
    check("frames asked for exist", sorted(used - set(a["frames"])), [])
    check("no frame is left unused", sorted(set(a["frames"]) - used), [])
    # ---- every line fits its bubble, in Chinese and in English
    text = cjk_table(CJK_GLYPHS)
    words = Words(text)
    total, wide, chars, tall = 0, [], [], []
    for cat, lines in LINES.items():
        for zh, en in lines:
            total += 1
            zh, en = zh.replace("{n}", "50000").replace("{d}", "9999"), en.replace("{n}", "50000").replace("{d}", "9999")
            parts, eng = zh.split("\n"), en.split("\n")
            if len(parts) > (1 if cat in ONE_LINE else 2) or len(eng) != len(parts):
                tall.append(zh)
            for p in parts:
                if words(p, "", 12)[1] > 111 or cjk_wrap(p, 10) != [p]:
                    wide.append(p)
                chars += [c for c in p if c not in text.t["12"]]
            for p in eng:
                if smooth_width(p, 8) > 113:
                    wide.append(p)
                chars += [c for c in p if c not in GLYPHS]
    check("at least 100 lines", total >= 100, True)
    check("too wide", wide[:6], [])
    check("too many lines", tall[:6], [])
    check("characters without a glyph", sorted(set(chars)), [])
    def outside(sn):
        cv = render(sn)
        return any(any(cv.px[y * W * 3:(y * W + X0) * 3]) or any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3])
                   for y in range(H))
    wrong = []
    base = dict(pic="hug_2", bg="night", dim=False, level=99, frac=18, ins=1, hearts=1, hand=(5, 1), plus=8, zzz=3)
    for lines in LINES.values():
        for zh, en in lines:
            for item in ([words(p, "", 12) for p in zh.split("\n")], [("S", p, 12) for p in en.split("\n")]):
                cv = Canvas()
                for i, it in enumerate(item):
                    cjk_draw(cv, it, CX, 20 + 13 * i, LABEL)
                lit = [x for x in range(W) if any(cv.px[(y * W + x) * 3] for y in range(H))]
                if not lit or lit[0] < 24 or lit[-1] > 136:
                    wrong.append(zh)
    check("text stays inside the bubble", wrong[:6], [])
    check("inside the safe area", [p for p in ("idle_a", "hugask_2", "wave_2")
                                   if outside(dict(base, pic=p, text=[words("抱緊緊！", "", 12)]))], [])
    # ---- her day with a player
    f, writes = Fake(), []
    app = sample_app(f, writes=writes)
    s = app.snapshot()
    check("first meeting: she introduces herself", (app.line[0][0], app.act[0]), (LINES["intro"][0][0], "wave"))
    seen = [app.line[0][0]]
    for _ in range(300):
        f.t += 0.1; app.snapshot()
        if app.line and app.line[0][0] != seen[-1]:
            seen.append(app.line[0][0])
    check("and says how to play", seen[1:3], [LINES["intro"][1][0], LINES["intro"][2][0]])
    f.t = 1000.0 + FIRST_ASK_S + 1
    app.act = app.line = None
    app.queue = []
    s = app.snapshot()
    kind = app.asking()
    check("then she asks for something", (kind in ASKS, s["ins"] > 0, len(s["text"])), (True, True, 1))
    love = app.d["love"]
    app.on_key("F13")
    check("INS gives it, with a bonus", (app.act[0], app.d["love"] - love), (kind, GAIN[kind] + BONUS))
    love = app.d["love"]
    app.on_key("F14")
    app.on_key("F14")
    check("hugging twice counts less the second time", app.d["love"] - love,
          (1 if kind == "hug" else GAIN["hug"]) + 1)
    for key, what in (("F14", "hug"), ("F15", "kiss"), ("F16", "pat")):
        app.on_key(key)
        check("INS chord " + what, app.act[0], what)
    check("totals", (app.d["hugs"] >= 3, app.d["kisses"] >= 1, app.d["pats"] >= 1), (True, True, True))
    f.t += ACT_S + 10
    app.act = app.line = None
    app.queue = []
    app.on_key("F13")
    check("INS otherwise waves back", app.act[0], "wave")
    f.t += 10
    app.ask("kiss")
    love = app.d["love"]
    f.t += ASK_S + 0.5
    app.snapshot()
    check("ignoring her costs nothing", (app.asking(), app.d["love"] >= love, app.act[0]), (None, True, "happy"))
    check("and she says it is fine", app.line[0][0] in [zh for zh, _ in LINES["later"]], True)
    app.ask("kiss")
    app.on_key("F16")
    check("something else than asked is welcome too", (app.act[0], app.asking()), ("pat", None))
    # typing
    f.t += 30
    app.act = app.line = None
    app.queue, app.d["keys"] = [], 990
    f.n += 15; app.snapshot()
    check("a milestone is cheered", (app.act[0], "1000" in app.line[0][0]), ("cheer", True))
    app.act = app.line = None
    app.ask_at = app.chat_at = 1e9
    app.streak_at = app.mono() - REST_AFTER
    app.typed_at = app.mono() - 1
    f.n += 1; app.snapshot()
    check("after long typing she suggests a rest", (app.act[0], app.line[0][0] in [z for z, _ in LINES["rest"]]), ("care", True))
    # dozing and coming back
    app.act = None
    f.t += SLEEP_AFTER + 1
    s = app.snapshot()
    check("dozes when away", (s["pic"], s["dim"], s["text"], s["zzz"] > 0), ("sleep", True, [], True))
    f.n += 1
    s = app.snapshot()
    check("welcomes you back", (s["dim"], app.line[0][0] in [z for z, _ in LINES["comeback"]]), (False, True))
    f.t += SLEEP_AFTER + 20
    app.snapshot(); app.snapshot()
    app.on_key("F14")
    check("a hug wakes her", (app.asleep, app.act[0]), (False, "hug"))
    # days, saving
    love, days = app.d["love"], app.d["days"]
    f.date += datetime.timedelta(days=1)
    f.t += 30; app.snapshot()
    check("a new day together", (app.d["days"] - days, app.d["love"] - love >= 5, app.d["keys"]), (1, True, 0))
    writes.clear()
    app.saved_at, app.dirty = app.mono(), False
    for _ in range(int(SAVE_EVERY * 3 * 10)):
        f.t += 0.1; f.n += 1; app.snapshot()
    check("writes are throttled", len(writes) in (2, 3), True)
    app.stop()
    check("saved on exit", (writes[-1]["love"], writes[-1]["keys"]), (app.d["love"], app.d["keys"]))
    check("only counts are saved", sorted(writes[-1]), sorted(DEFAULTS))
    f.date -= datetime.timedelta(days=1)
    love, days = app.d["love"], app.d["days"]
    app.snapshot()
    check("the clock set back a day is not a new day", (app.d["days"], app.d["love"]), (days, love))
    f.date += datetime.timedelta(days=1)
    app.snapshot()
    check("nor is putting it right again", (app.d["days"], app.d["love"]), (days, love))
    f = Fake()
    app = sample_app(f, saved=SAMPLE)
    app.greeted, app.ask_at, app.chat_at = True, 1e9, 1e9
    f.t += SLEEP_AFTER + 1
    app.snapshot()
    f.date += datetime.timedelta(days=2)
    s = app.snapshot()
    check("a new day while she dozes is silent", (app.asleep, s["text"], s["plus"]), (True, [], 0))
    f.n += 1
    app.snapshot()
    f.t += LINE_S[1] + 1
    app.snapshot()
    check("and told after welcoming you back", app.line[0][0] in [z.format(d=13) for z, _ in LINES["newday"]], True)
    app.ask("hug")
    app.d["keys"] = 499
    f.n += 2; app.snapshot()
    check("a milestone does not interrupt her question", (app.asking(), app.milestone), ("hug", 500))
    app.act = app.line = None
    f.t += 1; f.n += 1; app.snapshot()
    check("and is cheered afterwards", (app.act[0], "500" in app.line[0][0]), ("cheer", True))
    app = sample_app(Fake())
    app.snapshot()
    app.on_key("F14")
    check("a hug during the introduction keeps how to play", [q[0] for q in app.queue], [z for z, _ in LINES["intro"][1:]])
    app = sample_app(Fake())
    for cat, lines in LINES.items():
        got = [app.pick(cat) for _ in range(200)]
        gap = min((j - i for i in range(200) for j in [next((k for k in range(i + 1, 200) if got[k] == got[i]), None)]
                   if j is not None), default=200)
        check("no quick repeats in " + cat, gap > len(lines) - max(2, len(lines) // 4), True)
    b = sample_app(Fake(), saved={"love": 10 ** 400, "days": 10 ** 30, "day": "soon", "keys": -1})
    b.snapshot()
    check("absurd numbers in a save", (b.d["love"], b.d["days"], level_of(b.d["love"])[0]), (10 ** 6, 9999, 99))
    def broken(_):
        raise RecursionError
    check("an unreadable save", App(persist=False, load=broken, mono=Fake().mono).d, DEFAULTS)
    b = sample_app(Fake(), saved={"love": -5, "day": 3, "keys": "x"})
    check("a damaged save", (b.d["love"], b.d["day"], b.d["keys"]), (0, "", 0))
    check("levels", [level_of(v)[0] for v in (0, 15, 16, 39, 40, 10 ** 9)], [1, 1, 2, 2, 3, 99])
    # ---- the picture changes at most once a second when nothing happens
    f = Fake(23)
    app = sample_app(f, saved=SAMPLE)
    app.greeted, app.ask_at = True, 1e9
    last, changes = None, {}
    for i in range(1200):
        f.t = 1000.0 + i * 0.1 + 0.001
        s = app.snapshot()
        if s != last:
            changes[int(f.t)] = changes.get(int(f.t), 0) + 1
            last = s
    check("at most once a second", max(changes.values()), 1)
    check("night backdrop and night talk", (backdrop(23), day_part(23), backdrop(9), day_part(12)),
          ("night", "night", "dawn", "noon"))
    for name, sn in previews():
        check("preview " + name + " inside the safe area", outside(sn), False)
    frames = demo()
    check("demo length", 16 <= len(frames) <= 32, True)
    check("the demo tells the whole story", [k for k in ("wave", "hugask", "hug_", "cheer", "kissask", "kiss_", "patask", "pat_")
                                             if not any(s["pic"].startswith(k) for s in frames)], [])
    print("sweetgf sim:", "ok" if ok else "FAILED")
    return ok

# ---------------------------------------------------------------- embedded data
# glyphs of every line (WenQuanYi Zen Hei, anti-aliased) for the previews, demo and checks: tools/appkit/glyphs.py
CJK_GLYPHS = (
    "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"
)

# the rendered frames: python3 apps_src/sweetgf/render3d.py --write
PICS = (
    "{Wp48S^xk9=GL@E0stWa8~^|S5YJf5<X8sp|6Kq*h>GGjD5nBy%RXm;nqEBSH`XB_8gLfcI%rI`zR_Q3XNA950Q-P7$}7ot2Wtdk$Lj9nVv>CX=42m<pV=(Q"
    "Y1t_)8iN+#i>t=3XZ8`*#f^n6RN+Lx1mk=!ZvSDkR|v33t}-OQq&CND$q;i_QgDhOzv!ZST6Op<V_t*;S1LMQz${|Ygm=BYFw9kC!;vo|<b0?%f$j3X?t)P7"
    "-OHHbVD1i9=W;^||7jyJTI7%(cT$#fS$^c%XJgBU06@MAo+(iz$Cvy6b2uHT@9`}=Dw3Jb-GIAYly!iaNEny<gNnGS#Ck5}b0^VcuM*dqtD3y=Hdn(foE}(-"
    "pqB9^Xl5jH2g*kbYHs+tsoN%F#UqQ^PD)~!z|2fp9K(E5UHH?bzTJ3f^vuKL$y4TY@*bG3rkMI=>1*YAJRN3BCj4`bwHa?hU3(WN@ThOgS8t<-r8OEqP!>~("
    "XPL5otd^XgbF01MB?=j!d>*c8X_VO-@aOQaPoUBx9T@$`gJ9fT@npPTus5B7Kc?mj)_CYTbd8FOrzu~o)W~jZP56uq9ncY5Js3wT-wD}GQ1B!Y)RF2mUasJy"
    "l^l3b8F$qOn|U@uHNw?{>hhNAnv!J{{F4ylxJEt2_hJcVFqbQi?}mLDeoUJ9v@TK$vaE}tm7o)MWE;P-sT}VR)FH11d`)J5A@+mzU*K8(bqJJZeS7qAo_(;u"
    "->s54D)}w&kM!F>E0%+TC-&J_75Vry@6!?G?JsW-ZodSxv?Kk53z5C#ok=U*-^doy#(Zs$ArRV)^|q@-Z!i8C^`*@kx*xuBP9}-km*L({(xX{)>g0Kyk|l1%"
    "%GRnlJ`-`tWEa}Sd}LZEoR%F7mI?#ID;$gWX_kxuK;xVaI>6_DN<<qtDA=K?57UnjX?wpP4(TGI`Qo*agdCN~<l>pSR3x6J;Bi552r-hbwU9$K|H$^VXkOXA"
    "(I{e;ob-Bi+Bi4KO|*1r%<2}ujd@+;Gn=AM=-4jmqv(9zp4x+1Pe_?T4Iu?vz^1<+792!O?&S2}pT&$Xhl(xPbpEdqrlZ84WO+PRL+-xM*?mN0`nt{lb91=Q"
    "T9M?`z$qD`vE%inl%Q>ZM!SAzR4G7LpfDrW?&475hQReQuPVoILA<PpaXn3nzwOiQn*DI8t0=xx;qPH{uEVFAlapZ^rf0kK2CgJ}NRD$e(=M*VjkotCQrsL5"
    "rE2VLIj6W>+NH^OE;*=VUT*28Uy3QBbSLubF8@((35bIani0+oIGi{y?UPVd3%@n`-MLMkm{I%IAu@Jc7jz_$P)KC<hw3&I%YwRf(g5`l@~7x4YYRe2W#6Nv"
    "I66t?mXR)z-j4e=Tn=6+p>tPofOf!P{Q5yWUysf4;`C`SqP3^Pxw^{U<mQiyc^G*I{(p7{ipmIQQVR$yj?UF_Ni2gx=0^rpTREflTh(R&sV$JhE+YLB%_x(l"
    "hw6H(V0&Hl$&x5w=Hld5k{UAdYkO07@&~lFCZ%3`3fgOuioQZ3HiSR$8yU|Y#-;a!Qo^E-)VkN33g2)dk2{xjCo6v@SF(r(O(7zqLZc7v66Q55GAA~Wt`=)k"
    "Ab_E;{5@5_DwzLF^lZRh8UEy0oi&Z!3ByEI5IPrlLe%4jn}|ja>w>39@#x5po7Lf3<e8Z2DPZJqOO=amZn00?Au_WNN8?CGh<k8%Uc+QRz>e@+DKN~?IJ13$"
    "!wn@z%UQ>YF`KLns`F+c^*?F)U_yAuGjBRf{J#8@GZ7`|y;`507aaA4M`_)G#qxC?@T<cdf86?p)b0<i3Ghcx<I%62p&^(=6SDib9Ap@4hq{X;x^SDGbal`D"
    "?dXD*MnteR>}G<`!YIOkp60EBb`w(=yOlVcF^b|zLpo>GQx54LCTH(P)apZvpcQr~noNL-{LJsMMMd)1Vof+#_uKKd<PWIAVckume3Z(G7x%p}o}_o!4}v=A"
    "&M%TV>v!L9#5*F`bmtAAsE72I*$^ncIdQlaaTS1t{Lnrbpkh~d9!Y&aOS2XU#b#Cdyz;|)a<ERaJ}tOTp2pdn?Bs{cMLTa9k+TWHSmW?2rcVPWnI8$W3>^;k"
    "9WRMuq8i#32_mWn_lvl5FCurqn#bKyL1~Td!>-)kW)yf<(wH<tX&&WdR?<ZN9XhAGwao)unbHJZue}4_mOYqBkTUNIAKKKTTe@dW(?WZ=B=HTMvAYPQ@}Q?c"
    "LY+)2%Sl(a5DCe5+@Z$fp{hxJpI<O}x3hQ->5zP1iv8LakL&b&{S_#J(~M(G3e9TNyxM_8wT^StP}ST65L@$qq&WrC4+pJeTs(LZ*hAUUOZu8Bel$lH>z?LA"
    "8Rz_U*F!r8_mjf0Z>*@nxz*r7Y&2_MQwBGGfBBH(=^^mOh8%YRP~37GWL*{MZJ8B;*vq(XA-hWN$q0(zqN+XW=I0xt0W6EimSw+sxFZQ?0T8&cE*+fH`(zGN"
    "<&&62c^=!w?M;aBfCECf8n}mDA<Ht8@UVcbGHLH82PUc!=CW@846vTB6>ekU`+VkraWhszHrGS4`M@J^mWe(F6?|_Kes6SJaj<fW9Lse0afjYBZedM<IIaMg"
    "2H?2n&$lX^xfo2%KsfN7Qhj1Ywk4?cJhapQ!q0%Q0EB_zsxaF^K|hc`0`vZ8$PEFWS}WrS#gaJpi&pVigT^yi=!K>eLgDV@@dgmITGgJ{L%=8V#^#WFlH+wk"
    "shEieMADmJ3wI<HZyQl0Ru(_t3~yqKxrw$wT|oOqHMw-WF%Be7X#0cN8sZ!WwI`b4TVGU&n1kGyx?wjUmxfvtT0dAEPzaz6dEHH&4S=qYjrPKhW#qhB?LYOK"
    "mvy(#xuX^`mhU=6M#$?`cc>ze?^k=O^@Hf+0cyA6h;>}LQd=eNX}e`qec0@>r{W?>dHj@Ow4+KjHv=t_%uXGYl4f~@!wnsxQBybcrO35mW1j6Cw*8;>Ds&K#"
    "4{)Yil87E2bz+a|=1r?3<GgPw)O*E+(U@O{5&uCpjNRZw*j857R4st>wS_@OsSe&4j2@_~s_B%CW}me{;|W4@=<rky?zdGo)Dl>!aw&2AHV;KmTNzzIo4O%N"
    "4^@b378ZN))FUQIL%B;<;eym69{^$0{;Iw!*AEHrMl;{*M-57JY6>t7u>%dJ^NveA<c?*T3}&G^q{5kgR)vqR>}=6<!8t3uHd4_;<#w_(L5v1fHoaDCT?&^`"
    "5^eV;=wZ49kxw;ZYXw&}*Pl`~<;cz()bkN{evjTG&rA!LecyaNEREkNb80V*?s*8nl+F$HGLj!Q;X0ftq?!>3bmwSK?Q~F$))sBFjO}cKHwkJ2OxQDJWTl(S"
    "v{k{pL(rX@TLJ|ovfAhd<*=5_wD$hwDjyp&OhKk7SDd+6VqysKw-RMzIaSt1(*4x^3`&^NIr3zyNx9@ec&*%xlA5rzLGTrGQjRXKT3MJnO|QLYs6|+={t)TZ"
    "r+;B2upS~u51S76wpz0j`D29+g`%z->|2|l7r3yrFKV?YoIixyfh*F=la|=~bkIA8{(_X{QRVyZF{Tj8_<aF)G9Yp`5G;V*<x>S}>dwBiIfg$UBnhLvoI{17"
    "iDFV3x^T{hJq@JOQQ6TVZEl(w3|Bjoy~o*$(~wublzSk)O^>VgiG4X_9Cy*YcpmQw-DuI8DgyB`1htw;Ea<+hXxJi&Z{|`C_=DtH@^lO_&oiSX&c$@m8+G|-"
    "_bYoB`7K1*LVm9c|KAIMR|3gY+aq9tEcTr6J<M>#G9y*K<k4^$TUlzqPY@=dGiE0RJlEbPm_D_jKThm@0vut^7~v!>$Ss<QkyKAzhX-S^?HT|})SbzrW2{Kl"
    "!DVOPx0Mky*s8MIs>(K1TBp3rKwlsOUL1gzJ>|xI7%ZS3JDmHa>}_A=^9M#l3V!DklHN|1H4ky5KY_e*RP<iz<DERzV(=%bM%z!*dr5^XN!_ITo+&%W+A)2_"
    "mM_ir<!!Bm(gihY^XhwyofNaf$B4Vd#NK6G<-u0~&1oekB3#lQ<Wb*j@+wNPp)E;5q|bNWN-~6S6NIYB(4pa0%MQz}SxFKT=%oXhZzMiUY0;Nb@LvjOh%x)X"
    "RN|-Iuz``@XJs5G^ecL}^GDhn^l|EpfQj01W78j~fk;KZT3fcxM>s8<IBo&&E;r~MT&#-)1XN2RXW1yBXc=jtadzLrZLiw5N&dyqfM@Hoy%a~@Zh;2;C1*pq"
    "JsldWv8cxvt_{-3S(2uxRQHwO?U<vZP<-{}+@?=H-qo3`D^v<<BP{Pm5S5IJ9s`eyql7}0uC&)@>QWMmntZ9G7LPKR3zO(iO2@f3s|lth-99j`70kF;V#?yt"
    "_k5(1SX7OI3RCirZ;h8HBe#$A*-=tcehdu2Zu!hBelg+Mok>X%saS9Z9%PG$UYOgYs0MfV#56g+CEL3y?f3b8S*fp5R8J%LKk>1Sz$`E!-vk}}cQv`BG1xJh"
    "W-P6^+#qf$euue#+A!m2I1*ytZb<zNuStp8r?Z$FSFFb=SL#(;ijg(A{VY{K@w%@+6Qjm`<`2EgnkiSF(RXaUfyB1L@UIG+v>Fsd_W}g~8Dq}TgTiAkRbVKD"
    "vbe-k&o8J^sE(jmF?)a@DcFbMgaJD45%B^YdBvgxK+V9%C<`qY>2*6yvqbN2X{9gEv;1dWztWGLhy8-V1%;vls5J};^$>&o(5aJx;ar02>sxE|bz2dpH<S|B"
    "Z&x`Y%=x6C9XT$~*5wZ|p;P)4yF#7XX0;FRoYBHD0w1H`gVw{+1}VNUG(teXkyKjFkQUe<a<b1Qjj_&;Krd6hLZuTUcD|{@Q|U;tiYmmBiq~ovK`VvUs^;>+"
    "9WPV>s=)gG1#rajZA$rSv<<%95XaeU_Don4I36rSxC?ES(0s%${P1W-$dZwFDWXYN0!ow-1)i)-0njV6V(KY3*A+>E;Q47d02`EL3=53usvdL>^M)-(J8V%l"
    "URt&$zoGH>32r5K{?F+US}*Wzp7`a0AszGsS9}A}cC%zc_Wcvqf9UDR&5=p%$}s($jpvSt0CPw@Jn4)B!#+bTZMFye?_C~zS*OR?g$EG_!FG?dM%%I}9OX~E"
    "!LByCXUnmEjQ*{>YcWe)GNKaan6KGBAy$?7d;Y0BsCJ8{7r;5iyR-O$>y;EF8qBzsu#^^Z&Ns<61$v6Uxnyq9cgQA<7Wz++kiwy6eTZu82bF^Ut6X4Dx8ksJ"
    "wtwAcmQaTsEuY!=$zouPW-Pmq4ZTl9_Y2`wrtmjNX`W%R=m{W1ZBd06dP7ePY=X2a=?ov7KWi8i4j^Mxc*7#ooPaw=m(N#5<n3-6SKmfw@XhiK@dNl0q9qnM"
    ";s;x@TGCxN9VqOT$U966MEg01*A;{ZM6c*O=i9##X;*`2CaoM)C30h0=ls-D?9-TPC^GE?FJZ&v?J%SoWwUYGp-=+D*+5tP{$4QFF~yJ>LX4b}<r4;*WWWwR"
    "KbY2iuuvkjdndT7Fw*&=G7M1ZFXnW=OP(rqv^5kRO2Pnvo#~W2X!yW?Rdc1G5MAgx(O6V!_SpNK|2oH3w;Td3yBfwktiR}ho}i74Z>Y9e2}=Nd4@1pM;;BYs"
    "tJ+0m;8h~rgy&kcl(321HaNyNm1|~_t8F-ezyRyHAG996pE6$v7opSoXPp+_7W=o+x~i&a%S09CZgLbv>M?5dsTDw<Z*EA3vC_IZ$-mewvz%Ph0Ooj+cl-kv"
    "gk&aT81lQ5+Q%JHZ<;_%HcAGq>MouQ>^`-dULXVzqX>vSwVKi{N19{c+_HBzTn6|fIgzwf3=L-k67W<wbCeOVmRx&LRsZqOboWp{Q$HJub-j^AS4ULSX)rJS"
    "C_aF9UYc(0pQ7V(ejbyG{kt*Qmx*619r|*hW6ltJ%6#9Suf7U~uWR9fhwr>q`aFDa|AuC9jI=&e&<{Y#dSQy?8Ci)*1-chgxNe&)*^c`bvI(};lKbB~W(PTR"
    "cU}efVtk_x4aeqV=gQf=X09(H#n|B#qwp>~Pp$SA2Yn*j_rt1I6<m(^xL<pb5EH=^sx`78d0+kUgUi!If?NApU)bUx(uWl1|D&+=IIsmu`C#ERZk!|wTjU~~"
    "o6ZR)(2HXc0wAlb`K3>_K0JTb;4R8mU2?QyE!)gB7e?GvB=&$=gz9@p%o+5a;!BV;Px8bo_}>uNLxlS(wNjZ<gtu#UM8Y(vbGqr>6ZyxQio|IE>7*^Rr?~>D"
    "ApC8O{nBM5jb`%vRg`@NjV#6C<*+?Y>JMJrWe2VvvkO(!!QiDtp%8#wKcpNW+S?DExg_+(Ux`3ck$N64ox!712aW|0OL|=@jr@8gA<jjBmY!Eey0x12pMVv="
    ">rGecPA^l3NNAXV;>C)Yb}hI3u_goX);oK1Yi%T2bq-a%QkMw{C0xaoeiSV!>@^-WLdh%i3t34Xf*t<D-IWe4f^ZmI6M~EqOkNW@v7PC2>B~O7cErJ0=qk(N"
    "QH7nOYVG(~p0<8}5{Va;G10BkYZdNC{!35P%Wsl(TpnNsTt-rdP>|$!Q68qcfbEkgdsmwGJuohM529Y?Nd}(u4W^Yor62fG`bng`SUdS{CaUHzfisVu><vxx"
    "vnqTA(tuds&OFW7q={9xo7tFXfszUJv4(=-bX(L<xmZZ(ub)~e_iS}6Q}5%6Gi5b=_g>BwHg$~5ax37Ff}+mQGw?n%Jf<_cv_J7jXL#Oo3dQ{ZaX#=xjAn=k"
    "E7dev0RkEG)z75Zz}NxBp)5Jj1zo}EGidrs%V{v@fo1Dcd!odkHT4Nl1oT~+%Y%COjfH$s_T|j~Oq`m=;90^qI|r!lDlouTC9l6vdltv4wb${DRAM+ADbJbz"
    "(cAtC?Ku%a$dp+=gSs^h`@)HQPkSfFBAHZ(KqfR*otGTHb6o=smt)bBb>7&)Ev_;2>xvJZO)geV)q5rtjpc916UpQbnvS+)U>v&O3Yd5<*VV&jsNHN!s15pN"
    "`^YYGVyz?q1ltzzhtY@!|F_LI1|3z?GqR-%?8gvswyWeDY>IkC5+{6?SYo;UCG9QCXWI?Ue4AEjqo4!!C=TxWlxlA1Vp$_;x3y>7CWxxPKsVnOQHwxB>YE0|"
    "7Az<teGc(bN5^W)T3|~r`9WZ@48uSyEiO};kpLsPqRczhoKEvHUjn3?Xhses-#W@ZEUF%r!vJMhvQEuADK!&gz%f?*7{5X-4fG{`wqag3Lm6$1c@!ezn$t!%"
    "P=IevGUcEn5#fdLRXRhDot#DrD|<%fm?PjP9N0Gku6BL*z@N8qLF~gxupT|V;tb5Wh!ImZ#^NKx)R(Bl{)$ZI$!r4s&dGP_^exL2U$h9dT%_bPOs$iQOwOM*"
    "ZA%i{e7}AnPkRg>%{2`(oKCm~xG|NcBULUdJwlEjA)d>-@*jh<05plV<!WA`whvf81Eq{f?MZ{0BhyljwVQDaRL%f?%Of?>xGkBA+chCM0|)?NL2Y*}usrSn"
    "aPSR-8OwY-J9NFKXzDgyQs`LCnkJvJ%vDrpAqH{t^!!I5-YTYMkbIN+aktemkp=XRAyG>G=N#D%t*7#%lipl(bKItr#64W*$vQWq5s@lg>6xq>k{e>q-G#%7"
    "^dE_Qa|2%i;%sntJYt33R=6y;WtQLu)UKZCx4!@v%mQZd5^N?+W$z3j>!fAb9uKr#f%C(Wh9B^h5wB9cStIi1#KCIS{*co*II3+p$);dUO^pX%V=H+RM_s}n"
    "GIJJ_CK5%TQNa`KXs*T><_tfB4Upj|!0@8NZvEJ4GHfqfwl!U**?y0f^nQ(pE2vgUA~0wlHEKObN*Rlu^KYp{$5NxRShS;Q^`-2x%;%j)195lhO7P9dNV8g%"
    "uh1dckhW_z9HBf{IaPX~50MgW0i4wyj0Upyk*mD&(%WsU7uCMP=xL*-*)k`sMZ~P@b-288Y=eU9*v@EZ19M-_f-ayeVe}PN;y$JIC_}|&*IivYnF)q+b0E*E"
    "t>0!;xu97@e=P=NMQC^-jo<9M>LF|)Lxb3J<kW?0k@(DE6YrIlH1`kcB3Vq>refhL^J*5!s7*Tdx2VidMV#A=W%(TIhUnqf7$Yfa3G`{EOM@VUJn6qZKy6*|"
    "YdMIR@<P5GHG5>a?{J`!V;X@bkMfz{V!I*i>eDh_?<jn5&l-{trM93uTI3hFjI^^~TBDu5kizgrdXVaAU=@p)Cw4jd|65F-*H=5%vroqQLiW-B7flmut66~p"
    "EAurj&-kWR0q>+lU5^@s{0IYHs4Rdjeiw<0!5F{)qgMpKoZdH$e>EXifZu<kS?m{e!TNQtQ39JmtTAqg1j=Jm4N9MWe0Nz#Yfm?5Q@cACI2*KnF=I?1&XOm_"
    "?m)u5gPdP1EzRe&Nxeno3a7xk>+96r#nVW>)@=<FcALV-r>DF&|B|RFQ>|6z<81BNCu#brt{SprN9;|proryhI04_LPESg26N?gBV@eR7@w@5bcGZF$ExDq%"
    "UXpoS5)|&uGc|5O>@c7X0{Y6icb*AAW!ic8?c4t5=&Xdq1PXyk$qm3sB`*9MO=?)SJ*Z0_t&P@{8iYFB1P8P10<7aO$IjKDXR}{q2OlJfkg>M(^mK50szAq6"
    "z_+V!3)m~vhR6jIEN*rX)(MF+JJ5TJY|eAxcP+6*+6uAMmv4`(r#**>jFWjJ<HIL4oi90WG>{AtP8l?mvW_U;agV>QOK60n<X>S=;9SF8(Sa?t8U^y!wmWEu"
    "5`nWgRu&`VVhiO`c{<$n+yDB36?ES_hqQngR0K1<hBX7V;c+w&9!<Ni`O~3*5h!W47#ve5k#!q@EMFEDz1Z!`;?dNa0S>D90@{a>S(FMMnSfB>*O>hd1F*;v"
    "8=ac@7V^;1`~b(ZfmBoP)-qi-6DP~WIHQzb1I|$D-YDI7%UeP`S4`(+&-}!Wi6{VyRl1lHW2p$fq~3X>BW@ZhY6y7)B@I=dvkC#}Y$$xt-il(Otxy75H}fFB"
    "WJp+9*j`2X1SkK-Ec#>$LsOmd7q(ADyO3$wB(C!l5klNQD6Lj7C0}Yn<_06$0`&3sNn0;;&E8D2hf_nbRF@3GT2~-fU{x~{XQ{K&Vi}yKqt)Qsv~30$k$0FW"
    ")3!C9s<V8|AZ@vlgt<zt17Z@t?=G&<ZqrKDf1^}QsL&g^tqgE#>X%%S1dU^^{MozGl(rQXumez*bFT|ix8e$W6OE~!k%!I)LO`I3Wk0Sp-BB-DE1I@c!JobD"
    "4y~V}r_3C9BJ932?nX;2ZKVPurCb3<W0>7|9Yd4J+`;tV?gYMTgCcop$*lxL^U_bHeH11-0l21EpyoM**qD2s_KqR^)LYx7n%{H8(evBeU^*K|uM!o?7CjU7"
    "+Q12)B~El^);<obP-+&``tdhq%dmuJjMCbdbH6y3$6g%hx~1+@a|~?#3_;?yn2M_7=K{PI!ErVxIjmJWSpn~S_4W*2`xcDDTc=C*Uy0Nzx}F=wBt+p$mj-GG"
    "-Qf$)E>KcWm=wm#4VRpuCK2*q6t0S<k^DOZJB!0=QT_rMs2k(py^-wN5TNtnGZk>zz<Zig`!V_~X^qB%Nab}R@Rz~)xg5uLGjZtM7d|phOtZ9%2gd7b<iKz~"
    "WpCPS?@TO?451=Ab#SznuCAz`DRe&FBBvARKez16cphx41x2Z*|G-G^iKPiU=BC4enRB?0D+R};E-%zW3?nm1seKNY-?I!kuGcCeZys;S@zWEK6JfPZ<7!xD"
    "Pn#Ia*)nj#Y^ebF>)VatW1)t&Xkpf+P6t5V`B7^Fz?b*lN0O%OYqO~5l*%iEb$e&$Z_ba>IjqED2>Opxs{X~OiX1pxgP=A$u;zZ?DOXl~ToCA)+YRR5W<EhN"
    "n98gywn>G1SRkCyOt<s2{$#cNqI@uPB`gK>Sf$!}unP=A?m;Pnt?v8Mav3}P)IP#D_sy+`F6k=nIaLY*K&tms6XaKU<L)aI`=N*&Jzt)+0TDn-mFV7hd4GNZ"
    "1~bnM<rNwZ<J7{df!e-+(msnkK9|E>&K|yf)jM?Y;=NP_Fl?;gST+<*=r{p#cMKVo75GK)+liY{nQLvO&7oOCzl&tjFXFAyUBqlRpH=}Wuq3DV7GqbeHey-M"
    "=fEgXIdY>v+sqe}y9Et>HA)qDOK(*LY+y;kAu#h#&uy;MJo@1~%a_Xt0)RXxo-hw@YQTTnet2PZGNFGJd1<FCbMt_f&$#ius8GIfO=<Dm`4*T|t<45YkcAqD"
    "jl-r^k?s)Sb@zI_GZ9}1@3UhEE!%qVKiTuIg(2^EHDBD=CaWBus(^Cz79=$(2q@$BtbkP8^z~(qQCbVruw?1R*6WG+WT=N=SRBix?aAZUh|719IiByYck%lL"
    "MFxkz9Dk@>AK7M9m%#5Fjxs4D^5WJ13wuS*yKPhTe^AUJ5_XbZv04g7eou1;;FLwI1u=(-yM;0{T`SmtP^;eQ$<mG4$7>ge9r>SaMKT$wA3UqhG8A7+0%A$7"
    "6paPF%TSqQ>pW&ZKl{w4row3;fZMYA`sG_)*@hitrl^TCk_`nKn64FQFbE*q#)$c>xZ^O7$9zHQc<G2IV&8r<KZ$ptR^L|>@Q$M}cLGO{Unyda2z41n(qXsq"
    "$};B7j9bg-QNMu2WMi7`9s-%cWE@Ehs5qpH*NPMy!96e270H<fQtiagr$;Y*VSZFILOsO-TceS@4m(!WrfxL4fcQ|{z@Pn)@M^=;anyJtE*6w9qYhjRmUCpp"
    "{UcP(C=SRDpt&Gqw0|%(nA14AaBfi4cK(r7&@vYjT%F^dojFpikchcd(MjlU%LXv!w~%NT8|~{d*ZtAj*ZzJNHf5BWf3-$$$_@>RaxAjkhOpLf4KZk!IH=pT"
    "94N3qtW8YZD#_^q9BV|Kr_<M<h9lB$rjVOj5@Qtd-mzUnW+N*>5W`J-vkca6g=p4T;)c-l#L{qcm))ubVcYDI={!_?x+bHtD+937>#sl`XF|d71AC=;+63Ce"
    "))^3gLNH<-Gr2vfEiRv|ohRu|onFVcPiV@N<dy(oD=32v@RwkNuDUGtnV(9cBjaH(u1V+rzra)xFJ*H9dsK<EYesGKtpOE2KCHdL^XgP=XQ-&jHwe%pPvnfX"
    "J43|%pideKlPswPLYW^j;Yh882}^s<R;p1^S2I5)(|tKM4CCJ+LiV(N?gLvQM6-6xzwQSb8;Oh?29)9Z5YVVuMxrJz&7rx^XtEJj4KYA05xA9~MW6jDC-=0j"
    "O(E^|agsN&)<<>kvr0D@G!Te|j}S)!56R~sy9F=8dC>b74%WBHrN@M}g#oWGiswyc@JyAjpz+Z#?uPt{^ZSqd)SLNbY#z2Wxy)DkSy-@ZMA6WAMuBUkFhIi<"
    "^KDq+2KCL^Q^;{8xk1F*8&oq6j;o5Y!+ajP){;gj*X7CUy_+a`8CEz1Ox_Zmv&0*@Uv%(PjE(FDVtW(I?=tXtP#x?tU06N$>qYhmS*$n4!4d&#JgbMIhh8#@"
    "wsV`s#*oz}J?CKm53{sW?JSsnumKv_;EUqD_z!)c8Y}(J)glTJ__B3dFm!9poSG?|a8@^dyMKO}&Jl(@tJy0Ij87IT`wS9Hh_<*jw_%ck(dWN6$8J-&;iB^s"
    "h;C|w{k-E>e5Haw%CW12=q&W1d<jrBc?~N}0yYdXPibhLz{TqB0atIk{<cJuP=@LRjU&wp58T@e0{j!H6vab1K8KR>!rQ>l?wpxg&kp|kS9$LBvbTkrr6iCT"
    "87b*4mLl#1D-efzVxYjA%pc02(MR1-NPt(?fuO=>13v{3ERAcvS4kF^4~9CWP&?C4t=bpK;Vu%fEP^Lt%s3%ndlG~oN-nmD;USh=Iv|KQiT5p!90XSInz`Q*"
    "#A&G%#e_?ZNjdb2rx8x?a<|}iVPeL9UlzE%X5`(KN1haN3uA-q4kDnLS>id0nbHKjwn#Wp?Q&QHP+&ETK^l4-2E%SW4@CJe=?l}T0Yg}T?H36d^nHcuf?6UC"
    ";#FNt1p3}X3YaFbs@W715}&otSKt&z$F`?1x$A5P<81>r(YVQ>Jl;v|E_Ig$xqzZ}qCc!?P%fHX`IuEu%dHrT1~;i$k*ClsLQl=I|2wFUu-KZgnhcn@`lcY7"
    "^azb6^7Gh<!gULgh*C`bya)oaK|N-YM|vA`xH5T2%IZ&S<-sN7jRccMj07q74OPKlmuhD&)GF&idAZ^C)%uDE1zDpwZay-Wvf?7?CdAo2E=LbQ0&bgvOh8Va"
    "suL3?r17z3G2*#Uqd^WfkaLA-^lB+TJbBPa6%+PI!cj-){F{|f+0ys*bc|}fIYF_(o9HcBER^?I;O?~MWTJjWg4xpBhrPovV~_4heiBy%);*NXt|R$z798V}"
    "U{jmJ2`+--fH_!&+tw;QuzMT<1oUExfwK;X3%rs%Q`)h*0Ruc<3hFHXGX$5*Y3UJ_Ea<{x<t3CT|CaPXQ~&xf?_k|*QX)VYQ!tpQ?*)71&ay_WTxS%cj8Opa"
    "DxmGx?p2IZdGGQq{Gfs%79)03{Uwy01C7c`+fEPUbr;d(ycJ#b7>f`_%BNgE-P<0<bJ+ix3LpS71!>2DtlRnkriCjVq8m0-z5KGc4JMnWpSY(cQ;d>T1UNQ%"
    "p|xtzmzy|D_d3}2)Kof$HB2wrfj)nDA7ulz`Dy<DfDazD97*J-WCSl?pTvZ*AeWu`-niLCiI1G}w?_Oo|3BE1jsgxwbyPQ@Ld`0FRe~s#?H6oxW$Ns=b`1p5"
    "EvJ6>==p#0mw2FXaS>UVfPih+AEc@a{-@eOQ|#oT7EsrF8TuA<x=&m+=Qo6?8C>F^pTO5?o%7<;hVe-LYl}R7W}PrwT}@r+C-&^bOJoxkZ4+s+8M8~0T6_E="
    "S29_WO0&-zAtt;+;-M0ev{r|_X$Pgj*~c1KGvbl2vubQfM=`}}O{@>gm$c1!0H>S-Ro{>GeZ#aT5Mp<M+QU7Q=8<@=$#6~fAu%hcLFsfSkDO>Ulh#iCD~irN"
    "4!Lji!1D#UNF^SQK8UEmv7T-`cEgaJOZmc}XL8;{9sd2aQE!U~WulbNW9$|NLD056x)GNX*)}YTu^c}hqyPx&@GWg7_5_H=zd))D$+-II^>7nsf;dx{HfVGL"
    "a+;;iH!R;$gHRrnZ=ZPebpq;JDXf)qqBcLk!Acvq$QTXan0_=k#K~|f%>-2Vn4+%d(NiAE_rpYWXLh=ty-S@XX-N}vH<J3Za|a62-{cgx7W*@K)3-fr&0Hrn"
    "?x;DBgpyLRR=5yd4~1o;=RN#EFC|9Zd33+<42{PjG3n>Dax6-gb*cAvs+bxHD@H|(dq)lGdfEQP>CAO{T9bH@hC)H-i0B^Ovob4%`M1_5jOMUnCGP?`5xG?{"
    "Q8;U+59o{4U@?)OrV$iUKK<Xf80Sh$reLp}j4)++2;55|OzCTcD3=Px0}{TY3zY{N_10e8LuS?+wjiHwlZQD<aY}{^F~NZUNyRm*Mz{tl(DS76?+$Z?LD?RR"
    "9vh^D-eS3bwI*82uMF*O^iCT<lJuHIVZ%%GqQP#78(UCEJ4MxdiqgZYU)dDJ`1Oh=V*@j_S*^=)DIC1+K$2MWI406?h&<gtI8ro!S<lzoQvb=yIYb^_haJ&Q"
    "u*jY$;p1vR>p)OkQH+@e=Q$GdtpIA6GWyo2-FMk5Y#80ThH!g=6b5xrGg=sE4e2v-tn;TbESFJy550JE&T(S%UZs0kvq|c-6&FXW`WkaR#vHTQzM1F=D$jz7"
    "mqO9M5y$eg%Q5Ats>y<UMfp1&F={y+vD8`T#I;yoVIt3r<_fF1$qPp}R8?fg2q>$BdEV(;bSJ^k2(V`c36ifGM%NY^TwML@;Ze^5`z*~H6axlnA)^SQq7l7*"
    "x+iaRzBy#WZFfg-<xPcRxI3C$q0Obc=)dpue2qgcrhWhwq_r&M|Byq@KdWBjJxl1K;F`$t>{i@4XN9;YJb0eF9oPQV3-M$5wMche<QlMY6kcGmHc(X>md?!K"
    "Y49!-38#P!1q8^L!dlR=$g3JZG)E;<qk%A{OejbDuc^oe%pn?rLK{!tN@nq*NQ_wSphD-khZ~6`@j1+fJaOS5C2VpVLjp&BE$zkKu5-UFP3L1*j;Ti`qu1c*"
    "h&{(OUilC{NGU5wrCLf70%9+6pvcEw-EOiun(G$kG@iMXFQ<KJ8T$m9ja6PlWZO+3rqA*C7)a5#;15$N$m<!QevI89SS(@&)y(jWm0n;E9AT8%!$)}<bvE;j"
    "M2)kQP2Qchu6K<(x1L6eEs5c9>Gb?2I15a?8>ak*c>G*kKvmCBl@tmQi*}aaku`am>^XLWvfPt_W!A39%cD`gep9R6RHI7XxF+ML<YmWrhD8MIu_UEJ4|)BE"
    "Y?wlTxrb^G!#MOT?;S3ZqNW3Ir#LJ68dda*c-z@}OyX<2jg?{~nzZ0D5D;};wj2EFqxqU9=vsuUb&P1fPv5I9mDCG>l2q0FEMPT2))spTjg+P_f*K@0NS?yn"
    "3i7#inc(_4A0)Kb(C*yc&XDoms~Om7E4#hH{u{{QJ+Eqwx3#?amEVAGK{Cap#?1PWlT-3fdKiFp@uO?VJyZR4!o7H+FiHi2ApVy?v^um(D9&h|_~lOy(a8u@"
    ">Vl1&{8AnY#5!Op8V+JLf9W9a!BH(QMt`9RX$FHE2zpGvWKJzkHNDsQfsH^<(PKgqq;y#U^_8V)hPUbR@$=y+xYLgKa)@fDw+uF+20T?_giLXmm=q|?-!uYF"
    "vd&dHgN@K%c{k9x$0ds4Os#LNuWv~5UUzLl!H#<@s>>f}hLMNa5k-cw&K*no8bUy1MA^-$`5!zzcVxMNKBr)3=z?6Xs8XUdX6KR*$V4q?l-qPweSP0(*qkq_"
    "lT8~p$Vb0|yWJhucS43^EOEVt;fSOuF@SJ7u-xr~LRX)G8?+NwW_*hb`F+UAb=bh^VvuM)Xn8U>p$SrSF8?Fu4;V4o+feRkuUe~o5LV-qtq7OFG2H#E*dg|("
    "yaR=$o>fH00=MdhZBjy|)VH^oL$-Qmn$g51xvB3~ErSGhFrPEpJ4sRf^OkMe88<wM&PIjrHtZLJ^ilVvOX=OlaCbi>$vhr`#s@hVJy=Pn)3`Aw*qJ@rf@Gkq"
    "Z(vcQ5r`{Mgu-~vV1P>{^F!9E$U?#lU-Y}dBm^aGHEBm?vb{tUc>T1i(=tjy;~q!N{S8ZtqbA?gl_Xj<piJ(Q?5*B%&kL0ow%z)xZ#u@#>6I5gNJa$x`o)2$"
    "6x!uZg!=6v;XT!6GsLJb4P&0A#DYTqs%9HTaKce?)DF1^wweSK60|9Ee#KUD<)DccI&4$?RzvBB@h;oy0qo77LhOj%#6f#$;!8SyfQhtM|C{OQORJee(R35}"
    "I3`Lg=eP&5<pdC@?bnL%$%x=|FBFMslTo&~t^)}gRP!SfE%&e>VI-bpqQfl~z@dr!PEmz^I;p$}jNn1l=>H04iePew+06!Wc~+rgRl3sguHb}}PLs}M<^)CZ"
    "_H9z?&?e`KXC(n*Dp4F$ZLwI}y2NuDpmBe=gLFGzwldHL^BXo{OWCdbh|5%?wgA^zI;<3Dt=`hA<hv!&16_qdvt6(Rnmzw=P3l3=A8x7Df>ss0TTJo{(0O}A"
    "2nwVc#s+DfV%5pWfZC_2M-_h1|5q*=IKtW=TjJ|_DLo>I;Q;1A*j1CU3b)W#pXA*a)L?H`v$ALx#+FDH>oE~l^9pPTGH^c^OW&Ehq|GA4r&}(k6^xIp{Mh+m"
    "f4l(5fo9lw9rzzk6i-@QEc!$G<tO_(qNZI!kLh#VgB#Z!J_1_V^vB)F_-0*Ut50{uOUJB&=sw(tw+hoa)%ZU?&u111PL(2|$L3Sh5lB1WFE1Xr7Im>4BDWAl"
    "Cz!WNNPwf-D{>C{ULS)NJ?KSvM1$h7vXvZ11W;Z6g@aFdM4tNXQ&G8Ei?@e27XQfU<+on1c$aW;#x&Kc69m<T;Jk}>8zD%g*PjRTu9OiVBEwnj(<7<RT7al0"
    ">EpKgqfJ5M5?V9+vC58Rp0{8Hon@1z>+qv^r!GOn>j0$b+}sWAVBnHQgg<5EXU&6t!ZZJ*dO!a>yknv`xnBZmaB4N~n<_7)y&7uN<kYX#61Uk<vfO>h&_fAY"
    "%g@#EHg3ZG#+{Kc*{PH?qXk9X&ZMyP5t?$FSKFJ6WZ=L`;NLcsut{AAVP~c^B28>%N*m3n-NU-U=KejpDXlf?^mEse&Vr{Z0AQ+OlYd|u?vNxxlvuUzu{ET!"
    "ou?|_0RUUq%7N6D|7+%gE{ix<&Ur<ubePN)oE3F7$1s7R#ZwRBxwwAkN(gZJy{_&yn&A(M+kYZXfu*PI0Lfp*t2srcu#r?|d{hu|19X!#il+)`tw#RSa#%88"
    "DeunftDgUEP531#wrXUR-l88RbINTaE~D-@0vWbqpU97V#2CytvNFJHz8&vvrditqFp565|26|dhy$Qgx>oQ!l==@`>nc0=?|)U|XaK|+N$|?AzBL+I%2{OF"
    "4?99Nnf!;!b<wRyJu*q_-B@IeC!`sJXo|3$MfG#%lgikmf<&FQt_`_GSaZGoFaSDx02F3&|9elw7$mt$<*upEThlTj%HzE2b9PsjB}YZVfwSXG;~ls>QLoCY"
    "AAUJLP%)}6IKHG}o^}n>uM;K=cerA!EckB(b>~md>j0?(nOLBBij3$@gxW8ALjakDP!vh$8})b)$gK=4e`_vT!lq3S5MTjo`z>2HqvNeGmq;GE`RmL;Ho?>T"
    "c~`@~3<Xi8un^oXVjE@vryeRFsHC>>x<0AjtMGD(tBo@KIcbFqhPe6s2EV5Zg}`1p2bxj=A#*Tuh~o#@abd)sqTvbNA{zyAFC=2%MPj%F5qPkLMC1tjc$7*`"
    "@oH9a&?YPoit{Ts+xOP8>(9C}p^#pMMHRZ0v<A$T1NPiKlm^1gD1gsj2L>Q8yqOM#t-h*~*NI&5^8IY0(A#eH2O&)g`ZnI4rX32OiE*>)%kj%(qUjej1D0SF"
    "sY^fhKnx*tr>=*qK*@O4G!7@txZ@D>%eLH^{bUAo8%F-I2tRRgNh>8nF{HEumH(u|JL1BlBvj|B$^JoIS|tda%`G16duu^)D&R9Y*zz5VHgF;zU_Z$v*L0mm"
    "<ePK8U#TUNJ}g!(zJxc+*LGOyJoW-_iCHVVybmXdoG{PRx$BLFLUIza;n<0zZhQNW_O}*|71Q5R<g&xI{jk;8s7`2kWG?G6qc9pOjyN*yt|7Y;Achi%w3F81"
    "{d52yaI9DRRV2Nj^2PT|K&j%<FuH%fm%AJ0ga2L5N*aS!+kEMRB@R_@$r|nV8a!Lqxrr$&LhG)b(Y{0n;$I|S@Xl7emBvO2*uAdvQMwsRF=7mkiy5>886kvL"
    "I#efY8UtG?UUHG^pCIR?m;r<v>oiQ(0#{J!E3S!lIwfbMPm>nu7OtRZi+afg&z!MT@m{Rl)VasN8K6w9|Me`&+wLzxj)l*U=v0wK3)Tci@O>>7I=@q99nFm&"
    "S;4=Q2Hfb)ZQeDmgMNzWMRCF?eG7&FVDE_qyNDp%OlenS-WHvec+bKdI926;Q*2BI!S`{T;PaOu^yd+kht2^Y_@PSL245ARBCuEH<~u$)slkD9+6S}jeuF%!"
    "47_=2RhN^`-qGWdF)CqH%hnv-Qy>JH73Gc4w*--y>hQ{6Y{8Cs5?N$t1E7<DkMf@IYV*y|^EPPNaCM<>pgLdojHgQUh7U+nFZY!5A5RW@%1R00aE%BAna~%r"
    "kHgOl8L2$6)c>|Zj(RDTtDn=Fi~-2#g=&_=5t%@Jkdf5odfW|V*9oavB+w71qG;6srurONkgY6Ic0Z^zL)<(<I85zrd64}G9|_uGEr0-326%ahkVs3jDBgfO"
    "UTPl;;1}2`!vo4|l>%`vC~5^aNKu5d#H#vhbB^dC4{1?p|McywzIb29kKbu^JK6M&Z(YJ3fXkq1CPxn=8pG__@kYEK`B2(Z9M%EEf~c^&Xm+wDo`uvjC}EbF"
    "{@5s_W<v$wz5h=kJiD(=uO0#QzV1Yhf!`rmdrXE#X=NwpF-z9`;OfUAa87wos<(C@CooRyTS9_xzAb*8VYqB(xp_jVzYd8sm}P(RP`l_q0)xNltmngrE(tW9"
    "UL=uQf?x*ebH6yuI26A_al-7X<{V`^72tQ_p6>mLB*mEQwUemzEeuv17~x@e-as>2Cm!k>MGmLkA%pAoW0u705X7m;R*@L03y4lFwA;9!e#;_wlgE{v;$Kr3"
    "U{B}jtOD)L-Z?QTx68%91ELj=gVUp=`9-VATKvx*YKGB$0E-~^X}t-zDJ09MOiB6E#A*`60bz+0vq;xR&Px^9YcRqA=*9VNZ}uSNYd|&rne>!R=2g9!bG(YJ"
    "6uzRy_jgNO=N6^|v8SI=*`l)^y;g_jmuE;_(48%KbbI$CEJq*w*;Djw>C@MPy%jPmm-1tv&IP|MJ;};TxG#oHq&kYTKUmY3z5vwdFS;eAY5ju=`&|r#x__0x"
    "eO+rLQefeupG{Fx2r)?QrLQ)6Y{N%r>X+zEVuf^yO71w_IB?lkUWp-6AMfPTi{Cs*7Fo8b8z!o50YC6E#~Ao4gHxu`7K*8~O!4OoMI)uIm2u1lC6sB9ZTuX)"
    "-Bt(@sSWG_y}%p*D?E7dC2!UrTYPR|g|(2Wyqu#=$(*)Q)<=*=kxBEo!$Xg<eQ+y-0ui2O*!l9pf&9;AM#Rc?6xY^+i7?a_YO?%BA7DspeW<(~G}|%{+NkFi"
    ">O9#3CrH(GJ1V=Y1^G{zr(LeT87+-6iJu(ITxKTi-NH1&uy0tesko~*;}f9GZp5_kw0*WM(<ScIu~HMDTI<LA-8E>>uKpW66A@khl`C^tb#rn^=-wl9XIpH!"
    "*HG=m-fcfQlAj+AuHIJtIF!bXg<qL@T+@BpIjr?a8&M<WJ2=j;y_;8%`X|e{sUEv8xlcGdelp#@?lmurKah%kAx8Y{Y0rPWHq0V-5y`Ss!c+__czUgxj}EDj"
    "0FjdjIv>9n*VU#_Itin&Y-qm{HFnnZ58|+d^QLCu>Ei7~>wG{o=ePTqL>M$7*VHH6OKLV9#tJ!d*9f@#_D4lE23Wz*sJ}M`eO3$2SPn7<H>PG|fEbX!I^bbD"
    "oJko(Kx6FE)l1H=o~+vZmfR;Hxe16pv}WXf=0kRntxEPxm!xNp(=ja6H~c%gPdPDXMww+tJd_&qd$A-1#YFzvF#Kn(=sRB;ix`(I<tq=)Ef=DkGqze89c@51"
    "g4_<Uj0eF)L}r9Q(yn?Kf72OAG~{Ae*f(<NNTK#FT}Ir{Fmsp5oy3zmX?}QbN6<mj54?%}!?yfEzH$OsN8npFhTj}3V}_UPQp4N1-Wj@et;cIKseAFd?E7&t"
    "Sg7`<xMP~0BnyNs(9-BtQQW0yJPWHqDw}{4%=;PvJo4Buo<SS&UQx^e3)>VRGRI2@6l@lgeC}cIeQ6HWJpR>u>Kl=2nnmecc+o7oMkp(`(+mQl5RX~2mo?vV"
    "ejuI#e%_0)x~C{R?sXEC!gkuHH~o^AX$6WAHRViV;w>m&ACQ;meSXWI4zHHh)-eR4mv{RnBniaW14`{2xsxV-bPvFNeZu(|`7>ko77c-#1N8a^e{H^Up4Vty"
    "afmKRF<IWY@IN#3gv2*Kc7-}55YQe{rwto6O|o%;6IqkQ>y3AjrGCqqY_i4<wG75dkHUJHz}6vY=I@|xAMYMir8AHI2XoDe5Y<lnhZEbL9(<l$Qa60(A?IgB"
    "k;M*1KtFHb!o=vC_18UX4hTj)d#qK3iN5fkM<d5Yo7blPVUf32_z{PNtyR&XcRqrL5*P!lnIOM?A(vzk(2g_D2@OG-hfp8zE4`s3{^_ar8Wu|FPqAp?NkCT7"
    "roL4!p)SV%odVTBaUMhAsDqQ4f=<{7dphZaA+A+#JW4e+$qtQJeO)70W#5@^hRgm*>W<J$!!63R8(t2bCLMB45aQ-8c#*iwa(^a842j~RMWeDHs1)W0cTJMM"
    "j~2l1F+@<M@kum5>rK}^j0pleYbcD9^VK%y1OU@g%Z<EATeFKOc0Iqu8|nT#i$|dJnpMR6sId#UNDUx@)nLINppWsiiuD>6w$3F(vg-_H%E{~k;JqxI_Y#=v"
    "pEv0Wp!sN-Uh(+;JwsU3U^F-wF=kw`Y2+h#1M;{Qbw?%S5A2>lrlEXcE^Xq!n9b1~Vus1Ror9!4EYr6iF4`@swhBJZGAOC~t5>8p{FHcslX$4H036=tG@5g5"
    "`6b7IiV!UL2G%RWj1Y8-U4vUL{2-VY(vnRC96tfcrY?qzLjk!bXG7JDN9Ya)OBMROPLRI2Buq7K^7%s+^ac6%)b5M0eA2Yk-_Ns&>fK5(1-rT07i^MbutUxO"
    "8jEF^QT7Az`1?1Q6zF*T${`(mbW{0X_2+D@&73_Lp+pNTLfJ7})XzPNntf2uFCw@-wf9nn=40@>Cy9WR(TmJw>*9uoC?oM`K`=jpr(%>%PfPh&V5Y3YLfb_>"
    "Tm>KzjW>2FKk=>Tb9WTinsuHp(Aj7kNSZ>nwROJ>t`sZKCh>jytzO|_pfmfvIoQJf4K&3iyWH@m+;VTB?V?a$=L|P0Fl3!bHAL-dWK*f1O&c%l>&EI-(q1Ht"
    "fD|l*-+>$DM&ZPd+f4K@=`W+=Wta+_Cw%{HyL-Z%G9LH%wAM#dW-A=*qaaNg{cvMs;YoHKH46HKK$ymB_aia5PN<qXZ4(Z~#8tAO%>0xWlwYSq^Rid->QAhl"
    "djcS&^4E9MZa<&a6^^h^1{98)4u{+*MNnTiIKEVt9&~;~u}BbtDu<2U@`r7NvS@AR(-uWIOicI+$j3K8UUE`lAR8KdO+0w$IUFb)k|<2$!)sjAUcSXkOLfPs"
    "Z}Z%V^NLfn5U)dPX4_hj^hWJ70%E)n*Wx8YahMizEkqWAEm<hj!6uykf_dnj^Ig6!x+q8VD-3JosfKxj2{#TQPQLeI0<}d_FtPM&!=B0T@W<|&-n46;HvO_M"
    "5hPRF1DNZ>Z(jlzrftt*PE&@+5Mlm3@uc6un0;#_2$CwRX<<+`4jqW)VJnN~SwJS?2qr{=!K59DhR=KV?U3f4KX~@f<oJFc-V5i$saF!TSfc}__7+)1m0(Xr"
    "twG&Zo@k#DI+XC<UPT#c2}~vX*o(Ky%dsd&d2T3^c?EWx1mF_KJZ?hZtvT0D)mOl2s|~?H6}pR+cuLPVtHN!dCK)JekATB4^Vs6z#{PT`4H6Zbg0%OD$dxwV"
    "8qZX*vyOKDN?-TW+6sU$4W&3Bev}lI4nH@vY6d&cL%!d3YeTZ;gpcEUnZn>cVRZf1q}Eed<(8=<zS=@K7f|&T?4>vF?+RZ|sH=el?yC_zU`AVfga#t{TJ0a3"
    "bTDPljJ{Y<{*x|3VDRS9YpcplxPy6KM*GMmD);spMCuv`8H96!IZxwz)kmm=qJ}wc6h{s-n{lo`k%=QRY)=38Io-u<&thI(iA6f@zIDJaX72`|1#J?%CeDSm"
    "ADGFrsBpiI4?a;jO&4rkG~su}*#;EUYYnbGa}+6m^Js`r%~YRkaQ5P08*<nQfCiPI_&(7#3;iq9iQRWW;&7Ul8E#NJe1DHSC7&za-8=sLR=oR5Y_y+8h+D?z"
    "c^dRXry)!y5`jB=XNfq`0Cs55l(j>VoRpRs;88z<*Favr@R{@4P1(QfO7+%;*~N3*c&T}a^+C~dM#Oh3!>EH2+xyl#P4wuOt@xnqPjuLFHCmAz&TQ;{zHti="
    "ngrxQkq4_tzR^K~C0zLq$DvSbaFv&1sXq2IkmbE)7=jRP0EbtahG6S_-<inPNe@RbVPY83(z4=6;<+Q&`7#TPXaj%GV=dUWq?e#LdWWQ(xuF**0}pYZba(PP"
    "(^@H3U8GOBy(W{|_bhc<|4G|u_%_Zi6(>9H5j`|D!OtJk^}Tz$D|8+i$_ZU^+i!rp_<utpUv++;w8BKe<C;f1M0Xf0nHSn$^}shP)*{-YI&hByvfi^E{3k{G"
    "aWxF7TXvqTShoGj0NDnO4`j&4*B1h#(M#A)9W}|YYP(q{&#G;bn=SzHKheI(`0N?>=`lgbi$VyDSkOwrM!*a9ix<o*DAbje;DA~XhzFGI&UaZg5@bqaqWr_!"
    "4W5)NYhcp)B}!xUlUap`eo=R>_gtVS=?=1cV6LVZa8(fd&`4Ss0FIR84HwOBceeG*BiQP$s+5%OUcnNdK*7Cp7%I@`v-m&qdFZGyqdShFqxA}*AIv~C@z|oj"
    "iDC}&P1fi5F+o=EMrk@1nKnw;Y6e-3?VnmzVUZcnhK>4WMXrfQ$^m4TAXv)F(&V-navE)s{XW~=^{*0ZRI=?)SPTUmVvRC%xx>{-AAOY`lNUBFSZ6ke2_~&R"
    "lsq;k`4THX+MzjPcfVUts?o#!hKnlTxK_XUiwWI)ipi#ddy$VJ#Yo*K&E;M_Otn^@GMkW%HreoquWL)rTNt}!q)f{48`9XMS*v&QxSe07G4InYUQoWe5TKM>"
    "d=SMy(-nTtpn|n9^Uzw6<{r<ictm<AQ2d162_~RknnSVspO1<aEi2tepJ6H2{Db~&C>I<ly3B|AP+#Jw-{g0ojDePy7;MQ?Pa?@QkymsVEz=;UCBydp2=b=-"
    "seKGu>2PPf+IWf98Tcr7ntg(J<IC2-ZRfzjyKX*W6DOvdQdHL8YtmaD2h5Z9H{UCW<c;!^kZNY@1Z1a9EfamN9eP=79;2j);s<)XA9Vl|Fz~eGMIN}i;<WGs"
    "g47rSg@ECK9?r{4HL_Y`PGjKu$8X4AEa5NHqN#t>wq79kyv4j-l@dOd^)|h~xyr^PAa#IEB$HffVh<5E#JIK&e)C54I0BdyRW<8wL8Q>453wHNA+L?24Qa1J"
    "xKIX!4+tceG9lti!ZXSFHiLEXlBY)Ff9fidzQvc7_IM&lok05W=kCnH%!rKC#Le4~rc07L$<YsJZ!#dW=++E$@4KAbf_c6vlJNcVufGfOvd+S)cU_4{2=s8$"
    "C-1>=RUzda=FgR%_6M#=?QwMxt@adQ6<mqKZzz1rL)!1VC&Gm2a70A*wJit7?Qs$ZvzaDhxX@8{LL?!k&wUN&eySa5<lhp(gX}-O_s)#Zp{jqNt^e%z9r{0t"
    "jG%|BaQmTL2bINgxiA#pFZl?f7&`!5+ExC5jNqpbQWu9osc}$<^8TtMg+|WVLieV<R<Ed<IWlmVS=R4GI#(}*c0`8Xtgvn7VnGnPCad7LDiM*Rey_#uxbq02"
    "f1rp+YqPue-S%w5sw1$D5_yV2vX2awl;+cs&#Ww6{#QYkHQZ^D-SBIvf1PG_{-IUiRl+XwJ>Z_Ys6l2mt@p=GBFM%n&qAi}War77InYqb?}K9+++puWDnmxq"
    "`oV++sib049X^Kx{gD-B$y6@mU==|u(5Z2Blyd#x{|f-9GVq2-y!gF<b)sO0AsSgvXs<wATOw1ekYkHOaI;br7cuW^NI6o6fsNz8Dz!Q#?FKeNSLN;K%FN*@"
    "_4J|u`uk1%%yHOs|Dq(qeM>O1B3^EBZ;UFUc}zd+Ah;?~qDMVZ^cjD>5n3^zoN-z<&YeZL1>v{7uc-R+6KZ_U9aZ3c8PSwldzD{-LEj_+FbgfYDiIt1Jgu!!"
    "R-tHNWU<tgOO4(V;KuXI=gEK^X45E&xx%;wNQHS9kvhrzz&LJl<`^r@p!x(srI7bQX&ScO=@79G(7R2lyWArrA>AH=d1A&T>pP`8eGASgE%eMl)~fJt7#eK|"
    "CKt9A(8h`aJkhNpST_#C88-CXFyCjdz`XF{lY}Q!`hu4R+_Pt<JqZ3kp_4abi#}Svd=AsRX|=1+1Zc=*rg4y(X&<7~W-U&L{(OU{p@gWWAa><XVhZuH8fGtR"
    "Z8OGVMn99Zkfp{jIudxy8tQW^)v{rUL@Oq&<AFQ+<S+$%rdqhHY;1GebS=r42oscqjRMIb^-3C*z^f%RyFr39x95Tg>!wE&j^9f~ZhS&D@~knjEBR*2<&S#@"
    "{jcb~WDb*;eYniM1m5xTCe(v)T@;0IT7t<l+jJ`)^(&$$SuPKjch&>fvIe0tyTc|~nS(#@$AKi#@sLJl5}{M&QctU&2P2t3+bTh)7dvU6brE*^f(bsmBrUIS"
    "r!Qq(0tfE*YShUVMmxB&=?g3tGKp$eWuknF#rs?Fk3pqnq_H(dkJLPo!v3`IE>F0orTbN4r0E&>J``O-WmELCzR?*v(J%H+Y<pyYimENKgtVj{)AMOC<rh+8"
    "Lh#2V+{hjR$d<A|)rFyb1npjuVX5Cm!cJ;kyr-u!4h{e%SI$;D2rUD9LbzV<f3>yQj_E0eomW&MojF;Cty`nVX9K>x!*zxc6oB=NE^O80Z`(3#XIa0T>^;kw"
    "7rYaDqqxb>u~$R#oKhfdpO!J(E;*fS;)nmZc&~0Tr8?7|6wv%xU)1K8O_7(759&4+ATVtyK)tI{7O6QK>{SV#3dJt?$C($=4-rH<M8Dp#3BUW`m$T;+#pD74"
    "W|*B4U`}X5XQTS*g29@%FxgQ%`}|s-L_w4jsW<UrEF!>KSd-GXWn5Aus<8Jee=^S0!uiL60Ugi5DK^<dKT%lYFEV-fNE8ik0wcxqn!Fw-osEG6BI68%V&wg2"
    "zPeUcd)B2(3vtNZ<lYy3f@T+Q?_Ymd9k@;{pVt+6{uBC+PS6$DD59wP6juzJN@Z&AG`|u0(d95bT&%i2p5(B)##@4K$y=yGA&fEDFhK9$Hs}w&#)^aGYlu*^"
    "JMDk7piw@YVZrcx_{Ikpi1^wcx-&P#$`*)|Y$fdqBfhZRnwAl(ms}zOyI~A2H+;8-PD}2$l7-V%A&PUVv^wlrCJkVy)(MI96W7)S*vj}F<G|uREi#o9qh#g+"
    "$4N{*NT6}uPmfW+)8YH&EEIi9;?aJBElDBi6}inwp&@y+JZ3r~p{*e*)i3Tj+j9W@zcwBnv(h=hAuYAYPbD~HGJ^mK;zWYWHmRDZr;QBcyI{1-S>sqd_ZKPj"
    "Aw9Q2jO!1>pi?WM_mxT~)+A5bgt&z|RBIG(g^0gdRR+h?^fn}{XoMdcSMdJo4)~j|y&p)rx%%^@`A-E&kx2y1+UgEc?^R*zt~y3RJQtPcRrDPn4KlqO6*@RZ"
    "kjIVi1{I+zo9Ybg6l=JR(2v^;2-@)1P@Rn47J~i^jg>b=WLWPl+c+DXFxp|hk~v=$J2cAt#9tLGfpbi`nD#g%ST1K3`Z?t>r+88!AG%Or00htZgob(OfywW6"
    "ZJ4eA1+y5V)GycExHo<G?xt6D^e2~68@#<SUrUVko+Z?BU1+BllhDm(78-e6Nmnd~eN&@p8}%30wb$2&C1Z)1t{49qUk~YM5U1|-rbQp6?v!v;F;$}%^|7~Y"
    "v_>6Dp3`WsrU*wVv~a`A#Y-lH#(Ke!xwKNRwSh<f?PjK?@Iwai0~N9$3HeR6PZka5D2Xb$$gfS^NlS2IoF|lZM$O^*-azmO(`DEesfn7@(r%;y>%1n8#CbvA"
    "@u@<#{@wp|7l6$+|H96fic|1xiXewT+cuB&cUf`De;u#bB+vk9=17kS-N?$j8k>&Jb6EYyTtp8B!$hzbE%!!NWm-SH-cr#0&XP}UrZAkTa?hO)9&aX9UX2+k"
    "Zj6uowrHdn?tSF|e4zn1rke%?u44D4W)Rc<wBk-)8_quvP_n(#qZgHDix0#ddIwG57>Q6b#0;SI-@pEV-_exv_ko&+akUNQy(&a*5ggs{@xwbV#V9`GDB%1G"
    "c7dPX&4b0EOqIV_=vqmdjlibN22W;5dXb(T%`YR*%%}*ghN@TR+OJ-0He^k~k&Q<({>I_ulC(lgg8?F4V=zvwNP1Fp-S`=N1<P*ebv6&C(FHv7yw{$pn*3$l"
    "U_s3-4oC~_DktjFGdLEs^q*fs$Fa$?fE<n2VfYx!uhGO4wgMxfVRy}r9L*uyG{*_=s)35v%`+~_-&7X_q^iCaCt)vMtNX5%og_?8gA_~~+2)RMQ*gyN_qG#V"
    "ro_?aj~e<9dz*2cQK}=0a@<4kkKaU>Z%m|1l=NwH8{gpSU17^`rlsP##*wa}e+$u18ex`fi*uYiBVn;WM;?jswjn3Yh;7@T;Tb}w=;Mql*HzhRAV%Rt9nz6_"
    "AeZ;4-G~P4`RlyBC5;<ZF7KloFDK&$1v<Tz#r|na`fJgEv??NQJ#1n#tNSp{oOrY>`!yBLIXIC+v%2@2(q84gQgAl3&Ba!ly|te4?e`zpeWz>9C_ricSmN-t"
    "h}i9ItaNbvP5Vbo_HXd-`dV$^^Cx3hb9BW&jvJIB4CDR7+Jzu=7)H+8ER*zPiC?5jO0G=hDmN_~u+E!&xs3-m3Yj<b)CWBs?m^>{8*FiPgVW9J?0PS2)l7VW"
    "@KnFqgJb1fjFYI6$IOGzH0t!O8mtsj(%UL*QHAanbWtBwGLsX5&k(!xn>BV|V?oN`2sMoS2$H#22Cnf&5zWLOI$2((yF!vpVJn0V|GUv<$V~dZdmqOxXNrc#"
    "=i(Nf<aGi-QV14whxcT|JVi9N>5LZqWnfG`s4n@?Hts5j?MuL^g;UIXsF6(8B`-$^nRLv;6hGYn(MOg!6r#n68>D`{i`aKm6o%H+0pdbXw*?Oa4*FCH>TtJU"
    "g-kz+s3aWy9^I+PFeL^)@gOB0MjF0Xu~`)rc#faPo#7a}^CPAL;S)+BVo=!8+nCPutQu@wIUR89)B9iHL<({uOU)ZVpflE)OLm70Fe<zH{$sfgR9TfULTA@G"
    "VDFb;x}c>Vz9;mPOcoYyXp?$R#hRw1XmQqRdV1Nska_x2DcegD%qt^O5j1;$q==aEtf~vCB&Qwm3HXR=6O8*NZTM9DM&@6tyf_5|yXsuW0x~ogKBwt*>Ofgv"
    "pgE!5oA^pi)QVLt!l5!SkE$sc9t)FcYNM|G!qJ@8UL^e(r?m^hEo6T9VTb99_}{4j<|%~{bO6`dhpSt+++aMt8FyeGVs(C)gJ-Vn{#?puKWi2F<9Bndh>jNE"
    "I*aiP;Q1f;WZ9K0uh&iUx{dB_MEZ17E_b?2*ljBxPO+fSv!%U847R~%@5N!c!bS+vByt|KQ&BPoxf-?&1(FX!{bjahg9)XLCI4(rC@e@xz9rNK+K^B#Q_+nL"
    ")X}5qOi*CCL$&ipnbSKp)FG^sd)(Da^haQ}LJBz_t8x+(wTRi*_<KFq2!y-L`Y;mR77CVnPSLZ*s$c<}X6<XHJ?Yk|N!c~8kR9cmT+L#bOXk9B$;NkMDc5j?"
    "waoEtCgh04VhEda+}Vx?*Yc9g48oJJnSVE?Up*d%S60RIn47YDzN-X7*eMYa>sAB`yQX^RFe{F!$B1TSHVE`wp5=ecE*WzD#h0`a9-nc1BILq7SG+vsT^ro&"
    "d&*EF;ke(3REk<{#W#LX72~%Ou>KnKA0fKL`L_p*P!mq6|3J5H!-<Quoh`I=wQ?2q5+{)@<Sy2ZWKe4cNdt%B+n}WPTRTDn%~`_TM~k@FTD`LlV;rT|bn&W="
    "L5m}-`iy)7V?5Q6z@pCS3<(D6Q>TZ<Isw$0KbbFkm)5HL{n&-IjKXy#MjoG!R&l`Q!&H}S!C{se3*T!cGT%W%CvjQTYsKWNAZQbuJDXBhuHHkRM|lFC;Kz2R"
    "nauBS^bB+>v;Ze^$ahB9N)b&j{<P=mazImQQw65Af%3}56vsTEc!AcK2$wZA>3;>ePY@s+;Y6QRpcg-?RbE_TcP6Fd6>Vm};KNs0bz-yug0^TA1Ls(Qx&vZa"
    "jb`I(ilI7e7yj8N7@ND(eDk=stzquGIt5U%ydYxPrFB$yLspQ*J4y8N5w-Oj_Flv}|GKRZ7d}(e+-RN8d1PXg`+=!O#i$~u<<AwvM*h)#E#g<w8-$<xlqmpf"
    "Mw#OVdleb9Yehf)L;Y7@=?!lWpe|#%?X*5b_=`;`J`!*ipmlG}m3U;R-E*sv?vv~xuMhE4aUhjyz|h}NTerwykwE#T4QRlS<hLt0zq|uE0Fy-A>wg~i3HU;6"
    "t)+{efGAvx+s3QKMmTSz5&#K6mcMUp`}nB=?t9agD|zmhC6J4F4vpitOSs2Z2Zm4{>GfF_1)C?I)BBgq{5bQ%guIBoTnFvjZM&_bO5JiBdKR+phRs^c11n8J"
    "k<{e&a!w^q%xdQ#U7bF84gx1YaPW-oc1Uesy8qw-muOy<Rz6S)%ae+?`X4oiNL!2G0v?lWAa!MpUsm6fKm4k+293m|?Kt<03}wh9TLC0{=yi?@HwRfaPSIO9"
    "=1_ZU=?^rz0B1HsJ(tovmytXA%dr}zm!}w8X|dBEOg$Kl_g~;0C5!xU0O)|Tb(`~jCkn%+{f6DlqF8h_#iHQ1qsrIYq0R)UP?AbvqilTciK{l_BQZGP2nk4i"
    "jxs8csfU;Ulqeq{TL9a-rrdVDR_Y-SUGbn`@TH<f!y>1Bi<cMN2^1=P0p)CrOS`n$I<Xn|6d&yO7~~KgADd<8C)92q&0P2A05-oO75#lATya(=f~ZmH+>U_3"
    "8DcGKp7MkHg}?pUd3&^~EIIh@x(f&l>!&99mS<l__dp`}w!m)*CJ|8xx-V|+y=P_eU=8dS#D~I$zjfrVdEO(mr)>rcAeYg6EHa+9Jz$Nth@Va1bqc<eU%Yra"
    ">c?o9$Zcgg?J5m_2Q5+JghI=dK5@p$iuDV8iLX|%e3!?)1@6o7?ci)fC@im!g~V4VW<FYl@t;e6l>Qs1#2=ms%KpOnUlVnVmv~P68%z5jT488}?f}T-JC8`~"
    ";OBDxEUP_?KS}swZLbRM7ilI4$?7$a|BJC1s=`Z-&8AaMp>r?rG9(DF=wke+7b+{`ngr=juU2lEKHRaBz&VNw=lH0lG16W6S=g3ghLX%i*^+R2Jj4TF?F#XF"
    "lw*{J+*}ACEF5fzuN(>+uYI@2Q(RdV_G8&#1@S|*ZCzf*v&E6hl2z=85Jb^KiWJS0Xa6fDX1ID;1+L<F|IKDX+#?T<LO$7TkOz<Cuhe?&_$+BmQf(R#RzS)h"
    "gVoG!gQWaCCa<W>dPo5`M(^C?dxd+wq;_;qS7=+AuR(8{*LsO3{{P4C(mW?KnKU?1Jc`iO`UTtHwA2rinR1eb^I&myyy>pJbm?_5h8GSY;fv8C4<1NbUO5eY"
    ">IrY;H6rUHV`=QV(#BT4RIjmv(-aT#=$!kG8l>K{PErIG{1~|?JPDl-WCX9Ynmf+qyvp7yx#z-4qhSJ&467B;K{>&d%?9Z3hAvnU)pBCy%wL2O6kQ1US(v*6"
    "FBlk4Bm<`>SJ3(I1kh!p;duW*NdHU^5v&FEe>AkUM{6>DG^-wajd0d$EFTpOMxe+-s?~B-IVu}G0^8fv3<2PVQZA69GpjvvPth7<P^!(ycz}y(IO>Pt7UX8O"
    "qZwsAo|XiF>*bU0X{n;|kEUTp{9B^C=D$L6=bwm$ZYb&-Slm}~b6RLn_FzBnxGOb7`4NlT*L^78+eKHm;kRdU&oxPo!XL>hTgB9$#6tl?RPCrK52*itYp5%Q"
    "*<1$k)n$xMclv3Az6r-x2{aUV*~^dsfni4j#i1i-Bkev-ORkN1g_wyk=N8I{^55?t`s73c)Ce2z8G$(|Jr^LaU6KXgqBbSG|JI{{owwm7iG*#r662pmS^^Q^"
    "yfIE%*~(^;{aiv<9lBqyOpo}P<=2qdxXzZJ?#y1B+k)k=_A88iAJb5^+FDmw!pAx5{EowS`Wo<8!-(X6&&P+h#F$R^>8lIwz1P>2v}exj1}qjK=zDEn8#mgr"
    "zAWAgK|;|+9)xc4X$k;88EIL^<lcUp*tX+vbgT`o@Mx+Y1XV|Nu#S2K-<}y_&eO!_px@c9POErZQB`}!!Y=6(LXB>P5M<;*Bp+F6;2|glYnNWyLZRjvC5f<P"
    "Q;N}`BP6}d0?*l2&%Ajmm4&M{^2Hg$5=d8pc4<0M*)vr1jtDd*&97C;9u!@}2M`D>(`-~|%&b6iG9$w4L6Enr{p(m9$2a83jg00pa<SIe?6uo=u4xERwU};?"
    "HYV;;wWGAzbAIdxoPmtlP=2mO{Y)TYxWf~p(oT_dNuop!XX?A&g6g}heO==iIp|;_f3pC_pA`MD<e&aFLkYr+d`mepnSLndL2Yf{SJ*&KbvKUR2K#54r!Vx9"
    "D>IT(1h)|sv>XAz#q+ZWk|9rHy^28IR|6SDx3ledb^3)@w8Yj&jJ_asCs_%#=O)AeAv<b&oheJ5g8Iv=J7>Jhv5e7`+<ojW>^Ctp{Gt}Tc+lh6`j1$w_NEnJ"
    "G3AFGPt0dH!8c!P{-j=|Nfz3S@l*dEmiKZ_$l<^C@zB{TC<1X{vRF>=<caXm2E5dol5bNZpaVF(LZdAzm4B<$is?Dq@AWSq(?=~kQy;c(Jj;n^gCu2nf><Zf"
    "@;2z#-jCwJ{7AT^e;G-DI$A{hBfX=LIcJ0H02wS66mIDMBO+Wy%|NKJ65>Ran@h&0BvX&1e=iIsgiXHE9Sc9gLm}rajqQ((Is;<eT|r-YQ*??~aMck^l`kR?"
    "b=HWh)F?e6*a;?~AI#XJ?k3O7wOgEe37xC|GOH|KRreh_u<0aYbI_FhjO#OQ%^i^2Mb(U>E{b%uD>w(eQJ+H;y}`jr&$xRXAtnXX^oN4p>NNPRBg>(fB06Ad"
    "ku;iHHSOgwf20jXEe`>98i9)CIK$L$6L3C*zz8?FpRi}0En9zw*4%sgi0t}_{>TFJiP51Dj|BuLuX->!`>te~;6^kXy#;fkIzeQ^g~R~Q*C9d4hHiz~C?8e6"
    "M&rz+d&`sRA$SY3%Pa0c)bNU5r$%Fv8qr6cN1RnAm8&l(0D6A?a=guMH&Hkm>BaC9v!zP(px&PNYuz<qX<!P|tHcFX4Xop-YgVrL(NAGBZ=`~u>E`hx`-a~!"
    "`~oij-~m0X#O1c|%Uho+i$7Auh~KMUFj5=IpjcF1_`;QV#R%%C<JIpf+d2)7%RSY}Oi!gdl-bOa3K$v%*XbdxG~ouAFa}ET0YN}aQ>;=$EH_Iu%~0DLlmm`?"
    "cL=7$`Q)bbIq`bvIdZAQ%R`If${#EtC*r7je;7*)FhN*TKZf}^MR-b;QWwROPSuPQ<A$VjUb2oKERuybgq@MEpI0n1@=EvLmjeGzjBH#^`Yz}$uUV_m87^f("
    "T3bbpwy)wc=!E1+{9@=<^-~vDsvUb)Wm}wdafpp6LvV+N1K$B$m85$dLRV<;oh~Id@<ZV&!(PEbdF2*kw%vwB4}?F=VJsS*n;@s}mmF;eD=ynw`M3l>7caVH"
    "dm<I~ygv}$48xZxw{|5WlEkH*261}U%Hnl5Wn<}1hmupEb#XY_r%(hjFZ$(WFm_bDB%mbh0JPhA=+;`ua_ijaP^#{=*fcCs+3nouqbH}VYJROMbc5pRds@z!"
    "`deBu6=V9b#Wy@c)EafgQ_*_Pu(Z@^Tjb0twAV#al&SovO0c4T$Zs17xbD?QQs!8KLCx{^fFW{&zW=3!Uu&DV^T%lb$#MBxQfGN1KU`bik{N#g-9<K)ku-oa"
    "NVJ1fUknES^)vTD_M0=t3dhUS@zE64#(h${Z$**b(9cB%dfkRW(|MYtktA#<u+C+E$@LZt1;`f;Y$P!qUp1z29wC%4H?nvY{<<>g?kGgt#iCEr-lTN=<jnEj"
    "2GyCsnys265Q14~BJR->S_6D%<-Gz^=L1$i#*s5!h?;WG6Ku-mDV}Ixf!i7Ofz@0)Cf5dn0mbnrWNR@M{ILBb`(r*O%hQ>07Qsb?NxqVGU=mO6oFpqliw!mf"
    "YfIaie$#y4_sCEEUY~j2{mGm?rCEs-AUU{Inh|D}R%z5!?X0PuNU$S!boN-oyx%!@*OdmL?<vVBF8qBOamIG8Lp-D1Y<zF~hq9MQCSuLJIu>a)rK{Dd1YVx>"
    "xDy#V3IXD%`Ke*fJ36)bOqN*JnrVq@w1?B_NP#Uw3Y=ggV1ghcHmB{i2$lEqnalz>+TZ4U+K0RlWB*jvh~_}b#xCIKJNxV}C^7MKTd5F)w=d#&mwIPsMh`Q$"
    "?MGyvT-uKJ%}5@+A7RkNb886RhKJzUht62dQGi0Y0R1F#j|qBLx;4(^@lz+G!#z*@&r(FMA4+~vz0Q2OtM>Sj+HAC&Zb|)9PelyR%VAn-Z7egu{jJ#gvU2Bi"
    "XqnCxI<*6%2wP9~&RP6a;BWZ0on@rrrxP(EZNNOC=T6pxXbQ3B``xXi`W$KnOkbzPcWe>O)QRIp590z9e3#E>u?XMOVQ{M?+tKS2mqMfm5{W9%D?P3Y{2^Kr"
    "9J3>RmH~6lo5ad;d!Q(Wxyzfd$01K0;Jou^bhTucJ&tBJsm$guj}ZdHWo^S*>6Vzw-O%g*9SxrB*VGx$uw}>&RXG*7*(V}IDxB5tOYPhBYoJsc1DwaXlV-~o"
    "Rd#zE&CWm<|0<^W;`ZgVheb6XTzA$WiZmm6B;|3FUeuU=<dqTuhMY)p+z3Wa|JjWguU5b1!h9-T);hk?wtE03MY3BXq3{kHILfewc{Rz+ckjnLoxI!^wv}<!"
    "%g7K)BgA_=|AUo{D*xf(jeK}UheVmJ*0x+-3a652SV&5m!amr@{x(`0xeheo!H8lRY^<#ha3I5pJhO8;P&p_9={OJm)p@lQzsXqq_>kzF8rB5bxmXXtJqFMi"
    "Ze<<MkMf`XI7^tq{Cn4f1o$?_I|Io@PHvYgM2-PrY4|LD<qmAK1}H)0s`j00{7M)6Hv_l+HXHb}h2#Qmv<Zu6ZIS8o&v>^dPA+-0l`+zlB@YzHF_Va4OTR&Z"
    "tBR(t*1)qmc*3&zjaj=7-p{}^+-}606TeP&)znKJCqc#f_CGoQvRY?;3fAJ<qE$eHOv%cJY@a9owFrbbv}UwZ$fEiMbUnecoQ53)4<S9Hpr@dNAD^BoI~t$9"
    "f!zw5y^$`$0Mm4|bfGmYQsBWVS{iArG{-7*>h@$D+%Ld%zF>8-Kz8qEmGx6Nd*IJm=LQLb)2*BmV3iu{;PYf_w90TpqTJO9v8U*e7gr0%VN+<XF>=2^|Dcsx"
    "rk1_bw;B#*(v{yD#bGO$uG~-zpWI%Q%=$-^J^&%*<OtoJVw*bfeuF_cWN|Xb#N;o8-4)tP)vSMXX(TK{NeNZk)8iKGR>K=ywepk*$`H`lWL%MyZ}7~Vr_tLC"
    "fnJv9X`Q2yy5YmPD+Bem;WA=(-T;nNTY|#urwxQUL&M){!NBPOOuTz58iR{c^1}x2!lX+HhR4%*3D<Aw16HCQV(PteAa0tnYRrk$;16TNDt*)dd4AZ1`u_8{"
    "Ps`(si)DSCPXe<RC-g)wr+isA(=jI<@N(J`l9Y#<2r<%8J7spNSmr++{4NB;ogm70mwqya1DyTIXb(c<@j6>cU{s2nw3%z<)Mi4O(*VoZ6hKFbZFQ9LUyP;2"
    "BGdNPEuT*kL-tDaVS_CHO5csfi5Ihe6p;IdL9mQ_7$7g^S0Do<ufRpNaUe(6ne>qURoQP$snc#fO~acqPsQ+oYv8)}?Mf1WL9im(XN^Kl6bMufVLP1Q&iJ}!"
    "TU3F3Cs9gJTt7ZK%p{o=2)tcz>F6390h#()ZI2&lO49~FD#^`bfO<eGYE8Qv<VF*FbN@M;*MF`ol+Z0GPu&qU>uqeTcynvl01vrUbJ94F9Z}54Jk`_zzQWHX"
    "E2|2$gHklO2f#%x(Wc6@o277pZAep9o5M5c(dS@LT&a80k2+eHXVQEZ&?wFI2rQ%=2);1&>S;xfOIiMyQ~TXh!;Zvv3!Emugvj}zxyITD*5npw#4F80M#ETn"
    "Z4>QgIqq?H%7^Qb%+dj=$|v<K!k3N#(^q3oatg_jsH>EK9<(U>KrbbvW-+)m8kAGnL2w}|Zeno90DGjPfd%(o*Et~tg<1rZW>AX74&o|FXAt+lm?RxsQ$YkL"
    "XHK{M=^Z@uW1z$;wc+C#8G48sY5~3GKB;g>mWThu(_Uq!<lkbI^YnU!8pad-J3uVw!>6`iU~z_l{W=*RQw4cs*7%Hap@#^>=~i7Q(!s4Fk*wk>ly!Mta%bJy"
    "7lhS=GZeH>9DdYJg{@5tB>A3q`<sxitz!##iEuva4{*`iq0xCsOy>_P@Vtr|WDMH4<s6ra4!%{R`jsh+QkZqWU~1jkz!gNzegYepIH03UBpcF(A(8#S??E$l"
    "E*I&gi9bgK;7dQ64igTsKSF#{C;m9Kxdq3yjE(*mu~)65!=wi^4Rxd%HlmjK5{-)SjOmcz{*hThc_eJaadAkPHJ*f$$*IzbuS+Y7q$+(?gOlNgMs#v8f70Ou"
    "^~cxQw^HkWA}Y5FA!V%nndJfKxTuTC_IdlWZcSEql{wFbo#&W81xqLR{wQSQ={b!DMI+-JN5*c2+wG&LL#1Q3v|E-lBh!){GA>bkGQV9^WeDQ66-`wbLYg#t"
    "e)E@3oVq(Vf<V~YOs>av6wbUJAzl@@r}JxNky(sppTqit1wt~rmwFF`weL225$)axaEw)$Kpq{pOYw19xtJiW@eZz840}{9!o0%<#P`(3r^yNXJ1G0DISUwv"
    "Ee&^m!dj=%jQe@%b%mJTsWCw9GxVsdjcKB`f)y}a^c`Vg03Gv~ba~S$DN9eYIOsxLAOZ&6#yjJ;Kx7(Bh`kj)<S(Ae?lBXsO$sW!IJGXhsy$Cw2_MlRl}sNG"
    "m%a*;l3ZEN7=I1*RN1GGWQHxyM~|2CXl#++*27Hk%m>xe>9F0<A_E$sQqM^RvEdoHzrDe?A4<x(?$p1m`KZE$Esd70KP+aEP>twid`aIx?}BD9$Y^##b|X-a"
    "7YG{_*#>Y|>w{OZ-1kh=%Z;eS&!U%&{>=l8QUwxo1-M*!2PYQdpQr<O&`m?k2IjwgT^q8D6u8j7T2{E987i#eUy>@~t`R)<Gtnk&8kYf{gr)=TA>evS@frNU"
    "=Z1~r6_KB;D4~I2OxD1F6XHsvS&&n$SKx<548i_d{b$X>1=wdY`*W!zbOpL5CE9QY%NK$Bn_>Esx~v|UY*;FdG>!g2;6RGD=TZXI4l-)_FxO-P%u}&I23lSR"
    "M_IxNV#us-6mq(5w+b7Pli*X=GB7`4S3Dqm9K8AfV!QWF3&sen5LeL33<f_d7zsam^aNuMLnB3^PsYA1cY>X`%Z3E39Q1Se*@fV=%=dunR0=C%f*cL(;L6ck"
    "q(Cs>8y)md$!%o4{-nvFzP^fksJ`bIhs|OuIkWy?#bUCK@&o(>^mQ<@rC-QwBf2Cyy?<1WG6Ko<e%mGgu}V_QL%lmgYk_IN&T#X)R>`nq!ODwkuj08OgG$wc"
    "t3~n3IUO?2hMy4y<a{?^6F}@~v);<9=#rr~p=7}6o_$BpAbpzhMQmh>fLX;2_goXH38jZWu&ALMLJG$`H}7E61BU~Q`<MS*kKp=4lfjs0G6v}I#>(6PvGJkd"
    "$aofhnI>`LJa`XPY_h@3@ZI(QZh45)Qr>ZdaKIRGGXesPvb~tBY!k(eflVj#6oFJV&%gSW-XID{wo%U}9W^pqOQ(7JTAjY90(tnY3dU<=+Hl3~^kdn!!77Yy"
    "s|9FswK7*Ammgy5zV#0ZcOf{Sgn6{a13o+yN!;y&1@h4%o%L+uJ<u+K0h-X*$mFWy_mA|YMfjeg;0{qmPBR(7MPspzXNey~pr(<*VH@%mzFdpR2QiC7$jKnC"
    "KZI|~@S_K59plq*Q05Sq(UESFdN)zG!i`RlB2DSpr^lir6#OYu^SCh0D<shS?Oj*%{|!meUPx_UChM<U(XGs*NIG}qe%qMxtV9H|0v0OE<VL$fp-aw69X0)H"
    "rmn|;nL{B-HwK6@FCs7QHWXKVRByAu>kf*Qc!Me+!A9i=zY5rkuDJFBMB)ejpDKf2fuqEOg!iH9?eCUF5mGd~nE)DpFx;u{6(osxRTGT;*JyG0kr!LiMnPGy"
    "oLtwcTn2msX>SWJ9zv!&P}OhemzB9>t$>g%9?0OfPY-o~TrBnNHoR0AIc0@v7$-N|kl<M6OZ?YF(s{E{pX$k91|y3HVn5ZftxbExnhnQ@s^-}R)=oQXZU4iK"
    "Mz@VkIGYyOoROjg=IbOVL78+Mf8o;RCk=hh=M$apV$M66)0;4l3IE2ZQF9KwlA>PZvQBLyBhku1IwdgLElK}-?eHC9N&L=rUmXjs_j^k<27w(!_<(i1>nA(C"
    "FS^lB&!k$neb-TB0e#L3CBU@~xDHDW74A?o03rBvzd&o#V;XmdalVxZrqMqg3a%gazHdy%->&4_EUe{&@r~m+zfu;3+#NPoCC6h2&wN|If_XA}X+)m@LUUN4"
    "3tyb5j?xYaMCRa6+VB_l79_dIz+cG={5w#2cy>u`q<y~vV#qogL<?|v2?uZ5$0t|<FOOmuNetc~N}P$R4Qp9zN-g;!8#PTVOXy0W;Z`f1Q`P^a;eyRAUZxP-"
    "V_ZN`jMsbUXxN$&5*Z;>`_mUrR_n^r4260!?CCalh0AzC!t=WsMj5sOHRgL4pn5&p*aMcyLSgZG<1rne79RKe6Lw773sD$p@Us0|69kr!FpsEz!5UnRHuHjh"
    "K@8pBnb?dYDqx#Cf$NN;qr()<sqbbcCe6qvyDwM`&bHDaP==p+-?YFq@k&SAos{M=*A)URt~-7}{llqgipW6n9;A#fm~rHHFuwyddaqdfA*xb2GqdUFV{W1("
    "Yr}#rt-fy30t3x{Qo!Rjl@1DE?`Cl_I1GTE2ex1pO}i%K6h~|=u>(tW35|;3AJrC-<o581g>#>FY1@Xt>!d50E4HdvXbXI-XYq5>P%wCTy5nFZOQZBS6(?Jx"
    "TiNMR#t6go#758#&Dz(YwlA>&&`B#r=4ygL#B^v3X}2$TZdd}LT)Q^;%*181X-?&OMix}g!)<Unb!5s50&_jx+l||#yCt(+VlUuC(gE5)DC4`Q<6qrwxEFv^"
    "32KTe5Vuu7qRoF~n5NiD`k6uHC33iiGj^ujWus)vTssums;_zv-nu4~{qctCQ8h~!YaNCy$t-?tWI<cAzK+t0pO7!$Kf&+5E|CY*M61qD&L5T7+lY6oL<oPf"
    "Z0|r^!t~9TqFH@lO7Re7n7g2t&g}dAU94L79X$bOx_V1!Bp9IUn|1EuLLL?j=MtW~KovWthMq91304F!r*Ax89{=8arV}7mqLHDq0Qx@#MH|nps4+Bj9<%Zp"
    "Skkmyc0;l;NIi&iy{q3;(c!YQAI|`5|LhR+hA>U2X^qgIV$Ip+MrvXyrQWu06?zIoKgrCMIu}V|TwN1F5q9_$g6GB^M>~-H$`|8;C`(7JXv7WDzpC7jMy1Z7"
    "L4$tTZS5r7*CVZ!@OR;^pFK!LAY8rF>|Hr*&?azh@##a*id$=$Ku-ni;ya`C(>$y2*Y%J~Uk!m13`pN3SqB27MEqeD#pw{R!X~l@%CNhp)@-yuueEh=l;PHw"
    "(3R8vHu+VO<<8ivO5AMc5!6Jnf@W#Y3>BnBtz}J|sHSGfyrlxc&Hf||y1>j}_lKelxDQ#Gi8d1=jFQqrXt=|bkU7X9c~ee0f)?#LT-*uXIf+@uYYg)k)a>ck"
    "7Z>S{*Rd*<Vhf9>k<WnwI)42k6J;p)C%N$rRtjmrGqcLKuK|(&P-V$Z@U+KBnOCK8ERQ5IXi&*2Yy^TZo9@gOq<=92?R@Y0p;+($3iRk!jn~Wq+pVz(WuM>y"
    "uni@Vl0O^{S?5<K9(^e^T^j07otL2_Qg<TU6*T7L&)f$v0--3d&2x$PmotMe1@kk1|K^uwD`QXSG7sladH_Hw#(OU7<(5*(THR3$he4i#yWG%RQlFMlFO;5I"
    "$(494rc^t|6}$YNFw7eMb2s*XN#;y2FY)!<Qr;*o1*cHO666Zz`Qj+}ag=3ei0Ct^(SdlD(dIT(8lFPfM@oWCDBYK=mh30o8&mI-#OIwGt+Zz&`CQW#K)(5;"
    "{kOS`U+3`${R<tpDV3n4lwZC>$ZIq(aMPfc*s%eI;uvE^=|U1n<QV6^)QBvT8QDAQ+R8NmrXC4kJNx3HMI(mGxCxz)>-Mmu?#hSa16J^VCfUi~z8^|ub!ox^"
    "e1S92GiP&gnz~VIu{#ZZ5e>fFg8~E~(>jsHG1nUF%IN9Dc&5)=--rZ@Yr;j?uZ0UKkU}#bCYHCR1$zUD#k(*C7SoK4e>xD3d-!*-J?cDEJ)vz~IBG4~ufRMJ"
    "YXsnBiZM9(%p2(cFPW_0v1`=mar3z@`trmtf7U7RD#X&(sYLK1(PjeI&+no(svivCTJYArYqf{~^s#93cf|LZ+LPe9#OJE5_M(r7sE7npM9{^$>6UGS!DiGP"
    "vv#q%AEHS?y|39HzY>W~a_5Tb3dtGAop?(}Qng$1jH*szc0S>VW9uIxrPhJtjfG!8HT$WxB@8!WWm9=1&5RWv{EYd8w2}VT^lzQ}mt*kHC%@Gvf@W14CXW{<"
    "Zayj$h30~cfM7bY8;DaL#$V4JjH*_xh{G|Pud9E3$SQTfYw~7XfSp>9PtvaE>>tKDDn_SmPJd}nw*TJS?32%4JR!=mjyN&1$tnGp{!O!61WChgwWz0-Ek@6O"
    "v~X^K4<D!%UGW4#)<--s(QPkMg`TlyI_{KF{Q11F+hAHi?EAqFd*HOf2@e;&5ZiLxuK?P%ZSej?s&kSz3gH|ck9JlV2`=8t`9TQtnFVIJ63bXct)qcG-?v9J"
    "4T+AWUyb1Rgj!o2Fd#B@qmV>aUm9ZEBJj&Z_;uD)yH@1q(hDV|2~u=*$UMn^_iUGnOz(AKI{IjWP>>h@69fUnEAzf$qZxF%?1*mc@ujlS?#qlCSmtL$c*6Ps"
    "elz+IJDE69Pb0!MF==isku7A&0|@H$_oY8254#UT4~UP#N)!R{pj#cHG*A*$eH;j;|I1T*xD1D9vxkLaeoX+O%FM6P{BaGW|BZ3hF707a^X*ms(c;>tb>l>7"
    "($Mdd%fS8JAtMSnBv1Z(fH6zGR4NvJ)2wFKh$tFZP|QJL+r#gx8=4m;`hR)Ngh6|Cvaqit9zb&BE?QbB%fg(tknFos6U6U}{WHheJn_tnl_MdyJ<!2;Gk>YI"
    "VtU{`_?W*h*(wSw?}?587VE$_=MCJ6M!L$YVDE<APH)qi|KR|2UAbS11X@{<5h6{Ld^y;;sg3^{D9Cf-ZXxY4b4on``;<P*mp-((_w5N?6qEs!tYOP$!F*!J"
    "3}s$fbJ)hZ-Ijcy>$70pu==aXfh~;FjF+Y9EYiaRCx-vjcAMTF0;TGcsKdcJrI)Vg)ODYIY*}FUIr2kEDIa~iANMRqjYeG%dl6Ah2RkQpgw0D93dC{7R6Ye("
    "Z+voX)@d$)*u79<y}N<h<>3v)rc0&c4|dQ361rJG|N7`BIbuH^(iHmxC2{CYWE$!yo|W_HwNKI4^!VeO9CXhiu*l{C!EXD`HMWRJ#FV$&z;@O|EJ<3ki&2Q#"
    "v7D;0b~ap9BukSjN45-aK6d|)lA^n{>BvSmiXcp;R1`@QnjS_LQLIIG$rpix!Qbcg%1!X_!O-PA&h#LMR(sJ5&ycYfYrQxGZ~7>NWk-|{{U$AT)%!ASva%>T"
    "p%!VoEeg*>1$pr#59(5#ZfEpcBVA0gWqvdWXU2h#tLpVi1m-_BKojHjY@82LA)ncHzx}Tx43Yp;FnOl@id>>Kt%9Nnz!sL9&!}5WHliRXaH9wO*-Xr@O99PD"
    "ks2`E9?+S-xRP2iY+q6BvyhlTRP;7{%mobvyB@+5OhI~#6_m6~y7TF6HBDfCIgF=qNZ9;9*sT4XvyQemLQOdX()cU_DfKc?w;d0EiPdy@OZNpnC-=N%;5TY}"
    "!jYOUVR#qX{s(wUD`r9>0bWQ)4_A7S5VT0Pf^1mq!2wU|YbA_qHwc?0HT7+`#hFIGCOUG5N6&DXSq@EuQt-h4S`~uBN-7KsKsGS9``j4qFjTk*_T2X&tGU}#"
    "v@n)c$?bZGwiMEKwh6EB6|hiMFCO?GW17>Wc8VAte2K~i%So~`FweZ}dZ9FfFRTgMzL*E8<b(DlNuy$ExI;N2-W}3^|55dVbm<DGrG{(I{nre~e<#MS7YSqR"
    "sJWysOM9zV1LnF<c5l9Nz^He9qJk33{W4A*TdLQ}&atFEjf~yvR&8Q}9mPL$R7sUT1T)9I0!TZM-HE+Vs?U?anGY+PzOv7ovH<f!r4vMwz<o_dJ7)F=WhsqF"
    "@*0HN6uJ)RJv&{8`(&!D9k|BvRM)I35n~%u8APWJ#ObI(o<~n(JRyrv$wHzblO?f9<Hg_q^!l_YLWSgxX5y;(OV`@CdzjFe_Ej}Eayj5chKa%YR!iqksXE0Y"
    ">lX!~7HQ)w<)^qB{Zsgr0D%i?GK`1A$;k#@gP>VW<xCacro&>z7BvnVUPfO^5{K&Bc+_lHF2?7fG0obY!T<Q)yab918UadPaiY;%a4SU<yt$k47UV{Qih}xq"
    "Wnf}tkXM&(iVj`Wxz?BffBX4Q^*8_A?XC<`(~(D>T{jR_x2>?Rd5nUD!Myb}L5c-umwb0qtAi9%<LXc?5>zewDrxXA);4Vt-q*Qjc3)coqeU&-l9@m^tTw)("
    "+brdoGz(W_E2Y?{?`ESVh2LcrH32Z3^6_SEq~$B7vTjQyZbVav%QCrCFrfF$hzq8i^!^wZXO6wAQq?8mu_GvObB~8epg~AbW@G``Uh|C0YQwSW({h^+5SQ@R"
    "=-F4-kE$rY*iKrJ1ig$u+D4GQfQNU&1~^PRn_YMmnzlO(a{#!(HM^S8(QQ;lg=$uEBOf9@Xp)xU;rgsTTIGh%tOcZroXa7kUl%?zD+F^7mlRWOlf01&F3R0M"
    "zrPJeqAP9$m=DeUHD*DA_WEf=lln0P$cYS>YheSHQ>GeF({I}AeEx_S|7xIxa}qJxUpRfLRGbXQ73pUxI0}d;e$DgMgaY7nou)mZT+;?u5L>WOVX0C$3pcg6"
    "DiA*Ac#SvL_al<GMTE>$VWX|O*X33I{-{S?Jrwp;T*Kp01AG=3my4pcmhK$NWrYhTW^%jmM90_08g2|Kp$6Ozy2rlK-}nuzS1CFSW0tkCRUk1P`bcgDLOV45"
    "O=WN5AmiUYxCSQ-JBam#fUS_eV0S%0$y)Oha7-L0&e@NWayT{%>tjxkhghq=6&IRaCNZ;X973M+PxZPVBp>|E<4^<F(ZHHR4sFwOB&*_1M?bd*V83gW1@a44"
    "-4qRJ!PA&W;=!>|i<d6?4nv|b;8-N<B>4pTmZL!DKMO~f5U2mnh_oTR;>3$(pU68je<M0Z88noNiy$zCT#>p35PZA4Ue?m8*)f(j*;gz&_6Lk&<by{gH@60P"
    "WD3)}k`%2Gkb1?N<BT?L0x@4*W$>%XrrFx^-Wt4hVv3WyliWh_PsqeKaIcasvKMRWFMUFUHiV)<n~Qq@WALkCU0cVlPCeyW9hCPRT<0QACHl>`BUj~&Du4B}"
    "AVgCY;JfH_6?yjpx1gbEm@)sb_FM<+9t-FnlMxR^$Jg7Wx^bKIdz~JLciwin)N3e+)qVhm28;{D@2m(LL6Kq|$vG_f;1thgDVw}S>jSSJHW<Xt#C%m72^_c<"
    "F=ouTBVJsBo^tB$wR_3+K~2W(dFLCP@#TK9d)BaaGRCzs_9dmSzun_sbm-{(*x<aB(WCzu2H$ppFvBdJfmh^zycp+RZTm9d32d+yF7X#K^&bBA*~wd*_n#j_"
    "Pq)BQ?iz9qlCU3q#@XJ6ZLh3?DEc!IVqU!mF@9m`$FT73aJcMmgY7T-;>;jQp=&`>+R#tKQm!n}TEPKxZ*yh<AP(F;OFzO_QB&95Y=*Ei*aBQDo&XbfDv)L3"
    "mEd7IfT6W9+fEDr;k-e2Aj;{(KN2TC#kF#d#jnR>N-HOmPW8qB%w92^>2R(nWo$c)5e+9!0{Qy}2b&-l+kG=QU&Dq0r7CQ69?xUt<`}&+NM~qY=6<{j9L3`l"
    "{$w7Zu#@2(=786n3AaU1>q)x}VKQeIE%i%?;--#e#ZC8wU#^$pHBmTMGM!bc1Te7W>e_)qv?GiiMR8+O^h&La5ac(`7P{fZ2xId#^1V%hM%q)f)D^7Q&%xVU"
    "0E7mL(X6V)%+kwdFrqB>f&L*x<`rz~g96Z<G0Y&Jp!cPHkbl5~X#hzvCkH1NHlw>A&u^cXYX)uga_AkThw$GZ9{VhuaDw)iJ=(sQx!6$AZ?Z2dVlNfR#?Hua"
    "d%HBgTojDXr(=w*`(OJ@@7INvV_hpg3BU9(>C3~}Z8W)$&FA1z7ctc8nFhF0NnL$Wis65_a5VD}_uY+n^1-)qZl**@H;iR(8~w?cYykIY;SoMi-?fa33D-DM"
    "=fgu?e<N%e?<-3??m@M%VDAt0q*1!pFG~AN(FsIWJKU^|2b+3dry-74NZ;EhBzDuLv*Tehz;pvXwmL;1Kxl6Pqx%an-QM3xWHaGBwhZH;WrZHdEt|23vt{Cj"
    "cS3NMCC23yeA&TnmW`HO60Nwj-8f7s*P?|+ohtEfU{Nv%3qO|2bq#BTI$L<i($Rm2+~lI*SE?e%aR`)64*dSs%f+*tS<8|;U-V0>3)s~s%&~<nM0JKgJO(c9"
    "ADM2M%9H-q+gOu<*FGn&Nv|wW+1MCaH@II&HgJ#=9Z2wGnK|_P%Y--KFXfgNvn!6L3FiRi5CG|nc^tfT(kP`@kNPOF&N(Lk$-D&7Nja6f84`RX{E-I?w-owb"
    "ZEra-=%BB4e;mM?J-DneS|kt~`+VQWcz`7}6U#QT?lsP@<HuBdQltyvsmQ^CU@xw{=Z;9G)%r$tSq!<}l_oN<%=g_9x>PN&xL54jhl%yx{m)TDy*<UvlP9?Y"
    "pd~*@lV}yQO<bZm5Y&^<&f(M9QSDDyRx_HdgK}p($5GsbZADq&tTN<+{y*08nh}e)^WAuFpj3#sHuxw?>)i!l%G7i~c<|rJE=7kshlf!z5WANeM!cKK?bod}"
    "eFm#dfVyApz1ACb84`NjVP)zuqce*<t~RexZRlth`E&eeEBz0u&y?9B@K}g+tdUv<>?U(59%I{>bubMK>n&Ug!6pJx_IW@=O~_CaV7=*?D}RCDP?jjCjvHy9"
    "O-Vfv>ul1%p9_3b^8TBZeUCzDewEAX__j|`h%;v)Z`R4Cx&!zk!y;}7Rh>pcG>x|Iv2y$by)*U>NF}V4dhpGiO+1I0Y&*H`%9v#ii=o`LC+m(fN#4b-DO2N6"
    "KPqk-F(IA#n^{#K^3;af9`G&oo@%T3HC<&6VQJBh0W7eC0*jQt(gW)dP*3&Gbrt6Y((D_kFRXE@L7}xksy~Pmce4Y_RX`{vphaCKAoAa3|5kA4D8X#9#jBAX"
    "Ozid>4nu>+Ww8pWQ(PG+7n;*}YeNfo6P8KBKzRbxZ&KYOSR2+}m=@eFV5s4BnPJb*otxRUy{fH{)dEDT0!(F?#N;Px4b>1!-j)?tBdueiJ<bZn=pn~iBoZ(f"
    "u6+eEsSjW``HXn#7&~-oUpO?aoqF!?c@4r{gsO_TM)ws(YuM#_hZ&MJes00qApZgR2PAxk%y+F_K`W$@&hV{LA6h=CX3<kkI~#_q9-EH)e#EDu@w8GDlV*7^"
    "dQb!MW$aIjF&bY861PSo{_fu(c2K@7a1Pm|`Gi~XkNYERz6h`+2H^~d{O43H%w{VSWK&`7FWVB-?8=##mZt+HP9a4|oZg)vV#FSR`8E+{KGkb#go7nH5LSSk"
    "^i!=CH|tROMowsANP9kk;|#>UnV1%+O(oxK`iZh}a1m0By?mTT+CH$}D=<DDUjVw1JO2iqW!U4j$7#Z(7N_qM;me~%D8gYU%2VU4rct{(dD$ahew<qK@D_Vo"
    "DKzZY>)qj%;F4bvT^#@#Dit>I#3Dg;y$jJ(G*ZPcd+^Am7w7j^;F|cw(Z~cf@il`<_Te-t?n72H&t1=b-&>bAv7l)E?b`YM#7CgU{Qm(BR~x;?*7EE|8)RN~"
    "a$)V!0!~EB?hNsB-soTT+PeWd66S%^`dNZ1dJsH9HG6us8c)@Klr#wNM*-p00KdwdH5#;rpnSJl_(wUt$zx0^<9mn?JJj-!!{qc?zB6)tSE2ra&zVscf>l+<"
    "0|yeZ{5nH7a&$`6eoM&!4Pvr-=_D|33!!svCgIMHh|+!-TKy8~sGd)hTe{@HPChs{Bhegn#Xe5jKpY<LG6#kMH};@P=z>sL>-*!90fsL|YRLi=d^Crc=P=Sc"
    "M<q?i>n&p?z2L{l=D(RN9*?V@a;McEbkC;`ScB4=YvA`(BjaO^Stv539Ag)U1PSqWUpvSttX|=rUV3if#R||P_p?`_e(6;ui)XM{$mdzx3l{WBRguO}N0v@o"
    "-1L78h<+4=-<|9=Z+hYEh5XDMKM<uP<6v2uyUN^uf=xrxrhUI-u54_UyQ`H<^L^Nti;WU?9JyRX6bOhS?UxuTNNHMxVs;X&YAqLJ92<<Hb<J_?fa3GZ!&V4u"
    "AA8W9)a2|$nCl3+5Jthc%=Sv<S#!>WZDM^<u!QWP?7c#q99xRGT@>Kd>c@zKB#>-;AB2A%@=orJ*Fi1|bM6AQtW<x{OrB``odbz23R0lhx*bqxDMPCR6Znf`"
    "QXqR62!DCJ8hq0;`tHo2^Gv_%cRWm1Yo4?o6U!2tFVI=IK+>$8@9OA|cup2VluH@t?qSohqOlqCvYqcMM8M4X5CE_!-R)D>X6Vrze-ZQf<JL^!+Iy!vhnutr"
    "u@~jNS1z4s-O4r^di(eak6n3=H$i?DDGt-4u+V3ztw$w>hkSyRE8@zP(1IsL%Hzr~vRZ70C(tSwqv9;rgQ#Dlc&4cZaTBRFU?@-Cn4a|gT5U#p^Exh!Uh|7p"
    "W)o(9BEq-ZO(en9uII~Gr>Y?E5Kh5wQF31HuOsi`vHvuB+z4{$dDZblg-~DQ3=Bm1cw4Q6MPs}iv#9O5qdB)tqQoX>(jT{KPTm~j?&xcv0M}=}!=!>fxzenb"
    "Q%Yy%!D;}>HLBDYc5t`RKyJ%14;wWm?Ezw?lm)efn!@J}qwFz~G3-qxtZ)IE=8s`vISls2Ds~a**itc>UOn^bEn(i<$}gmpEuW(&$stmJ>3NxP?rw%3T5W_u"
    "LhiiflJCU;H`MlkUc7)&18@ueGPS<TLK>MI8i*81FzU;#mXwgxp1}=KI)RaVdR_bm+m(qD68wV&Q!V2m^Z+52xKLb_KVigF1##kxyt*%JnYo^FzMKIsfUuHr"
    "dw#g~9!E%pNF(`vm|SMj`w7-V<IxAVeKZMGyMuLN#!-Qofz<s<3@$epMP*%!q9iIaZ_Y<V-O|<<T*GB8oS1{>CFp5&GBJ3{2&+~d#1|^DJz7XS`9}@88O)5X"
    "`Rm8Z7G|P;ZtK(AMZ9NQiZM;&xch^sv~vD9+#8eB#=QZr0%Y#&jv!Gk73VkN$%**j(`p3IOa@3a(tnQKryX8R<59p1J`!WmNftO_YYAm$nyEXbY<kpYv2l9z"
    "dg3-h^h1)V2I0#cK0}1Hnn)^F;Fa&%-<2p)8VHZ&ol)db5?gWh+=dpHjis`?O$A*|hJez(4)JsP$<#*yjyPphhqvmaqBiV+9(sHzWWehAmXKXUIQ&;hCR4^;"
    "V=m#@)kZi9(}n7vz}vw5#550!v1ap55KBxu5(e`G@VcD=6a_FN_Pg{r;ca<kMA+K(P<=0ljEfRZu`Z;9a?uO!UV6IB#FZ*jPksI)cOe^vhWghiVvf^e$7PIg"
    "jXxR=%N@2mg$yx`OR0}&tY)akKBF8n`e$^ga{mQ;!?K-Ru+sG_-P++13r*OYe!su979rKYvHq*@pE(i?r3OWV9gDIfgzc9Kb8aP@J);{Y2=YEdMv&j(2!nJ?"
    "RgKN_sYv2~K>Q6v0{Z*8S>DTmm6#2Beozh<i8sJm%NI0pKp?n3@rkb67z!Ef>7a(;Ks37X4@U_~EIu{EPo)~==L+#!P^{0}zhx!8Jz4r*7HJi}qqMgHAkJ1l"
    "EII0uZJe-K@+ZBQz5Wi`yHl(AkK#Xf%<!6G3<@7@n^5%ub{;hiCGpD?%2RkbgB+WoFb<0N%4i6MD&Sg{2PWXAS+^%T2DslR4W2-pm5@e#a)s5KX|?YB8YIft"
    "Zumz1>o(&Q)|jnP_w%7YLSUq4$8vEO9<)!#6zDLCJ!;=RxF}1_1RN5#P~BsIS9W!!=GX-x`SqiXmP>Qksx<3A3iIO&Sgv_CLN=wTZnztBztOy@m46Qcq=j;="
    "y;&cyS2X#YGAYWh`Er)w&az)$W^TG*1a%zdqmgf5r^=QX?$N+`!aw4gN8@hgKh;4Ph`o}%rjeO!)M+LY%k)DTZ1Lu{Bm3`jVmhMg0}JWuQsc`#k&+g)B%t(u"
    "#g!$pEiBiGCGLF?!{K^hFrrN`&6HQ_stKh=B&$8fy((8@ak3UAmxk*$H<ErHX1|3|krbSD!weo=g$h;<f1i!f*UeD~LCqIC^BES%*Igm2UJF+>b+}9%^AG8O"
    ";|%*#Oci=bb_G)e%x1kk_o!Z5|9gdW*!ef*FjQ}OOMM!CU}6hwLEq(Eyz5V9aoqU~N3v*OI&|V^OFIbM;e`6vWh|$pV&SPT4&$jMrfm^#|J_({u=xp+LtV1i"
    "b;|apqwehdt{MXND>%jrg3TOzv6B7s6t?a5+<ervBTLuCjMN2O$D(jPy4W=^oL?sPHr}!u){OTect$J&!?`lnm&rd1V9FpK!t_Lj%UbnohdQV5yl@E!_1U!_"
    "p3=+7_S)fMeL~~mnWPI5uBc{abY$oE4=?B=dY(r30f<)7%xC!pj#xC@w13BAL5;AqP@x531-@qJO(0>QZx6Bfhhg|avFNYns)|-pn+KvYSBKxc)cq0asA9g6"
    ">xNOahE9@P*qW3&cuC4d_%H8480z)sO6_Z;=xLydQ;~KF^C4pm4)&@;8)nL5QUl5muQ?ztv_Vsx*@s~)d$J|NfwH)qVPaz^I{NBO3K2*T^QErjM2xdii53ea"
    "qpA?4Nj8%YrGAJ`OHSrahgC`)>E)TEQL`76L8-mlYB3NeDytyU7})4w4!igIhL*dtuKec3PlSF~h(PimI-OwC(%Hvp;<&tn_gOX=64G!{;h<~fMUIYi=hQ6%"
    "qKm;VP_gq^GT~w_DORPj>pHXOr;iw(`ZG^CVSgzizlNMDJP3|a>|FPN9yrN=-7E~1giE#c1-82(K^%6oNRtS|*aY5_ZDt%R@ujeFdvqtj>EvVHDc{<lYHFcv"
    "q6Sl*ELxwHr*y$&ceQHWqBU1HZh(zOgnCyJ?p_&w6?53ye^**_by1#%+tB1QZ^r4GhECS>`_Ewrk(f)?n7e~3G~1qFlQCpq=Lh1+)P6_~H;G&w+i^&{LP9RN"
    "DMsZt+JpV@7ERpzG;6^>Y`zNq!MT(tJ;MC|sh+d11zVUo&U6Yd-Sn=4!a8j`y-OjhdNswWBL-72#f33;DCRmXGWh*o(0^oPg&ddMspRZ~UVK<L5<9Q{cw690"
    "-g>Y+RV9FGP!<w8kb?ag#W|Xa{Xj}Qqz_?LGqN2CZkrD8`QdeI=e1Lv2<v_ey15sH=g&b|;FGfb6m7js9#S&Y>WP9w7hDS2>0prbwA^Gi18_`?;EjvJ?PIW{"
    "up7b-2H#|bti>`kmzBd6fQM%^f_)mCzbHb=K?&(TbNCYLnnai6+mQ6IFEtlH@|$~SR5qX!X94dy3hj8k`FEyz!+_~3jGizC$1Fb{R&Z$ta`&ix^=j%XH00S4"
    "cQ#|sxW|!=pn6D98D76Lt^~ds3-@CZ_{yUd>it}tYRQ5&irkHcGr#>17h^RD#Zk^}+v&DKbEa=&VTOKe)i#@01crToS0hb9v$$8maM083HA9vZf?rDMFErKg"
    "FGlJu<jyT4@WibgQl$Xpe9Dgw8TgbsLGyM}{y2;RRKdaPTJEO;ZRk`BE@D((-!E#&0bfMgc>}D6bNGe<bz2Xq;YAvc^<o0pmgA<L^{^y?Lx(P%tjqj8uw8%K"
    "(!@)7P%&lzjrO)|9=+Cm4e2C3F<7H;GzoKnu#m+}eQPoG)ko`OSWovP4W$e`nE<Q7g!CuZ{xZ!|1HJ%tt#m?sr5-5xEbr&53hbkIC&z|sa)jp|y41Mt;UT1B"
    "equ5feEVl+xM2_jZU{pRvlnSA0lh4$P-D}$d7;3Hl#MASuy84(6)7G?NCd(rq5x&!Qn6cqVKR&*(i^UOPuRGC0~?s10+w2GI|Cy>+AU)e8RzJYZHn`Z2eO6T"
    "vmB|p$CEGkY0Xjiu4*T2W~dWWy%s01S<fw;%OTEJ|3aZ#?;jotSv4{KvR72H8jd*yFj`>I%tB_jr-`awShvA!9MG?HfDE+BE@{6{@oLkp!Ub~WDHQahP93L4"
    "Twakva1*#z>i5C@2)6ldm4%@UGq#`k>j3N@$CX#nKk7aZ6T*}h$F+x3mU5v>S(WJ@IT*=hDA$DTb^zGcJs%rY#<DaSzS*Sse^)o5C{K)00aGBabpR%_QMGru"
    "7Z8&`ayStFnd4+en&v3CfF0TlUn!a1-m2Eut7K;2k=rq%F3B=XJFaMG#n$~s^B^y$pFUIu#R0E@h?`cC9CWWUP70+9;Qh<{6=D&YJ_k8%`MzrnP^R_k&M-p8"
    "!6#~y*|2-*Z3}tWkj*BCCPnOS2@SFpzj9YjXq0`=x%vFklG97S4i~xi@B!oKcDBBjm;>wo!vfW{J!!K59%IsHb~?|m$y5;yrzJ9jWq<;%&~;Z5a>dSqLhDWt"
    "E7~r>Ih`l5v=fF`fFy{_uh5kO-bq7!C^xJ$`|rrKwku;GW&lj&gQF5VI{rYl*IJd#6~`8ei}0kDA)nQoH@$X?$7b}djxmXEsYJYH^Od>$C*b$zK$C#N(dSgx"
    "h;#bOd`E-~lJd$36iEwMV<0XHV8_z}i*IAh=Unt~hmoS7H5&zBhKL46RFH2W1S$n~QpFUp)YGcnw=#t>;a|xfKb(Hh1-F8>U^LyFlj56R_BhtW6O{e3wEeS0"
    ">E0f?Ws3AdM+VQMGn8x2xIbRDXDDglJNws<DsfvBnk9&E(KaU`g=zJTUY|BmGwl)|vh#ofVWctORI~<ecp$8M7Ayt%uSfh#sq>88u<v#7TFtZ`0(4LRxI(jL"
    "#jeVRi*_9H+IoOBt&@kMhLPBqn)V}JGroi$vpmmecFgYkZ+fX&#pl|PPsDbu%neP+;(2~E^Yciq=oz2%Ip(CuF_3oG3*{pZBx2Dw3kyWXl{`B)g;2Z!CYg5b"
    "a?D!u>OTxbn<dA&j@qvWS(uKvUkQOki$YkSqJ_{$h90OQl!;4I)J7YB=&U|Z6UF62$eQN`G`cxMy;XCc0tt@R1UPc(Pd?ZW2Y3ZW(tyXtR%NmBGQ#kEgCQQ9"
    "rv;SKm}lx{-fey86;bI0pD%KP^#Lctefmp|-Jldluf{{$-`keEJ)>a~^K9Dvy&h{2kNm;k&EnWapbVDaXzD$}VEUoCr{_hbwu#Q%8{%L}O!)<sixX8R0AVT{"
    "Q=n0YqN>S>(e9B#;6sOimZgMtFXY_&Dswe&f23!}Tj9oK2O_2>itu-n>SH^9!)KlHOGAx`r-%?xigp6DAM-Jx{B}u#5vQqf{=Lbz<1LBhNU^Ej**4y)R&wGg"
    "YpBC;$~La2{!FK24XKj}3^cO`<Y;3px8dS$RW}9+URXW}MeaE|;W+)`p#AtvwF0UJ8LX<MmAt*0G<57{+k>f1y@E*xGh;Vw5^j~>0)i#GtL&M{gz7liP=qvB"
    "gKKQnHlkeOG<QZ2FkNKLeJLWNPFct42rAzT$+$+41Lv3x@1$#4Xhy&A3qD$LSVf<DBaO1nVGRlP1y*8XI~XQaSH5hSk90_x(y7ikVhfTd<q@SUuIdZ^jgpPG"
    "wXDIf@L13<r`KeF;PcavdJtyAQ~G(_{@D7>>h!eUpvrliu+1a~b3t17%o32lWv7~c=yBuLRgrdXle?d=Ibt;gjW<(*FjV+xBfZ*zMkZ~5IT>LV>sWF`oWK<C"
    "Re+od1LQT3(uev0-G*tez;&2%Hc_7|t3H>rQagoFw<W*|04_}fCJ_%KVJIzC|HirRzw|aw*C$#;2Lw_qT^zyA;d2KaA^@uZb?^gnwFwh&xG3}hLpMS<o+S>F"
    "e7eSUVbUQrf)vZ_z<)}Ihk`8oKqP`)(T7GBIfgUfms>Ryi5Q7XoR&h<n_`t>#j1;vBJ@<z$K4k@<tXcBwcoMwu>k~C*)nvd>DLLd-S|Rup^$y~uLzD5IT927"
    "V;$SVwF4qLcDM{>7Ejn6pvu68*gmrHD&Fnh45$PBRiMj<y3y|5e!p9-qzqVwG?BCF!ByC;Vc&~zDlL5jm}TMDaPV0h9%*^j0IelhlPAk=RN7_S&2Jkip^!rD"
    "(e{U@1(?AuV5bbgZ6J_EKe}xoRnA4JDE!P4<JDCI7W=?nQ%vlKbA!?kCF2-N^0cm#_R5pedlv>&xO8nYJ0}gjZTg6)%!c!k-Gdwlo1KFON9)^O`mz^O$V<eI"
    "kME%ma>6pk&5UcM9d|GbiEt}<e7$0S;%ss)SkJ@ub9IkVtM+!pA4fwU@P_J(zQ~E~#W~=AGv$(*pnM21tGFdIdIm!drTcb=9@4W8(6_VglK+bSHt$yY=kiD+"
    "ev)Zm-0*7sU=4{iH$hUI_1He!eEe|j@e^vcOBNYb-)~bgNcM+lC5Pqp-R&>Y!<tX~CuvNZ?%xNUl{9++aaHy~PNQj+;+C}KC-RmhBM>u>ej-w(MDOEC8Xn_~"
    "u9<Vj8hj5U^q?gkih&|&Bk;v++|m748$NoqGqtbU2hqxK#~f!Y|44LWa3t9F8_ZC3nvrMD)Xn{%(qw+MQ7qJjZEo~C#g|nE?=HWIq>b`#3vglv@5B?#HusWB"
    "hel^Z5+#1xumcC@(7=KLSaQ8>zb{f-+`z}MZ>UZoz={-4S4C9_lByb}n#i2W%WN#OfOTV_99iS21CE5BIYR7KSvr?wvQoO;jq!P%M;h>V_F+HuAukjt3s(1c"
    "V;q{n9o6)_@Cy@~GzQfHyX_VN;gxB%(LcP+)nB~iG7l3xS-mCHb7*>?IqbR%rFVUJE3flfyOZXkP`(MNL1bX?lngR0sA0c`XnoZmwZgN!W-(ecIL=;X4%D2!"
    "7mW`|l<}PI(sgKG(Qe*hdA<1>F&a{WW!3XMbqZVK(Td213ODT1-}p$r%1^gOM{~CZAk6VujQ@7DWi!$Gp@wT2Gy>$ke*i-!3#3}fgTIAT;{sCt2*KdiLX6g6"
    "2ug|GT!pb7>VD-Y8Hq-O$B|d=iA$j}RUd&V@TM&<uqRME4$)h+pt!@bb(_NI)79pnh9xsN_KIt&5=+s>qIN6nd6{wRzoo~=TqO-r4klA<siwZqwIVUJl-XM7"
    "zLf$od4`vM@1!3Y$yMG0P+K8HtHf@Hy1tj=gU@op*)_LJW5#t?fQ8>1u{MRU_ezpL7}XmZ)}A#7Y_Kbd6NfYA0aX6U@fbLv`FZu>sC^*x+9o49lE$Ds;KLM1"
    "=Z86tH5N&f!I0-|Rx+zsKMhwL^sPkVLces4u}S<5Z*)|UIyvGnY@rY}on%1tAGmq?=fw?z2=o1p-0v<?2Ab4nqtc`QVGz{n{m;B<tYbQaocCmowT!KNrG=^E"
    "p3hs6m$5Fji}3tuLhq<d_0_+Bs=XviN0^t~;5C7p+dUBcTWKo=@(U~6#ij=7G7GIZ<lEm502s3OI)=qV7(lFu=k&zwk2Jy$P{j~zapA?$a|++o$sxc!$M8(M"
    "jnKt`D@A*m%eYvDysx#bZv=hnSV%9A^krVKE<9DN5n@*W&~l-DeIJx*oK?#+DjXDRDGH~9GktHONbC*2NV^Vrm_xpUpo~`r5JBP&oMh51P?>=>du_WZo3QvQ"
    "&@NcgF!%uu<nIt%+BzJ!LT%3rw7fke7S1<;>532~>Xk}#XzqC*?7tNlc^HwPMf>bHRNuyt&ELz^CJ*hC!2LqNbg^o=>SoxX*_0^k^5VkCI`82#KyPu1?KFa5"
    "Lvd9c99fasNVOaKx{@S&e?Xjd5wNHrkug7C0cz2dILIxl>p`Q$^JJ~l?-k^K<VoSbN)NY8-Wvl*+WS)qcXW6W_8w-;hY`w8lPt(^Y6PVFauWG<KO#^t>i3>c"
    "lcsb#{gjk2pUT36^0CrV08>`%0qs{s+bxG^53i^Fn_d0)<$ko*8OFE6tU7RHI>tWAHSwgPKax*8;iIK@>ugU}Uz=gwZ!Rj)mi;ObFlREKk#o1njWg005GMMy"
    "FI~o0%%ds0MICTLO38>roD~IyN)fk1Y;Q8#Dv&<7@MIbtl=jmXG?SAOOTlIdI{229yT6qYrgk$*%{sX{i~4&_UJ=jR0W8v1R{}Ab=DI>X=|1UwL2VGa9L_u7"
    "rFtca-Wxl{W2Hk&R0h8xn;@DtY>^Q_%~RX9!FS6XJ2zBl;P3vK975PHZ`b-ONFn3Uf>r4P(5x+0{G)^Vy<V6`bts9A355M(rZ*I8uOYH^T0L7Y4uL-5eRR{%"
    "hZD{GS%=&*bW{ILCFOJC)X7(G*ny3ch)o0+!6Ah1f;T4tozj>N{DrtBf0tx5b!xsxo?KAB5H@X|PD+leb1>;E;O^T?Yw{+MsW#E5q!7~l<Ise{Q<$w7v4u}q"
    ")l(O(0uG0lwx{8BI2WHLB?Ae2oumrvqq6fZh|7sWk>Vl5_iwkQS*^f+)C=qXRXLLc*cKfUy$9cUg&rx&-I7SK?u6(V(2%j1bpEh2e0lY?IecvTg6r9gWmC6H"
    "<2K$g4y@lR|3REl9NLnFLRI<vBfx8LF$8F5enJDT1-VL0z^|K8@I*QH@2X=d77!k$2yS*je_l67OYV!Q&ftr!zPl{VPTj)9?aWWlmgwuOEdkwMVujC;5avd3"
    "#Gp*S9CsFsS9w142?O;srM|@3L?0rI#En|+awoqb5Zh7u@RY&6RI>&eAFGK<7c@eZJH$@Y@t+8~DA(yQKUEfEh3yK~Om^e?h#X}y=igNuq<17N(k{IAN5o#x"
    "Qa&)Cwf!1Vqu!~Wx0dV8cS{Ec49OgTY+$xsR`i%Lyd6}@k+10Iu5nkjU6yvtASCi$Xa=4rrxZH6L#c;#g=S5XO;KI)l5(KKhodsr3gYSbcic_Ub(<&Mg@@u@"
    "U{MEVhR&_g!fcn(F_W{n@4(BuD8w*4p*(hVAjD{6mqJh!4cDGF#9wE`Ad_f@URUPW^)1kik;*h@sHm*)mJD-kf9@TvLy*jX2+jE)0aWZyp_Q8|568>^<oJgQ"
    "p=p=r7z46RYnC}gA0VC9kjx~Aq6<s@t?I^SI|-S9s)?lTq|l)l7cf`CT(1MSn__hwC-;&oW88x>dWpYcf;rOw%(agt`5&UD1QJ=D#kFw2we9^4^TW)nA&FL9"
    "<B~eLfW0wo6X#(YEcLDX^77fGR&@;&m^Sc#vJvbRxHxPBlDD4k=mV&0xPK`z0h+?lAwINRVa})qB6AgJWF6>I5;wpc)d#6-xaUPoMB3^Cg?m(my3E_h>oB?r"
    "_=yysJ)VQ(Q;!URQCAdWRYFNAM`>q2$Tzs#aucQ1c<3Eg(f-P}VK>r=-b472h!n0i=!CF^q5K>2-*OH91FeEYvcdaxP=Go3Yp+pY&M6Kra-oKs1cDotahkW3"
    "47WjIetrIZ`s8O1{D6`<{-H!pUZatZPyb76>`5+@nDHdHyLZu+Vlp5?B*v;m-gaZ6Db&7wT}exd;+Bk0&`Wn8t52ev2ksQiJ57xRrnU9-C<Wb8RyZ`&4qhkm"
    "CvCwe5x!fAo!KTYUkxXuR1sdRkD@lIvk`C}Sub#MPY5mGl15Fhnd64)X{;#44gsElBQP%MwJpeqtu_PC;?>Nji!uuqWGCwE1*hIC3-+m5K`$DL=i^#$=~YA?"
    "ioRaJIwRYB5^tyS-kdDmY_03)aiTcNQ_?#TXu2=`)!XS*6R$v5#qB+_CTUj00e)A(um$R>nHvH?j5Vx(q)KBm;JNiA@1N6`8Ve3TyVH{Z#w>RP#=F%#93$A4"
    "Lcp>xp^U&Mwnut;)teA8U3gWcVusUaEcO~DXgOa9Ny`WsetICARz(f$IsbmGBvlm_Vc|grQxliOyA`9^e7--~%y3&-_$j@f`=YM^Bccj*ktAx|{LM(}QFRAv"
    "UKUl~I932PW2<C!fP`b>C7zCsyOxf#m0?O^;q<=kUz%YfOd~3Ddl{muycln`t)0CP#Dn;`L`qa476nAq$Qr+5(w;AhtNHE7lsL+?MzjunNZ?zjhQ8_--{LiO"
    "lL1nQD}ZS2H){R?gf@2Z+(jp?FfG8?2dvnfPcGd6okX{Ne7w;8)cKS0!5PAhjDWd{b_YZWg#o&_085bku$9JYga7e&a*+T^7Zd}<!j!E8MR>uphjy{d6V5K&"
    "ZAlg%T0f1(A9zG{F5xbbWKBRlUW*Z@RlwD9*gqMbLjJcgR|$&cHeIC3qO*PlDx8UWk?}hdHi`do4?-G^EVpySi47ppQeg7!8~f(CnH$A5N~EpN;`m26E9x>a"
    "=<vzV<4djk#x0ZF3N034;1CKP49_e>096O-rT;Ep!+T4tGyu){7wa*>Q~NO`4T)=vBMw<5xPuXy^rT9ZA|$!bQxXPtlCEho$vvRgbo!y@OMaK!kwU^d7Y<jv"
    "duyq!oF@|b`%?lZn~NfQvM;X3vYhmTj~r&XU>#~Fc4u>MiC<t(;}$KdXrB#aJP3n1o&?c$vvF{R?rUN4S<q(Wi4{PF7UsE0Ug*|cOTry__z73ZYaQt^Y7rsd"
    "3y+^Z&PokcPoyqs+PA*$$n|-9(^f4Jy3baiD%5smR)}^g3dm3^m`1bi1jbEBzepV2xNn$IfE(EqgvdIL=J?FM#ieZiPVv@4Ti?c06%9NiFz04}W%=VaaPKtH"
    "9?_5KI__BDcukg0stWp<GK$s|$f)g$A4&IN=2j+B!N5vvf17fHTEG_onY{8E-0WYQ1U?p#-PZ5WDc=jW*#=ywP_F~OTYp1Jmy3DEs$A2;RjD`+M3d8<@fzcb"
    "pTuk(6nvi2av?iipoRckpz5HASb`$`awBoTVJkrQooi;ve842IY;XEj50#y*nkHIM;HOWfrQ~%bFSQ_;l2}|Ly?W5W10mkH;U;j!su2)%kUI#;iewV?P{D)F"
    "E;QZh>`%k7i2n?Wz<XS6<$}*w_N>wYF@5D9_e|{$jEduH<(7;hr%DTS@NRhG+lx_)WQB=fFE%O_d5p{Klypt`VPd>#eIzp6%<o8V{GDgZ{jl}WnL7@Q!(PIb"
    "SfjmJD|csq-Mgb}TYf8-0Ai9cl6A&(Q%}a_08gQe)dz#6JMQi_4P+Y`sh%e@R)+(Qf6e#x7^FCapsMv+hn-@L@VdFy|8Ap$xWxEd-*Z+9E_q{njUYBr0K%O5"
    "sSzM9LxNMH-7nDT9N<_3oWE>Y8I@W7Gj&u1%;=529~}hZFthE$4aSL+vc|(q;>Ecz+=y@A9;`8G#|=LhpqlL*x!R5v46ai!m)R#q$S_khFDKGHCCM!|!hoPS"
    "t%C_5zZ^B26%I&sX^M4OLO~G(D7o#ai93;m{=%@E`n{&1Nk5TR6U*=#wG5w0Km=(<Z*#DEpM307j7m}?7QCC9r(m~TNv%QDcFJi;x5F-AM=ePG50iX5dyS0S"
    "GJrPlw`02kEnAZbP6#e5iGfL96GfgOh@*ga&S~$LUW0O1DA_6_;j_<aRAr3yzv|76-O%TKjz-o(czWA)oDPeA%%Sum1;V!JXy`bln;(v(6udU2ZTBU=A;7w5"
    "!)#6+)LRpDQ~oMl+sn%(`wV+z4G}e-Iv9SM+mhd(_5)bT52t&sGiP)|4<q}-FjgIz_&LFUQy#^@%n+uDa{(YFh^w&mWMf4nYVIBo=~g9~Y>|INC7sUDYNAgZ"
    ";eF_63d6MFgRkZG-p@E8yHjnIHn7Qn+|Rv&biV&%aH9d2d;kU&Cv1<9ahq>GHuUTElpbCUDu}ezjE1#{-`zf+hk*e3cKV(HO{XhTnpOWo<}I>z8J|ElW}V6Q"
    "hCz+?uslsO=NG=1r(@sBp`0Qi?gmvm?*kMv%w0`~SSf*p!g;qt-Wt=Md0huBeN{%{e-zfdKE>!M$feb(*3|ItNKgtdT+r}}Xu9r1w@PM1RnE(mS<DDX(hc+b"
    "WK!EN%Jd!&A-Cn5`-hFO)>&I`jUP2Q!AWTCW3jQ0Xu_p;UBx`6JZ2xn(`<jP6}cm0Dvo8PyE+3JHUZW+vIQet1BsmT&C*K_ti`jgDdw{}qB5X-_R#-`%>2+G"
    "`s5dxA#asg#RS+0_ejod!NpLYb3NrC+~fxs7WjvHSd=_gjdunakj6R1EG3nJBdfi>zzL7Zv7y%g#vKZaO=-P87N7@bNIfc85N6kK(798vUsz0N%)$9SD{8E*"
    "3jHS%SR52-ppM7qV{8OQKUUPm_EU{LnlL@tE@E_OEZwm!>`vffW?q;dw9~j*-h4F_ivt^qxZ9m*s|O6RH66mZ3RXRD>q#I(q@CQrYxg-4P5kad=XBg7Fqb5X"
    "^SB2KCgf8T#1sEid4>RmM-t1U$NmM>F<`ZN*Z`wh8GaEsu=DE>AFi)My(3@YhI)_&ViwRBMy@LG3nBA=RgdZCP;yFi-<L05dPNflsk`&5C-bAkuF7AQz+0kX"
    "d-?3ymE?BZ#&G9>Gw4avgB8WLl4sK;oo4bFh%VU5C6LjM#}W(sVUC}*Z3am=!R`6RWA-enJ)!M)Z*9k!O|wttXMP2B5?g@H-36gEpYrA33Ud&Ql;OzNVmXO*"
    "Mn&b)Ia_``qdkE;6yRTy!LE&j3_er!L5|*-$D*l5&*O<dgepr))YummMb}@+L^D;4KOwoZh+=7Hp||awFp>h_AcCa6-W!BzPMF$wBg>ao<E2G~wSA1_G4i_H"
    "cW0D0)egdw4x^=_dxd-Qh+V~Jr7G}aWLlr%%va0Fe=pf1Lu>ML-Im!jHa5~JQacj}7`whXLi3->;UX^@F(0-uraKU@Wy6_~_>%pu2r$wNIAuqpQ}s-t{2Q*7"
    ")_WJM<2*2|?!fUJd(v$C-_#n4L;bktTCw+#t9E|oy_YO2GZ-kl;{Epfnp@jBpU-knA7fX45cwnSh>nYJ{@hVEWxzVW%R>KnbpGTguj7g-rPK_tmv3)OEU_tl"
    "7Ru2AohFEzgSWe=g*hcQ14(2gH8ZAo1btZM>JZD~x~F7>hbRlCPSU^gbQ7EFt`)>|fX8y%0t$VLq~VXP<h*G0kPeGizS8uGgi`6cJ21w5D@R~s2`_~AOt%@z"
    "Uo<~x1()nzwNz(jh6gcxj<aPKvs}lAEbn1WvKqZ_4pw&gS6Xf*maaxby9V{dvFc2hUn@VT{KN-X8|3kjdCB*e^U?wT-c2j3QN5F<;U!grC2f;2oP+oRc^@|)"
    "eM8|F5?x8L{oUrC{+->otL69o)pdCAoD0=npZJY|&r+42!`G*=VXfE2r?&&Vy!rb6!8qQ!Qp@@(vUzU4i%VufXLu4RU#6Np7tp<{qIzg=zbqj6I9THZ-#W36"
    "nKYgT?$XYgkTrlorzli|DuNmq4wK`F%TEYAAR*6(jrVnloXNe;M3KOsn9eDldU@sN5z}LvO#$-FTyyy3iN+}^-xw`8V<~Z`B>BCW+B^jBr&Tf=5&ObQv_@<D"
    "aln4uktYLCszX+r+r-mrUcJX7vGtC(#&TK~JQjYe8N>Q1!!st>fNFZ)nSrEO`hm!*42Wi}YWn6vPdG+%tSds;q>a`wB=hyJ;Ff0Nlg~xSw9df=z~{~XVt@8`"
    "Y1N^U`DbrgCE`bNm_KpI;c+0SxkMGgrg=nDZgObl(f?4cOBuPpDB`*rON*t)dGA~NMUZHJ>ifa=Fk_3~A@0eC)L}&F0j$i450qt(P&Al<Ynk6@FSH$N4kl}T"
    "gM(&fGG`hNJ5edV?vJQzgA7N(>Xy0xb-BqFO8Hzcz>7D5U-R^7=ciBfq3P$!3K7wf5;TnE?G(s=pzwP73O1D>7gQztIKq%`_K)A4F;hrRoAhFwYoQ7pd5TN_"
    "t^_0y9Mxr_$z8MuNQ0GN4wt_aCI?k}Srb}yt>#5DLEf$0-&^36#MJr?!Vw|$tYrzq3b(eS)>fb{;*U@BUozQrUW6Div0-)xab#B3$h2JdT_Xj16gITl)~V)h"
    "JjJrx84PCI`FC89g{hj)3TFo`RVoSQun@PI{=Im0fk(*Eu6TzLCVJHoMr~O1sxr;?Odf)ZZK>n4!uJD+LIs+<iU?;yV+nBmOBghpy<tXMYGhkb5M}K_4kEmq"
    "))v=l#AY38b*+CPL-_d7M<+LKn2WxY+w1+mb$TxnIT3&EpDoN`2i-9nLfMb7C+JN)5h8+gS@Q3MNzB7tMkt{h0MsH2@p^4~AqKezevV(rjZI~B-n3*dmbmFo"
    "?s3npno+Z4nf(oF?d#-Vfh91kn!q0TAxgNf^rgxnqD|L52Sp8;5k}(pW}+XjAS~D*Y>EO!B=~@{m<`Nz8-TX9@Lintm=}nh92B`r;}Nn%ht{LZzkNyS0a~n)"
    "Rg88LyeC+~y&a$z{u`%NUVlh>FM{Z1Qa|Htk<32F>;PkFhGm@G1Pt9arfn68LoZXM*Esb-4nu*vH>ytEX?2emjN61hgGf6Y#u<lZj_iBMQzxv@Hvv}`g8mC^"
    "bP76gof?#*y!F!Gd0`M_8))}$VER5NSJy(MhY-Y<<npzxvT!G)R?n$QRau*fSFV@g01#BV;vmD>_aeA^HqJ62l{HsFxOhxN;M?mwU3y#-wy|)yD#{Sx7F4+$"
    ">vc3OX~&d;1F}=wrq0b8%ig}WgEw3zIi#1}lMH4$Uf(u>n>Fz}oLFJXqgV33$$E<@<|nTk@Z)eB*Iu%;a+9w8&)eB*zWtQ%WH*mT5IGl&UxDcvwg2hpU-U)n"
    "0TsK7j#pqmI+ubDyM$s|NokLkPdM=p_<xfSW38`xtWGF4YEMpOE~Z2q`RuQA3c&;@(m%>tFdKr|*@~i!Psq09zA&vYM<C9gC!%s{c@F!p3e#^nG%Qpa1O9y4"
    "FducK9kwuH?bT_8-x~!5;H-}Tll-ef1TXX;sl@_5JDiJD?a)>%X(nBaa<o3g@-Y4;mrBiYzJVOfC4YSt5AiA~=dfuUqd7zkZ|}NVXrW6Tr+lmu!x3Dk(-zMW"
    "^pCijc&A}%9;<AkGI(@PI-HTPty!y2wAy|V)&WaV;x%=xh-YMTlIw2#pF>Ol@I1$dQ9mzO&8OGM5goK~+wJIc3^bRl`aX`)hGnU2>VTkRxWcbCJMj(p!MEnf"
    "ljm*;C+e_m;KG+9I~;;-!1`B?Ibeo%1f)#|?qW^-d;=cmo#Ea@N1O0l(RNySORSphWpP!Q^$z}NHOVjjPS&gJ{Kh_RMd}|T(SjakYs~i<@rW?C!$OCEXRddJ"
    "Eq)}(Y`hh(qp_T3Y24BVc-8Kw?QgxURljWg>!RinAIYAb<EY9iJJ=u69_oZy9%NSMC#$qa1m*3!qv)Vx&qx9o#5`yIKoqN<<>LFvCp(d|4OK;>KA~<wBqIFK"
    "AQ7I;2J3G~3YC^<hi2fD`!)of^Z0P1l@0Y4oCFZ}8&Y^ZP<BpQwVF%EaHfU0U<xWgnRSb+$(j=5k2!25mT#^#LXdX_ZPXbOZ?@qAeCQ7XFCTx1k2j*EIT;K`"
    "t+B;HOqCAUs(zZ(hoPD9UeMQ!9$51WV)@EE1itI+>1=e**d#u%26>ZfxLTGc8(!Yg+PeD}+B(Y#Ygzlh*(&MJi%x|gk6ouUq)rIXB2+6tZrhGxxX-|-8_80x"
    "VX8ih_IF<-OY#+Qt?oGAvXR&@t%w8mP1QZv^R1AXc;4{RbWZnnBPe@SSD>&H+U0BE6KM<}CnK_?cM_9xcs2R-)Im&GvcTOdep@#|;twYaxBc<5b8dZN0|(>p"
    "TX**A-$StYIZ#(;_ks;V7|{{F@@3Y$KI)H}F~q3ajl~oDOKm*(6GYLn!5oJ1a745z-3HWg<uGZ~T|hqXEu^#nMfkVu1h<?u;1s~%z`G?PhtaTvO`}rBA|9aG"
    "*{Xd+-J>?doAMKG!K=oD3uEHw>C^$fMkpBQZLvyKpYE)A(-@o_?pzipO=$n&It1e4{$_<r7t@UEkqotkxcAq$2K@U;!jWR-3>AIWuQ>~l=qIx>5D~}Rmod-N"
    "6U=fyT3$D?TR==;{pk~O^fqCV@gN-6X^ypm#9thHJBY9hk@&fttn-<vL&ROc{<)uGoiyZRb)2EN)oZ|M82WIWr`<+9&d#MPj(3wzaXH;bQu-zTOIU*?8zwex"
    "AXx93V+@+wbgeWi=)*mYR`r<^{ILrYr$Y75p#{c6rMp#Ba!-4xx1cFa#tLY$V!=5*#<#&Vg7}e{7Tm>z#l!Xk8Ig_ZFXF2ci1VxU5?zbwaO@*SFh~$eb&aRk"
    "=$Wsy7L{GJEqc!4PpM8}Yg!e;o%b+*qfQ7JPQ@X-x$}w-%l>2+t#C2vN&<N+c-JnSki=|1m?}+pQTl11MLeOel7~&Qw(q1jnk^S#_#sKoqN%^Y>SshzP3xWQ"
    "aWbB&pZ!e3j;1B=Yx^)4s+VXuHEyD}!HC&RVCJ9~MmOGaNTID=TIJwn^n*0~W*M$8mE75eZuVZuwJ93~i{$%;tva%gl)cO!;;ECoYt+Bd(-Tr_?JFh5HI&vj"
    "4avF>hXIkS+PMC<OV7}83^dl8_+?#TEYYfg2t~zXfS?n4iCx|1-ERv{>T+yjMD#P{k$<nXjjY;ks!2KpKV1>)5lvWG^wSK;PFWAvjFh-+L;DKrWuk1JTvm=j"
    "cO>QD2t{`z=;;CJshX%ODmF#=_;LZEf)ML{bzDaFvEZ95hV&~+G1O<%GcbOX|K4q=e|vv6yV`v=3REs2IZ^LnDj(hc3QT0gkf8(go5fR-j^eZEDdhOpO`6JM"
    "wK4<Xmy<k<2jb;{EJ<7)#?V`KYUqK{5%B`5Ky;onb#e4rIOoOxDbljG1bB<lQJ-cx_HOP%ENA`WycEoR{<=a}*(WUXgyV@WNr#^U<H%>)Gg3Gay!{hHD1rD<"
    "%aFb5Ck~#^Omdfdj_c3b!09aVsq6nl#z>?uDWSvIoGy;)hHwS?D^qB_4LYrE$T<IE!cdrXG;Qh|>sS!rz@3KZ$iK&ocVeNL(_Gb)axT3K<RC(+fWn*(fSfDI"
    "qIYj5Pxyq)Ivj!AXbOFlwih?d6mzM|53PjL#M!b7Nn)LM7TORwHzG!f4BZz#^j-Ew7{jqGMYK7{z9V!;tOh7GU0_?2$(Hn+&37%Ggdo3NGz(+7^yLD-<O*k~"
    "EEqf*!2z%a8TAr6p_YLA*n%lz9V^s-CzILK&~7!cQgb8p<|epeC|~Ik#Uk*qzMyURL_AdK9=DqH)Tj(zgU0I{Ak2rsoky|hiPK(^P!AT3V(}Q%c#_8b012s@"
    "##b`ZF#0J3k%vXUGw?0UoiAuo@{Ki3b&iQBhx%$&&^>KTMshV4G~>e*BUegB7im_kGqXm0kT5myF06=inXas8{bRvxJj*s~Y0x%X^km?HWxix+`6_p2Q?%0$"
    "*hp0D<?DS%;a1KR(pDfS=D;E%)<9A%NezOj$#o#nZm~LiIW_G(q6EI8?tuMisx9O_>p$CWy4z^3gYKZ0h+Vquu-A<z4K{0cUOvuOSX~@~g6MJI!Qw^eSyTFt"
    "0OuHr_~c!aBu*_3R&&hUh|~a0Bvk}P2&jeEsN6>m@UnK)x*RdPs(zMC%Yj5J0M^ovmHAfIRoCf|d5;P~{H(U;)#P-AsNrL=+NMLb;UEIx716gChHfx1KzzlH"
    "M*N-F`RhBe9*9xT<AL!e`9P`HtVJmdnz-mJ1@4bpKTF^wKWm;^T_B$|s{&FE0<@T%Y{QAMcd*LqP*$9KZdn!VAba@~tdOBqG2$6f!Lrw^&f{_%Kn5s}6zUW<"
    "2pvH6X>3@RNPLU$Z3wG)1xABUk{Al9H=Mu-2>>cR>TQJ|3*+pN^$xlooHe4_e3nRzHnJ+kM7f7hfkr{jNntW3Z)MWXc9PL9EMARrb4W_yz#Wg_+5Q~@#W0eJ"
    "{ZqYNJtkG-hI(OI68#G_b!_58$OtlqwE{8wzF#i88<{u&QJ&UAcD+%7i<_$49DXNjYK0&g3V=8;xU9cNS@dXWjsGPl!SDm3r8)p4mr+cFiRdlP#kM7R+BFW)"
    "Uz%ykF6yjF&bxZN4o~!}5RXBvTSbM}pX{8!zZAal5j-y3vo1DkaXF7y+_n!6xYTs~v|)^3A|yoAPz_ZOj9>K=`SBdD*KewB-86QLZdQQx(Q06461iVq-hRAv"
    "5)-Pe=IXctbmX>$Qxke!VD2Kz?mVKUWaMgW2RcsfYR8s6N{tAdlGU3wm{)-Ljuos-S&h!Y4>Lf$fS+P*PnC@bWHvyk{a3JqjCo@V9uEn_?eTIuU8yZu9Q0BG"
    "{*8{Fn_E<%gPNI6mqh7?z3XqoENQ*ek@RyNUa?$iOP;2e*N*=-$?%4Lq^~|*WsB(^5Ue2|Wy`?y(a4mE)iwiSYL8jr08Pd>NA{BJHrkag)OgN}S~DV%Oc>y_"
    "XRn>pf^b$~E-Y(h$Da9J5rcqw8xmhrYGw|lYIt>$w`eO3U?sV;5gqw*NWTqOJKg-GL=3%lIE4_(v4+O(o0wXev>0{F1xT&-p!Gw4kzWu=y2VCI9KkXssGW2?"
    "7GuvQmoGva7OSiIx*=|1eJDV70Uc$!fdq@qI5+1xKEOLYrrDWFgxlf)x0}H!WiRcI8^EvVar92vr3Aq+Q`SdzJ1cz5l_F|-;KH|LLx7Y=6DISDrB8c!z1(M8"
    "TSE;=s@r0jZw$&nI`%B^!bY9Do?AE3UX694R#$_<dh<`o&6qG(6<Okj&Vk0xO*Y<_*`-B%_;_uJAhgk}{`IOYksAt?c8??A1)^~0yMVUm0FA@7b4o?lSe*><"
    "ad-se`kZC_OZZ&R)~Qn+61C(7^hkx|4UBF2pRZYTnGPc!7YZR_RF|g>dU+W4|Fi(pjJj8CetDX=4dz1Et26*MHrC-*r>aYb5`5G%KN^iqsWOGS#QsM6iCO}?"
    "-*NCw5Inbx+n3oPLEf{uVT7fu<RjpZ33k}uJgWf?`cV~~%u;#d8DCU_r!kv#Nsow3a<l#}OM)TW)8bWeR3V_W0lgVE6W(Hs?W@eR*8x>9A1lw-1C0Tm%1(WZ"
    "D|%|c>Dp6@L*rX<;pjv>Xu)DL%1wi{esp^v&h65kxML7r3tFyIbJ0B(3U5>c&R5;f^}f7-1m-<$;AgFBR{l-r-7=}v8D|8%$N;<6-X*nP=dEop4H!x(X-(yF"
    ";Fs@<Ih|H6M?AP<p+!ptD)~BMftu%Jm#x%*xXh8QL`|xqI#wO=ctG?wdi2U;_2kCHUG(*K#Y;hJE&+ok{ALF@7jEx3C(@VnKUj`SQYds!?dv(^juH(Stk8qN"
    "B?@u84qjgrg`$1K{_st5u+G3sM%%47%Xc^?9|ha_dxK<Y?1^a6!=3?^$0`k+2ki<`jPF}4wfWB~Cc67U&{SI&O>DbwRYhFDVALTXu`!Y@F{{yl@I%Q2isq1~"
    "u`~NNAfd3Lzzf*TP<9ylpOM>y6r}N@Js5K6ryN(j{gRaD28cUH48lB}m96;So1VCVCY;CG$>V+#w1A`ros`Uzz#-|K->22#w|$o0Q71?p<TK^_0(E%?dj%Y)"
    "VP|Kurl|c*nhIT^QK-)1n+=p#icJ?;wQ^I=vi(!8d6~{CNA%i8C73kBjGmCkRnP?OI!94@b{=yUz_)ZGRUB&xfrKK~PahlvJLhTSuvzLs=H1+V5&W}lS)O~T"
    ";cT@~DBgbqm@F)@4;19K-&n%KSEjsMGL?LM2oypbp1noDRP*B;J874ho6<(obuNzHf)Ojdrq^b#p3Wx$4h}gXv$jsX!X6cB(3-p<@xDDWc`%a%Bqp5q6hfT!"
    "o3!b8Yd}IyH9k&wHb~>#t76CWU|Gm#T#bt-p&@3fd&qQ&Gx37`NS;BWGxAR%x!-Co1QZ}2E;)A}@PS|r3RU_6L)(6;DlIQAbG#ueTwejy(9LY4&aTjZ8m6Zs"
    "MVpBrs*a*Iooo;LCD3tpsJ;M|7}17fhc`g&`cemHAt<PkASd}#*N|#b&GTPy5Q>B{U6}fId+nduqBpdd%DUUknV{z6xc2jb##S$#@nG{9USZ^McUH=kbt;<^"
    "7Wi?aptk|7;St@+dN_Sv-%*?=y7O*(Ti1Q;6n_x^qSjQK8;4B9%FSAlw3{7=>?~LX9^%oFK6U~8&*BO_2-|gm^<yzi*uQvs?%T8d=>2LQ2+MOyFF#b%m!fxO"
    "^77%8lu?!~mwWSDSS`vp7hk3NtyTh3akXBYK{5(tR((xql59rRWhgv4Va-@5^Q<X}^vmYzz4}LA`s;G<JvVV6@Fu3W^)v6GGLsCwVPO8_<VO+}S<^26Sz`uX"
    "OAsaH@cvqLmmmw=T&okIimuGd24^wTeJin+bwp0S1}r&lKRM?YuvW+5b1Z)=3sD;ZlU-x{yRFafv<+kxLMN2Z8rcAekY*H#7jQLDrm3F1_gHBGFeuCx!P7vn"
    "mA4bKawuS_o0y>UZ>9(cTm{M0(gpI<&&vBEH>S*>?dKg*u6S(%eH~H|D~P&K=Xw7FL!+MNYXdbIpH0PK2n*0H1H!LJeMf&18^drv_OeSPWaZzrL*S8+H_4%{"
    "0|ycd5}_;kzih!5#o5FHDFx1`RUs%M7;i~SYgY%lFp85vkQms3H9d#0ufKNZ3TU61?cmIb7T(sYoO+Qz<(rcI#8n)Y+o)-tfu+lc+rSIVT{)QLZ}Uawo{`1Z"
    "^QOo!iJ4yt{yFvUGMD=SeS+F^&KzLvAr}@*n2uTXJ14GlVoFJa0KCBawr|w-AxzXs`tK3tEdb95YZaJFIuMD9623c-e`O__9xJwHIL=;rJA6c$kP?8R>Bmb!"
    "-gmwTB`xK7rsM7OdO}#@14~)$bi>~MKvNY`FeCI>ztHUMG6-N5#PbD^VKGTzRZybnmS#0YYM6b@<)lJUbr&qVh4fkl*=w?|FMGgTK~6}cGsU^P#Bkr}9)MM}"
    "iKd5OIT<&_`%=L|rS!#aeY-S?V>%U=Gz@aiT;8^i6(c=wyug!bwY5qs;I7x2#1{)T)dS81M@~zb`$4UIB25hRZV%=wV!7X(96E_wOrNY&Z5njTN9`IWA7vxa"
    "l_iz=-jn}~L8jv<B?vp=RI*0GDD_kD;3(DsF??J2d5%%spNP4<T#ab6%<IGO1z$H9EVV_eCNmDW7;W*#KM2$t!LbSkikXyXR$x$O*cMk68X&L%u+y>_wr&Ye"
    "nRhkI941I#Xo=0>h3?;5fZ???J!fW@b}>xe(@AD4eYChK<?*bd$qzb*s;)1Y-ng%)XP5dxkwra&izOU#t3}wjR#BBb?v5h{JzCS8fg^u4>MfR{7y4$d14j-r"
    "WVp+5ZNB86YgkW*$2%?EFpsA&EIz%2!NXRbAK|MEh(MQsx>ch&?C?O?&mAEmJi^T&@*n=@_U@`CFMAY}p$`|}5lo(|bY1T3C^Qzlr_jqwElDj~C&vJ+y=}6k"
    "W=IvRi1?(fcKSN(<3pWjjj!4gV<@8Kv>|BhqIgMR(|^}=vYhISv^e`Lfc3G*WW@|-=!Qnngc|urAIsWAmiCBYtWF8TtAlX?C4)Z~ni4#yl0KKx9IPY@W|JN7"
    "T(fb6Q7<41;C2Xb0nt++^gq|f%TPpeS<Ee~rKtQ-#ctgkF!FNI;TS+7wP<>|Ost<Y6cHiv&lpMgb`e3aBh2g$`~3C|<Xx5<3+on3RwMlx76jFNMrpL%4U?}Z"
    "pVBm|M7RBMKXqt3RC`OrZGT-p-%34P5?Y9|xg#Zy_vS#jOPkyted|_|s_4}tqcM>H1a#!E>vCDU1H;+gYCK}y<`bm2B&uk-P$Gc+OIKuK>Ng{Cf}^U6VRdNu"
    "G;D3$|D&_7+W;7pweNW^$}MINY8Y|n9AzI9XL9C01jvCHh0rwW5MLieI$wLB5w`IUOkvi8*rK5nXw$_*L4#~FpCalXE-K@`31io<Q<!WM4(J*&o|>}kn<veC"
    "X$19Sls~Na1&v6~+TEeI$XP%Y`13BBG6{=;i$Xu&hiWlSHY{)2M}de-!cu^XmD+exB+cK{w)nTUtrQwWK{{JsvRts~6(GLE1i@ao|9a)8fSfqs-j{_i`Eab6"
    "^C*0AY(U1RryQliwL6n>S9V3U?v{3?30<PQ-;b$E76pC;ujb?#Pa?Kcpb9eJeHpW%q^rh>H6<bPeOqt8N~H1P*nES<q<+4l#Of8c#~GOeoxm_#;l>SBCQ-Z3"
    "NLR)uy?|fx$8!@NU1H0<gGp?XVhzBEZ5@5DsgeCPgMU?dW-okWGn8(Sk)DHjOotJ2*T*vZQD@H6h|>9bh?&FFd26@F29GMljYk~CK|D+Ht=S`>TEo9zaadAG"
    "o~q}-<%1br=sdv`-RUU#FQl1<$c=^qHz{l3S=(mNe^Spwsjiaf!&5KA93`-r^U1$*+%@j^O7fyeX*tLN3j2qTM2W^bl-Y(p)BGYF2jW>f0D}2xOLnk?{(_Q%"
    "4yuSEZQ58yF{7$PJ-^_tK0vec!S=el431~{o<il^0kJq{fw#8T2a+WePa&?UHk;7_t_$X*BGJLw*E|qVE0S2>L4*7uFU)@Zc{`7)FwLgLJ9K}Rv_F%aD0vvC"
    "15Qq{_+??t5h+O0m6Y?B4-0~P2{E%GaN>%#+?{HFW&L3TUvr!Jr$>FTh#C=A;10{#1s$xOCnQ+f2L(U=(w0`laciC0;BI>~($@>2BP>tza}7D%w?!Sa{2t8@"
    "cLr<Se%13l?xvmA?y{>DTk{Yq$*zakLAKvRkZr(DP*?76-{|jQGY(uKuwJg*41Jv4R<2wUQ|$&|&^bGKgOy?m-dKcAYwi{A)Rop=l%dVbE;6j-cQ1WDl&4n)"
    "t))7#a1;8j2<s}cLF%REY`d(@u&GBNc*<LH40I~J3=*|eQFOtakp3r)vpTxYIt3W%JR`-2#S6&3phHr{4YjdE19`-6UL+!mg7osPly_W3sqKi@bipwAM*lL)"
    "uI(#*s>%fnb82mU4T&VBx(LEMyvNo)hx9!Cok#9b>4fSU(#ne0wxs{vuF334TMl0~u!dq``ygm3Wj+D4FIr@_dcB(Pj9vGXV$9ffwwMqHoxs$R*2!3I$_wo_"
    "Aef~L5a?vZ-aBY?qpJYkuen%<tpC&x<6&Ym&0X6<iN_@s-5&dA!>IC&Me@&$)c~OD@vOnt%iJL>65&hn;w5iyj#A&bNdy?bOmG^sGU-ecyyIt7dYQ!~bEyM}"
    "w$UfqqqOvpa=DqaGn2k;4M}|Gzk#^o*PS>`W}mO-{a;xgZMIq&2$#)wK0v@K<x*Ew_IURg@!?><#I3aEw!WX(hbk9BP!)e$ISVP7gw|6UUk>T*ZMFh=>TYV~"
    "oUxLFdS6umMxfijn0AOQ^2vUfG%GD7+DMgbZjy>kpc}s{ea(%5ux5hs0s)AO6y7e`LXRFd2TvOQD6J1X!k%|^*N)}FumEs<V(Eu>*eeERb4R%=PCE%-U*kr?"
    "c!MIgLEs)2ElZF1(z0L8xDv3+!Vwbtw<4mG${qu?AAvx$fGxtT&O8a`n%O_ThT&A@AHw8G!@k5HP(^g%&3SdG8@cftg}#KW7r`|o8vc}q^O?bfA^^=Y;Yrio"
    "L@CHj&(pnHTcI8E#@U#VW#k4>ihUwPpt5v_RoiPZ`!%3d3sO!hyGkgp4-AagU95)-@xY2RH=xAmAaUqY!GpWdUXm3LAR3WyBc%EkmwX#O!NkR-I8KcnQe+{2"
    ">&pEq<Z<dUE77JhD;#<FxJ#W`l^0n2ts`sl1AKp;Xr&IikZNIaT`$Q7w6n4^^3+g=mt{w5fiOp}bxM}c4Q_YZr@ng*vM4rL%YE_m<{^M5C($_?Qy=5TGD69)"
    "!saIOc~P@4Cd~}RLTt0<lN#mj+E~N(UQ`O3j)iDOTNaIICr5&C&H9_+*TEZO&!MMTf~3CiyoW^y^sM%-!TM;1{ZGh&bq0exXrBVbmB&nU+TsXw&E;i1E*@tg"
    "ltQX5l|D=GxJ!ufU>6Ui);Vr15!l3QAJdD|GusdOtc1H^2f0>7A>U@NVOAYYv7K|Xr7i(@x%8mJqBh83X)XS2^I!$7?<E_4)dv2w$VmV&9ucZzVXh_*oj0`5"
    "DF#pvx^R<)HPi7U2Dd30b64j^whJ#MYggJ67;V`STXl^TrJW07>o~bveeYCMwIoDuKEx)`ZRToGB!>>44;n`u^E9IFDwX|qC$z_pjh!Gsws{uM@)g!1Pv(bS"
    "%Uua&y9&Oc<$!8%sn-bmoRY;;RZWgUOeFM*G}g@AzsM`Zk&E8Y0em?1R67g}$$c5gwsB2r(a4k()*T^)B$e}_B&?%2O+U?IhKEqC#7=T&$4azf+ROsGcv>eR"
    "9OE*n?ei*PgE}XF21)=jZ4r9anw|VO0?wPtEx#{6nQvFwC9=2|K~hbLOHJPK;_XAY5lU0}MZ}#b0(^}grp}#;r;n2qajPhX$B>x>zd%~TZa-;urF`CA0M^Fs"
    "&tL1~d&NSErl??^CRaKA`vdfSoQ#0eMih1yJHNPq8i$)l%Aw!KT6F{`Rc9+tN)~T!s`n9@(=uWZ7-+Y^n6_+8I(TAXa+-sd$5v!hu~eZbZS+i-9Z+^xmX}K-"
    ">Lzw(3{|4HcsIE1Y?YyT8k3d!*CQrI&6=_Mbl);gA}FEOUB>?#2&@fzfb;obD?AD9mm=#}Pu(qpDVH!|5femY)h=I(Z}BKLK}3GIN+k9shxM!2vdJxe_0-2%"
    "U4-^&UtZ)26K+og75aE~+!|%r%KX;94G0lHrLu3OeO-)<&<d^ed8egHdke6rlQKN`aZMTQn#2k~r3kxH)s5B!Ln0s$l5BbeogBhbNrQPk$5!%n*%5Jrob<7+"
    "3~)z<+B$wL)|=>zH}fZ@Pih^QXO1&v*M5%)3KrlsbNI_~PCg?aju>tRdt1o``*w~~FjjRoFqii`&sqUPo)tpe<gj?+=yLgjg~-VOomRrx6Euj_rU&B|SUe|k"
    "yLDV>u@;1xgq+0}+1FoW9@FAiHD0vrgnO*&8J#{n12%D=oCp-lqeLE!ENar?r3!mJ`<1(lk|nGqF1Auwj?x;-^O0qg-D>NP=-zN6`nGJzASXoV4bG~8SGuG#"
    ");=df+xz)W0+F?duvDgF_@#QPx`M>P8kBBYG@apqnfU$(h{VIW!JgwV$C+NaGuR^l*3pboR3a4LELM@ac5>gDN`zIC1k4kmJ(w0c#jO}C<XQ0CbIMzR2(;nR"
    "jHOsHOv4_-jL4G>2g8h)#%s@W0Ng-XSTW)!2cYr`zNJ{m*a|iNlO@XyJ{MJ4w2;EkSj=nT?(E32MF;Y}XwE@Or%?hqhp`?){0k9Sl?J@)y_3OD+x@^G^d@(0"
    "@sL@G&*Ys*c2h4u`I!<Msl$(pbf3j9fUk*FNxe-2I3~IjMcVbhES`f5*wHRwHx}dm@bH&xMkk(IB4MHoe7Sda5Q&D@zSnPoL3y8dggDRRY5M8l%M}b@>w_1g"
    "V1W-WM|=Qb;1!6NiY5MFRSmm?LXb!$QRqOUV4aixy^9rDggB@R_Sp4{Ar8)nAb1}_aM-4^_5Dk$7-s$5`Et0p$|njZ5qg(;I@{vCB}=9e#!S#h-bM03&7hi}"
    "x6&JS&5~9fRQdJY)Vm#ETUbSIf!D%>B=}Mu4Qq-o60lq$l96AlSNJ$3Y37kpwST6KYKxU4Xg3d8`IW54Y|4n>S)(q+hdy{(JtzVS(IS)VsGQBwb>1gXjt?>Y"
    "X=njIoUSs*$P^P7vUINy<C$DC@at(J1_N$nMb#S72uwgUtnE!EIw25%4fa8AmZ|>Y;Bb7T@Kb%dlFmC+8)6zCs5soV{&^mPr-y%>q&bY|{?gth9B#k61v@7!"
    "$1ZgKb!;oP9T3&c2O@m#m7s9f)v5H#lw)PnR3{gNd?J!|-|gwoYIyeb8sDIW^oa29jh1X<V%)4Xc$;?eGq%ACACVUr8Iw-i^`>Ze&EY1}0<ru%vV6;>dq4hL"
    "+goqU$}p?UtLb5bswgsF-e>)qN;P^|t4pT5xObKr<MWr3H)|kCluq?**7CQjai@FDWB&$p_EQ{R*W|ZdJ<5l8jLWI)fdon#ax|wJW(&8W)f0gi_xn))8)>RW"
    "c*FfFJ`b5H7)#vPkABL?7+{mSiukhlR!Ok0ed>*Pe`az&)b%PyO`9ne{~94LO}7g01wopo04*jENLw^u-gP*t{?>X?Fl7V!kh=5?oOB{`=+^Fm35)7#Tsl3m"
    "nuF*#38u@WvrIn)noFcPV@)J+J+77hzYSgd{`ryD%0^l9GDXQ{W^1>+!^To`l<{+ot<1TDCL)wC<GWg4pwzSIAZ<k;=Tv(`ig|df$NXkVor-+AIZ!OfcaTv5"
    "cV)H~Py^;QFc>>VLgZ|jrQhBaXUHZ9KJ@0saja+AOmyD8)%Xw2<kkIZQg1O%2EMQy;E{MCxpI_|e5PHkDAb_g0>Qs6_Mzn}u5B@&V`OPe21Wl#!XPfk>v|AF"
    "K{+*|A>(GbSI}Z8f}LAEe*D#PvZlP1is9MDn5{$V(Z)`AWP!$)^X$HTVQJJhvCoXeBC}1>?RHuM-jk^8om)mCbWUYw8m?C^h*)=hd#-NzO+4f?W7`SHUsC+>"
    ";b@-fcKmx9E)yq7%aQRc=$#Y!?&$@re@#CZf05lZ?N1*83-{MC(xm0tpUwINZ*>dvjdkjk-$-bgfbw|e3e>vXf{G^)IIDay7R0?-1|V8`()=J(Lh5F&Jm>)e"
    "#A0t#_FB5WaTi!<cYfUfOug1mye(_YDgfg(pTlr$ysH1Fg$O(~VZrEC?I+dC+(mHP_ym7wOjDk>HSDo{ua2M>y=cwBGROyr`NzF`0E1I+i=C#2e?eqNejM(f"
    "CXfHnW-&+1BW1fj8l>P<#20G-l7v_ohOaf%cRW;hSDYy-+z{*PKgga39q-dZ2#gM#2!9D+uY9ycwwL=C|Blht;tyV0%4X!8q!B8wZ6vbtY<6N70q(O6GlP3J"
    "|JU8M)#Trn_r1RQ<1|lh1#^WvQPdzLXsuVO(veSJpYjQ7tV>OZp^7)2>VI$rhwm6}IVQCk^Wld2CSuvRn+k#*GUWjwQNI91!ETkw->=TZ8kgV&vddjckSOMd"
    "H&ucU*S);Jp+43%`B$KhABDk$*{Nk6EU^OU2~?wl^;e%Pdy2>d@1<aZ{%;-y+LTf;P+8xH$;&WdfhWuLfZtU?eH7kS@R`c}@68u*2+Au#>k9m*47FhydG=&T"
    "XXt!Cp|iC;3ewP}eUi$l7rV)CtEMrMl<pI;w&_Q9Fp~^KBR~mf>fSD%_-f@2g!Ow+IFW&XxpiIoRZ_tLDXT0T@o#I0xk08$yU~((fT-nYI`VHy^d?1#E#6X%"
    "uoQe^&CfEmYOg5SSPe>h=G#OID-L?uv71!XtMygq+p_F!>_5XzCq}B;hJy4aOhNr<Fg_}uT-~*d5(Wh@c(Xe(jVke6R#8RUkezPCtYk0S%b0Op<uI&$D_cr<"
    "?H{~ak3aCXUv1KloSA{c3X5C?Xe>#|OZRm{)G_0f+EhE_6;pP#5ueoA^6fjuBDp>atZ|eOl$hP+p->zri1I*rE>90WyhKKariH6K7}B=#>NV~faxKcVU+MH="
    "aLZBs^pBwz-+&LYNj|N~u|dCx$c`t_SsQn}6BXU~_wJV?ysz}IQNl#+K>hkF{2}g*O#pN)d^<ria}Q~NoML79$7o<GfauEcJAbi^#Xyyl)Awu2JWu0Qi#8^V"
    "<8jl6NcMSi4SKU{QkllT=ZV5i!WuQQYfuj7#5@+lmyQTNYs7n;WYc{SO6g#zsP^Z*4%o88o^N}B#*R+J`4C8bLm;}f)nUir-tI2;P-sQ^8xf_j7L~5&)exW<"
    "mfD^IJ5;Yx`diSGJMp{4rOlk!R?fc(R&~JE8Y6FfLOhi;?@DFzcK|Wt<Z1KMtE&|(oQF%22TCaf^7t{@lI|+&&^eUHm!y=6e}Hs#oHXk%JLxKzzNAVoX&313"
    "$O!tXRL2}MbO{jqktl$pJql=+o#}hxZSBz(1`^{v|Fy3OX^|+#SyCnwCEVG*5~5o<7m~q+N;sM!;0r>%;di?8&wLQD_Vf*<bL=)6nSPwX;*q?#tTpGS6HV_("
    "KG%-f;?*;Rk%Jl72^xMPyd^{ljHH!vvV$!3`knN>x;;w*xd_DVhd#e7e4&svB>Q$0lwLu1)H}!kT@g431g04O=UQmMjJVV-jsQJ-`7@bHNgVqUST2dF1(!~G"
    "1?%YaB_KwThmZ8xm8K%EN@*vO4NEm3%|rHH{1RuN!FDg+He2!!EFQ2na_{c&c+p{%j9oc{Jx4Mt{(ejb%fr?!;4C9RWl1xm0W9pc-M6dPx=k_YlEU~gvyphS"
    "OW>bfRKQ?g1uQCFp}lf;`!(cep;Ox$W*O1mxu$iE+pKMsTnExLeh6I^%JX`CJ*YysSu0?GQp0GDbh-T#EB<ZYaFSui%9m~9IcOeuR3!|D3yKBUEk#X}0UI?T"
    "OF$<MTGO_hr}}+u)N;J;%m^D19F-6hp9QpzGcW>nsR!S%%V*X40@K2W<L~L27~pgTGd;y+I+g->432G2nHlQ<IXmo}y+8;_86XZYplwCXjDYqt&O2T3kT8(Q"
    "UkJP?)qGjI{B;C9J*C<@ce0%~y^%SwlqwR=A2`s%S-7G$hrP1Xlh>YOld)-?D<{DoOZ>)(KErg(^0pL0SeLCw2HWtP-LwI^C=mrQE4p1er1FO_5&4+C=JCED"
    "=^xjD#Q7h0^J_Yvh(8k{F*Bsg@q4V`bllG~SL+;~BEV+_W<I?<Chew&e>vH-kfbLjb4|9rvYFMDAue7;P@K4hhtW0g1p%U)C7d0Dnc3{6+3l&39XgW=Is)d4"
    "k9XgsIDUkSA*oySXA<75lAchzFo|)eBJ+kZ>m?9T2e7e^w5|_(p4c?vH}VMpOU>asO!YaaZKFQQQHdM*)HLw-RlFHTPX}42FeAGUJ!8*GZfKFuT*C&NI{ba7"
    "Oud$dZ6m*ZMBn`(yYHUjAOY<~r!BQ2*o~LqFsp8-8s(|Z&EiOR^0P&hZ}eZ;6&{(7;eBdmsItI(Bi=>gLU*LXh?s`l#UEHch?dm^1&C@vLECQnMe+JS!uaj%"
    "55t~SyN~wMlnR4(B8v{Q;fYnSdRJ!BUHEf;Z8~NiWEiCiS>;>(^FFx3o5W_|NIgXP9^u3Bs%d!z@$WlSjLbq(0}st0gOH@vN5`X2$y`K%lh2wy4XMkmvlq-M"
    "zqO%M+{{}HDt31HAt=6AA_5<k>{Vluntj@5%h?}`(;sZsX02FR`7<3Zg6TDXRrgxPQ(KK)Nq+ecF6Ot;_=b$$NEp}5T+wXklz%`tmUX^fCx?%$=7^vx!@267"
    "8l%~ev#+?*udHj8;)V0C&Nq7X$5dDoXOzFb$u`l^016Hyg8~wQ9)XlL2>Hm541f8eM~c;X;^NX6>^>|-m1=@H^oM=+<eYp{%ksZj$Yf$W+&x*S>sy!ffSZH+"
    "p?35s0DXg#fNx##A&3Duw0TWA6IOO4rd<YOfh)vu>8p3A2rmlUL`}m`K&3VXLTX*Vb11pX{dmzmq-WM<5wdR6uie!2$duA&4gDbtjcXcTOixe9;a+S^Ruhl_"
    ")R%EtASqmkz-UY_AB-NjhT<|&>$j#zUvNqz`nI#RXW9!rxDP}rg?xd)Kt4S*nGMElrTpaF5BC&za5#5Ip~EQ|mg(C8lNQa5wH^n(tS;72B9<sf<J8x3i?}x="
    "Wz#t8%?9EZT-m%_KglJ4g7OhAO^NURHObXmnm(%i>LJRoiR)cKN}I_)0-*L2Lk9T(?~egi&0Gc{vwsdeLv0rp7&7%kB)5Iac5waP*P;#E!J{9-JA)>+1H>$?"
    "v@|Wbu(MN{Q&?MSiS@?A2>4q*Oh#IF|E4Md?Y3Db*mg(a9st6e&Yai&D$P-;Jb8^{G5f`56W)Iw_Etwq&vAcL3+Iq+SiRxsteF*00B*cR`(FY^d(TfLc3#oM"
    "!O|y0fvp3=zBZdN`|*@Ldt?U7K5Vrgado$Y$uvqxEjgr9aEHXAW4PvO=^M%RBSW8D8jF96N<bvlj^vCGCdtpi<9+-{#ne$%ymd*nF7}(8D+J(IvIFms+4kE*"
    "2d|Cr<?g|o0}QN;NdB#W+*Hi~&~jp1avHw*=;=D*=_MpYOD7~8`2o_=H<wlq-BGa7JX7)f)nKPVU=ZOG3HSL-=ivW>SPM-YG4G<8Bkd*O=O1vp7qxv|FiVIH"
    "7zC8^@@_<+BD|5#Oc~r>T$(YL46a}<CP@w1-0N-Pc$RmdwUDoh`zmkjQ-ySDPCS(kg_G-O#ORfgQ5rktPn#0;w0xxb7`mVC&a|;hXzNCHJynDnTO>RlL}V;p"
    "_6^rVi=hz`V4S+t(*1r!j+t<NtAEd!NsJuh@Vot-L8)YFt=DhcmN(;7=&R6YvGRp=PNw+hl-|ZwEm0G!PP9Saw#v^{_;MM_GlFtGaP~q0f)@LUyA2)if;-lA"
    "ZGEY-0SwI=hWb5(4$?%*`oE&Mw?<BrAgF{m-1C3;9@hENYYAI9mtdvJs9jXF&ub5CQ8)HKBu^+4Oqr{3$%}BuI3;P~C|_A-yrEKKFRX34x4~O#tSW`H=Pt|6"
    "28&518H!NY)wgDqe*_XjQ_W#^Zk8P-1=LfY6RCK($019TWZ!Pq0PEwNfCso`T~>B^lMcN>z*C0m-h--)h%4Ov5btXJm0S9&!4>K*E~w6-8L6I|dr`;%9lJxH"
    "BtsT}BUvnF6PJ{>v=>2~=0TWO$t!Nt?v^)VFa$g1peK)SdB>=2+qGB>kjCq1J7mJHiex>YY!d8M^ye330WA0EAEw23vzm`FFbvDrchy{l2IRp+ZKKn!Bj321"
    "=qq%Vxe-#}tdqMP_uenNxI~FY?un$$`xAe*`rtqDlalQK+moLDSW9BDQ@ZZy@@a6#1!g<fKaypeA^+0Y=IDfnq!Dtwao0qST`WAVZFh(ZKR45Sg_r?!NZcf-"
    "FY&0&Gi<%Vo-5U#>w(6<c+wS#?97jvC=3|8OI1eYQ4PNFyjIKMzqx~!DqF;I?<D2SI?=H@@OI@pbH<;QvsiKEWnS?Lk!drSl?D9tGyC+nwwJY4Bi}u}(!5)d"
    "<`l<ZO6ZMh@dmUossOcpYbQk7n7m~+fsU1;Oj0hWA1y`nZca^`4~9EMHkz@E?L{RCuhw(Zgt~{<My;N3V!$N+@L^vf(wgLYXTib6h(7o`eAh!yg|rM%4)Gss"
    "kT?gdqTr3KDsOlIeXum*Z>C>uk$Q=%ysJ_&8w=8NdoNg59PF5{E2USZTvHdOG_fom8zE8z^wv|+R>&8N_<A;yj6tAk+c-V&5<UxUuPFNbDfcccEZEj6lC3P<"
    "M6aCoZ>PDG`d4*ImSD*NYL#$XE)0bR_&0Mh(rMy#OBGvseN|%+H=~6LGUsVD#^>Uz>QKaB)v%^JbtK`Ho(WG`oAALSaH)__Wlu{i_BI^9uH<57!@CcbYISZK"
    "z1dN@tp@>F#O{XLYo%L)$tkNl-YiC~%3rki0m4XyDl-hI1G;>aut!yxvgxX*-aw}FaF~#GwGbdZ+f13KI@|tx+lN<H-nnhYJ_m88O#yrF%_@V9K7ChCJ6<Y!"
    "6q9Gcj(!P6$CHvvCa}6qO4?j-Gr6<qvg0k6luiV#`rOM?R$H*XV`GZVWtD@O@W$ypq%DH38-Q*w^M7|<|Lch6?zC6h)X4XP(FQf|k{R`D<t)s9pB6xh64Yo="
    "BmqqW3WfOq!qX!WJ`Ty;T+)SnR-@ZX7<YBf<1@b3Vk&}CXAEJtZ*4(SY}j8158o#nYt{#^)k6WS?%=yU#WaSTv^<$l1DzSt+8)GtS(y{?@i0GyAs#zQ!Id{v"
    "Wnuq&X%F>CNJXn2QAc@IXp#j>`C+M0gu}Tu_DE1Q6?S4%_c%rAQ~i(;nim5UnvUbreItrBJ5xYu7>$TP`$DYTTAq<?EJFnrIj>#<cF6$Rh2f+kin*V{wgFQ*"
    "6-8=|gmcA>`mxC6Y7x{gPcdz}+uxI5O3NrXkQbm3AYpQB){;`1t{xo)C0C6&2XLri9qMr}$2sWF3M>I2N;g<9buATV9MN7n0;hnmzHi|s{Hp_1T9AH5QU&C>"
    "xK*faX9BE>P52Q||C@*cO6khb!=3OPk<#Z!9*Y=mH<5r^mfPQPzPOodrGGGzS9obfmbHt-;%=KuT^=pVQLBHi$otw1V)7aTDQLqb0gROIYcY$}4H#<$I=5C{"
    "83UZtuQcjumdGQ`O3`Ei<DpFs+uh)&nY>?!r|psi*L~;x?Hgu2wcb&7I_-{oH528EFVWFhka>1?<@%CV=AC~iRZtcbQ;CRcc6fB3{b)}j3p{VGv|W8(>gJkt"
    "6Mf+2BKtfe_(~U{0DP~pRD@SICR^x`TH(^5iJKe}U=FC2opsXPoP9yfWrCfMBDGLNh}c4MKT!H0Zsrs_Tg+@$K!l4OupAAdQ8OJXyWxZ7(X!=v!?S39Hvy%y"
    "wC{ZVn;akyPV);n=U>i+Yk`=S$BX_owYx#TWH97Os9LRajV=KIc~*gd^7iuLQw<Gy4K+l-pq2cK+oQYPH>{;k<v^?3@zK4;J$Pw>#!?Xk*cZZrvYPjK1n65z"
    "d!K;JkM+z<SfXcTeGOgz9#I46hXc!mTph4Q3666u<+APhjx^&RVznE!t+h*=lZlogo_b1j_AU<v+47o?jjCI<H1(>B`X~ZDB@d`G;>9E?p4$u?x#8Pb97~US"
    "S351#AZ86X`}e73J-020hXSkE{6k3zz=%wB>WrVT33v=<UolH1_BE7cunjz$%H&M*<@6huiRt|?b`f6~RM5A8k=&||t*6FOmC8Tifw2X0#80coKJk?=(Y*~="
    "9k&c;$sNg?v$`ws@bB@;CO=Qk6A<~C3z^o?2Yf1!7d+>^5h6{tc*IkeP_*fdfM0$*`>eF%1e?AwcjWVqxo2QW!R6BBz<Rje%}zHGAh3L3lEN&EjqlFO(fC~c"
    "Q8&>Z{*#Q6L%c}m4(v&l3f#bX%E+tmJ}d8Q|1<^zS6w<aOA;wBewcDyn<}{B)+wWI8y(R*_JaUgziU2KVZ|{Wd+*Q_Y2|I2BDH0~<@)Kn{El}Uc!rB`;uD;o"
    "nm`c;o^l@N69Sug*k28<VtlaLs1eP2G}CaB<N#1pv1<a&26jIEA_W=ZyAca@Ty+z^6Jc5OC#Zuitqec4gQGX`2fMw^BF!J<7+s}J<UPW5isAZXB!OseWrit="
    "+XFMRP^C>R^8pVAWsHou>V=OnxitU8P5I)+fnew>R3@<aM-=xMC6V3%H<ObN?#(EYzFEWYDFf@5%BX$WFf$JvYy<)!n~Gy^t~ehicteBpm8&LJ)Sx3_7s{>z"
    "*l*4CtI|c;FNgZ8s@}&?G7SZOryONx@{XQBRoN#XsI3DBYX}Q()A_7Z^X;vhJ+szmp4ctwcV7Z-W^QAJ{OW$@>m^Ii!<WxKXBMH3Dh(-{wNRA&EbH9y31%>D"
    "1KB2%YB7TairU`r(Cl3N7UD(614EudFtgSxVU`$ql~cyer>7O^;`Ew3_U3rLM?P#Q3*K~O!x5tTzdx_J_GmI267euMT|Nf!C`tLt?yfXlY@2JVOJijQMUZL{"
    "K~YPC+0oYMI308#1MQ-THTIY>C^f5(V_dxe6gw$23juCQ0;=H+B`8$>Vk`F#u#_z`x}Zd%AKs>gVi<BB%Sl**dO(o}^2!rm^rLWk(O9GaP;VQyV>N>Noh5cY"
    "W*`t{0j-N3vb=?ul#o!JQlptpmPJ-eel1>f?Kc~4v70lzUh6Q1-0f6`H7&Fq6f0<zK~GH2-d&-kz98pB%mc0RHY*+teN-|R+gbc<UDig1<b^n;mKbVqdLSe5"
    "G`45p>93?C51&fW6A5h-zG0z|;|~WgjCU(l4PZ4|>2GUe=|+U`5O|G{j7Bu3+v5)rB+GlmUB~XWe@;LI?0E_g`^dgL`v`ClQ`-VX@^_+5cxgAmrISI=_quD#"
    "v%IoEVws~=kFfMD)-*;=`h?i7O$-qx1$cRM>OZb`t-%czNPwrz_?ur@uL>$6jXm}1z<jX3plMQkt;nkxsZ5eq9**jkbaH!W6x)o>^(lP9Eoin|#Zu<3zr2)n"
    "$*PAk2LPt-fnk9{rP5X<&BTT!7=4_v87KS5RgD5>(;`WHuCc83C~4LEer6Q|bN?!yeIzI;s0<O@RTK&4LK!(LO_T>qC*C_Z65r>sL%LQMTW*}Fpuk|qwRDfb"
    "U1^EN{YUH%&n#zh#jJDuKc#X$8)zhR)Y@A)KK&IDu-%;g9T74~pqJ6#WFNf7V)9Y?pJ<BWHtWQLb(-3ngw%rLCPpgWBCX_+6ya}Du6GJFk-lmc5)&pMa(7bv"
    "4MjxxrH7~=e%t1e)MwM4S>DFX*@*Y<YCaujn+&L;cwcf@X@xU7xQ!!VLbm&3mK|hEyM>|h4oOEFv8HeIIkmIVq@B8TNOTnE=D=waFuhPUmiUtj0_vjs2AD)u"
    "S0|h-<8}*Mf<$-7HQ>JX=dST1%JX4BBPmiEj8vworCIUF>>70lu6oP#FqD$ej$T-ZWb94<x&0v>(6_V$$R69_Lfdy{oVYK@cS|nGqd`@<`SKaZhyjZQSLoYp"
    "q~GD-eqVK9!i@LQ_EM?~P_wDOGu`5HA;dh#<YI2OWQFOkq5P*31Wk*t1z?YI5y$J`q^KHRQcYNo=JIZ|N0ADx8?5sY-9u~uw{{c?haP-$6pr$T!1ECZCZ>l4"
    "7d3b4dTK$GE~J}eK(pT9PLBDg8+&AYzqE&bel1s9fOPyFNA}Qn{`E+_q<2!h;Z@uO80`QFWsQ}jhR&C8!sBOiiBi&)RnJ2fjw`Bx%aGDOVUe$*22FjaB{)41"
    "-ohEhDzN^d{fA~+5m->5IuLc-q*L6*A$Z^Bj!3`nvhftJSU!C$<XC>INZ|mXf}j=SBelC2Z3CAnyuwA=5bJ6z36;x>*6o$l{-1VjN7+7C_u08n4S;Q;MkT*6"
    "-}&lxiTSPqa0NlU`3x*{>5f?~vP+7mBZ~zjfi?#wh?KIf{UMH%OY?bmLOoE67>({(w~zX8fb029lZa3^@$L5)*cFsDi!c|&nbkF_38)tGBHS~c%CNli2=%`j"
    "U#)(6Igy?TQuUaiox2eK2kNmh6bWXpgl_(|IM=`$F^Of{5R8-1A_d^8<Wnv^?b!WPW_<XmT#T*-Jq(n=di7FM_2L*Apt6=~TZj(eXcv)Dpg26i=bF_jWU*#?"
    "CWYmF-Uz~$>v%03pBlwZ^gPnjZeqMNot|iM25wpZaJW~bQLE*}{SI0-_XIsm%gX?VvM2xB^2QL>-B<ZSe!@ngUr6ns=l0QP?o=C2EzhqlB>3%<x0DK@$OIBa"
    "`t5GRS8KaW|DE4Wz99l4;IEvXfug)Il^T{W;%kv%7_FKDc-cKE^&SFxR11|@Csk71tIQ|nr?dbDx|-w?5AxwESC01Mjjo$0_Vc;jC_tQwZc9haTNa}!Ll|Zg"
    "WLr;jCurA=x%R9l?EcRyRd|lR`|b<?*#v5CE3vBIRIRD+5qN5->ii8~`NNUXOMYgo%tmfCIpMJ{*2~axE@*adHd;YY5~~$va-$Yc%S1S$%Yzt5VPA>w5pVv%"
    "su@PT&xqD7zN{Yt6WTZRSoPi?tZNO#;81s1pIqCv&&ASYYkB%z6{)_SOW15;n!hn1lcx{*+EcqS9scJ#uZkeUv+XX8(+}=%26Uymy8T$bd2%NwdjBz46L{Qo"
    "zKC%O-Z>8Tb<Lw4{XR$-TQiPHB_Z&qmVwqKv0oIQRK!pu{rX$*VbukFuzsi^AY55f9~CJ5&y8HQf;zIaTmp>YBXFhxICnZN1ozQUn@5*`eSP@GQ+<)}cxQ;v"
    "u%BywCMvbD=~W3WZsMcsHlu}#2zkUS9vzz*q14RaMlho(GnH}r3Ra0ZY@0k;@6YEI%OY3tOUif0mjSl!F_t$}n6uhDI9X1Eqy3oY56<5GEpmk#k8c;nPxMI|"
    "Oo7i@yY>z<W-{Xgm2yPpsqCU#{}OiW1F&cgge+jScop1ngP=ieVkn3FFTB&$d~s~_u^_BzOd(lHjv>#9f+C|JX$|2GN_hYCD)I|vuR`ypJ9N)rD>tJ-BHbCi"
    "zDM(8?rA;G&gP`fd6I03dwbn__;E}g2Z+dl)3Aabe3*Iw89{l9BZ55M`c&n<KrD9`vW)*vRICh{dwVtuoGp-=s^vH;wnj6%<*R7xHECqQPl7ukF<LOeGJwVF"
    "1l45?FMFXwEgXI>o4``UBDIt6hb2quc$~`kAYl+WJg^@NahEt=t<lrMR$kA^ZmO68nLF+GAwWSD;1A|WI<|)y{{0Cz0M(n`q*n;~Q#7h_I8_ux+q97<cnu+j"
    "9&PypPo7?(Im?)$J|tG6+S)a)P+G_dvi~X7eUE#9*@A(H?Ci^l6wjD9X5W4%0{KoMOrw%N=(&r~z({8eYwED5TJ+*N#b#5AQ0S4zbfzg^Z=DN-<Kr57jLqxr"
    "C&xdY$U&qpYQfz6>e>L7kU8?ZSI(%}Fv9J)1FdHNwNL$BmKTsm`v$~#3v00Bbs(s``d*c!2_tu(4L?+%X~(^$?P&SuD_eosctlWbJ;d_S;+PcsdnGd0T<RL6"
    "GuL8gP8_HoM!)43`)UODGfi~p2%Ow0s1~fAdx`8!%SZJ2V5j4%+NOWnfT_4^r^ZlO7{6bJ3C|^>(Vyji9KNb(fmd}QeE0+c?*baq9!l1uii9={{lVX7h1r)2"
    "I?iWltelI_OiyOen=0yFX5aO_fr&0{)o+Q?WJt`T&!SIE-G%oJY7;V;WJ{}$ZJOn$T)d_}Sl>d+LZhmQx}BiPx{_dXM0suCR6sWCHBxNoRwL5!GL#|(nRS$*"
    "A{O9|k&{0D^CTn3dkd3MoQhu)fhJX?hO@nPF|gP+BD){1eWf$zp(;1`ve;&%G4Mm9b3Cvr4(52u^?(pLc&H{RHT2>V7M#2Qyg{5eQAXoGXae;7P|e^Al?qnB"
    "7+SDFgMcQkmfQfSSDH%&B@x!58rx+0$Z9P6dXnen-_OO2b6L8^wTxy`4MO75Ka>~9)#7-l%SPAZt@9{&gAdS$nknP}*6U#cUEH0+JNLs4SBy=x*DACPF2vUZ"
    "rsmiE+FD}ek7zECcpf(1;@x(3x|`~5I|#_fHUh6IG7ew>6~o%0QFWcs#ANDuO8EHv(n|HCtoC(ClrIV~WRP0daJh35by`Rhj_6d>G>K+BqUEV(`k_MaE#|&{"
    "-GJfis2gHjfnqTM^*&pYNe(>!z@(}<$h?@T8<jQIA;WsLsGvwsKBq%NsR+RNTn~r;Z#ApaH6a8niX3@E@B&hw-0p7&@X_3G2%RA`G)6}jH#^e%2$KA^vr~<z"
    "V$e?kNMM=yln$x^n3rYaUWoi%f?Ndbd8t{}r~XvFZF!9xIF{ToL4MqhEA;)zzCS*VDj8f`=Y&0u_6Uu_iK7@jeT@&kH}6qAbZIV=a{S#qtWKGWLYKXLD0c|Z"
    "!K06S2A<Whje4{QA38p_aiOV({^n=6Z<bgZ(LIo~=+v%2uEVvOSIp0~+3;;L-kOuD)J_m_hwr*Ii~cN6`t|v;1|E9f10Rddw-Lk~GfWqIG{6C(b3TtZTc+D+"
    "J82?9td5Ufsmz;M3p=0GhLhl|W9$rm>V-ee;r#h7FU&|@6aN+1dq{v0`Ojy5fR3~9+Q)^eUo9(jVl(xWdayP7>ZcVTdqnaXu|=<;=Edm-9xCIUY+`aS14G)2"
    "R51+9rT&w-HSas<?IS`3=ZLUewSs3Y2tqCB=G+nr4laD!<q%Z=JvRMn*cA!-z<~|nd6G;L2b~r31w|#W&51lBqa57~@K&Bl?6m};Z^aZz5nJac`fyNxmKe~m"
    "2K_eqik`|5a%BYDZlRs#2g@Q5K~Xkx7(4ziem5Yh9`@ttpV}yJi`>~0W`uMDrOMMkn>iv&01X*M;k`V!7Ki5XONT)^lnOMIzEwr`2Z$cb@2<3*3D`M@&>oz1"
    "x%gQfWjP#?9!%J`0>4NtHwIlKPS0el@Im);SiDA)r%nqnL_FzA#2}+i*P38~sRwPhrCqgUt9x!2t$uT`t>;$GaKw}8ssrQe5e*(P2JKnd6Pf56^-Xg7bw;+m"
    "^kZlRi=urS+ZNYA(oE_xK*Avoy>#nC=gqeG^{gm{_cCR^(D@A1b+_qFeb4~Dbe#!u84l11;ZSWTvJpew+BqfMwa<n?-05oqC7tcf6ac8)=*hA+h>Xq4$unI@"
    "BhZJdpSpjMH`7Y~zTc9Uwe58<Y3vzm&Lr`IHBP=8?0($fXmg6Swyw&dfphGPN=yUt*Xq5r-GK78%SVyB>RI3$@LYN*Gw4ufQ7qNY8COsa3_NC(4LsZj2*2j-"
    "(s}hPu0G7p(lf-a2mfk}?K_Fv*aFLTX~RgMnROJx8vXrh%t%PyfMJ2Qzo)ihU`+y}Zrk$FU823XjiJ+g<u0v@bB0IcI#!?CGNPObahhmEXGLV5E1$Fz0AiO5"
    "C^Z15sD8sbuaY{7jRE)+dp!l*uJ(3jT)7}o#hxE#xf6CdYT<6MdJtxXJ)U^d|M*SCryYu^RPLe!V&>474A^Filyi$+xK}v)V7eY=@v9~QJQtF<x^J^s2QKv_"
    "PAwu3e=08GR33Gvmkq(r*DA?W;)hb4KS&>*@*-=~O(i1KNl7|YItFC2To$-q9>V1=z(iXIm;7iegig=G`cCPX(Vh#zd49a9*jk^9pEvdL7X6x>D!Yq2_b_2~"
    "+kmsRYbe@a4@(BxTKL?;XJ)JHaK+d+t?*ml2CydMGXW@kH3TuZx)N99SeG)Dc8@Tw5_zGlD@VNJSKg-;c0V!0(>3OnM~vHCB~j$Su>&px-M?239F}V$(H7%f"
    "R|APjj~a7PafrS+Ft)BZAIo4J=vgaKfZP6B$5N_4Ir@J}kyXYIA>U=}sB+MZsyI*Z`b~z%EV_$(>KEl)w4px_3ICJK+C=%|y@fh9TzG@%*pp)-?3IUXQ8MA8"
    "r^IqRE|E~<CCaODWc`>_Q_w&%vOx`?B&(ZuptQ*lB1&pr_{oF6Y9|-)o~wB>;;>P^d5mt&3}o2r$>3j;u^Gt#Ne#1Iphh^(RWPztB<qH0xRtv8RP{-Mu-v#J"
    "fW0-|EMKOZ(hZ<}+POBk{}EM8bWno#z!*spSw@g$<Inf(1mc=XrhpPiHsD|Qp&(!3t!*)9o-qWMU5P)gTtn!s3Nt4+=zRR5qK6MiQ?sy3X)l8`L|-KyEho4q"
    "VY|01K`nwovy+%6(mroEX0lnvOY~xN$qIB;?wY5B#CyD5apl}e?<O?Kq;b3#wvbW!i-4Xa6A$G<AbLExN;LEmFgBdHcKz50+{T8$RJKZ2m5TMtY-GkFw;2dK"
    "h>ShHP^lU7wWz9N&hnT1MaS8>W$k#V(5h$;b5~nkW-QbSn<TlFchJ&NRkVHZdhk~~CnjQ0fPM5}F_`R;fZ*l!b66u9ZikS@5m$7-G`O}KZ(FRcn}*F85s1zs"
    "r;skYv4Li0z8yj~*64dq5S~-p6Kg-c#OaNqT&}*(x+O!nUe3PI?b=FP<X?}a4@QABcx0K4_S@>N=#%Kk_D?VJpyPsc`n=fen*sx32i=Y$aI^JxzqbHl0EroM"
    "hB%Dk^%Bn|@@IhP#NfHjUY|l`xmCq+|EfOQQD7WR4}5%%vD`Amq-m<&RJ|#p!S*ckX^ta%NWW3_pV}_q%O@=e9qT&;SOh@T?G@o{vT!K=0A(l~FxrrhE0?RL"
    "w>xiM<qT()5FLLXV-Nl15TWvlB=X^Gt>B|tS^~#ER+Eu1Yq2}RSt|8+Va}%za2m_@Q|6sE0g6jok_#KmJ;JdoH$ITmhHBUb+LQssKbFRY-b4r*Q)Pp`woQi_"
    "ko8x^fhx(=%4LD^;6!0W-&F^U#*}CEV6me2Kl(xpFy@zze_<>4xE#pj9j)CFE2uiQX;W12zUA70g#lvM6wuRbYVw|ymNM{Ccp5xluL)Rc0;#;y^2#O+P>CQ2"
    "fqL2Q-Rg)hY@(Qbbxs5WvBF|&TpI(ltwWH}6eEp0H(|~?qa*+Nf;>*%LuPn12((Nfud+9JL!9aG0LFZBE1q}~?FtN$z`xsLrliN_0ABe|X%^O~w&<YQGi=bY"
    "`Ey!eD)J^Ie)1{TB4!bb|BXmc5h_Xhb(n0P6ycV``P(ek3A`dKc~&G0$D(ym4vWbW+8DBlJqF1CvY*GsH6rDscl)R{m6&;QEh1nGtIY$!@nv$)VT$fi|C6fW"
    "O>d(_8vIReE@_v)L-kEd?vX_ZUk^!(i~Q-n;huus1~Q(^&L)pOfpFcj0Hj#`DPnZ}Hl}mKU#!m5%mS#;EJ<sf3#K>bHpB^}JwJFioS8L<!cRY*FcbO)A!OqO"
    "$S%6%03->KH*Y};iKOEF1r!}$@rsSdM`9r=*8<fC>^ms&4LDRoPq|BCDDwjxHm0l}sVXnDjWd<i%|0R~QHCR!zt`Iep^quSAgW10YUSlu5o~2s;Bi-!y9s@k"
    "Ab+*aasFla@$40%E*Jm2t(!iv0+0Er8Z}RSM}Fu~af8tvW0RC+n`$^%N!th|1Y=T%%1I0<+y2&_EXwXQE_WwWO!_=J!%#}l8qXP9&C7-YWxC_8P0DLR9O3f7"
    "Sw#Uw0)s0|UE_6d_uIi>Mc*!0Z6&sydNCi-U{h>`<X)E9BAW|pdUwqJpdipK5vc9fR{SeEYEwdc`1O0iS#>RKBb}>Gq)!zrl|!rVmb{H&sy=(Uc7=@okm^r3"
    "i(P$Yp_G7^xC}j!sAkB8&f$mud(Qe_k>pMGTLt%-?j6~WD}zf}%&oMz%Gc7(?sV7J@3|U~@6+o=uN=eQ#dhVG1{FGObKx7t3#d-St=Rw7nolpzt>40CNw*6y"
    "#+O8u-w|73WJxiRGbRwq=wm11O@y`TYJTSP(^TX^i52fAenT>DK6v#Y!oipO4r>NKE5hJJIxa!U4||a3{)VZ%VE9)i{Xn>*ke6q>an)<+LkvE-Zt)ifP*DV2"
    "-3TrC?a~WHf}3Ld)gMQthyGLslN8NF)apw>aGJbw!me%<a*-BjOgcwsoaL*O*^A#-OrnS)Vug|*y4cR+U*xp~b2{JLB^<?4?wZDwA$NdHzljYRO7KU`z@Mk?"
    "aPR8okM&bc3#{t*+INyOfmkpo?mPSKrubU4+$b^*jj!%;MP-{MF$uUV53H<q(4d$=@asVA3Qoo7Ttwg0IN)>X(Yssq&*o*m-lY<EJ`4=}jZx}pNs$|#d+?hT"
    "trfpl<9i#_X<`)IVV(Ly@D1g!dMdX)Fx(A`hn|{lb-+PCgoC7(U0a<Df&TW%yy^Z>1Er#xw~GX*YT8AuUf`-qmQ4JT=y%|0EW1b~1~?Z84UY)18y`HMCdOu~"
    "RRE$1Dn_sl?wwTnNO4tnXf59v-)np+wTXz!Av^Vbu&}~ab(%Y8`CdwS@qIG9MvihCd=kO@-DL=cjy8{1CoQvny1KJA6cqZie`%+w$9GmsTS31Abe6m!b`+*7"
    "@EI-5{;`0VQShO)38HR7L<}5A$dzv21^o;(HDsruXoc(2(ADTRJKzZ*J@r2K9odQcn2i&D65dt(+gf``ZN~4_I%dYs&nVQd(=4@3i}{f7R=V8U=??(RE;Ssi"
    "AM!rXbH6G8l$bi3!76LgsauT|D9h#7@v;(5w4;Jh%M)hy;Ct{IJv%-E6wwrEQJ52T|LEwzt5kO@$KInZ!Pk&tB9*DGbWQ6oYLmj4b@3|j#0qxUJ+CLkRi(l)"
    "(dU8jz4{sMYo&OgY^_ViwfydF$zpulLlZ=Uy`S<h$n3en-r#eCYjL!!tZ(E8ylL}EMb?Hf2bf!O!W2f!LP`0>l^H?TV5`n$|51Dfh97>s3`qWwrHE>Vq#tk-"
    "ag@qH-vgW|n*FIv(X+fX+HYO|e)asZM@4T?x=>F#)5~sM{d+n*dBB~3&Y^=To7MTE`rSL$;Epq8HC*wmArTijyd{*^I41n;V6q@pn7_^=(#h;`SN-BSR6h=N"
    "eMm+TFe%G)6h$jO+`0Viq|A_zO0~KuiNPMhjzC-lf`k>dLU;A=J_nqokZ*9Ae8qYYRF0NsN}At#8nfRu>NOHibONjDf#oNyOQLh5ArJ_gS>$g}bsF6t-(D<L"
    "0C4zgP<*T`$tP<N{b+^Wcm{DImNh&7W%6;3DYK6OaF}llbwz3SJue0G|3UPyefDP7SY)eN+C%C4?3QKRuE$sMY?P(i2+)Bs7hoO9Ov4?%%?STOyoydzt5T`O"
    "s+Mw;l`GUljg%++(vcRMeocbyJ|k75aowq(o{%SNY#Nsg^zd8An<(Va%7TF#(mTeyGd)c#6o2@JcPY>BD?+B(Z_tJoiMPP0pU%rW_~^B?O{dpU`X%3#6F~du"
    "(){5*pmQ@oAil@+BsLYUCh<l#$Evofki*{Kx)fu|U7yqjr;C*yaf<RHLtMj&tjd6U8R#TGC)9cLe&*zajoYV?7KzS&08vEWA%`6E+=D%>@AvMA2K($6dGHT+"
    "ZH5U}UD>;Pg&HpYwn3c+++K&LcJ%pdIQqwaUm2`{Y*l3M(}vM_N+2Q^YL0;EsZX*PuwcTsBpysq!A)*rdpNaB;`u>uolIN|eF1n{?!ljTaAsGFmtAN)@-rE0"
    "3nLKbBoUV))?x0)+pSYU$<q-#h35_zNk>iQjes042LUOwWF2QMSn0fUk#$Su+$h_aL6G709>@%`NUZE>0%z>s%-nWJVcz2B*}z{f)KAaE*r;XVqtJGmgt@$S"
    "y5--*B(1U{O;KE*azGkH`Lz&FqY3>7KvXD?V@H%8i-2yZf*<=Tn+!QP;h&#L$U*biS5WgtbfHchTBfvcAT}ycQzy5O!WlNmwyrwt*?z|M1(SSsMOYw~qdXtE"
    "*2A41`4#2V0{dr@xq9mLYnuu|pYAqZEeDq<903-;t}xIxaA#qF|G4n$@RQg;LdMF0j(_Fv2Y-GE8ruMnu+BlcszuNTjpK`9BN-`EN4ln88j?+;*2SsircnDy"
    "qZEd-GkVf{iXCvtsL~MwKg;W%)25@d4n>h7+G0Ue2BM;*$kG%yXRM6j4thFQh{Jk)6{0c9-)}`?-UaC(Pd|uCSB`5)RjjSBcp{S}^)k{owequMKWsAjvNoM@"
    "OG7a?P1$4K@`*gXb_29ulTk}{#0u@!Wi3B{5?~)3^7+7&X8l%Huic+cpN)#KQI}C1m1~ATEluN(@jU0U5*I_$aOfwI%wlIWfH4i8L=Yz*1d}u}2gwIS$H@yF"
    "mBqWci0@rU4AaF5b3SMvn&4!6gloUr8oy&if}N}o_T!&Ol_PYH?WVf{Bo`&b9OOUxu6T7%t4M5a%H`A>-z_7*5h;~*ime+}2NN){K^^N~%w2=(ci&*Q;n!s~"
    "0Oa!D^{xIB<j75T++L?lZQI`eN$9i$hyNeR&=Hvr)UtQ+fd}-eUfIU>+s=69i1KxGX4-a+lhrT%VZbA+Upe=7&2?*$MQIFMf$(;T6o!S3y?3Ldow<GB@u3Vr"
    ")v2KW01PEF!p7^}+R~T=CyZ8b-JK*)?Q)UAY6@TM9)ThG`BC$dd5k>I(wI(H0ZoZ9C&3a6rs5MTqAE$Ok}F47lT&n3$4A165rUAo)u7AumZtriWmCBq`H1ll"
    "F<_e@L}7Rtje{ybKD}QYh#{6OZ)v%*=ACKvHie!qRl5!OOzxz+Z&<~|HlT3OEDd$4NJBR?+qhl{!?N0KBSI8`Ap58!@dMDN0e1fPHMKc?QiPvbBQ+SI;L%OB"
    "5VbJO5HIqZdIjaa#C6<q*AnpC)4)W`$7C~wFhS>`<KGW%Bt@j(5rs3B&PC=)lg`cN;algEd@DzOn-&!avgyPn4t;r9DMD}SY%D<r#@2g}YsHz0dx-JYZHe2$"
    "pb{APhk=WAHnEtAO+K(gnZ`z?3+&9)!OC@(O80BlnH1eDvkqV%nH*YQ4r!t9J(7=tQv~8W^q3P`%hM+&Ap$>Tu>G9`hj2zol$pz`7Q+K>f<T;zel|f)i#s>F"
    "`eZ@ZzWLt%wyf3Cg4gEMeB7AXj~E&Yz}KE{-nS&c!+;dEbIS{Yz<=Rk^iN+6Wz_EjoQ;a=jWP+pz_vd|WnFstJ}`b;hbTXrr?$qJEL|x?-_~Qe3Y`85(zzcC"
    "KB=J3MTq;%7Qse22i$4cG7FhE|3(X?bNij@JKSRF{Q37+0EK0U*#r*j6v#38phqWHA!^GaHqUv0sYBfya~TT#w}yqrVI%5ty~uA3|HCxyoT0suAsR&6xc^{C"
    "pb-19)?aOsY$}IbZ#DRxY1xF$QK@0Lic0f=OjL-55!?d}O>)-7M`42EO2fkw8fm5NznzyHAESnrjn~W%l~PWGetdOK*YKn7J?;7hPa7L`ZU?SD6uoq)8}7#F"
    "a-+b54r2-7@G$Y$P9@_qeHL_pJ(?|!*;0q=;QgUl5bm{bjwk-_)JHIaLw+e4MC*z?7$uS-@x!#S&oLmh^<*a9!m)0&0BIL5cY#}BDhDBT-j?)rVob`L&u4i2"
    "61=+q!<6(;2ng2paFXoAH1BIybiNP;D&E%Cl@|<D5ChxJk~<V}j>M;0^afRxQh7SKO1UA?1*TJY1M@^cd^YS;Lc|bC@lUQU8HUsdfEtu*qJc`zTYW_9CBh#f"
    "*^JH)y<p|Nea>qt`Zq07GyCCZ3UeGKGzn87G8@2zP3(B>LX%Bd<SlwOk6F^tYy49`{P#Iu+h#>RNky?_Kp|C=hbOJzh(ZVwD^#Z`y*)4@uk`5HVV}b9Lf2+f"
    "7L!AR0uj*YHc%L;;pX~a1UII?jQaCuH92%pKCP{;44vY;fcbNIL=;|m^aD*tB@ayFRGVyXrfityEH&(+6;F7{7fg^!RY!k=c5ZQb5RpWxAOd&fH(2)SN)K*h"
    "rvQW_O@nS8+~i@cUF-sKI;~vo)b-}7T6<^Gf)@vGP_qD^+O-dOE#nuxB5<0l^<YP8QLw%%A)02cECau{bky{fUK@fdd7rAB*8vs;-#t2dcx2hk8<s-O&tb75"
    "Q0|fm!l#z@7^jvSk{|rKJ8N7)UBA>&nPUZ10g?K=ycYrcxvzBJ@s~$fh^sJ!1Qrc&1M)90EbTl%j`J%g%qT(jr4&Zb)1Sbl&6z*RE)koTl_plf2<SXmNIQAB"
    "csEBAuvmfas4RWoQMLEI<!@<VCn7vo_8_g{M@;7SHMUJG)Ke;l<sz*4t9-JNcx-ZroL;)0&t<>=(M$!6-_&(`{W#sFwRT%Pfh20t<f^K@mi;%ENHt{!^bg~t"
    "D1H_j-=6dvv2P>cd)uAk?hei(A;O)E&XqJ6rZFyD6^*7y*NL%jx52CF8oH3;)8QvwkJj3{5pLmy$4pX)f??LA*+~3>pp^Xi5!Rc;)c(Sf6E4rG86(id3Fi{S"
    "?8Kwc-+7JpQ-;iiqf%5}0nP3|+H>M@z8}>RCcjWHNKU$%#UJQ2%ch46G{<#}tafLPly~Le&~C+L;^2l9hFF_i@9ODRR5gblAL-JzNml}le;+L6d1!Kqo?F9x"
    "<QKI(B53-&6TkO!zfh0-Bm!mT%TqAdFp^<BtIX()=!i)LE(B*O=~m)|UB>UrRLmkemzgUFci7FeD(Iq@{Lvv)YWTbW+@LuKrgAQG2uVS=rHPJs((aZy#z7Kz"
    "cI`E`4fEYa?F#5_k3~-ycB{0v)n~U{C^{Lr(pjl9E$1%G5&*hPJTOx#itm?YA2<%^=zvC6xsreldrKx;&ai8iSJ$`(>(5xVF{0DK)vEdotF@V8O39i3IF&LC"
    "3B$1{RXW=0^l`m_y6a1WP%R&P!ctN{@nUW4PjkMY7b%IvBsh2fWZ07jwzcxV#k>F&*@QcEE4gh5`SgIEJn75RGv;OWQ|iQ3xiRUxwfo*}yF}g-lWd-lA`25D"
    "vdLv+ZIE)w3v4>$f73mGXg7N3-SAiVn3_Fl`TwmwA+xa>g($qzc^e*~tGRR@AccE!hw~C$%<Y|B4%4Q#Xda>b?K}e5N(5={_d9H`CT9<b*kPqE6#G^xSKhPH"
    "sh)NqI1jNr0f^Y7@ePY0M7^a5Mw<HVJ7jH>wWc;=C*Sgv!HHAjY*){p7`A1a{4Xwe5SJTGR*G;M%Ud#P)%OFVq2{OKoYeryu>C_!BaP#L&RFQAq!;VX{GXdj"
    ")bd}Bgd#k>K=VhiR!a*uUlSWkEXuKp;Ul`v-5UqgW!BFj%CTMi+J&=1KRBsnea-qHi|}mKvBeZY9PCq_pEpG93K3hJ?;PnKvdhhB0SncNvjtz#UPXIW0<L9G"
    "HFIzUrusz@cO{2hR}K#Ia5o1bD9$b6h=7f{%MFknzYSH#xq!v#ZcZo;9c+(kf)X|eR_!`o$!4(rW2arqr{`$o$W@|8>KV83A5YpW!w)a8HUg4wLKzLHFLxV`"
    "-P-~gTQ0i2Tve-<_YT;zRhl*ykcbi#QHoExfVhna*u=d53>=l(Av1!YX93VT9>z<pt<@?7vLIW{ap}se6n4d0NkI(OTUq#Yc&!KU(5d(uQ%fe>qE7EY2cBoC"
    "y(umA{q)$`u-CepMi(#mGXR3P?rOZDC=crulSA(<xm_%GBHUvHVPXnq!yV&j9I+!=3Y{2Iz6KbLjZk_ix^s+*i+YK~HY|5Iv#uu1W_iZ!v%HV##oYOAWZa}z"
    "tB)gag<;OqY>(6U9WvBU`m-Ni(Mh;Zaw;@bb4F3)sI@fWRM2pz@Km50Jd3ZxbeV1Yx~N5!%4AbGhisCLVq))wcx_(}V|IlZa$qO;jPMaHFxrzQ0*QGD+%%MT"
    "#*DSMYwx7uSlGEYgo+QA1;y*l4W6->5+|yyp{YOFCHg{+mm=cqEz~8qUbCfsu@)JZ;tZBS@l;vpyB1ieG%~i>596i-Pid;0i=wQ1Cxy~Lk?*HIp~)+C1V<fq"
    "@#;fq=zoVUbe(8(x!CT5oA)Tu<Zfj7mLOcVK8+9)7>pHw3m3_Qmo0f`v2r7DX;QveMCr+;TrEKafNdjy^K!lb7`L*VT*5%-y;(WkOwU(xYbF9>$DM)stsJTE"
    "TZ&kt>YKQ?TiDvvp^IKReSSdi+H|YMz?&`g*OPYT`G2^e7>@9?+izvUKs5vZM#NUxmvgCXfK`qiR%g%|l5i1yC#L`a?CEzV2kt}YK~cH?f<6GS$Nq$!&G2cD"
    "o1q?qy#1RZ$-;xW3iv}&dBuu{t4EgiE(=Ub{sHWsvXWDp9W5o6!U6?`Y%6ld8?+kjpt*WrhZu{XfeD?S@UdgWD`;rxH=U24ox~x$aW{WZKe&)X<v!ptAs@kK"
    "`H+3!m#@<R?JaF^rbm_$FhYk2Nb%z}G73x>WeP~pemCN*`Mb=>F<#_wOVu;oi@QK7OMxwMvkDMAJ)rhoF<Yae*BB`~5K~gW`|8FOsd*X(aZG;#LhsRNnTAN-"
    "H~t`e6W%~%9q{t{5{+!Ub~6CId0)(<Rq(+ZGc4wNL>64p7T_?YHGjKK-r-{+_N|bPyxj+IB6zD%sjF-eF8ujf3ceiZ&Sc+M_#7nA|H3OH0<|v3cy?FH*-55o"
    "8vMw<z~qq6gJV-`g`(N@!-%KBk*fbb3!@WqU#MyV3*Olg&F+<`*xP7$PTDJFS1+6F;Q&YMXc376PX&ZgCj&ZtK#<VA1;bwcC5uqx5o@u@(eWe9kI1e$5lAqj"
    "I2ivp!04w{tIv;pPYM*-hKyO2IAsFk#!QzsrNFNKJT7TY#I6seC`=uD&!dj}V0AdE375A+RW2XNSWG+H+~hz0?$648PlKE|)aqQYL~kNJ5TWkQ8e}OCufg>$"
    "(l`KR8F4-<r|vPt^X*?jN-zV{1qMMgF#R|$Q*&t@JAow%oi`rqArbuRIfoRg#f|*E-E&YcfBp(;opQc*wWMMpTfj+^YJAyHd!(-Ee#Uuq7fde?5Qab7LnY8c"
    "l#OVY3*RGtw?nh&MlFF!cNsvX7<$VI$!J)`+|e%hm9#e1^}s?IwI)P$2Ky=zfx{(#@C5dKSBN8xdx=$bYBh2LgE|j>M*KK1XcjD`5jkM4Yh`0*-lM=F^F10s"
    "LJ03Jgy%1@4xB)_sAbEyPhVC69}~LJ2`$0}_^#_UT9Kq0)QDt-mDGEqNct${Hb`L5=SruQtHxN-Sb9fYDUxrn<g!akbulJ7fdcoycaV$-cf~18n6V?I#$zp2"
    "*2%u}{b-CAgr9laMxS#4OZjh6bY|)w!1CF+9<)lUDNP|19<7)+T18w^r=1)6rf|CAoWPwk4OYUIf2@0LM{+ZbQOKOj`)<yk$fra|yZUNgf?&%!VBc!wj$>eo"
    "8@GS7?ag~tE4`D8#hH<YzhTg#VtFr5Zn-8e%|(yPXd?KZTK<xnxnTw>6+B-V52_w=E9zwVULB&xRJjO@)>V5;-l}*OoawP5d%=}~70`G$Ao=3&v9tmq+?-U1"
    "@*T>PtUcg4nb8q|PMK61EZPHr0pqtj#bKiUyi|+R5hBZ1`-+1-h0taXZD23Dn0%qjzGHbjVY-jG+mD`ubDzu?B&eQvRzu5R_aI)t;LT{|5#OEHSBQiuAO)md"
    ">S5fQx9c6-)a+dQ=JKHgd-6LU?caI|G})V;J82Kw{GLOR%_P#1LhknT#_{#O>wqZUW}e7Q|2NxkY+P8lIp=zEWtB2~$dk+A96i_DP3V45QKd%8k3Mb-6nm5d"
    "8j3z5dzK5Wp(QWYr)~lN<8286BN5&wGxpOv>%XUBa<%vKUr_<_rIkK;**!djlOpX3X}ZOx8-cex#IX=448#2%mYNW{6Q&-Y%|$5CU7&kZ)sYh`{44--;EFKJ"
    "z@Rq}P!+DNrf30S7hPZ$qfCqpDc&r`o4KWShbdm2U0KQ?WQBAL$3!Sm)JxKOaoqt}P%e8X&7}ggeu~_YXxPtK&RU)*NZQ{$ZYKiQSiL-;>)YHNGzNd4u?~^#"
    "|2B#y(va5h;L|nin^4Q^-%RBPhna;->N4n$8gI~=kkF}F=X^7!0*;yRNFsAVi?voPahzTfrxa)VESfFd{POYV`V^QDYmj+~AZf~FkF^BIOT=#$Er5H-%2s>T"
    "i@^2iy*M8Od*W5m{Mvx5bd;lZh%vYVAZ>*=eTtiV&3Vv8Ke~dT64UR!7_#xZXvlsCM+r(I&&YPf!6)BbTS*vS4SIS(T11&kn06(s+9o%e`V3a7^-Ye)4<Pou"
    "Au5Vs0Gh5}Ri7XY*3(A*UVr#`YW4QLX|_X!)wwJyslJnhr!bi;jQn}?1fZnG_&o7ien8d&fmY~2GCm$6m})w-9I5d!+DhlJT4Cp~Me`>K#!K7jsy02js{_j<"
    "`kKS{+F{XGW7wY+q%tvI#)Bd*pWDiG(W3t+uecSUz6mMre-^!ZpOgAPe(rBLo6G)q@*iG5%Q49VWm)cZvH5Q&wXl29lok}~23zg{Cn%P+F6`HcU4E)izZ!d|"
    "*`p1mivS{9`h&5BRG~gv$XbClyQ%-%b>0B;G+R@3rI-T_#QTa*f9~-RA4+c-@5d!?m8~-xCS93*?G3SMX^*ieV3G}gfGfN2OVzjk!H$LD3wS{6Q&Azo_Zn9A"
    "=I%d{s`f~T){SjUKv*g@j;ADBS221;w<DhsP7Fq+-mXW{_V<6%ITfwr<o@<b%$>nuZ^Vy1Ig>m2tRynIMiN180`-q`656QxBaq#!&|R66evkv^J1iC&lD33#"
    "e#BKm^6C-vwg&yav@o0hded=rcXr{8#U2Ua<9xIz7^e{l+apH#XKQIzvhH_z+q3z^8aqm3qUK)$^YWj#h4W77hLIKYex3McrHRw<2#Kb2=@*p4&0Ed~wHVs6"
    "k#^5cwodlO{6iI$8T78)<n_Ya-%>zEl4y{lF~Bae`wsf_852-?`9|KY(|A&shQ%g?12yP+e5rYZiHAgCt?V0ay&7OIi)VGvM@5z1B=`v9GGUv3W!}eGxnJIZ"
    "b8{vPh@@#;*va3Mg_6DwPEh*s`#cM$?#iHnSiFW&XYq@#iRtJlIx>434HN*ezxLES?8Ui)nHVHRtS0T|PoF@#@p)`(=tLn5hv(}%AdGDaRQN_1r4tRbXjoSa"
    "H#<R83Ftq%JdAn>qWdUS5-9#9rcV(QW95Q^m=!`+`J<do%I+86>wTvfhsjvsv(fi_fbE_M<+vY)7odjA<U0rR%J>XzAZ&L8Q`W(bYzeETgY!!?(w~Y;JxsJO"
    "gz{PIZi`pTSYMVlFtDBDEZ(}r5|dNvCbHiP*k)$`f;I9mx(mi2fx)83UC*|8ZY8b17wLSS2rsW)oUZT(5ba*|S+yXdu9_X{dF-x7&%!|1y1S<^*@jQa{lB%g"
    "4&Rl?aDV2%KPqiPE%NrFq8}|1RearTmwJ-(1tVOU<7Zq*=|AG{988seRvPl(U%mxamf&<X!nN?9&L<j+tA^z)n9ps_C^hHDXnEMqmLU7+lOo%ss+$$Zc@+vx"
    "Z8(uW5KM7e09TqQ!Wasdn{wCiChszA!vmS*o&p6nd%lDOpE9+j(2azOTm5VagI7rJpNDa9kWNcc%r*<mn(MX$(+CP!Ey7GO2GJmj)yP-g0Vm|ZF4ThL!a{rv"
    "g{KD{A9a-wuOjF*rucTqeN*+BGr!56js2aHNUJEtFybU-m!)cA*^7YjaS|AX$jZICGCv{LmFtiiSH+l^<u-Zka;`RKT=Wg~v0($qC#ytY;-3Gz)#6K8D_#rq"
    "fkLW`nP@7NJ+qssZ*Xb$?WNiG7$jy^4po>%5{Su3i|-q!G};^mYr<%%nKLRd#fzT+q+=;<aF}$GgSg4VmM34bPMOaQ#93wO1{K>dnXvJU`L3G0SW2IoO4N%<"
    "Um%8Z;7t{N{!k|}|JH!$0G;q{zZTPY<^@+PVty%T{tkwbV(T$j>`5wv3Db==zbMii9>`N0%uAtM(UFrPp8?3|S8)vuFbHxg9*St+q=VZqz#$Ir&@F8@<{{TW"
    "n9fn56ev&JM2wswbCra8ekwXF`UH$xTT+KwCiS!Y2g=jJMD~1zHYMDk0nnT(HBlaZ{gEcH?T#caJ;yh5MY-4mjU+MTQp*!A4|EWadW+YH&6>_cZ}@e^5v$z>"
    "*!>T{%fMM}B)I0B-4LyCy5T2@hZ5Mb4`DTIo`M#Y`X-Zxd)>JjDpU~{!curd@-l<jBTh1ZmGh<Vpj%RJZpCRciD_4_YOF|YLZpzPKm-JC8O059J}az@IYjwY"
    "M&a|8@puldcG1A<ithpGz1gCm{$rZo0L2r#7KXz;cP9KxrWnP=`JbXQ!6p%dPSlb06L5h0Tm1x)4FExJ6lkGZo)R&$e$$w!Co2VWQOMN9x%)zf!=+VFSRc+Y"
    "aX}O*MBg5EAhO<MAl#z~_jjBxxP~G@YEFXeiezZ;rb`%hm;XuU1pwOwQ;_Kx%9c;~VdNP-aT9*2Q^#a`J|I4J_SW8pmXx#s9o~TjP4*$}{}qnG+#E0jj&Gf!"
    "A$ROZ$sX=~SRZwEuv*8fe#4<Hs)Dz84$V1Us1w4^T>*NzS{$DtcUNIvh~}=;1d#xb`x%O<sa_l2hEpa3RJ%X%4Dg3dfW--4g#Jw}1~&mU&urrZsEOy<iJ9E-"
    "@0?y?1@?;E&w`}`)@QAA6C{f|>6oj{8rq`fBJ}4*3NY8_aSJm_GNj|v_3c;$E39Dh-yfJ7JxeU4V1F6ZQ26jdwaG#Wt1})YDh53VrSlV&LZfcgud_q+B~mVT"
    "J?9RL=7B@UV^_>U87F(QVXKg2tso;%h@+Nci|x3mdns%tCy9x^)SC_CEcR)vU659q7eOvOD*7#8(pRDI3vJMgt{=8VZv+(XIPu~{{?g%9>RiGF{_-#Ix?FKX"
    "{sO)YW3F}qALS79*Do<<B9%!(B)&qVmtG5w%(ey+Vp4=w#qb>^)2$=mR3+mlB)f0{7oRNuIK$@5-d`uk>>+Ls-;f|zc=EE*V-?U!k=_a`AuR(&YW_R`W(u0W"
    "g4PEFM8S5HNGYeHB`suKo49nMdMwl?Vsjwos0nrUZD;9n@m)`4t%+5U52FU9Eiw|8xy;8f9}|;G@BZz+;_&1%fr=)M+pHci(U`;wk@z+9oU1U|3(+seHEvPT"
    "gvzWoGNKyO(N5Y<0zp4h%jw-^<h57k-9!~^L0*42Dh9QC?_lN>^!&Bb4aPxSs|4N^#-6nfH*1#;8|Y8asU|THp}qid!EVtI<%__bS=+BmHhmHw-ey`re}ZXl"
    "LZ%<X44e2f&$E8u=T)khW!jp8lb2I*Iq3&^ReV9}QXKhD<pTyzhR@evX+2Q^$G^0Qq^!@Jp9-uOtxTs*23NDlG_2oCPNKvnh{D;yp=k+OJqKPw4|<&FXq2k+"
    "o(#m>Lt&tAKJR`)92&xBLY1JiYQ7Li8Oo&mSihNvxNwJ#9$W*8L>*+|75irPS4{r{Jrwsk#xJv`8n0%g1Id`;&n~-4`yTGZQ#B^g&m%j8!~&Qv#9{Fcm*_-t"
    ">If~1AG!|evn#u<XiXMDm)Si>XIxZPyG#KmWdG9C8k?|c;dqCwO9bc=tC#7^-5n{+*C<a^4aKSkybN|8o5vYYe9WkJt%$BVV3)04OJN7SV9U=L${WZtZQ+sE"
    "U{q}FdoKB%?Fi4d#Lpw0xnI6w<@ds*tC+r<{wV3IZ>za5^cTD=Q5qXVHzBj{jI^Ik^?Mv>5g@Nm@SR6cyrzD?Z^FJzz*FF7X6lat_M7XEUdW{cEFf6?2z5YM"
    "E<g-7>m3-LzM3j)a3y57lGkbTm@|i4NW(aK0XPuF=H8@bJ=o)z>dY0YS81gAanU0`D?sYd?cc%AjoaMwLxQ9&jGfIOJ(~nK)!d52u^5KAqG$ysUcGCdV3~Go"
    "<Lj-5YerW@@QsDc-{uh~+(6;9t(Pbc?_m&%yy`PYyB?E3>f+m$3vegiFFh`)a}iNdC$y*l_jiAwjn_BON8B8qB4v`Zz4PYV!es`#5D?ewRtmwmjn<`nlj+I?"
    "sD8>IdhxOMuIWuU;scgfwbbY`WeWAsZ{Rin36iP*80KWHsvc;f;6{<&Ucsse%}f&YjVo(~YtU$|`9B<d0F|0<Z}*d{bd{PQAYkf{!|ceL&)LyJWacma1D{5i"
    "I*r0GaW`FE?|g^qL=LGQgqE4v*YHW2MOg--bs;`11N6y+7F-eJP5<#lwR<0xU|8XbfWbKQtei%4uhr1DyVxgXn_l12!t0b{EcEM`z=Py}a+dPZy7k$Hi_&Bs"
    "UGx5(IJ;rpiSW75Ggt=JlcX-TK9!3LB|7v2+RSF-*J*8xGS8113kyh?sXWlOZS|#C$*$_+=T|Q%Af{L-s2oi_es3aLet~U~qU6e(|2v27*V$ZN50ZWz`>V3*"
    "--FQTvDXiK?b}r9Yz&;j`I6TZjl1vW%_nEigvE?=+OcKH4#>_#kj8<i=N74=c5hZC>s{b6mgk+_C-KM1E~z#?@>FP&Yd6jZH%(U+u&dldTw6v$`EcK)R793c"
    "Z7;k8-$yu{6*bxwxw1`+i+UO|cD69RI=9yT3N#oa3tg-mi?jy!*D>L;>c2X-_6vU4Zsr5FRv=HZBjE163^+F=s5TUQ#O1WpL#gqIN=0CxOX?NiQGZJwuq7bJ"
    "_aZ{8cJ=s78t)=nn+t!lL?hw0=3?BlIC^%}@7XreQ38+&P`H9)cW)(nLL;64{L9+JwG@PT4NxbGcumG2_$pn}MvQh<*hk6qx-V4S2U;Yx>Qz;tR8^we4O6Gy"
    "A;$(oPW_5Vi9)3oKC}1N?{P6l-e$uwM${El<A*H~XQgHxc6S7NM%P1q6CSF<mmKd}rAIROo2^k`I*h8y9g=x-8YY4FWj4weL44H0FV-xMMr^cJagvq3sIqVk"
    "Mz4Elw%z%2{?G$h%9(N<NVtdngPu?V3*HE8$>!}10S=j2p}D;k5;Su=l6a-|@;2Q&-c8KpmzLe+xyJ`pLrL28B<9X*2DKZd+Av4%`iZ5bbFv6W*B%c=l(p#z"
    "%ueER#B%n`9Vl~iP}doC9x8J6ocL?+O?wGVp!BQHKB|&7XC`GZve-I*+Yi&CL}B$VzpXrXHeXkoH2H&mNSEgbHLEbqw<&XMe^$p4rfIU({0B3mij0ncb(Yol"
    "{`?Yk>5SY6#=^N+lx?aC;P4#AZX(!|E!i}^B7-DmkjB;2II2<bU1VA>RkxbfQQYqGyA&&Qo_O0c@5ntIZG3P>0r{uHC(25XjyXGt?EMMm2xHCGr4(h1YE0+j"
    "ckhMuj$m>R;<{}B+uk^NhA^W_O=TO-cQNz=h5(N1gpmVdXqKjb_=HyY79_y$>?hXu{N_}a<E*E#n3S=1w@AV#l~MP0xc(8>)OJq7fW7nwwv#{QHtreOP*rnN"
    "&Z=N<yr$}>XOE8MsyH161i3h=+Y-}R8z=McdTh$2S26mN;Vj65-Xs>LNXiJssRyr?76K|$S%sSjG_(|&36k%W%jY~z1{(G?3qCfmmChw4eQ<(1h6b8}g7nZP"
    "$CQ}j;Dou;QA1EnjcCom84Xbpu*~7Jn*-$S&u3buzgH%pcyNRt3*!@bXV1C24uTR<RmHf23Dd>V2rlF*i-2A?#olMb`?au0wq*T}rHP%jz{p->_#N1(4v!LT"
    "4CYs&50jM{XSnRyHx&0gZh#~kxuqYPD4Cg-j61;4mKhydOv6wPhWrP0x=3W57t2_k;nUl;5pFXDfotAd6jAh4x$uyvj4LO$DVFTyfZ?OC;>GNz=kVQ7cm(*^"
    "EzPY1(4PW2inYz|_AObes`finFevGdPkM<^wBAF{i-jP5Y3Me-YMlchEWf}-gn<BCJlJHCBua-gr@>vo`P;2o<iG93@UfX)(zu1*b96wBfx_!OkL}`-qvk1R"
    "y~An`r#%%>N*N_N$Mpd5fa;)D2ERvt*KXwqj2445y-aCU9*LUpS-l7_CfSmo?@o%vC=IZ|zNso+1IH5T&1R6B5f8*(g@aSio!HZ(ssDi;Yr)9j^G4I|F?*wL"
    "{-~MbCq;5p0_<p^<c>KcORUXxd!G5*FNC=Mhqy>V*$&%wUQPHl&PFI4SlsEYr}l!)*&G&Z5-(!kc;7l%u5Y*s&zAf<o9%F2)nZTK$bY&*GU?3HXI6y1VsvWz"
    "WY6@KVin=gb-NqR0w-iWiuo=eVhFFUA9z`$u4|k&VQ||*+HT*Og_vUt)Sy3uv#7+|v6I|V!L#%8ITZg2hLJydCb4o{(?gssD-1o&q$6aP`sgWHX#Ni5y_#VU"
    "T>=^@@Ok(F#6rtA3T0&5AEXnFsQfS3-OF@|`BS$|iAToUxLJ7hXT3B=Ij5t|<RNzKgD-eupZ=?WN1?IKg`prlb@j^~Q*>VI?>P{2{KDZXAg9=rii%Ioa8w#$"
    "fpCQmmirR<pjyA0cm|MfzX&~e9FrUtsNH=|s@m{p93bAd(g*YcFY<W9!SEKE`yZx!S5+ZK{9M~7fhhaMt!Cxu!S%2}KF%8@_o-_s&>G~$ozKXWss_rnN7)9V"
    "uSfF#C7Iu$6!GVk*f=VREyTURdYZNdJ-ZF5C;Ypr{ba-?g`z=}R6`UnX4G-oWscMF-vGJ(WHm6Jhjo#Bsyh2wi9?F21*Y&duLD8pM&TwMey9A<BNE*_kj8XK"
    "pV~iA>Pyir<-a=Cy=7+#b|yxLLQ;dIL*R8J{fs)yjiTg2sE$}qFold?o#&ooiNBq?AmS*cjEz<hk@?&F3991gWPI38Qe0v^Ukji{gv3Qp?$rZNJtk!6n<RIU"
    "-xlX3JgGY!?mg^Q$)|-<@6)VVEDF!t(0))O15&<u&j^_GqJVf}5MOyv`k{Q+c2El)@5CInx1snhGt=5B^t+@4XLZ_^(dH+z!#fRhlx@-8i9iZ4fe#KRMf{W("
    "@@ZD%iG%xmz6VE)3+zu6SQ<UU9~HmIOK_tcdW)GZo0rT(#Fux(%~Kf;)o%o49EMzC_UCC;D^dRGFSj2py|hbFwJh=f8+I0v&Hu^mLwKnHD@bQ=uRdDuLgTlO"
    "+2rlOM06a@;VjZ?nJnjd^v#*98stF+)??`*uiQvZbC}mMe^{#FT+3H4=l|a_R9Dy@N0$|7HM03Gix%L^*4A-x;Y`CeCWICP5HV?o8DN>>)cD6W61FXLqx`EG"
    "fLCbvefz$|jk7CsHjfFBx#!X8IokMpBPSd{J?&AQ;WDF4>&<YUWK7<bvzG?-gkZP5*6*3VP9g)a(gPd>+vfCbIhJro><N?)wW={ZSi~C%MVk%=Jl6IJmtm=x"
    "^gbs`w{4+|M0?oH(k|N<H8B(`1-)sx2KMz(VO7Mw91B@20ug!v59v;AZ#cssmMI2{b&%UZioCnt>9;BGQzXDCL{1GGg)DQn9}W*##<k(A?=VCNnaL<%6eIHk"
    "s_)viR($ZeUwlfZ4g?<g`@M4)oc4wNpzXRYem7Nst_^Vv(M>n`wMrL*owi~*mM?#hz6U$_VlS7<VCxW|)ufoW-#?XS9!sTtk%cRDVXZ@`CwV*G>Pg!&Xz!%l"
    "1Uh>db`dafZz?MvFWmZD@Q9m{W^;5#LlJ$3hf?`dFTYGb;QT0iy|?tbE!27Ug<oNl1Dj3D-PPA)Bwt`*`XIrL703{B+C-NU(#@i6ArY&r(k>yJ@5vv6O=X+q"
    "+E%)hjfG$yZ&{6|pu%=JXLNxS&oZyjsiuyKuGI`vIbpH9-;8P}7*WX8>upHLSsr~M$Y|k<XhS!d;IskapuMy7yfi7pJ7j3uJJcq3L%SV{Usu~&>luc^s4_-a"
    "MD*x<qvgWK$SN?}tiWY3siI+*TN(`(6{i&J7uL|<CkjH?$3v1j6x=0wNwvgW2Je9dkk9QF#o~iR1(6mP2krdT0_$m;=a{480;K{oS6`Q%bUL^x1E|Q(YG(LM"
    "w0W^LK;ZYu&uOSWcMr28-CVC9KT1D|v(r-yB1J3V1Fqb72qWz@UgxTBA2l#tZzn5hcx3N23HgB83V^w<_i^G1<uxTpGfcR*k7inQQY916?bMU3?+H0xq^q_t"
    "6M=72wR#*DX$ml0e}4O`=q6N#tIlXV%wZ@*fSK%jG{|dSA~HkkiJ#22EkFJH{*P=3rfI$B4F*SR;kNY3TYFgb!n=UdB?Uf;N!2r5v8Pg^A>_@#-YOIf01@8z"
    "a#F<~3qq*j#<jInpxCHvb2Ga)gp+OzQBWfl6O?t!IC7&}Ssw5&nnMb_ZNkmnotgz#DweJy!w-gU*@;6pF39Q;xHHHae*1=709L#<$zuPAxeDBkI9u{@BPcrI"
    "%)H#jCVM$zd~wH28*#X7>nj=(^{I!y=ZaRMeYu>smS=@E-aSb--+KR6;^&V3KHpCU@($TL5uz$F;7&2Zpvj<RcX%*TYu>5pPwb?yZc|FAE_*oqbeBZ15)Z(5"
    "Thh4dX%b*`k;7A_h5X^#>4Gy)C1)8vxqZO0fs8a0`mwLPlvV|P*Vq;<>=ZQ$=(O{4l?8aAShI{+?8ooeAto63=oj}Qb!pj3AZTohyQu@F;D$DhQ%VBHwycKp"
    "TvIWsY%BdYbIYn94~~K#SYwqZ-~@Jn|0BpVI3CqAQ88wdy>BF+lg<ux$3iz;qE;&8V_mc&Qtkc$jeD7bXV63kJA>i0F7;Gh5(#h!Cz)1v!!64=e1p~VtHq^y"
    "6zhfSu5@Aw0+|Qqz#6DbUDxuK3E}+RF^XAPYPg+f04bfs=X_Te`>r<%!kuN4m@OX`DB-nDdon^s`=j+S4C=GMN+5%y1RZkmIiBsM?Nz31PFa`nK%0uVoC32s"
    "tRVZtV3~w1k0~id$)$@1#qVoGrvt@06SY;^++j_%+Fe-+Dw3KUM)5Q3Vc{?4Bx4-Ai8jPeRrD^?)vy&*FFqA|Qbj8`ApmfQYytK3d$o}mB&4mlc=adw=CxqY"
    "0zyjn`gqYf7AQ-hSHW;FHbta96uwuYF9=oRmP>;_&poBoA&+l-R8bcvB6O=So1+&~BQX4j>hwpbhTZ>5fUMRuxHUmn9n{RmcRTn}0^S1EA{nx3<@fyH&SBoC"
    "8R4E1)AmKd+CB_0PSS=S$D@r}4mbxD<WMU$sF;?~H{GjT{~y1*C!;9GcN)gJx6KM4c1Pde6ZlhY*%`RzF`l${KmW3qc$L`?sJ@qn-GdQ3d1T!~NbWS5NUCW@"
    "J-ltUnjLzV2b`szO|uIO-JP;;4ir9P)ZSv_@)nESo`M(vP>@QT-rO&>mKexQD+=Gjxa#NI(uN|NiE0f;$VFZ@mu?R&;JwzF2rg{<G*?yv{-+6a?6q39f{Ufs"
    "(Vp_+E#w2pMowHTX&DC;_4qfh{0r?fKrPbH%kgA4I2kr5I1qlHFk|JU<x^}_IIlr(zcY;Ep*5Hm(8d@+GOjE;uu?@Mk8ZKflG6uwM{qGKKUG+Ja*LlUBH&q@"
    "kyZ8DpDr*7R=zDJA@bc_1&HiP)(A|*mrrKszl95B)5F#;b|H4oC^Q=X?h^Hf+*PoHub!7G(iM9XwO13mG~{dvs86lE_r=%C)VX61sEuO-TrZLOgP)MSN%?&j"
    "Hd-o#`{tC64bhN!NlCE4rS88$Ocy7K{!I51dml{p-*{7<9i`9xlIWp}_?htWJi@-Q-vg^Y998ytr)t0<`nP-rbnZ-SUMzUvbnz#G0ZyF?Uq{*#d9=+Ttn~N%"
    "D}GK;=B)2I@@AN8s-ru_{wZW)#s305gBt7Ja;|Q_4|(7#wtMOMi=N)HW-JA7@vhEz`CKv@wzg6W2qH3y9touGp-25n&Pzopdke&GhKZZX3Mh7G844$9TH(U$"
    "d{F6P3=t34OP46j$D?L9$ek#qHyW<4!v1h$RburDy~TUM4_OFK)Ik(SHbL@vc_ZCI30?NcNve(<if$)CYIk&n+lBkNyrHE}|M75Lpta6HG=Yk5%#4tOU>{V4"
    "xPc^iBUIZV_AOmNOAL`?hh2nt571M1lIS+ae^wxg$s6<z#)42l1~=Bi5Rqv@0nGJT2CA?UY(OC)Fr(v-L{c3$e^;qt4XVD;bDug$Jc6@rwdQ^w()^J}dAoL6"
    "VoJ5v)v0^3ifkN26*DfhKEDULKA+b2(GAtJi;uMtMV6ojy~ShKbsPh@O@Do&((%B)#&H?EfEk{&bu#P)>Sbx{A+E}B{MkugUEALsfvT4bL=aNUACkH<h9x#E"
    "CS@X-w_H|Q+DyGRt&Yj$B{U^ofmuwnD@k_7>+8=lD%B#>bxlE}HWDBKM-^mAQY#euRA2E9wX*b0&qY~!<4GN{1{ZGTnD&^3$W8n#+wEy&EX*q&p$*a%R$YUc"
    "<_&pg|J6zpvk^btr#CRMqLkZ9ASlJiPzS>dCeq7I)<qy3UlO-qRnh3wl4bX+``oCm!hf~bc!_gC;BwaZ69YWb!BFCZtC`d&sWNR;7~{Z5(?NS*DyJE`+8YmR"
    "V%V@8M3XbenC!yw6MYuePGapvQS%I_w^L4;dJjk}Vq$nZ2#)cr7SibI&mqKSoxlI5b`Ixfz6*INk?gWZ%f%!KC67J182(BA2AEoRccXurMaO)m+07E&z+Dtt"
    "^JdT7$Z||NJwCUb!(gAF_^^}7gfske@w!E$E^2_~C_Bb0_X%FadfK|#6D%Qtq`@|k4lr4Y&w;t>^j8UU8Wn<q_QoQX<oyPbDMJ$pH6xAUNa?3j5N<Wq+Nx@G"
    "SpXOJg_;8XzY-UKQLIl{=#~A2rj6#_e@BkV)klyOCk#>YF(H_YrjLL`6`yBAaX<RjP$7mN1SurHWCy;vtnMW~$!^F|5d~oO>DS&J*c>4TdV5>+r#8^9?Nm3V"
    "J4?+p6}~aT@J%*GE2iEOjQT=tMN$du{2E+cuL>Z+_Cr)NB1gi#hI?aY#DR#^FK-XsbLgSTA%BNYti=fLq?veQfHNt=oEpKpCHYkO+>nrsdX~|VuD8W_OKPmT"
    "3`+HAJZEh^Gq%Q!Go4mZdOeM=#8Qu9@4K;aXPeF;fPvU^<6Pzp0foQ?Yr^zv+FX|ZC(b0~G?m1hG|~Ow!A&zsA3Nzc<p{rS{1nez<kas}R^!y#2cV#IfmMtX"
    "U>ST9On7P0EcKCa7-=&5<^II9=#F2?(_=!0{Lo+>c5JLJ>0tXrS*8_`&RmzeT@rHH$QwUHbX{uLEa0;T1jYxL&+7BACOf}{F`H3UprB>3lZ4y$9={w&`&H3)"
    "-38a{{-0?SQG@(~v+i*FDFdom@%dcTGj54-%hpC{p$s&EZOS2tURFlzp1L37v>iYvmPMW{Gl^A1q^D^P-gJF1qO{mQ4kAG$1tJC|OrIN_+tihQvRX!(eN#_X"
    "ijf90LAh@L%1z{JvGSXq$feHYOlU>zzaQk~FP%8!g|7+a3RN^$9s{u8^F+_!3Ve`{_fk&QIEfgbnb<`)#m9*Nrc#QSZc3KN1#mFnbAj1i@^;rhEen;u>&+ml"
    "mI9@j$plsub#>!Q#Cf_Y!H9A=bdGsO5=bk-&WkeKYv$p-{t12^{VXvdPz#Y=(0Qpgk`Qhrjb*2aqsYQ(v~jAxU-xuza{q`N2seDkAi45)2R+hT1LtlV%kp-&"
    "+ttKAuQcP#lRqq1JqXh^ZX~$6(d3=N@pN{{0`fj>K~m^p9e#xgKep6l>w0~&L#&jtMa2{Gsc}WH-Vu!#Ku8>CUdiAlCIvIYU}V`M>Z0#)<hBU3!gBBOKeQHW"
    "O#19N6+_DeK9UGU-4O@T%vCdCiUoJ}nAe%2ZJ%ze{tq8T9q^IWc7h4hz^b5q*pNUR&EWY_#&An3yUY14=M+fkFC1XppRSIi-kG#erAW<$fZavFPp@p6@$PTd"
    "&mj3e<`M_3)o5A)c=1}pTGjU4)+WTsLaLqLu{;7kwHk=8;$blHk?TcQG?6QD+Z)3{BC-wPVGgq@M4KzTv6>XBQ*}*ZZh65vYNy41<tLG{Wkf^Zn>OgORz$9M"
    "osTrcDuoUMt|<vg(Adxt8c(OW`VT#w|7bRf0oFrgkd9kr1RBKQ<zedF8lE*Ri%h{;!!zKAk%bY#j;|Qw%K`Ui6SG+gg!Bm8;qy7GVPFmYuwPG@H;L~Sd<k3u"
    "fuvAh0S%7|{H?{jMDz-I4^gFDVVT`rPz)zQ8L?rj`{WOc{0sPX%I(g3HNs*61Y7*F2gHuXU?=GTZrYmA^D$o+Kk789*z<p+jUR5`!yp}U#hL{b1B@A6-g<jh"
    "*carGNk_2kht(~N_IiNa5(2R9o$m{IZ~nGl^8{+%`9^ml$g0wb%Z~KfiZRK86uid8NyxePiyevRp^t_~?qPgG$TQ5E&vP{1w=-q>|J1!~#YPdat(M{8-|_U<"
    "yJ_IHaDU;A&-&6bY1@K&xwDUN`)qci)Sk13#owrZaI&OWQTSC-IBNwE^NRX06|jjs=|@0Q9SMGv><YcF*dBBSwyj<CZEz64<qm`$F9fgeT}~WaG&f-&LB%Di"
    "SH=ZPITtY*SnIETNx=LfOqf-|$|CdDFT~eluV)}Yq&d-2q}gduUiDK`Xfkb%(x{rI+J{vlW2)`kLw<_cAD=K7;e*#o0WW$8LHNnz!3T1{7usE67vl88j8qC|"
    "d$Dst;2dx5w_`{^9$QoW)?5{Ij=*TzEtod$6`yBtx^W(q%F3v?@{LiFRK@<mx*iV`Lwi{a{pRO2HLoaM?bmX$DBgPmibx!eTnMA>bS?MOJhWp!t8Kq%>Ky`-"
    "F)dDFruUbIcXVekS3f|j1`?rkE6yt>v**M?Mm$Z+%eW{LOrrr_aJgSLK$ViZ$v<+(Tz@o?+%zF^i?-pPvKLkGOH!mzcKLeDCisV!8I-{@M4H25)o^@6(T>wm"
    "7K@7;cr(lI|GJjf+0$_;U&;p2u#rjR{)oCMOb$QTkp4xmI@=AbwJygb-QK89gtAZTLGEHe9_mpGWSYF3WrlT@N4cyTHSFDm09z(gEnOD^d|ou|X5~|rd39Y8"
    "Q4o{@P6p>#s`#mLS{p-Lg!;&CU3;rs93i`!kW0Ahy`g0p{U#~I@TT}S`idOWcT42b15YXi?XPenm*G<0cBw~K8gFWSQWt$V{D*9lkIEN}tKje6&wT=eJP$6b"
    "{MW3z6X~_Fvfb$A`|bvUGf4JCbgaFiwz>u%4_daPrneOLB)G-?N<2q^M9^jbCx>sbdJxCG1!92s&h0*YsM#bRFIa?Mg7P^+LVG&~o=OG^>Y2n`g%e0cB`dfq"
    "m3a=u+h#ou0ECcjVY~}368Ht^*u{}g$vEW%UEKszj;SQV(Oh5}I2Ay-6P4qXR+T)=bytcg)`#1=YksrYZ)b|^Vly8;W|;w_&rs(xg%X5a811EDaX%_GuxlXT"
    "G+MS$=Km4WZ3LWGHGW?R*O?s7yaaYFGRi6Hb@EW=+M_!7t}NtcZO`4s(sc7B+;|OiOUz+GE6NcFpD4CZ!UG<#IOhL9ovcEI7b{Dq!Grqge9n3!?rHk3E;>?O"
    "_<WkkNiG@B_?}j3zn}KWOF~_Ep|;!fY|E<p^E93Cj&WtRMaR_<wqKABEo0+65T`2AS}I!Y=NpC`QanxPS4)kKfsDCqKj}JPB%*t|Lri}X4d*-<0i$iL@i&vf"
    "e4_#6@>@ZP$A+?l&w=2Bh>_fJCG>Be%7$@QnTNzmrfJLvq4~!dCVIL_AW&5=(FT%2yy#0^0FoPcuI@yU@2-ew1kU6l@@)3iEi(?DM1k<MegeNR;i2ZTm677R"
    "+M6SihiH`9#d@51a8KA6FRNi#f7HQZ3^pZZ3KRfz>M6{Fz6RiH3s=4EctUi`7A3%OdkB1(K3%SGgJ5PHqnAi>J9lg4(<HX7R(<`f<-exVV{z*AH&}yDP_~$!"
    "jI%vZjPZ4koGVOkEJ3Y}o_*cKrDmeFHdq^d#I+HC!8p%$SJJu`{=@q0kMz}OaXsD3WC~BMhIcw!l(=c&&w5|R5}bfHlPUg9gz~_Dl5T2$)3xSoh%pbQ++?ik"
    "+yZH&6jtQ7XhW%X7MSg{rFl`xVXny?bdsGG`q94J#{vYXQ91|&D5b=-%a=&Az)f5qw@GehWNp{diyEq?25bIZ{w$LSuW{lW1S06k!-b|=j23&e9+by)(Dj@j"
    "PBDPj1V`@^7fa$$$+~Z-S^R%L`>WC)_@rD!;hB(&L#%bA*s97%>ETT6$bdu8@2Yn(BsOmZ+)&gU;>&Ju6Y<+zZ!#OcL~i#p$l}DO@wP;}5BnQ}0#~@NuTGz|"
    "=c@^w0M|Fh$x$}*?5w$5K@supf1SPcCzP#ae9Sdkjwq17!p#$}p$Kyr@9o|A7$LDkaq|Ai!^if}=*h+WY>}gn3;seqT4K^Xkr`$Ku$X35@V%_Wv()Qh>P*c^"
    "kqh^Q5^}L;0=5)z=cHj+v+Y$Z2DDIvC-+liBQ!e6;9sTp-VE0msiuK0#Pc`4EMSqWa)0ML5qw6Ibdm^yxZ~ZG8c<JhJ>g<zViHrhA4<4s$BB-dw>a9JP2eab"
    "mdtQvB^A_So3Jv<Hk(4Xe`kK3=@jOqZ_^f>J0F;rg1@x$xC-0%P-Empp4s_{o(b4D2UP%br){winGF!;Ja#a(sf|36%Q}n}E-?jN%Cx>5jM1}WgH}IwRWY+Z"
    "FJdn))L(#nrXPZS*5BRQ=RmP-rR#Hy?3%(8l!SEXu$VFY*ndiNacIgB2!-3ao7^;{f~IT<VuRE{!Z2kPTALu=ljKUNvUDQ@v$pHuZ>}{tp##I%KU1_-oWdhL"
    "?-qOG9DLB9*ad@OjkgPVZ24iAVKR`qyD9T@L~eVrfCHvsIj(6rC;Osw%xXVFiv+d;5-`*Y6Z_=~mog-*X$Pnh@9?QL`rRG!d&(NZZ2co2QdH`iAZo(fY;fR!"
    "IW*e*JFtUL0*WM_m1Y()DLsQMN%-+q9%8qm;_~*HS!s`E4QBJ!NTd1#sd!RH*xQdh=DhInLd`JSMM_{MXJqZBhPV|ZZueW3Zw62gz6lo8mUyv<HiBn&q8emS"
    "j?pMImRV>ZV#>#~x*Gbt)_k!>#z%L?PVb`0g|>R?QAfS@VGQ7_=%Ux~@+Wh!!!^Zx4O)nlAF&BgC4g+BbU;5PT9oGT&Vt@uAb8Z5I6Z!{C3flPS=Jhnb7)O("
    ">_VxR%AGKx1*3g$wgU&gE4WW}&M0e!jL`*`nIOo|CVqU-tD@RhZ<n%B6+G22vn5C!G^T^2q&*ME51fe4nOv9TGy%fx37pzDBN~bDWtdyUGa2hcGv^~q%?dRn"
    "#ua06`@b1qtjmX136%pJi%grvY_~=TGbOH+vbv>)+Bwr^8&jC>tXcqP{UiwlvZ_zkAzz(e%t~A1SWE}lD$mT!0(Z8-`Yh5B`>{2Z&Gl{L1GX(TXC)i}-aRcY"
    "dcg0Q<{7%~mXgSHuHgv@IEQ%4#QIP5`z^XMQv#fE%-6U6FbHCB9|BLS3}(<k7do?MJA>jhX|x%Ctrc7D;#!x7@)4%5d`(vYv7FSe)Brp6dT_^;lFr1FZYK-!"
    "ZNe)&`NP4`xnq4e>rCqKp(lpY-hxuRVB`~bJf|TXd|m((iN*tU(h1xtF-ig|qEcA2ho`wa!6#knQWA?>{%{?6!2YYkpV8rTo;IJ)IseeV6KAtqy<SIPFfjcL"
    "MgM#M=B^vqYdV{gxU4VziD-6AiuJv6Z44;$(pmV-@6Sb+?85`W^j)LKd~%Q$TUKA<|MQYPDNJHlB)Q=K`|~!bpIB0REUbckB4_h%jB#pJMkP-hj68`w%2pTr"
    "6RBOUUD_|Ra*TtCestH$OoP;e*03J0p>UE7d!LmMgpCa#(qSjVKfaZtZ5asf*T^^ar<q~XA3rMPXO$W`>{Zaq+u6=W<RVEnwQw8qsm64+SH`gifziiQ6G_WJ"
    "dhpO^H>_Y>b18?;1g_8}2tlA*;YGx0dt06Y(&Ut&$4il|Q|QDQqMU^lL@{#^pA1m+^N*GCVpF^E8fc9rvW+rPMT-B0OTzpnHPv_qYQ#md?*xi>FILJuRDX31"
    ">^H4(N;aIAL4c4^w2GXj<W`4IQg|b&fS9lo#Q9t4E|t878Zivng@2_-g|Dt^KK>&Q(p2#r^7ff5RgqWEpeF4<Tpu7hNWs^Vdg2)a^Kgh~JX+pzov7C<nW?RH"
    "Jvy6$*@C`o`KB^NQEV#8s6bfIJC;UE>}Pu9@=kNQvLrP6R+`F5I<bCda8?!T{G4+nd~n?oP)(QYm;i*}5@$tB_YO^!Qwc=c&JEhz2K8#lx4&{hzvqgyEc~$_"
    "I|1i`+HZRHiPAepb81<A2)lb0Or6&0+SGi_-b&XATnJ!v=Nru0-cMdbwj-eHIKFJjz=(9nixiJJn`@lk3pP|D_v3+`{_d4gU~A3s8E*AtZ2V28Bq{5n`3?D9"
    ")FXh0$WmaVFmRgz_QAH81%bP6*+TMQevb4^OeD24e7?I&r<^Cs;5FkVy9nr#nK-41I%#v*qXx_+K}?pk^+<fT+#J+p-f}nf4_LY2>6lUm0v+`=1pdq$$MdOa"
    "3Gn&;`Yi32a@J%k5ZIP|hNn>_8Xid4Q1xd(ug3<c{j%I8+Ic5s`N8s~e&z%QI+a_JFSqG~E=-$T8SlWyZn&Kae0Sdp86%}Ye1LyTSzo>$)5&qxfjwl8+66ZM"
    "CQm;)CI$+!60=*MvCss8-5i3XP%-B0x=KR5kqP|!sFcaae;n5TGLdyHec5i&4;@egl6#eQK>;nGDg`z*g>D21Y5}1tblYFuUy6}o4H$rLqbndGY(vT2iY3=Y"
    "uZRFHWZ+nJXc&gPY~AxeFDpj_6kR$SS{^_m3jDKN@We|lYzh7NR*TFY1<)7qehXcz+#fht1Q^8wvuX;lbR8l-*V*a_$-!eRssvf_H?V`Q@lK{85jHPXl8_~X"
    "f1SK$Bb^p^n0~3z=x7lxAQ(+;I9dB394?T5CQj!@sh=><5bD$dT6hG!#X&9xPDin=hg)fdQbKXdUlf8c6|`1CM)KVW=i|z>dj1PCis<2ogXi88nzS&56W8VD"
    "@O14Wz#1sfUk@-DEsb|HLHJPVh1EU`YGedm43s`?cXEq6ts<*Yy$-IT_XBCJoS(u_9MV%h>(z9|ZIjuq#y(z>Ab1${x=k-k4C?HiQ%h3_yLpnF`+50lsUO5V"
    "+P&`s#qrU}(U~5HZ+@6nJV}Zziy|lxpeXH5=VGzwSfowg!(;J~u0?MKi_STy=9Xr}t0Qznlzg;=NnGmu8|g4%UUJ%j%CWAX_3$y+nl|Qhy}033h!{6k3dLQI"
    "hj@7ltFtiu1bl1vLEaxqKDEJ+Q3N<!K8h_XtP#HV)5ux~1%iNu8AV{Qs+T%3WCE(71cR$f-*i}wvsSF<Q>Pn5N|rK^!v=zfx9P?xH_mucEjVI|bTE!Bw!tKL"
    "M|)?XHY5<+@BiNEKYT@G8sC-DkZWl;U7rJTOv;{(`Nd%&7tfrR<l>-m*}QDflk-^Fw$a{yL<+P-F?@2zCe1ju;{YC_9z^~K{8a}7?n+@A@b1n&(;MF9eej?A"
    "x8qNxwc94<QPd0G-MHPs<^jrz@ehbGvxZB{`V{|iII>Yn+;fu)_WwoI^CF<5EXGT_Wu{s~{5{R(=Rlp>wLNn3bCM_d*Y{(Y{GkFe%v2ZjI%3JP_4RI+)d(*o"
    "-V<HOF%N^@b@?{@v0%A<>?^^qH7bkZ^4z;HZr{u|@&!Jy)l#2RIGI33t-bHP8G;2}^j@o$g+o>0pwEhZrecw34?NRx9(JfZ-BuKmIu+LquZ~PW<;hRzrQ$n4"
    "K>c#gbg+DO2yN)(@m%JNM+7oMBIGq)B3yYmQe036E14}!{ye-eBqLN*!!8KQILKh?VPi}wYN6sqT2%OYltV4mPhqUDtyXsNn|HPu#j#Tu2E`;4NJH?DtxKL}"
    "s}&u1a$xkIt48O80jg8aGg5Hd*?79FH#s--=INxU<)KF1{}xplyUH40Ex^EP+#EgvNhCgooYiA7!hW-_cPT&lST&x}u#1^taA|+kv)R-XJe1!xcxBOCJ#u|T"
    "iWK-f!U~1Q(z2ZUB{%{Rz}{3tO-BnwF4}qFDJo?j@oH~vS~`c*=F^wWEXbi3w&YG?;t0}y{|=y53MNN*gF7DtKI)0dXezY-j`<jo7BYSPkP8zR_*ij>VM4i?"
    "Y|l}`Sm8zUPM424#Oo`+mg0lN(z5JbJOf_r)H#fZRutHO9S6EN6LXy1qv*tz`Y=^a0VU-!tj+vPp$SDNrl2EH{RxT%Lc7x94s@Xx#$x@orn;|&Ks*#nvH!@;"
    "p&obHk?g!~N3ZFMyg{_?SWp<>vgTx5soMw~NXR16wROR#x^KDXFQ~;N4cd7M)$AnZ8it)qrl~rPYpq*TDJP5V(7%vO4=LJLAY%U=^L=F)LKKLJL4YjwP4;Eb"
    "fl+3if#yKi)zNn}1aQ}v1!gR~Ey_h-xTai}htyRtS+%d?8O^9vgD(l#_pUbgpxO**!K&h&5H(Q~u|#I{*Z*Of*h+1H1_)9Ir^8o$XfFa0y|7;smRl`0rBJVc"
    "_kSGwp<Nh70e)9S1C^bpyoecz>NR#<SU`Jx>sHh;HsI9?4vuzo(Xx>Y6u?0c&8>P2tUZ;47WTYR<uKbth+8(r&!qcb<3t8@pm3rCrg^wTZJW*u;+TS!R(*1Y"
    "2qQZu9D)Ln<6GFMVn}L4sJ>PRhz0w%hj=icL#JPA0RgzsS{;}iA&}}mIhb*+9z`<6Twx`UB`VI-zXSJttx=%IZ3a?T30tgn&{JdxF%7#kDDN|u%h9ha7vgv("
    "u^`8&r5@>|-!dnLB5xwhqGsAH^(*~(Oa}_GGk?{%4KHjG;K2Y3!3NqHNwWnn%^<k7_1=x5!C`7Hh$U13Jlj6LFox-8I6~bZAg0GR=L8{6I<h$9PwBVX#J%d{"
    ")l4!K*SZy~3P@*_*YRO+92L#$C~iS|3rQXZDu=`}&WqAzXa(OA4h%$orf(SM(qO&P`xGKB4vF7^bFQy&-;J4T>#6tOI-4F-MhmG0-vZV*btRFaR5fELDP;+#"
    "r$)d<hckEM)Z^Qc7;w-5$XCSHzrQt+CBDp2UMk^8$kP1h>9Avr>qgD+?}Yo-t`hf^U|i9)!&~9@%Lw}@vC&;PE~^<5*dU&88K}e0W22d@o@7}5tn;Vi#(&Kj"
    "(-45fbG`gFa?jWPZZw-VWr5)<rlp!p<>|FnlD-ePYeox)E}PjtBtaH+;b`_n7g#7KpD|JX+@(2AE}9^K{(TF#@Ed?4cSHL@F@#hYG+sMTj%jsD3Pog#fM1Dj"
    "Da%X?co^rHFxSXZW~soSB`qK7iMk6(-{UNor<bKow+DZP*&C)yy;~;W|De6_=XEeYE_V*dZxFyEfpZqwJNpi@0rSRd6hq8Npvc|<@nBk3rW;c+?tmZrX6z7E"
    "8rEstH2GT81(V{3l^&9k&wZSK7f!1U@?K?08bZbh^!QF@*{ARSU$&&LL~EB9BCG`m_@}K0?8cO$WTK!Cw3j0%MCB>N-&eayTeY<y7&!eYz!Ama-n-1!?>UKT"
    "5c8MQ(D(tV(}-k&bn`idnp0yB+Gf4&h)E;9U^;KYEP#kJ9f+)JU94n(^<aAQ>dFRHosxK*u)@5T#5Zd16|CJe){QQVS{6tUhKy{HB1`~BjDiLVj?GS*S2(u-"
    "f)wNWk40>gEfQj!vsb(a<;{eYuVm=g%>XvWP&|cohCn%{K_b)>Z=6U>XR4p_N?a>|gTI;-iUwXbibp@9(sU$l^gm%4F{!z?Q_1x?3So<9XnhPDd84fncY`&*"
    "9@$ZGv$@_Z2&udPExo}^F&>}YVPXTMJSex*(@$DsIz97!{oq<E9W!qCET_&>E|C<~tw6u!kCrFik)>ZR&3?rqImqyS*iklyXL_uP)~0u0{vli_`XesOY4Nga"
    "g_>lRfpRu@i`>g44`oVtoX3RVc>E1w$cw^+Yq@*{%z#mHcB)T0LjG>%zalnT;)x$K_g(J|yi@m(nlAJ`ZO#Nv8K61>^m>toE-g9m^FD07W7OYN@Q8ti2{#^3"
    "-s<CxF~WHYZX&B@%O`U=spbon9s#)vf^?#sSC3hdH-!J=b0f`$yY^@{=F$MqSRP|0^b1|{D`7;qT6buG=>5ELLSn+8m*SlR)zWCPJ=bd-T;0-CoYbjN3AoN("
    "#IC)|R`EPAR|8|9su+c~?=XSPnF)yOtC_2E1!ce=_&eO{yz?87`3ww5mqj^{B}>GE90)TsJMG)CrQUbX2Y9V`t-@V9byv$3?Tqf#Zpq)+cs%*8W&9DX#7)G+"
    "`0=Fza2bH6;BsgKX(<4Sm5q1yZ5-}7$2#(xW=eyB5alFmp*wm(w5=<L`Iumc>T;oOnK@{u3G+oD0eMd`;BL)i$qu({CaB~Yh+u$UknDTTGoyiy*f*o6`NT=D"
    "l;7$b;_-gL`;!LsD<u!0dR$<^HIrgyN??FQuq(piigDwyVkvCfIuFn)PCn}9Cc=tI;J!5-s0GYl`FfxF{7Xv|Ptg7V?LAn0@J?NvxApI#2QV}+ndy_SewA0>"
    "n@q+(07^euCiPkv=+ns)C2Dbnp5t=0fEh;HP#Qlx8&!bWG6P1(#ziw6TFwcv^5Zd^GJ_x!R?77j?7&#K1UO}O92?PS`Q<EbjSM~zMluByw{bY7D%kBKz2mm+"
    "tT0(4t(@T;+9-g>B51ZyC+quV+7@yKP{V)6*Zirf6KhYFh%psgIak1Rc5G1GeOVwd<4Z?FXOQSTg-p7o15;`XC|U&n2-xB=VDEa|3}`{Spmk#>$eYm)hl_)E"
    "F$qYVO2G8<{@0>_prt}c2}+8#I{44=UMqn94}%*sDqp|k2<*8CF}fL`IE}O+&3ncT6U4(fcWTW$sb2Jz7A{I&kBpxpmEJVb6F6d?h#i4<8I27}`mc00@iv%+"
    "pslN{Q(gC^m{0o7VAEGROBNDjO}ya*>86pWlgV;r@9}0|*$4n1(3nuKYugsbhnB3Ww^`*#<UNs2=;?Q>=hsd#?eWfftrCa66o^b+W&V-s7(P0aNOuc`dd$L4"
    "J0duMq~wfDAO6hd8e&LQTlG$p3AtKsH*~Ubu2fI(QYX;VZMjNziSprO2R^&flQNH1U~?3o)e4PNh=IMnCjatp1d(yS)c3e8{&OWiENc|__2poR0sug2!8LdT"
    "$Gvh_l@1%sAUATEULa;odaT!Fm($E(vTZ<U{bciPUNMd}_<+Y~vmu*TUyX5Hm2o)S$?S+N5+ug1+VSjt5-%hdbxEDk)_8fKAB8rKaW5qlvc)l;R5%0RZp9r`"
    "S1f=M{Hq%cG2P{O{~azo%iwBi0nhOmT^be}JHlPAINJ)yM`RCg*K(KW_#(rO8=StbBQWuI8k;T%P^FtYhV8H|VDb8QpWD;&68H;#L@tGpC{l`|R5<`FpEC}d"
    "xxyVfFj{ZqFRH#LF1-F@=>GJ8YIeF}RwlX|&C5BYAP&Hmt=raV<LW^aZM!g1QlKI=cakw;DX%x3MwYc8NBtcx+{Z6x^fxPBCAy4?veH(JDbh2~;%f~3#nf@^"
    "NQ|(^7RvkNJOf$x($*zRjARXMF|7~h^kHi_=4s>0_n$Q=G$dBqPH&?J#A8C?OhLM_shYD-;4mHk3dTup<zzN*xgNx9sC8K^a4i)1C^hCaG?5<sy;IP`Nx)!a"
    "@4$3og}+vda8t{Zlci3!ZAZF!tKPt;6nj?I9X@RX|Kb}HZii-X@Y{XS^<k*MiGSsJZMTzOjVmwE<;dvKpd;(NNwX!T+rMlmXIlTD$ugcOK{#Ps`X-NOCFdzn"
    "n^ch+Nc<78x5(RD-#V<4NG~x@8i6oEKK2Vqz!Dn~J=YHDX}F%5gJ1R?Sg&R?>iT>%o(C^{;G#<FVd;9e10-;@wS+Q>7ymNUqEgch53u6BHGZHO7i&n-8nFLe"
    "&7c?-=hK0O{F}O&xCihe3N<b>ZA3kXUUttL=hNiK5j>}QA>n(zrmv1!fj9bitf*PaT8q&u`MYz%VMTcaY)`No!Bp8Px)Prl5;UX>F+Qkb2fxGzI|LYs#qw)@"
    "T!V4HA=r7ZUGp->M1s>~^BF3gL=Bd;k)FjgS8IJaO5`hrl~$k8MoAHTqk=S!MH=qF42mVfDk8?63!tH}Q8qSyG5Z+LswKKLp(JO?t07p7h&5k5i22n#GJMhd"
    "sBKUXkEg+%jPn8?{zNtWY&KK|fb(`PHMnk8Y6*{70Oo3N;t_smMDyVvc?cd~-x4aV$73euuy>wzBs-7Mv3H2wG*TA!uMA?Rfy;{KjO%gbGTB9;kZ@zt=Rsxy"
    "#+z93x9P<q9Ca+5#^&z9CF4M+5Q%g#;wKjm2)-Xlr0m94zG6tfUR#hNAZT!X0%B9Lj`pgQmOuvPSs-rvMRXM6GY<-5Y^SOQpwzVYn6j{h#mg|KPAv-=pnPb8"
    "c@bbxR=EbcO>z6tr@P&%0zW*JIj2j|DDxVACgk}~d8j9BYs(i^SSiBd_w**0KNV$keFsZ(8Prz{r$oM?HPB&J7}^m4m(0dztgf-QKP%1yrPBPEh2MX`_IYNO"
    "fH(ado4)4>JeW?{Z~eKAg=YxuZ@)M$`RuG_Ziu0`Q76z?G~kd12)Qxnaxb0zJ}W`kDDLnCDbh^4rlCnfX{IN?+f=0Uzr(UGaJHx17)CD8hQD-$TEi4ayS#iz"
    "(PgnY>PPj_@0DTDrZ075pwGQhubq<oD(;HP2fsVbrMM}=-je`<gn-r#VYIIs>S!5g#{R7BDNW=hU#RC?PdjKD!w|UL(%tmFmGq*WVAP30r88KKQeLg5)-)VK"
    "tU%WFJYBelDN&Xco{+c1AnN^J-q|Li1IHN@le+`tctu;wXNP<&4c%owrNOB9!aL`XvF$sXyh^u_ES0Q>SSEA!6;M=bUPE~IUxJP1VI`UBm(E+#i&Z?iKv%_+"
    "iie{#uW(j=6AGBt_Cn_hSe-A-bVjZ<Mc2yr_rvB<R&h|7kgi(T2>A;hJXE?fRrsM{k_6*U%))3rHQB-;zndFh{=gc;uOKWz!GhOOs>OX<D)*qPuDRDdhcbsI"
    "R0t-7GiAa0!CKJID@Oan?jIy=^HRTnI#|@O4Zb207kVul3_|J)P~pJpB>*6Xc#@l0y&u&p<wymd^seZYt1-3Bkbp_O_xK7l@kC!rz82xQz?@rR<6O%h*;Ii;"
    "ab+T{FQ*M^?BW&$*D*pPQ@vf^7%8KZzU{MT<iyx_ax}nv#}=3`!O^@1bR{@~y$8{Z^un5}JPB0IjsTKkU<j#3_!E<Vnz_}Z^WToCRdFGy*+B+%Bfent=LBar"
    "Nh6YSQUlu<2|6^xdVP*RnD}IiPlUDuA0g%>K%a<<Tna^~Vbq|p>fR8ZwxM{$B=EEB?$fO7lFsDB!N!gs4t1Wq6me#&6I;Vj0c$n950Yqs&Jpwj=zB-{g!ZO5"
    "Y|i_P$k#{mVoR=@2sXge=cCt<N>c~W2wCEYK9g^^B8@9K2l4E51J$5Qsm5~w(l7eJj6CeZJZB!t0UilbWo)-Yv`afun;^(#-Z14^Cr^>J*+rDbWS>*^l6KM$"
    "r)|xvp-y%}xJvl*d0+Z~K{jAu@91FV23;0g|5OMSGsXDBopVa!lh_~FuOI5PK{av|k=F4pa0~_de<EzW_Ys=>E_=?qjU=^V+|8B(T&Ei)#Qeq5lQStSQOsP("
    "IX~pHn0=eki$D(da9M_U)QfTmJSH%=r;E+Qg~1AHffASIm+Vp4LOfpW?m&{h{j(vr0;P5e8$%~`_S+8~mhHv+t*7%8k1c6&1%yZZfJIX+`3^4Gi9{WDxDlF&"
    "OQrlB?INO3$NbN{$|{*-67++7Dv1^!Ta_A8(sml%soFav{Cbsc$IO8=&oDK*9kg4&za*!u3I`zxbRWY2_I-6I7pI~?)CGULPFdYLVE5liWTk1Hn;HPVd=YAP"
    "oN*2faRyDd+gp-{i9Q`t>>cwsX7nZNk1$y;O37HE<s^ym%(h?N*T&sg>k%bhKoj;yy?c8LU)Y$>And!OH#Wr5*ztl%3V~soHQIo&rQsW`ICF&Oi<>@-zq9pi"
    "u3b6;KB!9)I9JO<4J+mSsOLkC*l$V$R95jl6jBa#D7h0#%>rE+xhwPw!d<%cW*UBSH{N-60_S^@<?KfL72o~V+cu*-yv#d*p_?J=4`%+AP&*kIwF-MTM{uQp"
    "iTpr@u}+gbY#+3*9SCQJl>D|X7iB&dW8^)tI`92y7vXbM3=0VZHKho#X0XG?Br;|SW5kw61kghDGAK3`$@rznL7r=#SStAx#lW2+osJWZ4BOm*BBAeGPTf@w"
    "05yO9_M2VKbFvk<r^5!Zww9%DDC)g}IYRtv>tM{{PgyhMzXSyD#KqxsT%u2?tFJ<O|7`O`1fEL<aXRkVL|?PYA|k!$Y&RLuL@a#SRQiBT<<cvppZRxieN#o^"
    "p!aN?c~`6GSPSGOBg#D~-B~>dU~vTULvL<&CpjyiLd^J%r_Ii3hUD_`)l2xd%S*n&BP=WM4Az0GhpO)r`lg4@tSOrddB+8v4Xp{F%-|U6$Py5=i)AQB3^@S4"
    "+DUA|71|GNczx%e5Woo^RMV!QovG6LlPb$VCHA)v(V1Yqbv%GQ0~{muLXg<YVN4%BHqo=H)zLqb(z?^s1axgcE7n4=7#0bS%pdPVh|y@})yYnz7fhnwB@lX9"
    "Hm#yo8Q5f}Fv6vN*N8_zv;pRD<SZgxb%(lxz&(5R=(JZ>LB$6S;1iNYR*Bi`oQwPoa)t#11F_x~SKKK%NL=Ni{WOS2aZ^f`@W!%>k0IXiG&0Ei5sA(7#HDRT"
    "CjeGm**o)a8hE++v|eFaB3z&-g}zmM2N!xSQPU3OTuyLyGCQqG_;+%X`5g+%;sDCL2B610^L8}Kl@$y1zIngl%?~iE$xG^=k;`k}NIU^Y!;Ma)qgs8bq*l*W"
    "^OaaBmb`s6!w3^6BwY0Ji?#Fc`mZtmM$NDyc&-JxkcMFok2h7bbCl&R;UwH=KBBUZ@t(nt9muEHx_-{}^!~1Xl*>QLk+M{%xvO$Zoh++8EdntpQ`@<CN&QN9"
    "(4h$M`y;Q53Xb<@VsAkQIcMAQnsla0sqMW>Tn6pAojr2#tZEPFVJ4#Xh=+@BIpn>-C0GLSVA%9=QUy3{Z6nzOW`hz|x4Sd4z_T&zy*@<n!>VZBGvBh33)<-m"
    "f^8b;_$@~hCwa{LWY&vq(iX^Zh5aM!*4ZJSau~qbx)6tx#QMJ>rrN51Pe$ZDbj9v)F&eUz{=%5}DrvDY5^7WFXg4!GqyfNiPgf@hB~`=slk7~FF|=uH)oX&R"
    "1&JD()C3bv<>2fK8QwsV0vu24Jl|vuh+=Wt8Fvw_z)fh(FPTM#Z3|wQ1by!KQd6jR4w?ZgaU}u|x3sS^nw0o2Jm&vwhh2|p)&gGR{0V}3dbc{<=ZN45=G;Gm"
    "7RipACI}{7SvJZsAm~VuTY~dSN6cg@t82Kw`9m#ehsb?W4~er_Z$=@=D5s=ZGYVUwv4@|KMO+8vjq+gCI*;JpnJeN19XM`^yz*~(^XAA%a1jzXZ^u2@$n^s$"
    "3G1<vB)P01;=u;-k*hP_82d!ZDURH>^uN0mQVhIRhI{d|j)OYd)v&gcjQw|B*g+e$3^}TbJqewlLbD(>?(BXtc`|UQWF*F5AxFzX6gz8f_Ut-NM=XCKA+@;C"
    "*abk-5g|2lXJ%aK2SC6SDkr_-h(z>VfiT__L}p(>*85!m9)_=UjYdgdMAOC@m9hL`Ap_;8jr3%ulQad$Fyo?=*%T-x3uf(<`N5yx44nfM&HtLWq<Kv~dJKu0"
    "UqxNh`MdJ7b`px9=^BOeAXk1z7oMl3f4B52TpTKl{tz<!AriW2b@FmriT!CCwV=8PRKEtP#s$`&-(gM~01#4aJT7wivan?3gIls6>zz6Zzh@Rh%Dvc&r1(-6"
    ">VaP+-I3r+<lCgX0!O-II5d0O3_*Sl0?J^_P6N{O_HtSD!s+uF*iG#NE<ET+I4_xKsVxe4AZ!0$r<n+lzU`;D2yU%!-~t;!@f8TxO<B3P8b-X*Pr1#3kU~H?"
    "X8|s!DKXr?{wid9`DJyh<htA}?nUBy-ML{{GGo`qoRD8!9=A=MljO(IWJ?mf6GxH$FiK+-aNtilu8DH8g!tuaiB*c#_j3$lv%l)l9BjKSx1HVM+j`=mypnBZ"
    "W{^XqAh8TL&3Md&@GC6WQ;-}Qt3u28<=Sg&MY9om6DC308qys}sx5mRLJL7$7)EbYgM?I&7Dx%s6zcEpv^7KT!fvOfYD#x=Ir$}PnxntHjUE_}?ClN1Y>6$z"
    "ILyCd+hbT-#Wr&R9=%*zk(l{$(5KYCr&tx%>jxNO;Ax(a)AT;;)@&0k4Fa|$3YTdUSA)9{>}#Y7&JE_2)nuda(Q_>2!&lsc*wRWL6SF}Ru)%9ppA&kl^IE)+"
    ")6Ip8N)wk9(pcp8*jFt_E#A5$Y}e9jz=zWf8;#_A9EGNz8@Fi-)^F2n%8`_fwMED)JYsZ!9#6sFx`BbV<6i7gipS^1P1ACw6>zmPvCVmRly+BZ9d#bFu?%gV"
    "^YA&s!b^}m?{6ljACeXO+^YOOxE|i}k1SE>Cz5P%BP3hjE6}Jzi0ozUb1S=%5NTR}cD&DKanY`%t3H*!<st|cau-(@08o%pVq98rsvOF<PYn|Ul6V{GK0XP0"
    "U3Hl@3Gv}e42V0hsG65fyBv_S#XDJ5jmQO_rI@*sFxhUsri>Zw2I{jy1cmcUW|6Pnz|nX<ST~QtvAf~e>bT5sIA$rI1NT9BxUmO_+?U~bPQp0=oRHsqMzE^0"
    "-zfZ+c}!3;b1IkVlxg&vxBF2@-Ox9rJOI$~ASQ@XPU=R|tmf9f`p<?isYkZ_rIuz|P|PS`xrzcH`uq+il8_pSv2l>>T6`MCLvLJRXVL)3c%zhRsol3@<QJ{M"
    "qGCVMtuHf!UtmD<-^_{Nj#@s^h!!RD6avLwtn}K01Z2yCB2P(zu{iVw1ze-r#hPwlxnJG_d%T|RYwfI6cgu#td0@!8fW_f3vy1(5%Q`vZ$LHoS|00c&ePoC)"
    "umkj@&%`Fdy38y;mhO~gTioC*j+=Z`i8*aA-^OcFPOgSv8IHZ)4gD_ZcyWZX6Qf9F>zzuf-&hkWr0oUCZOu!a&lpBRb4k9+w6X8SDbm@28~`h=o+$;8T?<tv"
    "nKKA)6`ExNS+^v_5vdnX`Ucy|0%Qwq61312YLu{DgBl0RmWCj@O_&*VPP--dOUApp7dWj0V6CiP4w4dweXgM9G~Zwzkp@VJU5qOU1QyiWsg8Z1lJlF0k0Z$*"
    "h$n}u(jP<&OS^aIf_@>g{4o`n^Fwm_G}wj8f96{Q3-lkMBYG$-m;So7cXl}PT_brd=a!j@1eHPQ9C3rmG%0&=s?FqUFpCL(HZ4;UI8wH7J|jz$vi)xZ8wNhp"
    "c!yCznK;ktA$40f_&*x<=!rrxlnr89oN}ppM>KGIhWCF2=+wUW`FCuQ!s@)a&Ft?4O83X>mkvNV$svq}>!iI5rlA?~o}|H}iX{{o7_i5Xb|`e4FL##tS(u+U"
    "TNajbvAdT;Cqn6g76Q~lK5;6Sg}J5t06x#Mbalb_W)F;r%@BtdMIit>q=x+`Adplaa{qQYO8C)M$gO;}i1Di|6UI7CLxIA?Oh-SOj?=FwtCLhQ2`l?#?h#A4"
    "y&xgbIkvGVZo-Lr^kZmVA?w~KrIL<8OarmvJm@<^gwq2rL^UM6&^g1|V55FPPI%9>gr`I)4+zF~0f`P%q{|=A)Z4{rP0R$=J(DXagt*mPvW2Cd?;4|~kte~y"
    "vqBU}*E`Mn#N7v8{9Ds|GJ-~m^JvpQipZSx$q3CiK(8+{4dFDPCEH9|p971s42|ObC--L_ZeshE86}7$imJrlX5N7tC24;*_GMdRtO}=99<_djC%PA+oz}nK"
    "Gu><Wq$t`IF~12b2#R?k?LxDJsbGnU-TNV|kvE|0MDYw}B9-lt#iBM$dySdMuqA9cL71G-mNfygbDp++@$n?~{7I;@xC`36nG|=S<f(5RL`uve+v)({mLa~)"
    "w@jc9CK2D6t9HAPjY`b8YsaHwnpm7=Uzz2uVNx(F3xpVoS5o|6L88JlB!r?az>~cSF}^YQJ+MeEZQK&OtxeetD)EG^8o%J&CN^X`8Y3SA3!#b-if46jq#cx1"
    "%g0_cX?&e?0gJ&WYJaB}g!rR4G(1ftQIOwu1g5%@R8B?XGrmKrQ=WnZuXGJ=(2OktbcsK3Tf!8SnnwvC|L!#)Nn;TvtaGu>o^o5X<S%ffh!auwcZ|pf;F3W-"
    "%OXh+!556-60%M)Sk!<aa`#)m$HH$ohO~iw{!3?RD5>l=&YXINmf!tFKR-?Vvf`i19zLuor5m0{tX$%0`5;)aX<c@<gG})27+${H#_EpFhe7essd*FF?)Fb!"
    "VXf;E%L3ar1(S$vxgPxnyL~FG^Zz=1#g%k@g>@-hZL6w^&pC3;pe{LO&_9*P;{n65O<*|*w9HHw-6(gw=9KZFE6rtL4XzEkl4Bd;2)EsEdNmv3E`yE^kS)h?"
    "1yZ-y9zJ`xHRp5CLCSv%j%e7ddnys|J-7Z$7sB${4+&DZ?!tBN$z&QY4h4OpU=^|&514Uebn?%6E|G0W^L*f2N`eYr4wsPVTAqtNAQ5yaTOvz21&A|1lRxOF"
    "b|ZU@#n0g}2sW@iirh<4tHMJ4_NQ_!z~I<TqQIWv9?!2WF+cmC=<9#oCZbO++YKcefl(1tDuf?6bR&B0Z>pqi2+U)<Wp#trw2wx+S|Ved<D@9SdNtu;(g|}&"
    "_n<NwjHUM-Eev!*eU4|hpL_q|?D*KS4)4_RP=ZEicDZ}I1<&n>eYlS?i6L-*LMn9I7ya=+oB4=Ns8km0>eSu+?V&*`M>8~>z6leu#{7YnUriXO#G3Ga35Eg4"
    "FPG94^MDk~Pu$=Ra_X~Hx0j-<9EotJU=<*qGUZiyI_e%Gw(y!<Qd98G$2n2&`FRFn-XX39647?9IVu{UC!hYlyG8s+KLG-&HcJ-wmf!pgI=#;YsCI4uaLo2V"
    ">wnmGr7Vj}pWqh(M0c`3p>9BO<IgNwI%!%l<Gt{)Cs+E*LS8hII8&I}FnMc2v+cBv1dpfWD!NeA6eDe5d$8UAXEEmKj<Hs`hwznZk0>UPVcGwznq+zdBS)*a"
    "mvT4V!pXLzNNbY<fX2CLO$OK;+HghhiZiumC4fUON`s9QFE&inwxh3@K3Gj|Y~j02$C60&hTFT59#xZ3Q54tR<Dw$g9fb*V@3MK|s}xez5Ov(BErZ1pNQ^my"
    "ZD|q{Ru$z#%^4nZnT0o+;;X3$az1`<+>ck;Aws7#{vHE@a_U=IE3Lm*Xn_Vi@@n?aF%6mth*MZn{vd^2JeTJpz^Rl;4n-uD3{F*~V4f8<V9oo>q7g<x@>Uxz"
    "KX!{;Q~Z~H4*Y{so~qfs@omCE4#^$z;w}<(C-XdK<?<E43hO{KoZx@D8?jZV(U>-8Ml}djnO<y92`F=q<I%&EIOs<r+ho^%ss2xv<K%&f9rF~@>j4ISNF9+k"
    "T0Ob2GsMVPc)OUfhL<@KCOnRsh4el&z_O&0t5B-pf3c1Sx=$zs_Lxv^GJ3yGcs@YeDyOfkBK*MI34c<pW@U65HRoxhqdCr)qG8;-aanj0ndok34Fa<Noj}x>"
    "_-378-i+1B`~+r#yBrZH*V@py|Bq79jHfQpU7Ge|AT9iC)$u%71Q4^PbVe{<WqArno8k1W?*|)WNmNsu0deHlceH|DK258&SK%YoBna`BSDs*F&hzB417Q6M"
    "?jD6LG$7O2MktEbLJk#N?kqgGVQs6wjw_H?KnO=o;$^@$={xm6r@B$Jpb+nvlIo+4>xRQHO`fk9WMF|@;vQaf5wWwn!c@3#Lliu}_o7JZ&AQ#8Ao<9z$HsfS"
    "{#(}S2tnXnKg&ugrn745@({39fal=E)wgDOD#W9%R}v!<xw1i;RKY-*dsWa*5(@WYy9tX+c3u#Zer(1!5?kT4_bDTzIS+QqauiYc;`QO7mx#(X=>Fa*cEwqy"
    "MdRB?z+dyV=`to$Bv&bd<ZcH~?Wy3;wZSz6A7%+J=H)o7{AQ6dE}r0DpmgC;u?@!d#$t5EsoKz)tjJG}rAdJwx+MxTWM=&hNvZn3&%Y&rzWZjFF-wB*9Z-qy"
    "Fa`dK73?n}yWP7VEk-UBem_eqf7B10K$<W3{6qrX11s=Byt_faJ`Vl-ik^`)hE2O!kibBs6ow%)nzUZZ@M!CNv@*Vp_?NM5Y@>5;zAoE10)W^pM6Zp=H=PSf"
    "DcqcxVJ6p~Z>q610kQqKi^aCh?VnRCW;F9N&6BjZi$e~R^%rJ7n>>%jIB*z&#Jps20ZLqavE=rDWBpNP_6M;fI5GMeYUVsj7McTVy5+aIE0O^cQgz$0-ty}C"
    "l<a7;_SlVgp6`-hKVX8!PAos7{_P(%w1rK`Tz~aO%uB&+iq5^|uB(DzI^p1zP}p?-(`Zl~d3GBP@rJE>dkC4SpM}4!2)7H1GNP$)5PFb&S`XdPNs%6V7WVM1"
    "gH7jtYx)*Pev>!Ry65`|BnxZKb0m5Q&?h5ImJ|2ZO6E*%?}-=={)LeFUMGr@VQqnc)I4Ab;@^2kXJfjJg^m#F@%da1x;I*1o_59a>+hNb{w^N{wO<S%j8-K1"
    "Sf;qX&6CK3glE~4i8R+SQY5Tss-@uB#Y*K1)WRw0sl*{6Njn7xb01O9(CQahG(9o2TL7p&57g0W$8*4RMQb(slE2P#!)CXKcHC4uM|_FF>%ScXtH&`USAp6H"
    "FcIVYY2C44asi9%1Aa<F{v*Xio+d!B2(K*`3x%}ATY@u%j{QxZq>k<EdFSGvg*DTtGLNr3h?Gje<0XC~RDzBOW2?l&#hTibn|*-%LmXo~i+IL2?+Ma+!pwOW"
    "Bc<~77?v&vLS);LO^7)uEP!X^Q7(I$Ouu?^*o}-P(A9kH7u(z~k}4o71yG}%%FiFodOV+Hhj3Z-kuugkU!*MHAvq&b8DlkN{Dd_xaUce8IgQsXzVtpZ;cc*n"
    "gB%p^Iirx|>EG+KSwpU<rlZD<&G_DEjmG)b(CoV*F6*?vz&7g%fY&?v85d;}18S^;a^)*v6IP6V{v{@u<v4_%%}Rlf3WW{9s%0RwF0UvR2s}!H)#%~dTLSzk"
    "uuxtT@>dw+z<LUDEULZ24=S+jl0bkE;o8$+fP*4eY-z4LM4y}!+V~opG&R!mBZWRBAEp!vaz)CCBp<dWrsY%<8C1ZiJ<1^{;5^>f_mbfG;K(?XjK3$79pVmO"
    "S{t6`av6OM6anhpVYPQovw>K`uTnzpzrL7+f~znT#7@#ma<V4lw&UB|V`K8as6t>}#hj;bC7fuZqKEkwfdOlD+4lHE=Ww=)2~4+&pS>4vT{8S|6dvn-wCwSH"
    "sY#((|JE1qgd26OEpgc9XJpiwnc^KBlk<E0&_dgu5>|&lxbI6q(TddIPG<s)C=n?w<(cD|3a-jK(#+l^-a#R#`zVPT`+Yf&tt%6y)N#v?^DQiyICkIUdx1JO"
    "L~HO7dXmP|cjA4X-z6-1#MO4UiA}s$Ui2<lA9{njn4vL92~!VuP!D1+Y00p{JCq3Zo%5#laZF9LQ)(KRDz#M3BGi_g8q|9A<p0nEuqSI5Oil8W(v46~qjH`X"
    "vORk-0RCz?L<e@&Ml-HR#LnM=IaFP{uEtE-<QNfELo(hGhW=R3X;dXwpLfA7EM_>;?&y}=^&0-~TUHrUX1};{3DxvcDFuaQBEVQ`T}4}%kj^jfTbwdnTq;tC"
    "QFaf`dt3|c%PS3!>vFJyS`fMxSDbF1o)bnMiq12Nr{A)a&QviN0E;)V&(DBsc!(=rcD%?>w>{yEwC^QNkcRUzd>=_1nNYnY(^?OS>7wvlW`^s<Eo{ocBA8wm"
    "C-Dz@w@h*4qz`K=PV@!G6vg~TbAxt-q49}<W`%z0?6qE{hr~v9Lpc>#ilajM$1wu(iIfwD!cmdEs=DYb7}`7!jiSt%X4_iM;aZRtUtPDv*7Iy0{@m)hS?qOx"
    "@f#enK~N8DP1VV<5|&~ewEs$b9y1Rp4PBsH_mwBxAAH`{5nL7mJ3)AAb(odYyfp0k3pf0X+11vz99MLfk#o}C*^Z6A4Nii9&g8J93A<xnaGxqKqqdB^1!z*<"
    "Y+<7%+5*8$1jM8jc^gFgyL1b&u)sdQAHQUCayRZuBq8ZLbe`@{GDY3&hKkIks(R(<?Es+G&Y+7S>%}StdD`2rm2pxsX%gPA=?j=ax)+CZ=U*#IXuLC)yaRyC"
    "+5_NxU-OZLYi;x->cqAijt_81!{{cpu#2tSI$>`sZz2G#Q<Y4g$5+@!?rQE`v7gia_aRaWgBT?{Q%+I;l6M9L;VPj+lM98(E^2^m<+P7I4FDdGf0wWA&`p}x"
    "mBEIP#Y+Jk?ZDT6JK(9WA6)CTFE@_2?7}!T<??J$-QQ}E2rJ9YR0Y00;nBK6p`{QF(nzTw{<X&vg5V{FiVI%8Ly&9`K*`KEnL@}uDfixC*MOMw$H`%B><+TR"
    "i9;;k3z&z_HG0~fhF*H;LkKtfo+FSCQx}>DWMn%4r`*sIW+`bwAx$)3-W!zx>IZ{7ueogIoThJgQ;J^y9nhx(?oN-OQ>SVcWT<($9x6oO*D5!P&GIqN1&kq1"
    "1xb)(Xs<xCR4ukuG{`Exr#2Ob4&sqfFE;PjduEZ4<xBAt{}h;ToQ3j5qY0`2x~8jLgh*7yobb^I5Z8?Bv#l^R+YenghGzjw7Q{Z-Ylsf~_F&7seq|?4z?<3#"
    "&B!s^fGDM-_)Jn@ce+8=JfXP5!5Y!H4RsRrQ{z9u@_EdbQI?-OQ(U}<Ki8;QQYJhJApV^<(ndt(3az^#_c|<tLq!lpTF;fS$T^K=a}B0b|DI~LeI)<OUo~vV"
    "cE-sH((gcT1|!}D;_Rwc;tn`YB8?d~wUfgAB`WE=vGDcXQxFbzIdsorsX#z#UX#%Q5m{t6MD3O?+u^^5s{}}k@Rt3J$FWaVeHQxH;!OBUAb0CI*ZFz1tXhw>"
    "MD2;1fx=vklefKGZixib$!3D@_P|%0m~g`tg1ujB)P2P#PsdM}Qx_F@g?x;b7*y^pM`?2-H$%!<bl}QoegUU;nCx;i&7a3?B8gl~s<nVNS8yNEdb`g|h}q9%"
    "zx4xTXOo8L=V;KzTy&V)i%PHiyD)Jfeva?KiN9pHO_GAfi=n#!H(8<HcTzI+bB{u9_6NqUV7z8i4gAL}>IFIN7vvv?KbScRYGiF%Bd(bFUMF)S#Lr1sYwUfu"
    ";@#xknjI+t8Q>~Ys+AF;W-yBe70$S<qkqYnQ>T%NJv;pOJsXlDzZ<Za29xMSelko{6N*h&Do0#ow0{e&fdt5zbzx^)Bg8L<U#7F8LSe<#2R8w5Ra^SWg@^*H"
    "!4tJ%5Et(rzHGV~k;reDGv?oI`=*9G-txv9mZKUylKV&S*0lGxsz<i_Phm(mE$Fdf4pq5Fnlh+(pvfb&1AMK{yU5)QXgDGN{XCMppIFqrPshEJKA4i-fAJ-$"
    "0pkWj@<z&zK6nFIZU2SDy#E+ubXYJFBzk<*dK!~T#(GVX$X2cvCJD7b`|$%q5I&6vDND5OH(P1k47DT@=M7hgGERZGBHA-2WYk-EMx6MxM)(r#h{ET_&9O^x"
    "CWx1<lSSvpm3~t<dzge4A!i7%$aU+PIk~~0b?~}HU^B74?@Za9fs9UCy+n_cZSC)ewSMiWUPPRQN>#O?qXEIixYBy%nw8h;&HeOHyf-Tl0YAp{`^FYwOll^8"
    "QbN4)gjM4H7fq)J#HBtHAQn|K)lV0hnBe~`&m2zlzR0<Rb|7PQ$c(wugRi`gNoHou9CFoO(V}@1x_eM-@A=+2pChtNH>KLU@^IyJ8wmOqDU7_{AB!LR+<phU"
    "3~@Y$k8jCP0UIM7yE&gVt8l2GwsnTXhLj+3lMFzKmtl3jOu~oX{%71kS5@7rNZ{+c^n`ibqK*c_jywXh>|Zv5-IAVv#c(^(=;_KLf~pFRlmN(l#MFEt<P+`w"
    "b({6ENNyGJO1n{T(i%|MoPNRJPXCH+1v>kbv8W8YopD2YK6L_fC%Mk@6b&vfxKC!l$i|!MhenZ*zZ)(WpOZXcnWz+w=<s7M3}L`fT_QljZ1o+;h`wFt-o4Ex"
    "%`OBKy%^>KuNZB9g>&Oo4}8N6TOwkfpW#Qs!VkNjgDU5E>I{R0+L5oLnC)S=iLbWbfM;%@>wCHOA<zX$Gmk`+kNBIRc3N^E0*sqQ##W?&FG>{)U>`69nuDwV"
    "U!ERJ;)bV?Md_=oQFP5qSC9{T6p>pVDYz#Kg4z>@;&L@f?!IH<SQ*6Dv^8&%7lu4P%)CX1kOh|Kn}HZVEap^>B=e!SY!ZOvLfRia;%jQ`dx9Vb5i1MSZ_Y1D"
    "yZMC>jTJ4USa+~!3(#f-F$3qZK&(jsZaO>}vw4Ts+jvi**W88dKKj==&aZ7qh)9*eh8Kx-WGoQnZe;!}1&x~RhV?36_&?fq71mYw08_(CerQ(%*El*CHL-6n"
    "=MW%)wlXo=B}ZNKjaNjb5`x#2g*>NfH7)@%QS3BEg)i+7H7>QObaPsqI{<=G`5Ii=dKrnXiEL_a&w%T;AYyh|aV^%gLW{zR5|Zh!{>MB5pcrK*SUt6DHsF7&"
    "GvBkWBr8?qzB&LU7*Dy&UH8jWYT8-Yu-<mtdI~kV?JfA2);^T@{kU{GEn8G5Z9mo<Hhbzq9Z~ana<85H5yPNICMs|5NJyK{Na8{l^v{}-eJP;Ih#xv7XMmJ!"
    "F}2waWFij+b5n=#9pgAT=2e*49_zx}^~59X6PlYCNgT?1NAFeU)G0fQsU$&!gx7ag>rxb3lej~F`5|@QbA(vP^TpI1*C$!FhQ1Xr9fx_7nNlC9F81$&Hx|Fg"
    "^$l^{0qDUm6t!_q=urr4Dqknad%!}ec6BkJrD^H+0_!!ZqW0(P)NG`SGQAi_`NTnVq@3$-C13T0pKH0DGEY@ggs5<!P=tN*xqVwU=s)wa#qZNv3t(PEh-pH*"
    "R*u_766su-*kaWngMfk!W?8)67YnaW3CPsI9*)i3ANyzgB-C>fG5>Q1x(K$twQD~Uz^cFDPFL@-O5yhN`=F5!JnOO@4N0`Wnrkyh_VFfRwre{@q1o0Gf@lPI"
    "&C#7D;hE-n_%B5Mj*)Wvy?EXS`X4WyyF>dHBrGjI;Ez1e_!f0(ROn*Rct^4$9&7~a&MU|6_?XMx6sD>Jw49|U_@y`7NlmvGY1knQu2<_WE9UohK(aRcjur=K"
    "<b&9<=yV+t>e9mQL*l%~iY4|6S(I3ieMGIKvz(6PKfV(-C${VfQBNGye(YQeYY;j;m-h5L&o27F*fT+~=vGn;9-7l#zu$i}^_nnt?ynm-Z(7(Mow|MUkFD{b"
    "1)(X5ks8?k6Pvs}<f9x^!yt3?AB@2i<9q_U6#|xmZjQs@3a&D>P}8}YVRpXn>2e;+6EKQrQ<8bSbGYs5)pBn%O-4F`773`+d#IA0P+m_9u_jMgOh<7oANl$r"
    "LmMx5pCo}|QU@49=v0%DJ5g(Qw5+i-+9necVRv&?Nr`pUkFf9FyP9MMPy)+}{6K0%HcInZB%>l6j5<cON9lfiyQu-dMnqRnIt2LfljIbps<w%w60D20963O+"
    "AOmW8363N48efM%LJ$gZE)9#7nM;MW1a?ofq|e`AIzCJ^iHN!ye}o0CHlNChc8Uy;y|{qnn3fB~N|^@23Qx3pldB?)Ijcn0Ae!d2bt+nY=QLui{&=;pI78n#"
    "oMM#t6md~bHrX<x5YI=<8oSE*-?7}j3CATR{3(~rTxtsc5%TqpW&&s<n1uK@OKc|y`H;B<bm(x&&!Er1u+arCQqfA#bw48T!3JoiMiv&nK_4w<hf0__rRLkc"
    "J3Xy|(aQ{@kkNR`ifkDD(+>M2QZvNg(rbQD3WVJgw9-p$U&GedE*1N#o+m2?w?89hd5m|`I50}17XbPU39)V6orOaMgzv9VkXhpSw-jhjzG4=HCcGnO)ZLCG"
    "xc5Nr&hZ-rK3b6NHU83rC}FXg?m5hN;3BaF)_Cx4Kf4885=PekZ_DJb7^M!Si83o7{NGTNk1OSM9p>@%my`@MYh}mP6<S1}9Km<l0+u&!UTk%sBMwdTDkQBK"
    ">4vpp{S1V^1A+-Fql}GyW0%@HE}gin3-qfW0ry!#Y92wL++i-8^`njv`>c)32Q@DN@Q$eae=M1={1hKjp|pKPvj<DL`L{MGzD$l6%WVAj(%NKx2H!~xcl>ji"
    "tf`W@w7==dn$MOK(&Ru+*g{Yg%r%ip{gVZt#klhqkoXt8nksmgmkiHF%<m~Fc1h<vRyIP9hbyeS^|$`)3~09q|B$ePK_pmR^#*EuZy)T(Ia49vEwl^TeqG!w"
    "d`AmB-~C9DFdfw&&V_1~7y`es#aJ;!VYgGK=>*NXjoM&~xE4!_@BBZ&$@h|y$Mwp0&t|hQf7m*<>d5|pJk$Ydv}0mPRyAVIXK=5(`-QH6w?lmtjvhVJkXGa&"
    "M@#I}#&WXTiXWk&o*yK?H|OC{?FUIBH6g4;IhPAuXP}u0{oArg@y;=(Gl5KwoNTlSdiBsffM;Xd*RbUvgkPg2B+t$2hrKnH2rrAK_YWLPfolqBnY!ts+sBD#"
    "=QWYREQNfFAv`++X-Kp%g76{t_@=n<c?xj!TM}QB>8SbS0I@50VYWC<X(99jo6t#ctm$P+2Tu8>s{<qCHv7C1G?Iu?8feg3Qo!JjEq;LiQsuKk+1y~I!8%RO"
    "q9O<moiSRNBPt1i1w)4iQC@$oHfBqbKDvZ&%QsEJ0rB6egu>au012HkKHVrG1He*=(ryLP$p~M3g|0i8W_9nkz7f{n=->8800BxyOWOJ}hRj+%${jEMx;^ib"
    "=q`<OPxCD(dIWCMkI!kvsusj)@3Kx6j<!rbeUM+4Zs;7vf<1JgR+dW8cxMTi;vr)i_6b7cIIY%6%A)i}Q1w^sVz}UajE>_W7HBn*QjK8tN6&VMqSK}CAQZba"
    "%ewc^<ov7wg-&y2Cf@t*FFvH%q{}<Cr9qOWba;nU(g+ch8?Wpl?SV-Q<zUejEyZU352V?tL~ew=bkvH^!5Wen7bVfK9jAI7XZf$ThOFL8R?@$#8WppXtCv-1"
    "Ff5jWIM@h3A<?$&f31+eD8)T=b5YRtrBD(xx@x;U%K|Sl8#%_x1N1QIjU-rbza^==rr^H0-PA#>1XVQ^WND19EWfy{1H*GByrAinXuj>9xv{e}g;@w8IN>yB"
    "YyO!()HuEKf2V5X`N_BW?mDusUdE+jBTMeT(8*ki;VA-B4KbvsfoPkJl`p;c`cc4SSk)Ju)4Kry@=75Fhl9$@$4oTw?s@;Cpi~9b&a^QMg+}(*D<^w3qh+mo"
    "_55d&Y-@flQFSIVlPD9v)ou1htT|^!U@PWQ@uF2?>7cDfFf!BT`D@!q4U2Gd+&PZe1@!Nkw*h8BB_J}T3LI|C6mU6kU)1>psUZ6#)}8MN*me`{Jb0XL<e-kF"
    "WPp*^rbTJu3Bo?GfYD`-7ZJqW$cHRnbl9&KM(r(4ugF)CUmAFq?btz9&qlJDK~0l^@bG_sF7zi9v13UBNPDsv;A6U0I@Bqx1ex9^)unk$BDxLtw{i;Cl8{*z"
    "1hhW0b5jocM|>VWwyC~{pe8d0o9I&VP;kH8>2!ZyN5p&P5=ABtn12Lx-OCKN3&K+z%|<7$Wys>_qIsoFnwzs0V6C7zZU5G9qK>XR`HDajdE5~007VeQ_Ts=c"
    "q=$cl2}a5RcJXO?NiN7tnv2+O3}XVq6E<MJ9~V_P*GJtym5bFMgkee|TQ5rU_w}@V(-y)Q#Tg9^8&CiYXLDeV&1K|+dH4Ri?xQl|z<9Z7M#F&BN}2=-EEH{i"
    "C!YZ^=xqa-3}rR_Nt~($?i?58r4~a))d&>ctNSF5M8!B1S~XH{4oMU4)}p~prq+R|ILUtGSj)@K?~?j?xWQUkBe`K(RaOex5ObVVL;)t@eV6F_amq7>-Zal}"
    "7i=oxqmA50lt|KNme{+A#X=H<eHtxuNZ%abmkbewZ;}n83$i~pe5z&zjb7<-cE{>})UJQWQ!I%Ix5`pGnINdqkoLlvL@luRWa#H<gUH&d6FB9IBO!#AWwpHn"
    "wkH;JP`>=o25!9TRV8(hLO~>4>pZCWWWILkL+vCIOcNHjt<)FJp0wn%1oncfxva=3mW%YCity-Fpsty~BYf&p|BW|D-zJ4xqeU#g>VQb<n?V&7)Cm4MHsJsO"
    "#d+Ee*RZz+00Enk288Vy9QA$_vBYQl0ssI200dcD"
)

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
