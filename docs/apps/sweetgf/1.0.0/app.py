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
    "{Wp48S^xk9=GL@E0stWa8~^|S5YJf5<Tz9B{#^h)h>GGjD5nBy%RXm;nqEBSH`XB_8gLfcI%rI`zR_Q3XNA950Q-P7$}7ot2Wtdk$Lj9nVv>CX=42m<pV=(Q"
    "Y1t_)8iN+#i>t=3dW3S7ldlfa_H3{NvtJV6zpH-}2NQ|3N<5Ms|0dSjDFNOto3?&y=k#xl-MW(|IRh;vLkl}M8G*yej;Jko`vvrFFP71|r;Z1f!V0!d#lFAy"
    "^!~OowrpracF*o5bMq~{_<g-_&Lg^${kdzG$QOoF(eM7`3ZnUJu^fr)#X!}V2WjfgAMQXRfD3Wy>iR$A+(}WW#`+4oWlcicf8c2Q*z-OX1zF+AoFF}F^hsWu"
    "=~cI=y^J=X4>ahAPg~6}R*NVRuSsXG1o87`q37NgMZo6LBEYN#R&I{kms^#fi3W|X|50;24a@K5sjF;p`Ji&$OJ_OALXs_5P;d8Pq+Q@Cxch3X6(vOx1<(Rj"
    "5C4i)cl`mPFs(jWRg4c2Q(-*DbzGMyK5hIcoR+aC`;eNSOUlk?1(Pa|e)SomArn2fhL%GjH}pBq<rvhyo`<W_fdsGD=8V_%<2#ia#hTs!uMQURO!X;92uNSO"
    "oGbG1ZJE~T*DX+u)SiYH=qx3oUV@(CR2$~T8C6#LB-!V)qJb*wD$zYvr?MQxU8lPbp9y>PPda8};F5pt$M@{G3#sd-DETZwxX3p1r=A3RdZ($lns0)N+>aK`"
    "(M*|~eezEOQbZVpg1x|&_TY4&x+*Cb=|~bG7oJ_A9gd<0%+(>d+a><QpOiJSRreTKm;ag7lMHm&e!}_QOv7>{6mY${YgMFT5zF!*;CpE9vE}QblFoFOQG<?H"
    "o#MtLhF|0{WJRhc)UIoL17*9%5%C6Sc}MrnH9>C%vsXD|c3IX`6HoCAO*>27JVy!V*tZx50)V}WbuIdz{Y?)0aGEdOlmnu_(XRnZ^RZkSD*D~Q6z-lnn-E<{"
    "Z!r`J*_8+<Tlr|Y){%Yte8ihyK0m{3fbUc}fX5NMN1JE^9Jd$u*0s9a0lnx)%Lw>mDp(5mYjWBJepzVwjtD}g3j@bBo4g+?41B)9mEfb~c^Vyq*py)lkTuJ#"
    "jR5PXPRAtmLmNOSioGE|alWNa-qzxe{8o%CiJn0}|Kn)JL074!E4zUlTKkU2mY`4FIa?_BBNbryR*9Ft6*asItr2HMm&aU&XfFw?T_%~eFbn~x=#HlV4|K9e"
    "Y<oYT=wTJeFnZ&e7vbKg0K8^0GSlA;yR<de9)I{ih+~1e<D@c^Wj0Hb{`x^Xz<$n1=c{MQt+;$Uk$F%5$=S<LqRRj5cZP2I#J8Z{>a&+n>1_A<fM8()@@d-1"
    "UDi6heO(8zQYgI=EclP}{oa%i`XhSP;Jm6KMB>!Ok&S9SWkPX(26Kq@uA}Fp9Mue#X84-qkK95<goq%?htHTx8CW1ppE>(mf?>2X{s2nTNBhGC_#OtNaJM3D"
    "bo}loRt4m4rpaKpw6eh}DRuBhp8!()=O5Qiz)DE|SFAxbdY<Au%GuDP{58N0IBVjGlCZo5{j<BWk!w%*MY=nN8c)*e@T*WNKF`KA$TSClto2b#y!eF+5FvD}"
    "$61PNu}wDY>-sj+Mms|z^Bku`LMKK-5xYC$t_Ih<m)qV`HYG9AR>>WW)H-~Unl4?@;zFHGRhOG&$WA2ZF!pVnjdC;troP(nM<3~Y=!CSlp}}<(1+5KcHH*7<"
    ">3D=D9i^`i@$8nEEla*;*rzjO-3H>f;Zhw_Jx#}h6S>aWeCDw&Xh8P+!N1D4y?f6{Ff^KVSs1up*eoM8QIt?88L5-c@Fu3N5k3%lr&S-impf?APLgG|3rF`_"
    "*;U@ru?0pDfBD#zq}LVpd(;Z!HpEw|nOc^H&;LJv1Vei7;=~syHi6Rm$wn6PI|YE%G#dTV9kvsZ;f-a5AU2`QucXN$gLGpj_I>x}XayA|@dhhHV_pzSOS?eE"
    "sj52H>s4{7NU`{D%|76M>-Zb}OCJpFvE5q=c*3%pX9hs)bKFqeWs;?5JqAhNi%f#(|J<B~h7A>-BiELz59BYxj+g;9`vcpaFL7u$7(bVCG!-2|>c5!i5&ii{"
    "$DgXml{VM7U%31i<xv1N^F$fv;LIB<z@^Y3Ft*yqk;2M8tGeXecTQT!9mOsMqclHnP7d#$R?UAD)x_?M12)r)l{XLpOF9Skay@Q?YYBq89F1XvaqNP@@*9jO"
    "&<%3N?fNIPM&4&ey8JdQm}9ky%CbDd?d;lB(C1EjQTN2=aDsm{I7AOi5o4>Yw&>?<;Lf6&sL6#O2z~B0N~kXM52kHc^M~^zOUu`IQU?O^pVFk^RLK7b1LiU?"
    "y~vMeiS0SB8?mHgyF4(&YemZ?M4t6~VTG?OOinFI*fJaHi@8xUmyPeDBzK<1OfvM5${cI6AAE^EY2}JK_>iCmf`l!=%jf%?`06-Yf(<)f`jjJKaZ2sGfvePq"
    "&n&6eGiU-xZClc4`y>&}E>5N*=|dJ4H!6Z4Z@paL76@^`L&S){uc1d;Pn+7pDa~uBfRgLnR@gg`AMEi`j#R8asD@NC0S>_3St4hV4ytf}Q-v$)B~?TmRmqEi"
    "3AY;@8GVO!+$YhaekHg(owuA{Z2ff<Zq+KJ%fs3feJYe!HLl5vfoR&X(}UPq?*Dch(1z=B{3<iPR!I^xn@`BA)7vGe&$kqgVjYBkvu<>kc%Kv~DE^;_xS16A"
    "Q;f$ewnP9!sQhZctk^_JIl)E33NFJsA9Z!)`Qx2P7&@8*r-w$;&`2^j)Rl&Pe935GD};ke{X-jX@1lW-AE;ta(skgeL|-njSesc|)3FGWUZEw1Mq;dF%`3_O"
    "xoG+Zqt4Nz*|LZ4!8M5M)K)484>YTtd50-QI7l_}QK}onObBacc`(URoT;;BQ^k&j>KVb;#H+TU$C~t~8u?wK1%dbGY&nRd8~yDiLD;9VvIA$9V?_~r?@fd5"
    "ljec3xns0ZWaQ#w37ANbfB;&gJIbFrnX?fd?(>TALoA!<XTg~3zdWKV-p$=u>pNb>>O)ilsWg@B_K?r>ZZ51f3()D<Nz_2_qUfDA5VW|#dqS<}F0^y-kbNvT"
    "&@>jHoc8N1FwL4%rMmnwET(1E*!VH;moEK3DEYSImAeI!4Hnff82R;cIyWjZ5od+%fLgOvjq2DN2bt;l9h!$L-^b`}Gs;zQIwHTsZyHGsoO0~+`IiBo%Q*-$"
    "iM;gSM1}_Z@V?sF%ty%7y(%{i?#8c}(|Vb-*OXbnAQsN^aF=K73s50sDbVMn(vMp$cuJ>AT9DwedHc-nR}1KEu1EwJB}v4Z(;ZKLN7#+BoX7f$7?B!WYc~AW"
    "{%ukCe7QPB^x%TK;17lLY(*c!SEjbk?#eKF5}ki&oZCjRhO5%DSFvQ|D~w%or*nX=XC4vJ_D@M*$ki3Y^WjKqu$Ozab&g1R8p#ry)=wTz#ue+7>BTDAX`!-Z"
    "LUSz~<X3zdX@aj<f{<JJ90d&b=dh^h-qljN3_J)R5qUo4UNfYnO^6qcgq+7C-$WNq2beKqt1Du~izq-R%ABm08UvPRAE~Uv;F;^zcSe-ZKEfb#{radU*Qgj?"
    "D$4Uh&c_A~z%ZX(SQ-Vt!SJmDaTuo~AE+OqYTapBJP&$J7;eg`r`DeTk;1?eBOreIsq1lA>(gu0Vje*lpYZ7_g@KId<})01Z3b01kohQlUJy<BUXn;(KQ*ee"
    "=((s;-kFTHQJcdj@k!K*3>&T}DYw-ez8l;~mH+h@y^ReeukoRlSy$7~%jnny`euBlqGHM#O1IO23eJTZnhKk^M<46xsIN|VCtUzax|jY<sNw;&YEn1Yv#f*$"
    "7vco%897NPVgsou?P%t~Qi4Y1o}}m&Cp(~z9{4Ql*Zyo>HR~mv(O%f$j`rfEQWTjAgzPXFa_XcmsnDu#0rm5(gC~sUuy?iiT-k;}uK(3+pxiPR7nGOw&ki}B"
    "FOVqKW8lS+3f{vc`1L*yT;co`9Dpkt5H*hE-WP#YO-O{DRrK43KJ4G}IT^@tK}K*Q{Q)uM;LkrA3P!MSA(RtR`06cDn*7lCqiszZZu8pKpCmbJL^v3VS#~Pw"
    "VYncXIU^%C_t+wtr)~QDAxohQ9(mBW!os-Xy8zHaE8p~R-U62uP#3L}yIi-y`Qkd_;U_UU6a=M_lz=nx$Ko}XP}8I<u1%rMX0E&6agp~C>W#pUsUF2J5b_65"
    "2ovoxjB_KA$z&zJWCx`uHqEiOGN@)!NR2Tb?{~>TF=w&p_g`xm2?Lgu*Y}OO-uf5+#rYcZt2e|X{^1~{m*P#@X8zC%rbZ3R!-2>K+zkIGIm@E~@aDw}HXect"
    "zNQ%s=8X*PAU@gqvgGh_&VHQo@+X>fw1H&F+&OW-3CoYI+`1p1N|XRX!2-iJ&pE0+;6>I(v<7&gyf9hgz3m}<Ebli7*$?}Q0jC-MMM(hZ(4VVQO?-fX@NQY<"
    "=naOI`@95A)YfRv^>&qJ{I_mf@p30@YmHG{kJ$TEMXRaa3+o<1hL8qS56FzDzNPcJ>c4vicxv4=^zK~6IokX7sByR;5kpDK&KsobT*c?B7g1h_MzpY5xrs6Z"
    "p(HLehDE1S&~c`CYE?m?Q$l#4y}AtXHIrrPbID;fA4gKwbQ2oY*!E1tqNzNm8dw(aB5I(Jcoku9zJ(0)A3dP`Dz%B4elQYPINUI3&ABH=AcoXNo;tPY1%7B-"
    "2K{tg9Pq95<ztq-E?&G!WXp=sd%o^O+x_?I@YLRZTp?f{za^pxJA1c6c14g)Um$MNONu|%tX>3W+Z!wQIT!rU_BOMR!6z2{VYU_HlqtQYUI+!hR78Z^r_T$~"
    "T*lWW3Jq!-OL|ZGpVF{s__55~jRLN%qn32@WXbx7b)uNY*^VzrI-3U<(!$d2Ph~Hk#~35UV3G{3bIB{)C=F+hnpDuzXCdiFxBTR#2&EKm=JaGWzk`d_)h-d3"
    "!Wac$w#aKqTv|9&Qvi4<&4if2^IH*#mcW<O#m0m7_<;WCdjaITdZ2M%ERvXWD2^$Ql=$Q(uO42H_q+Cr^CFsDbT`XNoZi%PzQwmxT}czoKZS6t0LQmB+mIHq"
    "G07f~A6hoeo?`cD+-lQ2@dG&x5|#dj&;nvI$Dy>0PKCrIemjg1rRVD(pkBCshG!FgguDb!doR;<;G0%%Ur&fi?%EfWL+vlb(VuPjG6ODx0CL>f)m%H%;QKu4"
    "XEm==Lg5omp*&$nh?TPmn8Kh)A6|hF9l++mwrTTsHt&C=e`A}Y@(YE(RPf|Q{@CKLyKR;EMMM0Z30h?=;iFR8sxT8~aJ=JU{eHlz-KxtRz4pEqc32zUYihuO"
    "Lr#~MUvd{JB@hQVN;Q-vWQpn0{7Kg=4Z;2lxbA4HjLIC@*DVsJd*3rH3&)a&G((cD1Y~C{B7679?zBd$O@hTO)NQlt;bfam0vVtH@x9{u`#V4tT5HKga&@=p"
    "4a--X$~kfSWTf+TP`8fb&tus0J_okDWile1#EcDuk4JNw4a_lqRae`-&M7GL3@kHYR>lJT8IOwBhAz-|-$NoM@Bu1v;Ngl@V{>n$<5h+f3s=v|tPLsOOt>np"
    "qmXrmHbFHN|0+Y!_<378WNf$~f(w-6T^~{b)$Frlhr71BOE4G?cjJWSnHSfoCe_~no?j^0CcUEn#&oQm5g%)@DNwc2Iutc36uCVi(<g9*FMZi<Dq+f+%T#iL"
    "v`#o@g|EfxyK97F#VIh_>Fo`N$zDuxs$Hh<izh7yheoC#(rt?d;SQ`X&gL$~pAt53y98WSf^jeZXRGFX8T2SrS3`Q^%hd#tT=+F0WBH%H0$QM)39OV>n*SJ7"
    "H9?j|QHlv5bnKw2v03w*DD7dTk4)%BEu>>etslO<_$kboz7^eFN%;p5Y22uFuj`iBq-}VynE^ObB+TrEA1RhA=M$=lln8WhuJVuWEchA(j@+Bq_zmEW^xOFG"
    "Q8fLkrc6ka%22bgE}R_{?<`2#j5jHd>N9E(^6T}rm!2dh(p}&foufH3Xs>hUq{GPta54y{NNbsf?MbVmLPGQLrQ&Y9JW<dg-*FHV(|3vtxmbL7OdWt0k!(Q="
    ";lLI1yDFUnLmlPG`O#uI2bgdib2{Iln#TknZ@1@XzhQl8)}OjMm%ub5Ia3MGjwX5m;ZEv7nOM3KaLT-cuxNK_`1W8-V=q*fBI2su+w{w2&Ho1Aeh0(5IQZr`"
    "**{r@FhA}?h~~cdh)i`EKh70uSp-j8Mllc<#EPlyx3DJfrA1vw=t{vKpt-<?Mf%c4Yat_#&T0+qanZt-z>s9VodNl6v)7GOI@(C@RM$Eilel&G*)x-{8tU5|"
    "NI1VgfCap4T!94P(?X-hrFy*?rhVvdrmMLz3(_<zgw({<3!N+uvd+iB>!j(l9sL@W--i-fTJ-r2`LhXDOT-M-Vb28H{1F->WkCg|Os^5bnQR4nvh%7LjplR~"
    "@1!eNe4Z_j>{W9QyK~m4{Pp1T_GhHlpGme0c{C(edFi<bC;rgPUR9Fn+nOFxy=ku~N&i1+3*)*0<ow4^AJ41_tcEgXWtNxL8z`|=^3uo^hCtDd7d?*W-YX4-"
    "Jf%s^0e@g!lG7B{YRX;vX%cF$Ri)SB(~bKNOb<8K;4)efSt-G;-uW+?_Iy}uv?nfGpd#8`NL7v5vW@QSDxQ5^*#f+4$MF_Q>55(QauW?6MTf}qCbK_Ls|mOL"
    "7L6$X;%h&pycjx&YoP<m3ED*h<N({SMR~8QZD5Z~cyx;JWoR*n+_9}P6x@bt<9Kp_^la+<dH^9Odf4_2UAm<2h@_xc!XNX%DBPVpu|5fG;R_7Dv_}Y206qzV"
    "!^i3otwvmhcl4{4oH8})s9h)+t7pH`YpWz=0y3g6UDKZt77(_57df|!o{-Hai%^&N?eM>bk#2p>ji;I(kGt|rhn6?f??qw#M>cDopXx3bffW8p(2s1Ujh~ve"
    "AJmh|33!-!bm*r0MDI!Wu&0GhcX#H%E27z&;uZN>gMXA|?Qosfqac~b3q^3Y8qU2;g(6{2K}Bko=yXp*(*J8T?-MpdLkWMOl~c0{pz7;*{*@*18XY=~nS`1%"
    "QTVqo7dD}_$Pi^wVZ7KW&DV$B1W{Vs(%_Az!Rj~7Ez{|ypsfe=zrOUyHIJ-crsUxuk;=Z$@Lw?r_=oBmN_rHjlW;#vBFJX`ylvnsw`rl1<UG|70=VD5oUCnU"
    "C^LyNeKMh;9tR1p77xd0PpX!mp&kmuHTi1vgmHIh<a1p)aIAW<%0$J&0pyR|k>Nq{4-&JRFeeZ^z8_bDVt*Z$;A8qfC*8k&_`8u_a-to)rOhlMA<rVu-T585"
    "+9J^Xm%cdo)~%J$SfiS~qK<Dhf?fzfCx@bLeOBg+K2W<kE~%ozd{fw)oOexM1z2b=DZ?PwZG0^OK9clB79licp+TLYcG(u$O!sxhtXLo}#+V}bZH&vl5bzOH"
    "_KTM%RcsWnAVa1RW8iqgmLIt}g4q|B!V;J+U@Tp*@;4O6#}YJh!O@@8L|>*!@<e@Kot+z$M2-391OJ#gKP0M%w4=wGPZTq$v}KD1V1^2>{Rxby#Gro|xq3#J"
    "MPlkhmVW;y2@{iYFqvhjs#cJyG^Cusp%RTzY+a-ozv-O@dyRQj-QJs`luY5ScWI^rVSEu^k9*k&x$e^YGdbGWl4e3u8!5${P%;i@)1X8r<FtU<e$)Db(UKwd"
    "TPij71Bi=fbQsZUblsY?wFf`0$ddAONnKt0DDZyh#aKBqw!a7xiYtQ7WGlRTL<jk;#jBC*=HL4T0ZG8HJUkGqZ?szSe=$xH33-T*YuM{mPTKIqQaKmVxKkdX"
    "AIy_DpCzl^=dKX4*V|l&NZ93pRp0&M;F!VEP1}I!Hr#P~`81SNbU1jAd79cZ2K$U;R<ux@7K`t2@F(L|4F%5bA@LJd`>oC?9K0=PLk7_HVjIni|6)Y?r-F)4"
    "q7W2|S@#2i+h6uD*5-MaVnsCi3?~&=J76Qd%?`j9{{<enjpou{rY95&fh8Gu-R-fbfNhq9>MD=ScnCjgBiejDsREb83F*CX@r5kW2?_v#5*eaZ+!a+CbS;D9"
    "4YH?AI((wWf-4S$75S)uUhiAU$$XdKpnx&=zm3BtWgC>$ZDtI85vl20sLpS0s~2};fiq}A`}$L}ry)Rj%Re<otHzjdrf+sjcbxlSy`?$O;%I^y+)L~|XO^?6"
    "`CuZ$H5rl!Y8Y4u)aRdCVR~>!4|`)xs;u=$+`1H;F_OqGmvgBq;c>Ua8NqhzfiSu70>;e&$^C7@k4v^dBW2<lw0|Slh(jHEMUcG*GT-2fAt%M8&5cgHi~y%8"
    "9oaWGi-Oj$CPy9vTT9yfN#+OyJh6CGp>a{uh?I8~y}kU>2cU*(T82hJq-R;k_cMSyG5L6knzt~|3EDn&Bud$@*!E&?X~_iMwsy}x#<I;5AGoTJL$=&0B1@`7"
    "0$UqvGCdDy8{<nCwL)B{_~(rQDKEL(;uF|Oa*(&$<i?uA3C|DzSAVGN(5{g9Rr^~8$o0U{D2om%Mv}?ar2wAEs~^Bk*xbx$+yJ(gClQk8$LtU(Q8nzTL1%1B"
    "WJh3Bcts{<77x4N+J^@(&f0DicW9xHJ;(?%u}b%5$`s+#smn4FOJr=ifQMW0xG5?M83=Nri2dj|HvZn|Rfy>jW2_o~IQ<iV8L2^r4dHy=m<UE*?q?Ae1R<S#"
    "f&RxqjQ5iY-byeYglmh)1MC`?jv&tKjJjsc!+HC`m+~fX0#s<0&OKfx8NVxgRZ)Z=fIK2DKeg~K)c(+|L-U2f<HYa#4%_{`YIQYAZQukUNFR#ZOQ;IhOPss4"
    "t3*c?9a~?AIDT)Z&Ol=~r^pO=0?(Z3uDOK=n5*g%j0c#c_Q3JUZ+TuyKj7-K@rDfo73gEN*5HV^5*xJFPS2=l_vg)4URTP&M7a;_bD^`%vn^-fusonl8>HIw"
    "eAB?sJkXWp!SZk6XBp~Nlg<tfz_H4xbM!am(3xw?&VESHX|n0-@B2>3#H!*jkr5{-QPm7#7T6c}g=wf6ifq`9=4Vt_+US?VL!tfsEBnaWn7lYCWuSTbYwN|s"
    "dap?AeUv<chF5?0ezD@XJ1zYn$HqJl<JqX}M;uW)iTf^NDZ7Ul@6ml3-MMruL(gbDZBCoWLz1j;i&v(7ols>z#=V9@Ol>-aB@kZDcZ4w=_lWMEke;k*`|M5!"
    "FUYfsJWWIxktj$gW|*;H8^{msHAtckdRY?#VUnjy6f0p`-dEKF82fCq4*C0V5zo11eo!9*8*Xo4rx)*}gvHpswlbSF2fYq97(xyaq!YhW1ak=|drW}nX0>AK"
    "B#rlcMT35BjL+I)QjOwh-@8tYr?%M<XNi=#0kP>mKyCnsPENXH5`(H@FhhC?SMdHV?*xy^TJty=o#dMPXlzR{({R`h{?C|yv6b_;Mb8l#l^U{Oe#2O0bmHTp"
    "Y&{Xisd=1SnU+eT&kD%n{JIol^l|)RC`!=8^(*CbNX6h@2v{&_HW>N}9t}(b{0?O;Uo7%0+>Qykm<AfpK6c5`llQpWj~6nTVUJl`KfoKrfzeW2!%M{Qqe@r!"
    "`-kT#JeZiv<H%n6F|8z2iE3u`lkOc6HHmrW+r(aV?a#H=e%Tv3SXPP&`;=G@{GNM@26#Rb?^c+Qz3>siCvJUzCn*Flm+oyB2t<Rr@+9oe_Pkh+{9FjW-Xdkh"
    "W~#H5N-=2_l0;tOHCi;k0H1$nFP(gSHtqje1~hHYJ?VRD)Pm<1M3E}jLhE1*9|G{5L0zYiFEX(1oC;#M>$b?X&J6~rL#pR)@|{z7{<ivT+o<?))5vm%4;BNw"
    "DTf+aTiI5Y$Z;4~bm9gx#*#0*`<FI@qjZ<P?mE(9I!2GSNcE6*g5tr-OA}gqXqT#qN;@M_z1G8%G(Yk=8$R6+yvB&{J}}zZn#MidFhCCc*$M`ZM}*m6=n=Ll"
    "2AZe?ZFb78^s}UC>bN$IP@8-FX_%|(w|^htK)1rr$nY?cmNWA@#b33i<?&7YSz&irDwl_B(g=*=H58KTTPRT|2k#G?YvGy;_C>&*1;3bSnZbXPgUl4=1Y5f6"
    ";wieEja6cz07l$0jok#M4RxxgsSuTWq`kMq(;R9|A3;0XSLQ8Ihl@oa$xZC}9-gvVuaLD+I^7shNj4WF6eKJQ+p1o7Y|k@LM@t+ek)kl|QtKKA7)K^L-=y#@"
    "5IUa!m#-8YK;Z$q2-2a!A)PAluu|=T5%>Rti*-)n1+$+!_)Nt}lR8?Jt_!AXHkw@w<m#9<#i_sV1k;RUma5^#$i|Lt{eyoi?^l{T6Mwe9wxs#n4+J8PhnQfz"
    "uvM5s?W9VWtb5U(NAe01G<crbR9amjbu4|dD$`F5DJnl$iTZ7rVm`oD(+#RpQ`BHt$EF;YjxQdV4cpjdIUZ??c`t_4h8eAIM6eCY2e;z<lc`J%7-{zdrW#~!"
    "l0N|N>2Fs!JYH2uz;-ZEVoVM77b?*xV4aqi<IQgu{EHUcU#+%Fz19;Bb+l&5l(`hiP@AOf<@}|p_%vi5g;}WD71zpDz~xKg4cf}RF=m94bN0){m}!Fsr%?dQ"
    "FBN=E249a2FUk;U=+JqiqKyR0Aku0u8AA9r*kzIHkbyukwr`9Qw;MZdQhYLu2(pqo^ZxS=APNeH$f6%*#@e+_wtxKWy7dR>4qd1`->Z8nS}CB~mdO(Q#+3(h"
    "FkSNo3nPRF<~H?lb8#|mW<85!Q0jK{4dZ(Ir7^YsaZxH^1VVwDbtp`j>_KWA1=taTu^-6e^G9m$U@%`xkc_)i1^Kjc#@c!8<V}&yB|u?}<KiL@l}4?zXw%8?"
    "heA$&9OF<#*6vmKTzQ3!B6`|IEuOJ9hD#KM2K#_}r>3No24dmXOPVC|KrQ!{an`|S=%1`xgN7*#&2etzn50E~F-?C{vp>y1<m}MAj;r**A#*x4KyXtIw-s@B"
    "B$VD+!^DaC+vCYe1<h}~DbcQPObOl3wv;$iq}#&Sd%xUlh9EGO#KR5<7l1D6!6ZcKh^(y3o}aphfeQ&)JY!fV^Fv%NVSS=?ZGbKx;^6e;Rt-E6fXHw`1~;T~"
    "wb>Un`ndFNY8B<+BhNl_CmOa;{h@zCey$XQaz*2kjSj;_q~CpYu45e_@)I4Rfs9=`Gtb)MU>onqe-1;BDo*?RqTz>}VG+xtfOB(gUKq~O6$CxRM4&?Cz~mP<"
    "D<?9jor@!S?T>0AD||e=trXlL^R`IY0TY560}^E=j2pV)ZfLxysbm=Z@GLJECwwr0OE@&fnlXt)$&dD(xtXPt><BtBLkj+|2jFUxF)jVZabPH(T}+(TbZeN`"
    "6;V!Im%2;bmG4em=d49Xu8$FZ7JtDOg+SHfYeK6x1*rHMOP)%9R8s68Ft%t^OJYCz=EIbjg&0`LdA_Yuui)8#1(Y$RpX7*m;Dsa381z?)=*pJm#S0oOb;blC"
    "O^|{-kv+!yuux0w8hSxsLE}7W5mlKYi7KQWim|?%S^RwUQd^b2YV|9e{Qxua*(X2z5+!}MYT-o8j-@N4{U}tmbCZWQPcmLL81(S6ibqSmh>X=RW;sTx%^m1Q"
    "tU|NMJYVKg$Z&~BqY(!3{&#<$@-P)Q$x4(xsSQPUr@6_&$_=t<Q{Mt9F~B-;#RG$~KgxR8t!MjFcC1twX@(>HJKK^umJ-{#7zH8B`s#b{r(rYu;;buOJ1J}g"
    "y0==@Ic}YH-0OhEP8EfL9q$sa5Ql~OILD=+p~H8h2MPSSW5f)3eebbGbw!17l%~+?1(uO}UTd`FSS%&3y_%|RWslp>+XHVnGpsAaVE0OM@!`3+G&;VKigtMu"
    "hNzZ!I;ssa<c7;ia0PbR%g?zbK9dEN?N|b<*7O>HXAyKW?TlLXRbgrR&mON+wU~_bJl;MxNTLp$n%r(}M5pcWDT><ceIAmW|1}yGeU84Ek74qr7<~3M9EIfR"
    "fDy6<<xhO^@UENZo2HN3ts0?R0J860FCM0ecu#?{rmBZwUyP%c@fEX+z^TA1=VyY~C$mlH8YY{8#*DEk{eGp63uqf4dl{Oh-cB{YQj?pwZRXU;+BAh`HL%;b"
    "Z|(b%jJE}vZHg;L0zr{XHDqZllWn{Kh@Fcul72#}hvG1EvBKC-NHv(HA2JBb7oLqz&ddDjd<TK;Gx-ufbgHfh_|Lw;5Sfp{I6Tyu^3eg4G7<^*iIHMhgI+$M"
    "*P0PYJqNTZ3MAKI@6yZrjn+|mR}&1!;}@e}=dIngnX6u|y~&4?Zh&8*t-iQ_9hOH9Z?^4jjF|HR_7ue7Kn<;$>^|xx<_=oyFUTeaU)8iAdrj%eLVPVR60Evo"
    "-FemLAy^_Q0-nlsLQ=|u8&?Kq@+iK85mh#xCu%%qWX6Krqu|$sEF~Z`)X!6T6;{lEYa$^g;hj#sfMDbVys|`R%AuoY(*`O+xdaSrKsBZ?PxY2=WgMMsrRdh{"
    "eOml5P&GgJ>lmRo>HZKBy1#8#EMhBc&n95+e|rAjbC&gouGIEyK!E`zzinn~?@<&^657r_6^{P}x`ZJ-y%Po3;eerW|A8+st!Y2`@+vCQYg8#aK*ID!ar@l5"
    "pHJ4{@DnhRRVLVW5=W@a)h+PNbto&ayfEG#O?d(6;sQGGJ{x!h<@?PL{HY(*X&$dp#<FqNq)qJdiYgFUSNy(<m_vUVri3MJ1e^Ec)=YDVpwKpny@f{AM^qpI"
    "3tf*Q{niKon{aAIYWtuVwS)?+ONoHIc`#}&vlWTH3z&&XX5;hIxI}?tI662nZYJB!$6_K|{HL5&H~v=hrJyB`mmLrXpw7v^fz_-%TJ&&UllHKoX!~0`wHOWX"
    "m1!dY4sv~Q+jc^8b)}^Ox&y+FV|=up<^@(Kjjm=Op_jL$HDQ@wsbVZ_5}WG3$F1ErjjH3m{7~nW+c&gi+oDPe+6ezhzw<8>mcKeT#3z8TS3{-H$Yz^$xP6oi"
    ")<H^|on5i@g6~38NtIPY(fL3K?5b*Hk6E~T(3(Bvw1<-<0F{m3Q*0QB#mE>a@OwC{DGYu3g&?IUs3qKB>7O>E&AfMe@6N}M(BE~IBvIKdk4e8Y020;P(jsXd"
    "HOEnMX?&-4XEd-jF$NOjuFhJ~|2%DTZ&KIZ%fpV7G`I20gi_W?ev+<k0<Oo{bEbrR9oBo$T1NGJIKviC#i1Gzu0h%mZbXeP4@ZY&DkjBtg+a;Po%#b?B;l^_"
    "KYOm>P$V;$yk{}A!34cvRff5|(vw_DA?CKQBrqv1;EtRpTION*y-V%mVC$$}mp$Lb!F;X3>T^YZIKA(5h?%a9KWJhHXc8CV-fA5c(yMwI1xx;)fkmJ;3sBq6"
    "p`ukMq8qkhwtm~5@2gK7rqKuYInj1b(MZ`_%<~_0TvOA)RPA)HK{geP^{F*lyQfZ=Ej~^)OB6EJo=3Fp2+$;zVV_w^^H=fo*~j+e2to45()dKvD*?&ddY~~$"
    "H+EF%rd81q#c9nElUYT0)ig)p!cZmbRE#*yY3b>NmOS^+Hm~u1Vdm-=05~gS`%ZaQ@|T~MfU@Vh$&wh>&1_g>X|A`lWa?|ucXyoQRs1?qJgr&*#x@P{jZcsp"
    "r*-$^MT~pNquvL;B!S%j8%KrnhyI4^qYs76BRsr|Is?73a5%{r2<UxtS9sV=3fP3vXvtXC@ZsDmV51<Cp}Zzj<$A+JlS~AZ8Ro|WWRFEddO~JYVQuACU^U+a"
    "aAhcUG@wN$435XbV1lgsrBnJh_5$@E2ylx>fWs|DfZdVFmepesV0F|GY!HZya2KRiDh=VXzvPY?Y|<1xEN)Z=v;o+PZALoF3HhCzvh)j<E7~d>0Hu!PR$4dA"
    "xiU#jL+F3+{N0J&$OfVWh0qPXEMZ!^K6Y{3nNs$oCuBm$IRkA0oR(VDt?DIDd!O3yFlq|RHRq|lSJq-X)J<iBIV6mfc{V~PG<YwWfv<}F6LRvEMbB)5lbnC*"
    "+1Eo>p8TCT9ItD!Q<W9GE|k7^B>_r3I=;L4%e)w|Y7|xEQ^+#l#uUvky(8Pb{~nQTKVz(~9S@afs`_6|B*91F9!F;q_=t<fVzCgjN*xPSqV@<+6&HX+%e}~7"
    "6el0R>tYhuI3o?A=AV>1n|T$~7U{T7J(~KHD^!JEY^J0z8NiX5f62!~a<yxP_?JkMaNkdpa0Ac<$00zl0)51&mkNEH#adz_a&=;>J-CD<z}sTS2xs=Rk(^8V"
    "bIq@EyP*jurd`DOLLEQSvY<B3S16M`TmyYF_s)i-tj)tt;YRL7ueD!+c3<NsE;y&~BwGo=;@iAx5NT%E2qQrVw~<s=vYxjC5=xhu%Iw?AM4A}Mtl)7vi$S<{"
    ")vOXdbkQdoizK7pssreAl2f}z(|7?&^J31}5t_Vn(!3QeO#fN^L$fB$GFg8WPwzmEC&ERzoEYOx!!H<8X(S{Sb7<(%UaAQTy}FzqG4LI6G?DN9nrgAqNj&`s"
    ")ln&|>MS4vsH9R5*Nj$>b6KAuwq}~jAKX0eQfle)nGbOr&04Wc5CN$pDe}LKr*FO<bJqyM+LnlGI&K!Wa)a%lV@Ho@%GR}oegR#auE)8F6+vj54Cy+`;1&aY"
    "deN$l*^M|_bH>>JNm}2kuxWgR-xn#^K>*H;O|CI|<WC(z6lb{7kaR0Wkz;PljnoL!kKs)BL0J`W%($9Nh?1)uIvF<9%wytf9$NQkx|{SO^vSmq74W~*#onF<"
    "zx9g$x9Fw(yZz9VSxg1}HI#QZ0a^xE{JYj+QEbL*gDaxcx=Y9aNhjTy6H$gAe8eLTKqaYCoi4eC7m$q`Dci8_+PkHQyscm?)uhU;?7hzfwhTgR9uZAq2O}&h"
    "mU}1|&uS%a59zvHneFxTkb)bBs#~U|ol~3t+#3kx-)i@v=@~1iA#WJq)@!bYgel_^O_{dJqQu#Y8L^Vabb!EKW#>SP50jw7A4R={zV}~fl73q4qHK=!Noglf"
    "zlToQ#(LU6O`tODj=8qAtaiyu_3;R%ihoX@6jb=2T~UXpBZIa`YxxTkVqjDb-MDwbv+wR?04mn%xvYzppME_HVktimdcp>p(TAeR?qO`;Tog9)aPbVUMkF-2"
    "lG(KKDob_Zgr9?L$fU+;xM(KE+ghV4MTj7Y4CJ;*uAuXs*x#KZEY67caaAPqxF$k>Q1A`OcuY+_Umu7!q(>T)9RxZqWbrLFPhC~4Ym*7<)&~lX5=Mc+$RLGP"
    "9!Mx=wWEESfWCdhpEm75R7-nX;GISQagLZ@$+O-7ik=`LU9-5<KQ-|boS(ZQ2e5Rh3SKx28#Xc!*-*DHN`5@zH&J>Mk~qNnZ~`6WpBg`@<rB&A6EP!41?6(V"
    "&T=9>kHi1JcBMrir3ZY&hw)Qk)b%ydr!BshmlVN&JhNbOQ7Kpk$IefRz5un8MUzm2#*dv&jrDm*YeOVjhfr5ZmZ(v{DvjhtG?h)smSVO+@oz#+P=U7{>aJ8o"
    "30B^6%?2+D-$}kbL9%)UbqurAw4(U_0+BhtLcPI@2qEBz(FjUlLG(jLE`=%C`-Vq~jGJC?QeN0awuD92*qg%kpTO7GpSlxLW~<xsburT4zWTcXV%pckDl*-X"
    "ueroOl(i_HI-M=|jkTzB@)l+g9r(N~a3?G+V?8^svLQt&SZbI=G>Kx}^S;8J1gk0^vItX$6eUdL6^n5hv9g_{CS^*2m3Zbgtx0b|75b&gfO-IjG9P*=$8!U@"
    "V*!+VaClP6Hk=R#_RP<B2jfUq)@Zs)+ZQrGbsyPDUFgoFi_ocHcI~XmB?yb4C?p3;FdQC2=PZfTKLj$d#x+MnShPv#Xkg-^RBK?uW9uRF;D)of`_SbMH>fJW"
    "vFov>Lkag0Hx1PBZl|U=(hW2n(`pV4n}fpO8aCGRPd3_|p0*eDx6FuNEpapAwGIf`Fe;jB_pMI(+>;2>mw*8tDas(@nYBcz=AE!%TVl+3472B%R7{w_YfvEw"
    "{=X^Bv$5d2Qbj6`?et;;qY8E19-UE;zivz>@GV_48NVR*l;YrBp~;Odrve;27;pTf)?*uQB*x&defvaG1Ao6xTWN6OfIBxqi>xU^`oh}_kpSz$JOg>W;(rT@"
    "7Z*qA0Y>^vxG>YQkg6jT1ieJK#ImNyMbRMNGYLN`e!2~_MA|D+?8a)^vZpuv(0=qd1(@l|og~$Xdv<&-8U&XeT$@vahQ7vU2G^H({03pvWGBQU@iU8Oq-K?M"
    "x5Iw>c%U-Gq@{0_1P^Nw2ibVrvG{Xg>r|Rs1hpmytgS)&69Bj=igQ(J7pSA5ck-Mx4oLOKEz5sXbQmb-$4cYlx6^5x#*R-SuW~PuuDW6eM{i<YWoK+Q?b1zs"
    "xvnmqANTBh>2CDnuYHC(aaTO9f>ppXzJE{D24^{E&jtxcq)Yl@{MGpVchiD2Gqw{@YI=)#fN*C00uh@~U@4B({)`3=?%YSAP=VPfz`?G-!OOSj+Q~95lLqw!"
    "xjc1}!!?7IvtJmOTwdtqQw)pzf}0p&)SHl-6LYAnY=epS{zkW1{hk7+kI5#-3X+BMRbG6KhcQ;JBk;9^W-e)kT5zH+*z=w35+E<>L5+Yl%38?sgpkn7Tc_8T"
    "c&z4Nai$t{V*8ibcSA?D#rB6H&Q@f~eu4^p-Ba+-RHhAM1CP;Qx)%tS#mzSmyV?=VG&+xlwmdl;bcRtt*5P|=E*&+a)!UFMwIwHXp#T?O_Exsbz*%Xc$W-^g"
    "nCiuSO;m87ju(<OBgF{cT{9z7I_Ymz?3B^M4I7E2F93%9UuT#}?YL$Fw{#(oB$vJ3t#5Z~j-!`obkS^t`g11-xzC)$766Ap89djXBs^%$1E>Cso;1vJwax@Q"
    "RqhJ@SGN(cnH~!j7$q9RE#YgqvY$jAEy{k8a2a|zPr(1`_@9tkn$_tOj<d~13O$0`3YXceVA=+9D0&F+Qcu&aD|(2jQ9dFB7rW3HP17NaKdlnNCWlX%Up|G_"
    "Dx`uM71_l->VDy;o%U=8s&Sg@J$#qrm#1*(skpVoh)!hj|1>M3ibB-7#+u{2H;tS~T*7j|^CgzjX`&JIa`pA3rBsiZlfK8ix#p=pb93?OX=_JH!{d@_a!sj#"
    "1L4juIqlUE5K{0AO(RZvMyBOeYG5@x$f|_7q*Ml`2(V5BLxLOGJ;p!3saHRjK_2uR#<@~;$&bC8{K1U+l0Zdsn{_JUI&R48ET$&(oIG|g<_WFV2{ToWSAX=>"
    "aU?nC8L8@3<MrKITeNKKba9o*+E*_nWQGXt+5u|UNHlUNFX0C-W7)YxK}PW|1n~|$R7Kp-a)cx95(Afh*1*)vz{425h~DJrteGDeiwsC^qZL^nR=qa}Rb~@B"
    "&pw0U3a}9@gt8+_BeBsxi6k7|E!QEAFYPiUfKuki(lV_LQ6ekDapc;4I-$U1<0i%di3YuG*pX1$=jB`&l4VRl<or83(gdsc{<oO0@M330E$XdppKcI-KO(<J"
    "Yunfux!dFrN^mL<eRkgKb+d|gZ@sk_Y>KLhy)~><+gvsD11T1g_%qssR|;7Cw!?cMr@|mh(x3HxhljPu`%fW}<$J{!<1ZUL>RrRmqi}6MTm^gg!<{e|t{*Xz"
    "k#~01(QD0@SvhZ9>;UY4wgRo=T+F)*3x72)UW{^_^KB>VB9{XiFL4V}#y*cu6$18k%XrS_E*Iuw63P$I>d{sRUjhBbsUKC%O><vE;;N%*`y&d0JkmAO>diU^"
    ")u>rET0E0U7=M?}dG{}}+K32c@y#6Uh7>qcM3uOYDy0WTG!63j5SzN2u)$tY+q6kIjZS?-Ouse#v{^E-9phXv*}?D<-ZyphBYsoui$;kctkKN;N|ppFCE+!<"
    "MBohn<XpWTJ%E=kzk9p3RSx(~FOuq|NNCO_s{`3^!B0b<%<pnkvv=57Hnjd#a{@jkMw;NiV_<yubmrBpbzWwiH2K#1NRixYw&3gi`bHR7at5rw-8MTQws#(3"
    "&6I$wNMqoQ)}3D0cHc<Yi^euldwOx$k)wML6eV5l=J{7QHb7}DkFngW$jv!na!79KnOMtR12xJ|vJjds(bgwaVThUs)8loj=%#ND`D2!4m!MylcL`LP&^VJ;"
    "Pf`A(pCU1yLYS$|qGY)arK)1JfGtp}M}L$6gyWnnzA+5nh9C*uI3-Al#0_85IG`lfD!>T@44hORYaGpTWY_;1X<}3LXj?scu5NVTfW=tuy>V>aZUTQRBi!FO"
    "5ZpEqx=y~gG+*lSJB&>AEz6oAUBbree}-W@eAll8RpG-QOGiNLLt&P#aLN_JI5rjFU3L|yb^1Y<rdA|+7^fe>;@=Ep$QA$j)rH-_J=pS|+_S*8yNPcTPOD^o"
    "+ulQM!f<Y92|Lo;f&VO9bnJ%Qk*ENxhZNepq8(vliWCU@%(WI^>Fm`r-9wT11tV`R1sX_zF+uB6q#TNJ6?|gPjGETnT-AQO^!%XEc6Qzt(qRmyA<AswZu}#L"
    "(BW;KZ?<%8@LZ5KEyo*t35spek|!|VUdR7vutQ7X>?kuxbdmM&00~E<MEs}2i~FR5v$XojS$njn3~!@e%gCRosEjzMl#!`BN!%6SY!XP-z-YD>GE5$-^_(|S"
    "2$5nFVD`K9X4LZP^}AU25dk8!DAf6`&u#go<{7ytMAr*Y02yZUm7^Ehe9CisHvwfMT*+6ZZI=CE(33!`xH)i^ksR!=qTlGla8y-qETjz`94jflFJNAfgG<Q$"
    ")7~#uG{x897!LqR%<ydpZkvw`BCgjw9`=JA(;nTx>ldx?iKE{OGb@0$LNYQi7X(EYjlh!z72q84a}9t_$>f7%{f5DVDnr?b2+53+C&!4B876&&&@Gur=yM>!"
    "+s$qGk2&u#;zVgLM{f*;#fGRo1&JHQ$0-sld}g-RZr$far8b#URIvuELDZYr7udE|+P`+T<Q#7RIhxcv)+xcjR|Q%3|E^ruA%NBjno}tAxgBU{Aeod;YG!eY"
    ";lF}a%;<hjt|QE3Y|jW<(;jBS8WKX+ViA`1kEIe_N`;88V~uAjE4xm3=iM!8B6gf;_HVf`vsEIfTIyr*IB|(sMgpp_T-q94zF^76iHLTr4(Y)H^5(*s;4s2S"
    "!9QZWTfaJ=u7+Gphpm(sh0d9xVhMMu4B1`mn<ByU=!M^%O_5VCSeB;GEpL^4^_;5RW@5d@hW`$Ahlm?-0%Oj+U1jxIy39LS&qqZKY#N*l!x9+JKTUKc8BlfP"
    "FBJ935^_!q3FTzy&)51P?ng6%rSMVOpc$a494+N<8HfWwal=q-YqJ4U)2Nq+7(4$;pLZ&ZL*TTMV+HzaU8#R7rN;UWZ%%q;8TAxx3lmQR(Kyg@wB{cMj?!_z"
    "iCRBDW!fo9F?UmP{e0;Gefr62tmT9%!M)W??3<z{zjNa??c=CQ@t~+i0)l0a_h@6ZOE8emy>PS*(Q+YwHFrxqjg5Y58*i*0x%I}s)1S16Bj`vZsdv-*3(j18"
    "E?}~#rM+&0dWh2k^={!Hd~ah-X2e5+x$1Rx5>Bvr%ZQ|kNFsUm{@0yhEm`u^@vVe3=>wbiX7Ow14#3krx(4{nQ1KVN6_0nsvC3%r^CUXu=^XDAet?3C#iJPt"
    "+X%Z*w%Y4jl(PI_m!g0GBUbE%dMR_vyW5H_2=aNE4Kwk}7E+JMn3l$B9?mBx-Y0}DNbbktRcF&sX-<eW<5GTb-n<uk^M^}DD`!o&EOR)YD}P%v<u|vCCc(95"
    "<f&`nLf5hDot9RTuUvZ3X|+ckyse}g1Pi8lap31fCXLvuKrkN{9Ec2zAkWCPAb;|0F2Lq|%1$u=GE_slviKP1!r&y$1<bH;Mh*&`>DW{kC0jFsC=}4C75#xy"
    "+X8CLhCygl$Nq7m0156%+WWi$-C-GZM5}?68xlp*3Ap;}hh^eTVc@0w4|!mSn28Tc5L%q=<&gjhl~JH)Z$_MVcYHKX6;cR3D>vwaFWfg&2eckgQoSMEsD*bb"
    "N;*I=NhP=J*~MR!{i7M`>@=PO5$==$|1~YSnw6^IwQtcnmp2&H?deNzcu`lvKTU6+=<$0~7vPfLY!B1Am+kqOTT5{4BxWfB$NPv4EoiTS7`}QB*`NnFpO)-v"
    "+FQza8<;;&-lVQk=x(~d;k!~%wNA<mP{&F^Mc7B!k7R)YOOF@y`78y)?jV2m{0t+iRl?>|Y5J)xj>DLQcGzzb21>d3l~1$#%D(f$@h8$<(U6HrSqkN?ujnJ-"
    "jmnT>Jurs<bMPkqrUb>6jPQC4OY&MiuVj*PmG6u7<0h*165;r&Z;S71ArNz&5BEsT+M&jH9jm&fFtIJOknb7+B7RNSJtc^N45g;^X~{hqTD-_)Ed$*{v#Yl0"
    "nnq<v5N~)%cI3~eIwj6zQ@+^}FY5pILOo|2cq?n@dT<S;mnm6N(R+f9uuB9*0#P!EP1I>Fm0(pPv14yQl<XD7#*E5{^4H*h%h6yQy1)*4zmz5(mhZ#Hk#4-s"
    "D%YE!Br;}z1M1B^7#?IWQ2tK$cwz2H42Oi?&sdu6_dw-EkL2f=6AfpNU<Gx-t`{Wxm*4S=by&HYX%WbF%3m**gDEF;Irs<gM`183KXR06b6thhYGrtdpi((i"
    "1k&eLI|L0l6hqjJ#*4!F6XDKPUp2+G1Dp*uA0W$)?T^~6NOZ}Q7t3bjmiD3m?7hi}Y4yW{_`fZCbSEXWK_Nk03c>QrDg|hF&K}`X&FE`^dwyX%1Q%8cyXI9C"
    "k`JOHE|eJcaYj-Cf{DMM)k2;`6&?g4!0i^#xB6ZB{#mO+{&d6}F0x+VPZ{@B#pKvOgSwH1&pH-guRt5wd0}nTBVxTx=hrSD!6S^Cr;IFGewA7ThoCAx-h!A_"
    "3Zr~dWvI93YQd{n)Q$~H=4)5ir;BL#;?aE9$jVWu34uiLA4I}()^gq%Cua{vrG6k$+Y+CLUI8xB`|;8t^68!867HNie(8Y=fT*s-oA)!uxzsu%jrroaMenN6"
    "V~-5Z|1j0Op`PT)M(_QcneS^&>x6@B?+}(pi6UY<->zhQx^Q(x2uS|R$WJ$QuLBvn^TF2CED)LS3PpCpe2|JxebL%-37(X!4ET-<3!%>#z^hR3HDvltP=*ym"
    "xa72}>7P|RqHCL7_1CbxQ~M}68YG3=n~l}~j{C3snoq5qu!mZDDNGd+zmelN`rP^KILdwPAzjinf<9;8dZ`LNGAEcUk^pSr&!g2GIFag-X<X=4Y5|M@Ge}62"
    "5DcXX38rz{F2Pd4C%s4}Um0x#*$r);R=nxij?y?^dZ$dKuX2rGUst&HR9cQ{%uwa@B$_t)k(Yp@8%bG$8Lsy6(7FhF=!#*1pr~<={(zpWlcetE&rKq!po!5G"
    "p%(m)>5Ypq#1kNV-Ql@*V2E)-l#kdY)<A9lWtRc8sq!Cg5Md#9O0wUEG*$pAYKNWv@MHS=tNbGa*gp`^VQC`KNSpnnbjk{Cf0V3e`TjPq1oW)xzkw1~4u}7t"
    "9<z%v7^jMXUw|dH>6m8(>U%atp-6G-cS+h`tVEjti7ktj(whl)Fef)I13ouiD8{jysluG-WIk$9))74a-Wm!{nrWO2MGu*A$!EgSo(K--dgbep=#gPGE}%>-"
    "!L!j^D&NSvUG9dnfq5{qWACDss6aIFkG<xs7VeyfF_soag1%Re)mBeMc$&D!)dXIv6k|+oTcY95Mi{16C(C~)Ht9!O8^v)f5DL&3l*~ULl3_!01Pk(4s2@x#"
    "SE9l4>I}c=+Q!+|S49ml?4E>J)}6KzwFx1+%)7IjS>JxYR`JHEYKU&-b!XtL%5$1&y$!9@f=|}ZtHnoiLr_(Mwt1TEi<g+_ygaVZfqhJlMIF1c<<_yu7gwB#"
    "1&Gs)Kd+#8%IznxXauS8RWi+unYTQZsnvGY-mL|j$gZr#TzT&BBkK7A>2*~hq|ArI#}}WC{ORaSWJa({%1otP#NGVL3v|U6)DE>F_N!AtL0zLj!SbL_b&;K;"
    "C2)0S^p(MQ<}a2N5ixV{e_E@*9IYE#Q8a?4lYAb^Vrrc$6;#xiZVf9;wHQ?UM(ZuD&S;D-PKx?ROE@ho01WM_YZl8x$H59XK6RZT698dV^(sQHgliZ7>Bxil"
    "p+$qgFaAtTV9`EPOL7_vxk0z+@BTY`hRHsltudh>NGgBV!l=fb7R2XsNKce@qmEx2lYj=}K&Y_I`8&K}Iu|U<55B>9%9)ourYi%3!J!*eI)Yj=+-DYQT?RDb"
    "fot0vw`Lw6rF}41MS{PxIg_pgog85cM>AsLbcj;hw%<V%_hx_rsB2#)2zeJ9=TgnR**jX59@m3GR*Mbwi_JO3*~i<lZ$1z^3Cym$r8RpS!gN1W5qEkUeG){z"
    "LTu6e5l?y&gxVrPBx#E#IT9<t%xFk^&i%NLEhhTA#^1!0P~R!g%Fa|lz#cvSr}Dx@TD%tog*{<;E|m+4@8`6u4~NI#-Z=%yK%!{+PBv`oqI6TmTnXD-5|btU"
    "#M-u88#Euv1Z(cLan?3y_lJ@`{n;L({jn@<e8yD)C_h4u9RH@pJXV8%@+g<Gg6;&=Z>y+Uv2-Kxg{G=@C?KjHGcCips*+ih7X3eg5I?-bA+Yumqx<^8H7zH?"
    ";k;kdm7+G5cA6R;oQsOF-Ft&27b10d<1v<~?ukIK?n?&YG)e^F^I&BN&QLV@@Cr~&IdKUr@)Dby+L59XdYh>VzbTw3&qixYXK#kh<kjvH>;lNOj9jq%)&a%^"
    "a(*LU6xBcg=O+QpM-1w5=s()u9Khv<c`ccJ+w(5iVC25Hsq{`*-#gAp*y50dI~#wn3R7s*bG%?9$Gw!8rDG*rCN}+{_V!fkxohy2=XU%B^@rvim(7pWk+R8D"
    "MxR#UE#oN`($eDDgzRBoyln>zc(OC@76iXG(x(}MI4O|A=_=}xk*D^wMY)qDrt;KXP3v*4+~Q38vMogZODZ}N#7~$TJ+0&)Pi#*6j!b9xNX=)r%5p1axu0P;"
    "oR*b1n&GwDDE99?eh{!i%4%ja`)577OPsbiECPpJx{S;KZSLf8=|<}5@DA;4?R^a*yJf6b?1Q2w)K_R{rQM$#^XHFJvI^fnRUEzJ_=JFl{yhB1I}%T66h~$*"
    "(-G^^_|8@(kj-K!zwH|9JgeGV+gHPY7M}<IexLl2_tF|)=*2cPCivd2foGD}M)d~McQ}5>iPJA@pkl-33bygo*doL2tz#;vu-~6q$C)!mEsF|X&Di4-B$2be"
    "44r^kEm9bt=<2Og1;ej;^ogW_UtSG+>E~x@yJPQ2PGL+IY^wN&1Lh9PJuC8@UB;280GcP;dkYR3Ob_89>PfZ_pN^%8&k<FCEjPG7I3KxA2=7+X9g$?F!u&Dc"
    "w5$HnT?%y0D3e3h2m{1yI0I?PfZ9$;t@#W8t&*WLS2hsO!PRWCd2iLWfG5O{6o|sAof%`Vl)?oLsOLN+G2R0sJ=NcpsZYRbkOvl=spaBVX36;y!>qu~&BLp4"
    "&Ig7dN$m4b$d9Q$QvW18sOilt7oqa*)fMuKw*{x?3V9ROA*&f|P&Q3mRtO|{WVYH<?g%E|ChOA|bQ>Qs&OpMIW7F16ynA}s0J5BzyN%*Gv#&HyR&2UbL1AOb"
    "ub{#LvHW=erMz)H0m$O`TtnNOqOiUOJZOWpc!A4p>cv7+xLPZ-0ADTFTLFRQFSur7TY6o(z0t=5w^f>{q?<{TGwthhp9L?+A3Xs%*z$6-=(k(P=jJfHbOvYX"
    "9>^xLL|Xqr^+zuSPVmk04Jm+oqk3XI;LF)guUT`&f)<%`mfsY21#03Z{{E5b{so?3q`>AEj-rwLW<1m~iRn$bKnL=AfHcRvkd*9;k{Va^z9fn`iAr?;b2>lP"
    "Xxd9BQ%;V}cp-~On3)~A(4FM+_0(<{D``4_kRowv7)6;Xyq3gw!$;i)g%B;5jyN#&-$M9D(TiXe8Tn6FJwiO)`eij&#QfXs0+(cM;~*&j#;xAuLk*-&ago1J"
    "I2!7P4tsakX`Xegn|=9OYStO|kV~llIx4C??(IHJnZ`s0kHvtwO8K{Nu9rb_t(h*pPqB1IO|{jaVd9Nv2BG!WV<}k$vTSZ^hCjp#GLH_D0@`CE9x_bYU>$MM"
    "w+qq*1}Pce!I(ym4!DmAj0P695jEO6@uNtm7&V;%@O%$a$=cy1Q^5nv=w6psA$dI1^B=4hR-*jITWr2JLXG%6h&hK*D4<`7Ncz%4g?0a;V8uV$NC(zWripN|"
    "@?MHD?K{u_-p5d6F{*JQ4`zNZ!KlfE%R&Wu^V)KrOSTZdBznwdxV(hD<4pnkJsy?#+dt-D)BP^hGA5I2wh584h3=W<MMQ())HtJgL7!!_>hO0{832wl$dN1&"
    "ZHfIl$&M_C%2+XHXTX1+t%}Wb>0cVY*8F)v`T!mUojyC-%tNg{Te51?7z?|g=L<;*=ce}fq0lE(eE9ZnVGCw-Q;e53;d(ao{f!fU(YNjBn%y}>YS)vsL6^oQ"
    "MX)p@v1BMSU^pI0I?}p)%fq|P-u|}SOJz=r1R#^}!JsDwE?9Jj`j~NtfRhhFZ~9xUh6<uG@TbR%c{l=FBuGr%&B+fWl+|z48!eZ}Y&(6Ia16>~ertg*%>z7^"
    "rP*&-u~eWv<UI5KpSQc{PTJIX-S56YH*V(mH)`R|o3_q{U50bLT}EHL%qN_p9+X&-ukFWlE&jEt@~|d16Db2XNqW4J{tEHwsZ~b0a!p;-pFV4UhBYN58AJ)m"
    "pZ>u@BV{7ED8RHNqbN{(33*#}aX75P8X<V|cV5osaW`|i|MO{MG0=@TuZBh%*94&TIvI|_+{fwg71cPf!0R_B(=?@f$Huml)^r2kZJoq*IYl}TDZbGcWS9z)"
    "VwfAheI!(clu&i^M3dU~G7)6&0y_hxxv3{L6CbmkOCg>wcSU$@k>aSKe7(mxG7EV5y}W}c+UsxaYqXpf#Am-{*D*Fi592xp5%MSzrl2!}2>lt)$UgnN6ff>~"
    "-+on~`#wi4|1S2w?H^g=K2pB`^NEHP$bPSP!lO|L;08N&j#mPiA}#bm5uh!9-*+F_IN>$t;b^o8G7I$B&l;*q!&@&Lw92k^9Vi^o;F(V0CbIOfDRI(}Z)RtK"
    "0UuOoKK%tJ>D=*(gdbPyru#356xO_w8y`IMl(igYEF%J{2EeDk{xW|H@POPBiCT<zvGe1sJi#1tPy$z*aX~OXMB&ad;0&QUhyr?^R4Q;h2Wbqff9BqI^}3Jt"
    "#THUBLz<A)SJTGbMM`%bqdXo3qTyK9w!eQ&RJ8DuFkTgLqt--9k7^x7_P-=oG6=>0C|<rS{Y|7TN)o3B(*EH)@Uu&g&~raBHCI2@s!@TY*N6`|7Nb1~*My}Y"
    "dh$Zb@R6Jj9T~V)>3!qBfKHx;E1LcExBelCGb<2TRn;p0+Lq}?bTWCJOd$vQ$v3_@3I9)VS_mh$;pJ{uiM128gh`(pJKO#Ln&hdLrlua-v(_`hU=Duz1ZUtV"
    ";M@2*w=WU0N?zFWQ%Es}Pt*Ihdzr%yCW_IFQx*Om%@}7YhN;5v=C&hV-HP3z-Mldbv6`dSr??iR{)~~^;~RI|1S-=?8pDY(i>6f*TiFkRlrrP}h*>HKrJw|0"
    "!Z*nAmqmsEuK3C5=s#@0Sb$bch8sHH5Vb8Gtg+`xgkwWNm@y{f$OzZ9Q?{o8<p%MRhmpYNqi|rQvN_zrzYt8~ntuG?oj?Hv>NUun=3hO35sv*GS;QMAm@=Ut"
    "QPW`!;8AgpPYDqCIQ1y_41e%Bn=z>C#ai;y_Q@i7^E^>IvV4oiG9<R<^ceKms#%YNM@P3&{n#|AiC0DPu_Dl6IP=K&ae`Q#V%LYqx2FA9nD!d%$%79m<GL61"
    "wO(ss|Jx<!N*=P=TEnb8o*62AJ^^}&*cw6OlftF9Pxfn(@mBPGH&q=53H4El&AOP7$SvB09Ixl1s7I-wOjH!uGa0=b-T#`vrQ{0Vrr(fXOF|@=opI4SV`l}5"
    "CE(!$^NGs!)Wgc_;FosQb)DgtUNvC|cr0sG90v_xj&tjq2k6C4m0ATDsKkVHtLd$x+*hwGz+zslFgqh+$k&H*$Ik;WBLzQ5vF+IG8rgV()~@%IIUcR)o%3@`"
    "H|*+0wqPa9Bttuyt|kPzbxZTPnGMBMBLB*>Y->fi%F^-{uSUfs^lu*<BE*3@2~RHbKKR+FrO8)iB9*A(hF_Nzq-)2IHNVw}*Wz2wf%e^82cG)QY|)yHIk*N?"
    "`Y2?^ul~xAN@SnKNB#498j@jbuDp46v%*^A!aP?0u<^#^oW-wQW1hZQvNdYDjP$4ANVC;tWjW5la}RyhzewtJ?bM(Jz^_}Gb&cOe+`B!h5E$xtV0i;&l2b?n"
    "9-;i4eY_%6gB=N24d)JL*)`M7eY9fR%EHDhE6s`bXv6$A0-S3n`9ggI@XYZXQjh67?J<|heGfWdtcHA1V6{Hc?;nB!tstZL+}ZQk3fmO>r*ZoeGuNZ?Lqu5N"
    "sdHT%l&QwBncr5@tp5rZktd)t@|)T(r77J|JV_U=$iMa4_U*;1?$hl?lky;iS+hy>sbG~DaHaNMvUI$|K`9CK-OD3uVjiu8HovGFfhH6m4MAZ-n->;;#Z9E$"
    "O-i?J?(u7jI%24F-hey>Z~2)#$A`0_lM7Juf>)Iqqc1f5+^-8eR!pLgs39dWD-@q@XJ<avxm1l+HB4i*S<E8?|35b}puV+ul3M!dAzIrzVGD`E@id-4r7)s1"
    "%C<C_C!XIl)!Uz_os_?We1QFTi88ZFr3F2{y+ZCD4s{Oz&wn8{K&RV3m??zXBAl~W?VWZmfUAIB6DG0a<n`2wEM&@xxVM+zAI`b3j1GFzge<IL+)QIPxzoE<"
    "<AzB{t-l2^9(=D*S^I53Noi&p>~i8KFJF5!d{bu&R?;@V6sWn!qscun?rRBXHBwiJh#|GE_A=V4{@0#6{{Q&GB!7C->61c>8@jj{oD2Tie35FBRs&z~*Mfyh"
    "qh7sCuVQA7!1xlxQRT65GU0|abwMB!hW<`7=xu?HT*>5?zlr9STNjCwo>KFkrWE~hV$g>0>7tzOk28YQ7KI;?Nz_{7HYQPlsuj#UQHJUSp^Koxc=f6Rbg3{n"
    "45_Qrvh7Tn>f%!H1rNH8X%p$%Uk)fqFPMjY07=^;yzXt3^++?&MGtw-g-d0YA2u=FYmlS`tl*qxZhko_ezD7kzzZCl&q)Sp7eFC}Ryt(rE5x5-*SY~1rJL3h"
    "k?lG84c{!`1L>N7qDehLDD$1y(l)E3xzCX#u2xd;9+1s1E-D|?@li`SuvT+~ci0lYPN@M99Y{TG=YeR?%DvC(Y=8M8{EOso#8Om$201xRxR|3gxZT2`bp89+"
    "-{HBlZI>{TW(WtJB_$H0S3enqrK2vl#|S-INI5TT8QqvX%o(H6EHPLJ_I0_8<M+*|XU{d`+i%IRgu?j&P*EdWiRX-miAMm<0u=i5TIGL3-(3ZJbs)xpHqp5y"
    "SiYp=9AooQ`jv~GLLqU~pK+c+Ezm}=C)oe|bqdm;5RdsMgfn{8AYzijFd<RShG#x3(4Mm{v-I4&gUSQvSs_9$iskE@;~q+C*)F>EP+K6*3=*A17)R$=Wo1ds"
    "dJ8FS;in2jdEgjYQy7`f^HlbMs0{zZq^;1i{f*b|zC&<POB}ixGuz!aj`H_K1)Zn|y~SoCFJH=~5xj6CD{ArY9j<bd)&7Q1HG?%oUzF$}3?i{{pMa?Or=0Tl"
    "H3ikpDA~a+6{~K637nMLebhmhE#ZQ)Y6o%*v6bv<R_%Wkbr_MOspt2ZHx!s}t1^H>!@xG_o4l2>IR1P+%of)|iX`a`SmC-tDcUc3*a?LEP;M-gh6Q~@>D8mD"
    "VrgeNJQhJLB;MOzg*|jmouc{M5fNoF)1pIJw9o*wm2-Icm8Wm{f)t)p{-)FJs*}d!*n@d&H;4623ohVH%xLaCSKR@*2-*IjdIN9BApM!mq?1^}D}W%O((QEC"
    "(~70u8h5t_WLKuJ*5DWu^BEdB9_Ad#2VFH8bC}_g>T4?T4^X_%8|i-;2&`nboo{cuzx7O>l(3I@qhNtULAH4}tG9PiZG%n(#QF$yt5zh6kJQAS9=?rL2(o9c"
    "6us7OFI<LDSM%)uOo~2NV7FHnpK=buwd4-a!r_1%#Mb7C-5NWi?J2b4A^Ds&WNzVV@KG_?4yc$*Dknwp6QP)_8$v^wcG+b<Q+>xvNDIUOr`<kmftGsm;7aF-"
    "cAhEi5fw|kAS)?!CF*4Q3Yc>%xBdWI6|6Py^+z(MDPMV~;lKEy<5Ia_*|7#jOMZjHQ&7;?U&8tY;uNoQ40x4VdTX{S8i8G6w|zOOE|>P05jemm#$(HDY3|rc"
    "n4?~6#!6u6of#-N2DstA!lIjQuQ=M^yPxs5;+_`4E)yTIPs0&$OAn<jao%C+3WR>q_$O@J&x_jSt{1xO!{$5?Pi5o*$Baj~W#>9>v^%E^EQPE!A!U=yYs(`("
    ";^#oK*@u=+%!Zc*&HR5p6=m9HihCO?V?o%qM|H0^cbNPIGhiAdn$>eY>SvHli>E=F7uB9q09d#5k-jIrvDgEI0{c5s!4T3(IdgB8Qc=(Zsh%H1Z+*4@?q-@`"
    "vkfS_WL;yu<tgn$%R)><7?wW{GzB3A1d0(C5+BL+vYI$^cpNv-*!hx*)nwtC$fol)*!F|b$wT||3e;`DJMRN|I<PGFc(~kj-&`9N@t7Ir^?G@taMSfH@|Lcx"
    "lMZl2;^@FNW+O?5;Ctp3!JTY((sGq%4DIp>l(IJ3-H4;4f_?1#(A0nT4D@^6=LxU&Cw+&5slF{%DOn7j3iIJxVKLBDbipSAcb`Unxr||d{=$}`r(w5U$*N+E"
    "cDqzCV>^h#l4{i4S&<BNCa?bq0Pdaa`8%}(tN|y713mf+d{k<!e2)79HF?V@3uyC^(R$F4I4KgVow1N&AN%9ZsZWK-thA@B>%^iLx6q2j4S&BAhBIWAk=eBu"
    "Xy9=y>~8JDBqAy->#=hnx_~7I_WsFo(IjxB6n%-YVaz{eNK%#1NDHhqa1r`i#_=_jeKiY;*g3)JV;<t@k1KEYbYcF?_H#ML8Z%j~c7={u>Nhe6NK|@?ZkSiT"
    "5@C&AwbNm(NOXs#-$>3#i1E+coh@LLL&WmI8hr^BEgdt{RGmLtpNFBT&64<e$*OvYf#V$8SA~0=ojr3q+aHe^<JjbY#RMMygIao#`E$vRvj!@=Ow$Rt10qOg"
    "^&t3PZnXBey6IiB^QhUBq)T(G{3-3!d{afhOdBsEIZk}nB=hpP`3ry`wvE>9KIdY~{fs@OlVH^(J;YLZa+aU7t7!y1wUYhjGPm+^+JM|~b{^<zjWPwg9}2Z>"
    "Q}aXeP<g?~o7hK@k)}p=^NZYp*1195QGszRn!Awz`>0bbA$-~uSpF7{WSei*t=8x*I+yi+095&IUqku1iS^$4-Yub`QeVy=+>G~j%|1`93mn@gyZ7&Whubr("
    "nKl<J!E{9)?&1S$AF~K2Z;q-$ctKpPWTK<=-u#o}fk@u%sPJf(VgrTT35}-mC-Skt^4eae1}9Zd2M;2H7nB*C;Q+R(gXdXcOb=@l!(`$?YVbMg3Aj10=pL@Z"
    "Aps90;iAxzDn}=FEV9md^Z;Mrlz1GEU^gxXImX81rD`A#=T-d1Op0VuQk|6Hf1W~LfP=nyQM<ydAYn3-UKy4h;mZ;1ZOsTkfi!zn{6MhyIa+Pj!*e}aHQ;B7"
    "y4unFpxJ>wXjU-DAc4i1n0o6Bv#)2?Gph_RJ8--#UP&$Bpo?_z8u_ME%+Xv+Ea^mZZbCmuw)A_Y%i-*?O$Ii0@L2&R_XXNm%h0U%(k}A^a|AWaJun(L2)N&q"
    "{_!@zcI3a9GtqTxK1yix%TEYX@A%%EV@r(maI94VK=kS<xDHE)-ym;q85t^dR<d~To`{0IJq_O^8xZ~vh5X=S)4bDn=Pso4Mvm@?k2Ugg>~@`VHtX6ZFMDd!"
    "`VdAgoIZ4IA{Angj+2z9<H^o@I)tBG)&CtxhImB;X_IogFkex9|DQ;EcIXNxp|AgK!T$5YgqDRE_9TWc-ssI^%aOaz1I_lRX}JTLrIZdzWm2L>F>OF+*2W~!"
    "Sgwo~3$zYriG@kK{OGYj&G485lb6@uXmp)*J`VQ>AoqB_fn0S48OuWKqS`qhH6$_+rMSXR?XOY6gZ65#ZqRf8Ll!k8^TEFZ-hh`zOwktq)qy)yKieR!{pg@m"
    "Av9`xWwLIqz$=1YKqn;8+;|=9d|lgTohT@eK-}xgco1i|IwAMS`ca=gr2jt%l#Cwk`=jN&0UN<-3Ik_cs05lL^NdLT4v_Z)bM|ZRXfYQRmbBx#ycyoOyVWwx"
    "pAFj=2G>Sjr>`JrT9t6kxuKjW<3on4^a??&W}YJwPpf|Qv|a=)&*WV1hdpP)fe1nnISER%vk90n#u|e6<yaZjb*wl}cVY&IEzHR~UWlM#{5PRa#a3O}88n$x"
    "IOy?ips8P#34WJnYQ=5TKT@bl1+d}7L1g5~xddEr>bgU^k)r##c}qR@B+(l3gc4dMdhmtGsum+s&?W}q0G6jT3*Th3O<h<IC~<UIrrFTP5c8t-+wcA~LGtp^"
    "Lcmk$IELK>!?S7b{qyj)pb+l)BQZsm-5g+B0F3PoYRIbGE-VoXB-pNC+e`Z+RE6-{5XtP*S+fYEGU%1){6)Oms%B;8D@50*NrBaXySG$}!%jKS4Q%eY26NOO"
    "TiSI#cGU_VduV~EJ8k3c^gN0B!k;(nT5(l5jIto3pfk{(Y<Y#<3V;wxBC%@^XxM?m1cO<VS@WVh4Zf7&fT*2(hQBp^i*LDeRmGt_C!8$s{xDkIga|D9SOgm^"
    "O@q!Ut4v&h%4j;6de+VF^_%D05Q%XIClU+7$`+h<DCH$fpG)Z8MOZLFDel!(Xz@Y!@k_rZQ{R>!DM*Kmb~IU*C)MqX1{i$TKLl9HmAMuBIdUT|12;Uk_a(<Z"
    "{^`0TA~FqfX<W9Du7F1}LoO?OsH{y+t>n>Ds2#iAV(8l+mqME<XM&5OLdV*G%J%GA{cUlB+>BLTZDBUS?F=XDEaJKY%|UTse^NX$e~`t%GDN2H2buCvS{0q2"
    "3b>Hk_eFo+3lc3EHTW9k_dmvcP#KA9dz<H{jv2ux?-Z!4^vzkL5qc1NCe2|OQ=#(q-Lf2?Sz}ZE)YTBVBIZLsuT;7an2!8gXIvBS^u-B=UR*)W-AC9SR?q6^"
    "=WcC8>a$k~ihYHwai^MQ_sN+hf5|u0PO1cR$s9XjQRqc2Lwo?UJbD&fPLPg-UKHy&M1Q|LTf)1X+dqvMGC85vB=aDSWJpqOj3Copoo74hpX{*?I5g)uG*cnb"
    "`j5w(LdY{2tc1?xrgU<*Uy1!<ZcSf$)p296*-bXbL)b*jIe^gVY6exOYt8i1<CERSkFyi0Wo(?YNcG+t9Eg2r5SP#x3~_d-Cc+RIKlqa&Dkw)*6WuJ-3)9r%"
    "FiH-At7B189mQP5DHJ7KBQ3Dt|DtwOL@~!g0ScKRUovjc<+mL!&bHO_#<$=t&On{>#cIGja0ZsA;hYoMG_og$u^O=-{Js&w;WQ4E<_I;HCF-t(?IPk?3R3)O"
    "{XFydCI%~T5Q8JsWBH`?x%G7MKflo~7S+M^sxJ;usL_#<&7m9-ad1?`5TrMqTvWr(3!Th_BpQ~<81(<FYeEzw*YgJa<p6a9P%x)&*c@!EuQo14tFJ)0?Z<NR"
    "D}Yr9ABXCtP-VS-DEI>{-54$yzKqg7coTTX@PoJLn=(+o<Y7l41oYo#hAK-b$j2bdjVTH3Hdwm6S9yrlcrQ1?cc`7qe1QcSdLUy7a3>vCk8XoRQ%x6a7sSPc"
    "pbS?RYAV_Ozc3bN*y{qxQMS#<YS{<BYtbKpAml@bHWfS70vyimrt2WFci`??QQACiuGKn^J;yX3P}bgU1x7MQSRgoGmU=1WF$w8qX_UpbeT|$%Ute6s&q{%7"
    "PD?E-p6T(%SErMoNkhb|YfpZZn{wp>p7GWb<A+vxtxDrKi;sm9yg$}Kt;7%Ul3R>TAlk)yCvYt0X`G#gs+%xzo%okyko-JoQ+4Zq6dyT~{FeSKf+eA(^Cf*o"
    "f9;<6d{Xy1ZDfJ=2s?ZKzsxV^4%rx*;maYAh@dvlMyjKSm!=kJGgh;epC|u;rS>)z?~d}{*ahZTfbx5V*%UMmVek{=Zqz`w`z-h2EiWg=)#FjB#W<{>kDDkt"
    "zkEN{lzNQedYx&IuG=Z14_+_h*%6p9&g<&d?m){`DzUn%raO{5`Tli|?mC?DnNjXcBKJyEW0}g&TW$`pP@Y+y<M<b|?)_XZ2Y)N$yGV3NpJ`5QU5sBq;d38Q"
    "Hv4&AOy^Eh?Sru$olVZ5KH}XnYmJ}uLs7JssSYfm2uwa5l(T#AK1?KSf_xWZT+AU7*d~)%vUYoyvzAI(Q+OQVlDdD%8zspfrtLL2V9q=3deBC8Qa=twOr8w;"
    "RK%Q1D_|vigVmdTX$TX+76eR{rZ-zga%-2)?^nFit7mSkpMpEV;yAN)7Zb@~qT`YuvBz0OM@57z@jckQE?x0D4x9mhOQnA9p6Z1u*VudDjr0J1SXPV@LImdb"
    "88u*%EHiGnu|Rf_*8}u<<k?eQ;(5!>jFrVp^Dq>-Y)4wzK=AgsoI?Ed)dcxz(y%+RLy7w}dT6{HK1UqX7~|fR8$vTbmLK}LvyLV+S0TO0x52lsHi*gn8HLRk"
    "!k*-lEus7u5ZQPbTU8rGJFXD8-wlp0YS|1xv;WfP-=|C5ZM-|5NnwWY=&;S2DBzi*MTsJ-yrwG-A|t*Ouxw59!1<&|)8W$&X^-3&E_r@4WbxABni^Y$*A?ZE"
    "*qmds>OkzdhB#30-@&*VoMbvjKWN^Ms8xC<I?wMvr2=YhXsIl6xC*2cAe@OL>JtL@rlhOt7BB$>D0d*^NNb|aLVg3*XR*hJM1IZactxSdx?49!m1RyIe|I-k"
    "<hNvQ@@$}*tL`bmB=(bf39BhFKCG0Kj#1j=)NlbJ5!@TcqSWT|QU3R>BYR7~<izbmGy4*CYxy&|lKY8g+Wm~yIxp}i+2mBu9J{LPKpemAXw-kr;7*fS9Pe{C"
    "F;G=KS#%pV0e2#DglF5_y+KLBgIN=vJXx9^xP~OkKysT6E}=YjtaYkD)aEp~+$-^m#r;{M`D=}b=xlJ_w{wI0xz$81j9#`&zZ&PT9LHz)=I$ID?|YNr{gz``"
    "qZJV2PX-nXIS8i0Oq?d>7u*id+p;oRNN*jnerJA85%Z9|D0O=y^mrlccpYwK|31G5l9oidcXU`#;smK3_V^f6TFbY-C;IJyIn?;!PKytlh>p*!t%J_s1f=%8"
    "-HA0~oy>pvch54dLRcA-JnHn8zSue^oll%^C&Ab8DT9pm%VF~=E}A$_{8jTb7gSN2&}_Y3o}^SI$RZ@*L1N~&VF96h`MkyJCjB)`@aoPS%~j>LUaG>=y(baN"
    "M<p1al)ZMqfgf#Ubp@$_%V|xre8Lj>|Bh1vS@mXn>b~&dk;&bye|K?XCtb7I6<>K{OV3|G-E=KmN(6&>b`2y#QK)Lh1~_Xa0mby7yk&1v><GBeElV?cEhf#5"
    "yQp!heAnW!M23jIF@A4d*oV<js6`+@*}Fn%mNB-YjP;K}kV%B!*=@%Wd+TU#Aq!_iT99MdWN@*^l3$3X3+gvkHAFkA80)NEWeBud^x80yV2`E7Ilf!Kar_t@"
    "Jg}0l%vz|Q<K|;^URmr)FM9t%vFpSW!-lItzb<Z`smRM#hlJZX(G1k{2DUZM%Y}wI+Ss6XdK}pvknrHI4w(wVC~ofOOGtNhWYKvUV|U^LPhd+_Il>-O>3l>?"
    "3tNMJron#qkZ_`{f}9#7g+Jc|YdPsc81Dj1Xk`lL>-1Td1eQ`tLF65tD-kY7dy>Myrb&SQ&<}k|Mc}+yQp9=IUWQ9ks9dtTPc*!=^;A<~2!iEB(8K(9?><gR"
    "$QGsgnd<VX-|u^z$1{tXVK_*;|8^rXGNdb~GL|pyg#q1>-!tvJ)B-t3NpYa6gDua?@m@r?<N>gvQoAGVWvH24$?2cnARY(R7UctO@ksmyZyiZF9wlEN4po<W"
    "BCsG41}J*bsu6F!7H8Zuhf>&ZnS5nMV(iSpxz*6j*rS#1PAJo|^>vdv3Et)U>&82}NGqGvkfN1)!0+o>ri)f~$54<=MG)o#aECfUUSp6%k5XKz$8L1A$_1a_"
    "%qy*`7NW&nMHATqxH-<BuMHOJ?@r#7V8r~q?USAVuMO8X(_J&NFLy7>&EGd3O86&~GFeU1D9GX4>2PFJt1_u=|D!2_BH|-+X@)-&TtAIln9`5}e;P;R8mw5}"
    "_zh?%v(`BuCMF3OMN6k7WKw(h17l#zL^T3)>l3|_<aZp$WZQ`wl6X$UAcx=LRMl&M>CU{^ap475%h0?sow-&^+E`Q#JBotZ%FI&??6l7BTG%JP3S#MDig__8"
    "XOC95#zSgURW#bO)%b`LbuN8ZqUiw3Kayp=)6^WZT4w;38GRsyjpnelc6;KT)k+k3;Kdwi?LYaKE4;PY%_5@xh#mBDEBrwH02(+B&^P<x1KWb84fZS#mqyv0"
    "UuRfG7F@?X$!@|pBBl;06&Y|*)X*3O=5}mdl0FykcIF!O;fv5+B=zX7g7Z4Ysy@jPMVI)xU*9G-j9y0X<64Wl@8pQM`lgxH1TavIwgx-xGW+w_R^c=Jk;%Vm"
    "fhrE2DNDSdd2xvIZx%)-d1C;KxP|GR@RZDO5>S2K5)NwHioSB3BaCUbc@@2Mr!A6ycbH*pQAJSj!7<s_$rXH|Rlm^25Vh|^Wgv*+?{))9<S6uR9cv?AAYmzy"
    "30g;~@7AAxG5yM(%pddK$EVgH_^T=DgS5!~`qcW)*30H+JuxodoF*Dts(v^`m5qx>j76cdsh%Lqm3ZmL_?gDhQX>++MX^fykX4!vX-wX_+}ODygc{ML#qXFl"
    "S#~m*0;LQMvss>ILo3fj+FF@zvIJ8rI>4n>gWIl<<4G$&pRQIZ0-sL`@EG%Yz)L~dI<j376rGh74pblee-#H7|CKv?>FT8ZErZ1!h3I)E)>NI4I?D1RaOAt$"
    "#xHZM@iF5bzF}@%Ek=A>-=9sRe>hP<v)3SGX1%=!oobFtxr|#E9jPh<*Pn!K!d6Qj>3V(e#<6#FB=)z1Pea=8fHMs}uqVCFuuc-kG|f=5BOm@aT1gJ6Sy^HH"
    "(KYtY+o4mqn(*mC0QhIen;INUONMhp4*ru>b$WICnJ_)SjdlE~Z7^L6CE+Rr!Mngf<;Wh#<QB(GmW?^KYWHIt#13`R9wgXIz`KXB1gB1C@91qe#pH2vv+60x"
    "SiFP~%sH_<MO!a2Sm2iv0U5|KeX+xI7=bPtHI6%*{I++&cNPNA$+)>jzN4bWMl3_96F9vBm_w14j)AiRmQjtMSX}sS_-^D75D{fV!G{&7$awloxB1QVb>rHt"
    "UHP1p6HYF&p+S#>H>ElmeAC~PvyCBwG(Rr3DwI@|>E8tEOVy+WtoqZ+0^ZY1WdtCZb&@;ky+bqV?(k_~DqFkErOVV&!NnZTcCb-{SNz~a3or2Frvp_)SN)UI"
    "ria)QT&k;RK>h0~iH1A2g6THBfYl?svYgA(d(gpTq^&k*OB?}rpt1lx)<1&gk^Fv(*RK@%4GX*mAxuCng4~Zg%EdP!tllf+c3PRxkEwn6{$J!N&#B6I5~1>L"
    "?jsG`xioL)ghM!-cU0pFmrXsp&P_1Fcc9<adjD4@m?~h~-he==z694Y3^8RD=EBiWvPH@HbR-Di*r;&%nK@r#v6v6O4&g@$MMs8uL4<xKd*t_u+*a>;7o;Mr"
    "2%|tZMAyU_TjZ-LN^w#?w#=IIpT=BQ%o+!ny9gPB{mGFGv?tMo?98IgAofz!g=%+<r>6Cs5a>&2w<Y5<EkRHNPw!1K)D>v%mGRV`GPBJ|L|g}N=8P3M3ME^`"
    "uqWT(C7Dv;q1Ok56#43k2L{Xs0ma?wz=z42)6R}6#25@e&jS+}E}MhyoSri`UX+l&j#$bcrsERDB!l=27-OlYM;ua)0r$JZP4K-A^pmrK^2{NnX?a7+!M(9b"
    "E$`VmB2$90K*yPYGG>y^r*44_11A*MO!07qre)4e)lW1UH{cM~ZJk58a{YZWFIW#7h|Tu(Z;^0yrBl!$`dsfrXNCBtgPi^dd4s5na`b90W47x42lE0%?gMNM"
    "e|Lo7onAk+1pkU_|1r9#tvswQw8;wy3tdS`NgN#~ndTKP=P?c=j{1WiKrC~a_;<A7AT7r7)hqMqPn$GS>i3MbpAxrolQa@Q#|yzsWR=Ki@XLk6RMOYhWYNaP"
    "Tnd5gL;zF2ZyBXM9xk;{F;S{61J+DgsJy(>kXqncOi;wzfXV<fb}nuZ_z%wX3~-Li;|mc-rcuX!v%{*e>o~(WUq%as*jr?phdSC8XRd<qsiKAlMys$7IJBAj"
    "<?~g2e8$d<39oVEO^=^`Ke)SBUJ-M|V8U|SO$sSbO_KltllC_THdJ6`N{?<^R&M6X$h%9^*2lP3oTI<&jDUe_`XpvD&`7g{vm>t7!px4WDfE8eciY0jp!nv)"
    "mOLhBc=J)h&YMIgA`(=Z-y&Z<rGmDOE9zMCM^h_H1YwSinBaE*_|nH~pjt)44#!_5obghiRw(#tSWpA<D{Ca1GmoW@0|tMWRkjEE*#vf>gwoD%rg%;%*33R_"
    "5%oZ3D|ATVprM1|XvN`;NE8bpY!F8Prm$TrzSnDi$M+h<ZBcHas@v?C2tUz7b5Aa|lV-z0Q-({2AoQ)kdaZc=%?7iK-N{AOZhul(KT?vfg*Y?HOz~aEQIr#k"
    "L~!_YtB$26S`7(?Xe(MzMMJe`8zIhcOWo*zKSO<PoYw((6yc!+@3Pys8zG>f8`sphr2^1WC3vfoB9>E^4NWk_33%6@;`eqeT|cnc)8D(|d39INvdxeFJ^lXu"
    "iS*~lm>$aKFw~R7CyckiU5Fte0!cZI?M9^+W?ieXf@QDg6Lvrg0@nPQ=?O#>@e+jg9C8Spm88BI;~qoT&dH9!57s4ebbJaQzrBeGL_>h!#BVqKu|UJ8F-#3v"
    "4-DBNPwneNpsCwraz?0(GbV{T^)2(!f!*y>V^@8%g9q=9;mk`_!`n|GMb*<|$=~-;$sQ1C4!Y7F;Vt&43n!S7f*C89?mHavCkR054y>EIME?Qq4M+Dpc>j#8"
    "clW$y>n-4lr%MFC(YLL=Gk0+FLg!S{VpB#|061TWoVaQRKZkoC#EXtsNAD-xGuX9sFnGwc>mPmPs>ZCC1Bt3oAR7L`L!r|ni__~05>r2>9Dt%~`S{_$d;P^r"
    "Oq#hZl5ba|K?9fahL%Ty@_Q}?h~p2{6m#4w(6W6di8I^%qg1M99_$x*Heb-lz3RIGghRSD^s7@lHJ)NUqk*Tlv2x?YmZ#WeVYsG3)++7}6!e9vfM&zzN9#Ad"
    "PZjxu_l{vX#it&*SC0mHjxa4-LL87*oxM@IGvW`(YwnOaj0Edtxh|PT)YTsc+t2cI>s-t4M1r^KDkST2rtHIV?^s{XdPr^AKa8(P3H!EU79B#6>z~3tVN=v6"
    "Y%(K|NXDxG@J3zRRK04(EMVKU#F9wcGgW`r3t&eEnTlgL$zPAdr|a;<poNin`@&-pXApVWu6e+h-i`Cg^y`6SpMo?sEZmX)uV*qs$GJe0I`eT?`Oh>?Y%f4>"
    "6sb_4&n~Q-5Xj!;G+!@2^bmMbt4)tN4ZyIEO43yBdspl_B^`CAqYrSla+s^0EJW{#`%Fq)W;Fqr4h@Hw*`j@_W7tVC$ZC+W`t1?l@a|R<R|<q9ynIpsRX1+h"
    "C@e4;UvqJcj|PTJRioxc>pC?SPeor1sD+9iP~pT=?Z7weldX>r^S+)_M!9Thp9mvUWa_!)T0VrI2R_<^1$+S6-=iH$Qw7D!J~fiuY4g5cZ%D_y^{mQv-<)+m"
    "K$xU+1UHsrSCj#oHQ(`k{oB>x*4-;}zg-^lw-Z>s0ZU0G2CXMsLZa6;;eT2WIcxv%jmLX;(?#RFRe$)aVnHPo-7tI(xnZDHK|37jS&k7bLV!o6>khvxpztIH"
    "pG%rWY=j?M_ZK=LkTIT4H2GMuO1^5*+1AJC#NeP;WYDS1yKyubS&$M%NH?q>G0e56@>u!yj0e9)_!Tv%;kjO&R3M&jWbP|ioY=j!o*HhG1RUW)vw1)p($pX;"
    "N6tCyeRZH&rq3*cQ{YLAJAW^KhN}4?lHDk;qA1oyVKsC3w5giiOJBce9%KGP2aP*pxy-nJt9aJ=$VMcK$@44sMdXnSUq#Qf_OK>q$Qid4!c!Dm42FP-qt?#z"
    "hLP_K$_fcf=@qXeoqL55U`(Aek)K!rU`bc_k}1Gdi(j^y$lY;f@9r`qF1ix>;K<kgkH(M(8W<D2O|ns9)Z#+0OhH?w!sx1=VEZeRuq@r=FqHG6$<HF9Xh`yw"
    "XnF#$uyQZOR-fC*3D2o;rBm6bs&B>qr^1?n5IzI9-{$Epa{_QqH3ky{VgEh>aV{_SlAMqNacC$upu}*Z@kzSBcy*)T`lR)f5~bD4r>7C=jE(MN%TPd#`Y9W$"
    "fzfT?RA!j#Huu|c@0sb<786^yDQTZB@(wDqqI@ZVnf#JlvNIJvBbEC016nHg85B3XV3_We<E?xRI|D#LsDBUXf(2SyBr@*8{i6T3*Rf8b!AoYxU7)_aa&9*M"
    "jXhD4MpF93={jl$y4D=zzEG>A!l~dw);EuAct7prDANrHGl7$-VP(S-V$mBNV#p<+sm~6W_~^Fg`l*MSLyn5QJtdp-c)D;N&RB<Vu(g!GQU3YbPV9bPZ*80>"
    "7No%0O{AtnehP<#Ql2sBu1a$F2Z)yw>j55~z>XZ<fDR+41OKw`^~UPDSW=^e(FL>b$#%;`$+szZsDnYPaG_!3sHnj0f(rCT#D7f9Bt)lKnST=9AEC>uu<YcE"
    "&kPTZSoTwj<ot#VWsZ;*@91CUBz(sO+<JT7OF44HF$DMFznuuzDsWDWxsXK;jmd_6Y%?Xieq6^C<Kjgn3~&j?{rvaUz`h$`t@+nq8c79z5?u8jn;|l3tLIgc"
    "2TfL0dj;RUp{s!A;1q$7wP)XOU}o$%4Ez^J@?Y?z`F#L)EVo9O1+@bYsz*Q7&JpBap>uM!WftSkA=$Uyt5<46WY|<kg-ERS!MEewWtM!>*DqgLV6<Z<qw5Dt"
    "@lU8N!UoN367bNR2q&#Ym<N}dc)v)C0hXdbYCou{_4Sf<0$&KXu+zr-Z;kPCw1#6MCb`p9XtO(_D7RB{Kc{e@S3OQ}yTdKm;;*zrcxY-#ru0(t23OQB?6@hA"
    "*Qv1v7X~8`?8DG!uo_MP<P}7i(pU|;Q&w5Y33rxsBS1&yv}1#)zRS0c)15UO4aO)9s66EdyMnL<A5}#u6S;JBq;_p-Fp1p)b=?NkM6-+zvD}kJKcX!s@QKt0"
    "zeC{1qu+q@6sycIWup}^E8kH8RBVF9%q+z_Y_#CH{Z8#aAY6hp8#uQ?zKZ;dxRv4XngC9zTvvhYb|eN`(Zlk_7U7osLW1R=ur#WJ{$~FaM?c4IGl3b5&1yjZ"
    "yL~_a`SR@JBk{8T1Ihk(RuZvRpHH@@$|48GvtV`2OLHs{f_e@7KeiVCdw%Sk6AUQ!Cm7a-A1d~^F5nTPIr&AitFZzdh&Ix(p59@#$ZLm<YfUZZ)<?wwoH%%8"
    "!x9MwA=eFWiWD2Ps)36IU<QT;Nc(z7{EL`>q-{ZELnWQJ%N2Nv9(dOb+f-^F3<X>#@>{+AVrz-zu{D4(0@J{dSTed}a;&&W<Ti`Tt?aoK2U9AY&rZdT4(S$6"
    "Q69U<Q|5fAe#hZ`W!wQ^VESXsAa|nFW`+YuMskN>HphJA9a0<{hzDE8dOIJkdL>PpH+j?(SN^=lE-f+UDtVQnseN(>v#>H)iN|D2AuAj4O&!RNDd1v&lc&{!"
    "DM<|fhjf0tnAfPNMm%kBP8iTRgaDfViVr+l7?P)?K#5=C#`J4?doYkdPT-T5SCfp7N=9_(WF>|q>oh+fm6%V?YSp3}taQr*Es|xze7m}Tn8U_Ym0B8!ZxY?*"
    "5$s-3nWouDre6+DDTeAy9Ov-@@^Py;f$cW~SiHGBs%M@lW00zH)hh)ooXDV!`5rad*RNL)Co;ji5dqYRdN8Z|fzFIDRda?k+Flq{kJWT{_q`&9z;A0Jn8@zr"
    "s-LjeaETP3BLw%%^7CpQslNsLCRavB+9|3pNNg5;_fk4bDGTLt;-gSQN3hE{C4JAWdD|-Lgaybb9n%hSmD8X08_XRDTh{;N<<bd>N;5fG^VJgF{RL`pTx@rq"
    "Mgg?6@iy+dFr~b(uPs>5K-KvHoQJYxXJe)Gc4w2fH4hujPQ7Q2Z8?oP#X!Fvtd)*!Cl6hVC<gu4Z}o@+NIJMf3S&`O>CDr0cBCwwXk+1PEpYdfX;9s;*5<)*"
    "d@U~1>4lp+1@2Ss<mXT7f^&sdUa9{wd{gf1VcQ5;Mv4PyuuO=MQ=a*I7&@dvKMiqs2#Q8Yag^k>0}pp2<RXk621xD>-t&>$JpoI1fSkI&dqOo9YQWU9X7oyo"
    "Mf5McG?Z{GqzM<nh4$wrIetHtCi~)kS}*_#wTZagh)sw|bZcqWJ$T_`SqPT`F|J-HtDMDofDb-B@>$b``=&8y$sZX#2$FrkjBNspRN2A?+ebWh`I5<rNb=0)"
    "Q$R>(9|*PGb76k`9L>=ZD9fmyJXt7-tEDJjhwXb}e&rC5?rf@C?Tw>jv~=dLAtPsk26OYA&JsH$O4}HtONs@a@_Z#?_q(1=UK8>?%#4Fv*iW;kj6>GLhm_&e"
    "zF_sXCK~<zgSR<GdO1QE>Xf?s<U(;R|B8!dv)B|^f4kv|_^>3>*;GGZc}FPA*6FDy(vevE1<kb&${4SMd-)^H;=@Y~d}6JB#1Z*?9r8+-1MdhB$}r*;Tbl*u"
    "@7_+w0L)C=XR1UO%!AL93%$^-+X0jqgi~BXBDCYW5T1gR)muODFPbd$&tH;_Dq(V>p=R*P)*WSfxD2R^mvhV_@i=u9+*BS9SQkyIy#QgXvy<IRNKJXZ8mr2f"
    "{Bz?;cf_m^@rEVYIKgG$iVT3e19~%X@|E>7(!YT&V0}1e55WI;0$r^lepTd4%cqSe$!OawtSK3*ecEem0EnHg^IB7{K<ueJI`J0*U*f(^fy3~|y%jxQj%SsN"
    "{t23xD{P+s@s`FWBSyR>4q>$ODy?;e&EhE71sZE}B!S6w{<>-BAtfa5$RZ5pc{~pvm%@`<>AAqPfFi^n@(+8v6f`GLlXH+E>7aDV<_7kZ1Idb<0($9e>b>u%"
    "0Xkb%b=Ae?<iaxnRj9S9FIQ)G0SeATPjY5hct(O0^4wL;%NCy>0Px`<FiD>fTsWRq2uU;dxkE2<O^3G=KLaH_u^8(2Y8heyYt299S#8nE{BiVw_aXrV&`X;y"
    "r+^xf$zOZxz!!5%q78yEtw$~LORxXn2_XbuO`%96&L<IBaxfH}!cbIZOw@dbfdrk63qf=%##JA;f*h^PP*;x<#MrGL3AwbnWCI>6cbjhSHH(Y_f)bd}NS9RT"
    "**kbzVGY?zm9q8?d&<#fy1w=|*UDa*He8!aBEBSXti{ep<5|uxXYP4PDCC`pW=`n;bGzdj6BIpa<@Asmx8t@g8`aA^t>?COfPqTLqTe9(e&Sfeo+Gd_iN?S%"
    "Ft2?`fu1BkZ`7qIBq5^{fbPMpFhMk&b+$}N0@v*!h)2GG*>!QgGP{r`0rK|;y$tJp!Q$RhzAy3Ym_Q+Kl<0=W(bXE0g6Q6WUXs+k#>#fVFN?C7>&MjodFF=9"
    "howoShsC}BW7R_+s$Ku!uBC)TaoJ8|*v_0KJ4^pQqD<3tWaYbcHI~;w&J!}cQ9@~ceZx(r&q2i^V0T{@9Fvt^n54(bXsf|Vw;VC;wt`U5mr4BK+Kh`onnw-Q"
    "612{^Kiy}G*1OHbxAw{B8lY^ab<%T!NxX5M=Hd^23z91)A22`_hpXv7>ziw>F7F``x}oH5_q=``$%<G2)vBmmwG6=Dn!--t_q))3yj%=$k&zHTMde3W;4&@N"
    "IWFuIB~&#DTsw+E^GT%SPz7KhAL8Bkig_?Mp5{`enss!ahiLxU%74^BWhoRX>tUyy=E*RIU_D?jcWW2oEuQ8OUsFP93%kBTer5Na;&lDr8)l_oV|3?=S35V="
    "UCX47{nQHCGDl02z@;+linVh76NQ@}%O`%%=`FA8yI#UwrJ(%3!Vtg?n#b>Ryfea=ool>>P#~-E94Sp^dWmk_Mm4{#4+PMjaGda>xf>LeE4v7sR<68lhLQj3"
    "L+KI<f`mC|ce8{i%LTF~#ggzk`m7dxgUSNfg)sSts#TPp84SdDJwRU$F3{M`>B810X+ERZ7aiBCeqUVhkog>XG`wIVO(m#nu$($gOjj_zHQRJQa$HDze~j$3"
    "r$B_wszO*SH<)K&`HMYPb3hf3eerdBx}L?1HSoFlV{Dr1jrCF9ZMxpt|2p5!BgolC2CcCWgTNgz#n<rZw6gn06=Y?yv010i?)xhA%04We>Up}(Ee(3z-&d-k"
    "Hl{3l-)LeKjABQNDm`60BYilbhyCXSu;B9{CM6qX{>JSlwf=%%gd5DitUOCuc7Q=<p3YZn;_cExM7{&zCHWlX?muLevE6UA2JzHVtX2mz4tPSzxmRrXG!61%"
    "Vwa&;CGdYgYu61pjn(snu3P35A<oTj2r4c<zJyEDT%Nr#GBo`=Bi5e0wu6dXsurJG4Ae00OKHU<TP3Wxdxi-mdY+qU?bm7eVI0=rp+#@$McP{k2HWNW)vAd9"
    "Dmjo)xLWp?0|Hex8@j$t-u{aSSJKpC5M$A3mEx>HZ)2^F%qO)l?{WX!@n4v&$Ev$wR0~DM6U@Kx_YYj!*7`_g_ay;XZ0C$hpZ&P^*_Dg@PIG$w*s1};ES0O!"
    "O+cqu<g-z?j<RB*Zyi>6^c>v!gETf&d<fAfg!ulP+<{@MD9yI`;v%4OfRo;G-v4KQ4_QGk7YLQidCRC6JESTF1P$lxUkT17AMJ|!W_ng>EBrmV{b&qNVyVgM"
    "8sz}r3Rl5Qi(^%C2^;orkErWcqPkm0#2@SdH*@VLoG^gjDNNZoX`caW;k)>+b~a)|L>H*m+ssDL%_JF)2YEfu`}t$v;>OO@lL-K09eBjMY^b0FKL$=FFGU?Y"
    "ynWpCSF7-H<v33V-tfMNRM7DS=wxHs(?O}rN$dJF#Pc%AQ6fuWPB?}!f{E3yZShd6GjEW28RYYBh2ZK^gWj}Olr3+)tfptj-QO-6B*k0HAIIVM<UD@y3&W~l"
    "9s@QZUa(w#EeT@-$W>?}I+2;ChsNIT2yhnWC#Zz=O}siz&ZzQ1NROY2EAQ;oZjQu*y}SnCwiH;7q0mv`eC648oZ*}Hm15eTnFm!KkSy(M-ehHNL!jzt0qT|N"
    "q?0KG8oO-55Mr@y__DJmWr0tuSl2}i9t&48W*w#0g3;vS1vV>;ChyELtyD!Tni+^$Ug}fbrt+b#60{rTFP4Hx(ruAg-EqJ@&WK%Idr*NA&f|h{5n<wOR;mgM"
    "lmiSwm$Q5I^lcn)>3lP%XDtYYcW{kB4mjYQbHZo+$+d+d2`fyY_AVsyL06i4&QtGg5y@JymWV;_I~F;jfYU2S<=jSB;nMQ}(h@QUo)d7}{7vU1S(s6r6|V>h"
    "ut--BZ$+m)=xZ}Y<ww~I2!ZJ<?#;9q`z7$n7^&Yk16ZyL3e^%o5h};k)6#nYP=B~dUCtPN5i%|9Hz)(+!OQ$OxXbb^HS}WnoC0Ia43uO8-+`@<OSrEdt|kbV"
    ";{7Xl>wj@iTS{IE)c#hV8oGe}6YR?MyZas^k57djgUuIC7{MxE-f-gHa7JXINx_kE=QtnBewF%PrWeh+u+joY;wd3EdYqqeY*Al`3k-+ffQX$f_MxAhqP#-!"
    "P~Fn+nXsG?r(pTDCoo(SP(w&4<vtW@VS5J{@Z$ufv8GDWs{{-g7RN_MmA^+rhXU>8c_Fo*x1u|olJI^rqbpUs61!mbrt=ZZY}d(w2mI0QE0k8t^};ZG;!Pa3"
    "|0X5H+)pU)p__<ruh|cr_{w8rmWjFiX6Yaf5G`}>3b*V>_VQQ|c1y?D&7uTroo9`6BW<yyh6<};FL^#ptTM=IJG{OpJbZqAuXT!XAx0H5@f%Ec=KIkz)YY-e"
    "1Q=|0f#~vO9C5;3mD6k)lbZ;~fVH)E^TiT62!i(uJj7I0cAB|3f{_-qasxmiC>dWV_H<^)*Qf#5@`s*^Q}X|3FPqkOX%?)1!*%l+W<ZzReN)UZ#)d`nYg&Pk"
    "AEe{}Fk5>4{27t+%$J(>o7{G=J&ThYr|GxhE^~H6eSs&|GXi*ZH}#IzeQ=`%N216MIVN@`d(IM|M-3bpheeIiB6bmyxV#Y?Mm#Oxu&|!w=%<6{xM%jw!`>*7"
    "YRPLVN5+MISBaZ-UHR73O?XIgS`^6mQ~8>i$gR^uUe4zz(k6FzpX7HE9up0SdM+Ct8t%uB$IxjrMDlHU7<<sGDQgAp!k3=$JC2bdf6N<QyCSdztoxd@vDN;s"
    "GgvCdogs2mh(&pCs-hFiS;@K3Tb_(W{kcA-;*}ODaKY5mTV1917?kMWiTdw!=27)5Q%l1?m^VL*t9;O1W~HyD6&ShJ9Z%h1OePztnIqjr*`c;I)~pzrG899g"
    "ifNooc=JULa)bIRKs@Xtmv{DRkryEudw8&Vy>|8h&r27U!R7on$@PA4JNzcLjQVxy*tTuwkTBleO1wV{fLT{T7z)B+>9NowHAV-M`J!e}@O>r8(AnIp19c@^"
    "hk`REneMlbsWYFc{*=A&mhSZl8KeF#N<mKW!29qZ1q1f6Gc~wPqs*0H`O~W7S8$0s*_(=e%eIp8!-KNAMYZunKJnhiMa&LU=3_vHz88#dU@G7lLXrhU33@Ke"
    "hu;bK0?rckOQb>l5`(TsGly^@fIof)4Fc{NKe+7NXC#)UIJMg=HYUe>o}wbpUPXXv4RZPiHN>+VI>0y^DhkETpT&M6S`mdKl=6)Js1jp4KnjxlW*MN{kfH~&"
    "bXB2`=qm$}!A@BU4uMz%nhLoHgEPI?-m3W@TY9cTc1J^O13BrXI2u+`#hx9kA9k{1t&Wb>BOcrl9!43rRTLq{F?lGu+*nJ|DWluMI;PWLOJ6vYgd5#M?4_Iu"
    "R}*qP#|BXu)giCswmm;tDa@|zRqe!D>t?^5+kHJKbQx`uY3?UEc+S{*Vo$^x<rrE-L66WpX`b%@SN^~d^q&@cff$*F=K&+gk(2WnZbT2+6o)r{7-cZ5i|2QD"
    "KEnMynOqQaK(s%25W*K>H;=*Wm>2U`B2&RrLxJ`;>4LJbqpk~7+3I1D=Y58iIMFKvg96|8M+RY~5<9LsD+Ks|ZYmE|l`3%lw6@e`C3Kn+G}`l-+2TENf)#EL"
    "utooBo!d2*Sk#n3Y>VmX4$tI{E>iaUd}`hi3h(YeTie!y%HSq?6dPfyezwqcM-*dgIg$6L<m1GPaj;)l<kNA_=ze)89sWFGeMmT4Q7>7Lur4bCQZL9yfOx|l"
    "iJSxv8wHxcgHa=xy%D{FFf3u6U}vhy_y(E=o2S39q83uJ<0lcdQd5FS<AbAe@V9WT(mG}`xP(rK$0B09frybuWAkIv$9S~BwXN>#z5P8w9)dZ`TC^=4t}j#}"
    "AY{Mb7n;_a2e=P_7;6r5HIAa0-e!E-YTkh#hI(UrP;GL;;uWf8ZH$Y~u<N`vFD75d=x2ED<;7i2Rs7hlU4a-^nhI>yGDeomv*b*H7*`4pOB~5`qeuDM@)6#T"
    "gszmT&+?m#)8W>a!55bo0Y-};w)mRjT|AO?oIjMxImH1W#RW)Oo?^<0wP47;raZU8`wN##ox8n2Pa}L6_tFy9Bv7S1{&8SX733a5)+gByUmhEO9)|qnG^Jo-"
    ">VYDSqZbVE(G9Iz=@<(b=a}X9A41z9z>w=_6WfIszmkcmtHsuiu3^^(!D94XJ{q^!f}2-&MTg0z74So6?=oZC-o<##KYKW5e7DOm+yR(-6^hym8t*{;-1my;"
    "EvJEc#w57oNDvHIC&LJz0&B<~D{M5NZ<@8mf20qn(w`4vYh|XIsEHWY?iN>d`0{*^x8<G^u}H9yvb$mY=!V}C`Ac~xo_u>j%8Uoktt~gSVcMAop@kTq+7TZW"
    "C+BN*BV{-yUXT}q(kS)u%dvH^-Y6i!;^<XRntiuS2&K0IdiGMo8UIVq9L16#5+v35!*L&G40s{(Wl<XU`qIJ-s|v@kts{$SWTr}5jSbvOI}B+Rz*8n<eMn?6"
    "(SkIZ4<s-53|>9HSv_1VqQj0aJmeVn9JOQXTp#hC82ceNM%L6-6Nl<kGk=}dNVT+<_gG5|v+$|I=!r>rLw>s$DyWITjo^(UM2jvrmiYF#gH}S8;_Hs8u4A%G"
    "s$y}_r?o^1!v=HK|MMPgs3qw-Kq9zOLLw7Va-gnM97l@QIylfzxAcKQ#G~PeOw(SMjAZnf9Fc2%K4rvi3J_L(-(a_q;a}#{cm5+;M0gWuDc6F-%@=AEeZ<b6"
    "z6gIS82WCD?12eJt-=u8NWR(5{|w*#{YSZ<ugES-%QS~7-9g?3a7-WoH!d><__Z(=hJU85^ct&V{^p-X$YQJ;uqW!qr3}_vaZDX;`7`gQN5!{`et8jd<wNG#"
    "f0yPuy7F^GXa^!|lz{cw1h8Uo9v@tbDn_12$_bT)*>aD%Rqbqk6Id1_5Xjj_7=_Az*aBU^H;t7d!?m_9G0?nB0}{hKZUh!rAh*gRJDew%&48gfZViertz!&*"
    "6p6hzvzFQOE{J8c)bTQ#2!VrgDJ*2zNz=+tnGs@zm_ufNwaRr?l7j3bc&*?t_^E%~Q8Ps)K3_5r27nMyP-^6QO3Iuw;_72{3?fik$_yMj<}d!$NJfYZFqCR("
    "6S1Ca8v3BcjX@QHJj9RKKzQ1k%4EVZ?zBFj<87uBI$cguAQUEB+<D3yO9_Vs)>1L$1;e$T?y=db12vbf=9|a1gY|tR{s5{&dOF&6zdP!KKrehxR;*^2`u7M{"
    "g+<j%rM~3$AZZdTv7p=@{o?RsvU!Y%0|R|Q>&ihez=!x6={i<K0LGcnO7e_lkMu<P>mwGg!xq`@CGjzdDwq(Q_@Je|a5LGup_k-wX4UC8ri>x9ztb@D+#LK#"
    ")!CmKif#ItylFC(r#)D10$PPqf<Ry3UG+aMQyEGe&JZpcSDcF}YVu(Y420gVa@eM5k1ouh$jCfqwosfkw!yCeO`<9~E<c0y$)QWK3ygs(di}e|q+!{+3zZ>("
    "1K(uYq?{WuC;F$4n|g}|{eK#JW>kY;th{^~9k4TvQ3_?yMJKs43{yzW{kJLVd{uqW_Enom&7t|$6l;y(@1&V55F#bexRhGix<z9adFX(7c%_XeR`M-tRM>Gf"
    "FdNrgYo#+JOSpq>LAS3u`h=hdxo-NV$LZ`!@D1wMQ9WtjqQXoN)V-Mcxg>e8UiDw7-3h08U3e0{hx8QFD5XK56=w_{p}O4wvkii>v$yS@SBxGA4pbbz7lWo!"
    "`Q_qoT3SKx>00we<eUL{l_EUWh=$o-aA~YnYH!JJ>L7}*{$eaTM&QaUzGo=a`R8F^@~UHXHwr+&0XVz(t43A7|8U~W?WJ3L*)5HCe`~4(k@BiA{xKAFlNy#?"
    "E$<t#!A#*A{KnJ|x?7xN0!#A$JSxWlDAi4IFg1<LYq^Xy@!ZwU_+23;faeb#2N2qm5$OM$+c-rZRWAG}l7wiaN%H*|1_E}$j|boOyWBxGPG`UvY;uswQLw_("
    "VLeoUPO{6ptr<(XoftMSV)XJGOY{j~+KHZ!Hl^G9&jvfoHDnUtBs6GltVA<hHa;UyM|3t9_)8l~ydL^75(^O3;W<xkUqu5f)4LtTC8}Do)Un{;K?3`%0>Q5j"
    "H;|Ipn_iKm$~6&I)n%jo^ez=Cd4pWzBy_SrOZ5JJT6!ePthtJ|(`uas5IE#rZmnv+CwcMEj0zTXJ%h6l9ES0Il06?WRmvTQVkY3S(iOtChL|VC%tk2zsd;Ts"
    ">EFJ+*utJ9s7t?VA9c(W7@%@FDNjH--{tiB^E&b9(CL%Hyu2dz{#BQYYlSgQPfr(sZ4ocu^=r@jpv|I`7<Te0;MR{_h({U0ra9R(fu=SLF~uEBWcP&)Z8<H)"
    "hL<_VbAASCSm}^;v%yC0mrg1;W+Kw!sJ#7?v2qTZhi(g`?cb$hai40KaiP5FR<P4=?vx(Rq@(F&oj)P?P;&q575-B90X9Mm8Qw&p9F`8UkHEvkWE;S9@5;WK"
    "Y$lV+K#y=?Lx{LSHE;@FQ-dbLNCDqx61uiGP2`Fug(kxb1tLz_H0z1C+t<F%Y=U6Cqb%sW3wAN?q445GMohov8wHs0wW_KH*28doAgY$_OvF1K-_=7hrNobh"
    "m{2H+F*K{z&8{ddSPFz+Ld^?<+K~KrOWts{MKz7qYiB{kzS03?alz;~vxZMl_|<J3?>YbOv4j+nz$Ob?W>I-aTos_;emyhvD+~Zc;d#$yDpp=4{HGM$=W8*k"
    "LI$|r{hU9@BiaGZcI+YVxZ$Ba$XLn3*fh9EXiK;vi2%&*j^VLjoe!-L0II@YwJKw8sr}*>V0b|^c{o&*leI^rL5*%q*WS_*2RRVc4F9#s+7AGfqj&anM1)0)"
    "E)LkZ1f}o!3VqveH=(;qdL6(RJSr&i!<u9{q)${6=!)-U7`V-dd65Rov`-`KqEu22yAd*#uH`)B!!*MA#AXR@q<oCh#czZ?Yvo*4T&_d>mv+M-cbuQ8nd3YB"
    "-WCx@x!*)OABxiG0tgaYmqy~{0I#bYxkGmzt8Tf(1=d@EM8!a!Wx~m2xFnYssWl+rxV9HfToekv++p8rDo**Pm6kja{aYN)wr0AWDj&5_Nh}M#ROD3mE!}3n"
    "j->Ha&w_qg*RL8pe=k=7<bL|Bb;!w)rMbkRzjSViHj_M-QPhhOetQWg<RP~d4(xMijgQo&V34wK#S#`%Yd4ckiiJGJhelRIxKR`7!T7VYI4zcL+wc;{GML^q"
    "IaI25j~lR-WU(HwhB>8A`C(FB3-i+{usEV~4&rC*q_{9y%9sNg9Q+GcTZdQCdyX$<IDW$W3wv?3`h4C($3&oBtitpNy`m+%#-ota%R<7aB8_8hO@3TW;?SYj"
    "pz{05LJEE*p3yXd^1;<;)0OyW+j54yS96`|szHb#PwQS4_teA?fCq+V$}!*iVlEa+>Ctx*!;gR#ZZ9@5fy?_Xv;QZno6PSxHu<hsRvw7!)=)1s4(f?yk^|17"
    "o`!y2t0Q2#4gXU$vt)i0oR4JB2{JB%VbIz{@Q65i{<b`>vzXOn2oNCumW6)0;Amdn-u=SBXm6vXFrSD%(^g7QGi1mb$mca(L<Y2GLQU*U{UJr<BL`|NUx@sw"
    "#S!>8Z&8N{PJkn-2=of${(;Z~yHWM?XLMWGT}<p69+0#*)oDJ7r=C+_zOdrix{KR0Hp_>fS$kIuKfPk+ZsHrmq_6`%mQT-a*8U5j$_)=<uj5=-*{$7odLU~z"
    "J=)`c7Lt9NPe3s?uBUh8c$NR>CmWg7lND|h^N}q(ooeM=3{?s2kB(V*ehE9^=iZVH$#(^fPZ*ND<ZUXI*iYJyqj3w$3|MM6>aVQb3)X-CjiB9Zxi*B*F*6Lv"
    "qRr)}4GSMK$EsQA1e%LZyUCk}-)+z)tQ>C?ZF8^8lX6@yS906bxI=R-JYTeD><m@&bqZLeN&YLQ%nx`)F`G5Zyglr}u#JT|&VL&*Dui25nksmdk!Co<O{#Pe"
    "S$BVbt7Qv`JTWz{u4SMiRtJ^+>?1h#I8xX6<4C(9>s`tjf26_qL$!KmG0fvxvYER9*>0xk!}cHXBI3=zm&}K3y0x*YqfQZPAvubq>jqGzMfx#my1)Y%&;qA0"
    "V@E|ohnJ<CNBf8?QzVt5RGu#NA4|O2WcOFCiW=f>oI|%Ic5F{HbpEkskuQTTw79##wdP007BLm`g7YaeWHeBj-Sy_tn?AN<QEOY!xG~V?Nn=2c<D*P`bgOl>"
    "=cF8L%`ovnn@~L2b8x~ObEWl1BF`ry33(t1b=B~U!DQSVz_d-d&zWSM!Y;*#+PiwdLmGaw^8YSOy>1{4mI>JX38L>~4xRBQ3*R?^<pLJ=p2x<fl*1A=rGRUf"
    "M+aI17^|xVK$E$!FbvoYY>{X5<c-T{iokf;(vSi6yW{XES8+$Vy_OJ#494ymDT8?fO5^_(JAlK#Y>*Tk@HuPz?4K9xmSX#>sV<+;PV$zJV-2F9aMd|1N7bDU"
    "Orq%L!gSciJ69Gl_ow`;dA_OYeIbp`BHRND9WIG`L5`Lk%sai_V^Oa?nP+80ebZbC3vzogpK{rD^0yo}yDEhGP82<`mssKkIvoaFs>FprmV|E)^ks1GSluW8"
    "c#X8}&uhHsP;!aFFr9N@MBIi+@+~a-iiZ|lxBC?n(C|(Ps0csI2F_;+mzyBJyqH??b0H}4dt<<TCqH+|-tD`=6q)hyc*qFA+m0=>4dE*qOH^e562W-$&BZXK"
    "{=eL294_?1Yvt`ZKJgeWfZNBvi13HT+FcZjbWXy$5!sNLS)`}od%I-+#1~tCo>LIR-3g&zk@q~ZEU7o|sJcNNE$XHZ`b=QWE=sttyyS<b1mGnzR3-kaBEI`^"
    "rQsTL$nOBIa)8<?KrUXBHfH{FYNZ-m<o<IH9bP=GPjGPG+>H;VOvQy4N}N80wZ;KAVH{IIBvP#8oHno#T1XUu*{H<fsq5i&3xvWoz{()YSWR2MjGtYPAN5D4"
    "G;oACITH~I0BC+a!Se~Y6yc@@Y=EFm9C#+zQ-&)YjD6n8aA1BRkDAoHU~JLqd6tX@`a*S3Qxfu0E9_F*k_YAL>95f;3gnAp6IcB_))Twp4e*Yw8ZKZHn};c)"
    "0eDVB`=rfGiGoJ|*vSkYWJ~zt+)8t7^5#1IgJUGfO1O^B;ZK{bY<ObWuvdV&PLSVU(uopChZSyEY(fGq4wL<YaEvkwkOQ-0?oA7?#Q96HWlIVO%5V?3Wp1Y$"
    "+(Mb|W)mn=igXxKb&_zst}be6zZ(d4A1hOBl_m#c1A!1>#2vl1TRVhcdBz~416RLvOB}_2VrWT7CzhM6<%izqw{Y#EaVkDqCX13wKiP2xBQrpo?pKo9hF_N~"
    "O%k@ZnNm|FwG0<!N8NvvXGYt2vyoWDM2btlol8-~+9FMbdw&L`Ld%L)sX#A&I{6LE%3wAn@1LfW%hX1|HI6bycsw$utx&bBW}6O}$@G(sK429o%UizyB<nQJ"
    "*ytJmp7aePP-MZ1n0$?q8Jr(h<Fr0{p{TAS$meq>k#k;J+c$;I)?1PQ$rrj0SlD<juqvCc6tqdsuS`q3_c9*?7;@SAyRS|8)3SOeavb((%4$I9zUhC|DRiNZ"
    "Q<}aPFlao27cN!C46yV&2-ko^uF4V12s7n7;(dq~M2ACt+-<#!?h<-XHCq5}X(rV1q)4V&RaW9P-5w${zMPZbePooOA2k%HI*Ss%(g=H6>0cqtr9iAma`fj="
    "KEO6G8!b^%LrOSl0P3A_soYBI6P>5y3z&nH1dw{g+Zil|HsefB%Kv?oXS?}<$nT`0%RCv|Mw~EDcw)#{QG@cdAoqS)!A8c(TX#baT;q4g+}dAjf3MNwR5|pn"
    "{57(B?l<gRM%gV6o4@R1W(lreBOlbPfHr`DH{`31`%nxCRSKgpNY(GWS23QY+rscziB7T?f_)yuMT#66Y7}+d!<bd{#SS5hKApS)n2>Mc<xEmh`2?2muV#7C"
    "k{Z!tKyZ9r_i*7Mc?_)P?WFd0&+J1-o>xFQaV?<;`4}s_IPGr{Nr6kP7#G#xq7y(6@h`ccgREO$IW|RQ`%5!(4SO@5JZvBg+p-ZKS>rc$tg_>OzalP*n*)LS"
    "x$O^fKGs!RM#d3}9}XB7!}dSNK%z9eB1nX0ay%rIG}W!|3&r#}fq~Gy&9WOA`|VFEfi$FyH+3EyvgFBgtErJQ!;BXhRkt&tv>0Tu*M-gZ_&4NK2%lD#dv2NB"
    "0giEbu5km`r>1l|4GG}3N8NWf7ue5rNB;n>*1-cFwM^sUtZ*OHYR8mKlfC@55I~1t&fTA&wM`TiByk2;a5MX6Xj&XZwQ)gV(w@dIcZ*#k2ZU4XH#9;3*$~l*"
    "WtYJ$gCIM%=)_LJyV%c=JWh>0*}Z)zoEQ@1Ow@B=)4E^4W-_#Wcsw0#%Gcy{a#!-;Nml30X^iJx{-&a7+xm~gEy+9diH<pEdLxmiwNlL}a-MWAxYN12s^7%r"
    "LyFqNKW(85p`k`U?4{GN!-_<O1z^G-u6kf(>jSZM)s!v<EHWhc*d0r7SYWcXWgxNMDZK!lw}Ue?+~XJ68(zHlzIy@iGIOAb(OCjjob1hQsSChwItK-C9KL24"
    "s(z)EC@c5Y?5?Tk2`$<sYQ`6anJ0yaJ&y-#g8ltr`AjGiZj5zv`BZhWVN7NCho>_14EzSH(vhPB64N8B1erpurOxhU;`y9zi#k=^`K=9iXk#0`n0#Qcdc+$e"
    "w3}47!TzL;77&E2f&*GxaFs{N|E=s;93jfXawXaIqtl)T$`+hSUiH3H+h71H12Jkk&aUn*ZH)(-%f`Gu2fc^Jut#y<kr(2|^XZVb!s3w}h#piYt|S6lD0>*("
    "Cj~*^;_^6KG%Ew!kdJYw7IeTyc&B|yhd1%;{2w_5+Nn~$VDewfc4(IAMbc{4ZC(X2iLK<8p!j|BoYyRN{~vZMKl=kqGl$s0ol&pKU`fO-&GT)DOeu2Uy8X#W"
    ")-;vMJGZ4&o%#5mQt2P*{(D$)%6~8v$xDRS{Aw;?=y&Nx@VC>|lTe~l`}|@d{O|U0=+{+67tPM+esmuXToQawrr^5F(J9FXMt^cU{tZa?#`M-e(lw@XO%PJQ"
    "TE(GD(zoLElNZ$5^dWN1<;C2dgsCK*FnbydB=o$1hY~Zn{(-YKQ#D3Ps997v5UxFz0(XJ>uQSHisIcoR%sc^e{&R_QhGo^%d71ZFdT9@7MGQbRl>$$H3_r~E"
    "+?|<9M=V$2^T*mk^$4qg7@S3qGd*Q9u7L+R>_zJaYjyY(iz{-b^Ax`QF@}xc<`(g&p&su3p`MH;a35y{^veP^8dTY%{}TCfE9fd-j<%07Yls84^zP$=Pm6*3"
    "wM{!-$0W|cq5vTI_~@&%Jx@tcrJaIMmg!kJ-AN2`dBYAicI>At0&@$ONx_XW33{l`^0-1xMXddBWzD^^gkhRHSA!b*VFvz0O*MfgI#*%*#)dh#PIjJAqxmL#"
    "fI0UG9h<mJas^<fYzr$pmA7?aGPhHIp6d@N2o1WPB*5o!%#RA?-BCha+6`57_-M%|%Xm1yFt(ht=3G6_&Usn-w!cgp+2<A>5~kv%|NNH{fHVfhn}Bd9RZ!v7"
    "&t~deGjFk}R&h;Ie|Gx#r3`$X643n85j|5M|5<@c04s13&f!J}yZkKv3u@O{vbTV-L?heLom!;MeDOsL)3S}tEXoZz)4d{Br$}P1lA*a&g;^ioPr6W|+Jt7<"
    "beGpO!Qxb&3Vxkx3QOQnh<Cq0dKL<C8y^duYhgG<JM)v0X-%or$8={3H&S~)Z-K@oOCbN4v*ejx=}w**MjHE{WI#I)+-~ES(f-u>P=*zRlPC+asUc5);9s7%"
    "%Vp3{{#!r>Bol*jVb}^NM29W-6O%#Pfx9cx89Ce78_I?39OoYJX!@nySn_RYP0huuJs(;mxY1Rt7O9&T1XIsS9LJ{-<*~w6CM+vzG*#Ee3LhA#7#vt_wzo>6"
    "4I#kY0Qd@ajk}4;)lvAe*@YrcMvbY29N4)ZEO$(}uIxcr(I6v6bA7!f!p=i<tj|0+1Iar{3Q9U`IKc)G>Dc*ykWUY`@`}ee-oca+wx~x+q}2nUuAzb~+pn7@"
    "xezc4%4McabIS8=gRvmOH(>c@0$uTd>h;bY&roLDAWsVUiAM;<=PWn@?N@k{=)>gkcm=)zXs_PseQn^I)+wtzdQX3rATZ|@O&b(81$xm$kjx2)A)tg)OC%>&"
    "8~0@C!y6<m{p96NS707oGJ15ZonXO^wJwQ+YL3W$Ct!r*<SPZy3M5P;rE+WGa0C6ut;<B6x!M~2`2H4P(W}x$p9b+PBOxt?#4TKbW`&(h@oBsJ!WVigj00p`"
    "Qg<k;1v2%?xERBewo|}C0&bcN99j?5Ii+@TKHZ%yblfES!7)u*0}ZExL!=6sTAX)%Y-!i33<>5AzTJvclrbpK0M4NYwLbmRJ_9iw4W5ji<S%=N5(F<)dcupO"
    "1@@F<^Xk3;jByvEF9#r^6pH{wlc@y<w0lWI3lHdgfnx32VwXMns9q=-3MDtAf$1n_1I1|0#eZFfT@W=ugE24f|G8Oq{z@%osoR5un3<Xu>@^e8ks^P_w)Qi?"
    ")YI7c`A-tpmI9)F=)8p3r+kOqrVC?eNgX&_E^+eewf*|~>PwwFB#^2<lv(K0H*BYN5xESg2v!%s7mR^MfJP3(J_{FZ%g5x5qs_na^rPF*cT9_MF?3GIX7ly_"
    "7eD4DQV@U=X7cw@9BgQ-li0?8m=At%<gB*LB0i*Q5gzrogCZ~(JqB7ctk4UYT2%qcIc`Ng;r2mZ-;T%avK1E0GvQJHxj4P_!d^-zCXW>pUMzC5et*bxFjz=f"
    "txlPYHH3Vi$=b$Oxax@&iMHq}8E6hnKhFa-SX1^N96q8$Lh8~77A(KsFV>i1gWV=l=W!}mogU&odx7G9r>a=fkSG8#GiFwKnb6wJvG*0>iN50pS<AskRY68-"
    "O%<bLHN|wn70oeCjYzb63=)5mqU3h582neFIqwbb;jhz7hvgP#sttM$=6jtz=NKf$a}R}zL5tK??ntWTr*p2fu5mh*as+jpUu$7ds>hC_$NLc|iFwY+wsvWK"
    "YebioIZ>-^icgxV!7czrjX3UFkG7_79TDp_D8yQmvo=J+XVWSg)3Uq83*K1aJJJ!>T0NjaPEMA>{S-3O3F~+DeZl>)OGrs=Ges<Ye2e*ABFeagJawMKT*P4L"
    "V#nTn9a=lud*1&tEIoV<o{pWEr$*reU#2T!gyNx>b8F^9=Nd=ZS#NI4;;2We@Lx4B%IU1KOIctM&Cd=*&U{nzq%KJKbu|VD#{JzNP-Bv3lGD?tHOzG!9Jfc@"
    "84s8Y09;?;%+aXqcaxa>dGp5z1DVJSt|)~YyGIB&%qSSRIl$b?t`UwBT9KOb2#Rfw0!hq0KPm@QlubRR?fk>_b}zm^E7WIv>hk8^8~v?IT=R~|wt+XaQURGs"
    "@P8od#r{#luupzSw=lz;7l~gOBo$(lQgHd>{t@Atcg$QT#Tq<^h8cB_);Q~!r{vIE3zzg7oZm7cBCY@rSr9#n-d6H2o6oa@xIISUg5KJ|w1;^}--A-LN+$B!"
    "2LT8~m01Y|Yq2zc$DI_;9&_$WoYn?|0(O0AaM0pe7*mC1uLImbG)6f)-A97T9Q#K9GYT}yN>05m&Pz_2SWm_u@9b+@(3++(z$^x<bl9FpV+?7Rw}EH|g$=}5"
    "RCOGtwC)vPIUZ#1V6=m$f4*o2iF>)Uk^uDKN;l9HQj#-_IS4>Z4XF$&9rsuF|J=OM8HQdm#V?^&rOc~nO*%e=jYzu0xA5ddKcR5a2lS>bFpN=m)3`J_(5y;="
    "B@-8O!b6t!5e~C-1HiNPrp2<hW%lx^dy5~nqT~`+IUQ!uVy~JTNE!<NU7P}rE)o)pM4uw=fxgBTwVu+VYn|g{{o*KFBWqWdD;*_}WJVx!06<3nv*p%aJ-Hg|"
    "2ZREf5>`UhGu;{=y`>WR+Ye*B$3>~qx2UP!(V;h;XBWIhqLZ0(a{gl<U<{#wHEN!rk{>qodO{-^t(iJ930`7t2G2FV8wX64F2~<_p95}AP_Lf!;(xxCA#>pn"
    "UqaOdrdf@@K2hTtUd!9CvT$e^`(bdb086}j2-iOfGJ3hXeG}2=_~^_3`WflQ$q)HisU&FA?i14E4Z}IU%I%x0INUsd;O6Luzz2rbW|pv`<B!#|*A+E!pcLw}"
    "_>D9anwwqLgs`Isz9PAlkfpa!4}~e`YqEREfZ051lK7H^QTGbvT0Xe}N#Xa84t9^v4FEsIPZ5M4$>>F%23j*+hj}LG0xE-Gk8X8bPgNYTxt`mPu8<@+J{QtY"
    "fLJnO9-P&a&N*}jc(}vCnE}MxKTeY}b6<1}_a)8vzb#TBD1NpKS~EZDhY-DO-aP@>$0tetXF(=0GP49=leO4WkZ=WC74hqEC?!awR+#mHpC=TdS4U%*TkS-y"
    "v@afjspF&~?B`mH0?+dsBiVYF?u<n5KD!b4&Ct{4XKCY#+YGyK*}>b@)}6MHx~MC?h4l9kM+sY(gBs<Tv3)=Rg~F#$BQAz*63AD1@BuyYO<e^yQoOE6ggF%$"
    "7j<2*TA#}HK+E8m0a%E&P^g-o8j_$b1y*&v0>7iT^~C5z#L(ly;`*unt`nUa=?SK>e}u`oD2R!&nFlZVl69MX9#4#fMuajT@6T56i|?rF4R$@3=wLw8GWr}B"
    "S0p{XxqtBYsAt$ti6tpEXh7&VyA7V@)-27oou3zlGJKu@10~yE_{rZ8kQ8@)#r?jRK^4F~^+DC(gHDCYt1P7c$6-68-S=6&5gactif;&QSpqMl6Emg5SI1L="
    "0H-f*es*60HQr(H!vDRsyj~+*@Y&SqLgUpUM@N;7hO;wjWk-16^jy%*onMy2zm60P_t40d>gkPloqgk?S$*M59>>&p6<h@R)O2(J^a3f^qfSw<Es(_>(=a9F"
    "VHKhG(`t@lW+qOl+Nd0^w=N=doqaDXrO8wY>^JSx*L8ePO0Gf2X5B31_&gSQMA6J|F;rvo-*(w)>D{Gh6IajgE(u62hi)`YxNvAo4cB$xt{HV&t4bLtbUv&t"
    "eGy6%Bhf9VmAxzOPcAO|B1%O2*DXVgDq3FHc6mou0HW9{neU7>r?RKTgthe`aHC#h%*iK8uKRNA48Tsm1eHKrs!(>S)_g8|udQ}s(Aupvw+cclLH2*uW^KK<"
    "wx4v_Qbn0bQ}ed0;hUyyoN2aNyd2M?wCc=ZNi=G5Hq5eu6lkqohNm_LrMRsBPZ1FbhRjw8ePeiR;4U=nfZ+OSES;)hX4LnsK7E7#FQ0wCIBQmgU;SV)@Sp+Q"
    "U&SV*ifmeluk1zS9WlVwS-~~t1gpt6rH9Jf(hqn92caExtgcltncPl4Pu7G**aB2NKTxT5=+bBIHvK;f(w4@hx&y=%(IQ?%%G<?l>n@ErY+~B-^2Q733kAn5"
    "@f$i>@S&$7dL-j1ofbGMq-TOy8?$5oQ}r>}sWwv#rN~m6J=Vp~Qy#kFIgAWR2G~arAOA`J3M-WUW=-za&k)__2b6Xm4;E`v?(#DR-vm5fvLl1A5RRhAzEZ;N"
    "^xz1xQsq%ZU*#)KX^aW<CP3zdM~Ecc-&!<OeNA+3C4IH3<4w&QJ)kl)Mp>}_b`o$POB70J>Fy<{MYW-IwXCq0;RVMWNN-89gemMm6{IPsSqO47KF46MY@>wy"
    "#@jj1&|l@|%u2788CPgmYaE7&ID$IG6s53Rm4@7{^ehm!)M7Ll!WDs>^vJZ17Ado5;uche7+n@>i@H~I9s3Fd;H|asXmbr5&`JI4bWOW+83Q$2^nGhORE%9B"
    "e4?O%nO@`Xx%xzLmB65D-$7#loF2)YIs?b3(^HD!*yPU=-TOzE!|;83Oxnl1H(7X#Im%u<L;-T^PaJ9eSleIma%Y11Pfix)A(*2tbX!lkn$?h8Lf2F7ND0gr"
    "<0X_eE$8Qxx{OPig=|cdB1}z^G;l>Cqq6J4q;A7xq#jsNA4^YxSW<J8Cf?*GOth7tPPdweh%Mp#`TIU#0l7Nd=aydBR$P@)s_<ZU`M+1j2a^d=JsWVuHw%q8"
    "dsnem38UKt<s^ZvZ<VPiaBxAL`)5R3!Vk(nXd4t*-ewdLk!%}@<YuB%WgOObSkB%x9=@T$k~t<^8d|vmLs@tD-T20_^veC6P>m9Y(NEl59_b?vMckJweQnfI"
    "J7RMk?kP?EXfHiZ^b+ZLNt$#~zwQA(ZEZ<8cdN4(o4jsJ9i2BeXHa$qw22e%`NPwAlI$c;H4BV?Mo}~Yme=L)WVDbm;Vg*K6~?RiG{Fa?Y0O%5gO5X5tF-(?"
    "-O%C{GV*uH5aQa1apjRxux$c4lGwvG{R+kt1pV<M;v8h+$a9jT#K2##K(kJS{7(Z**1ky&Q2a)s*40Rb%_*Z<dfO}`SZXK96sQ$^jvQfj7Fag;Wfc+5a5^E>"
    "1_omy-<PKa3)U}cTIH{50gvp&Gbff*vIqBd!4*8ed56ct&cQ;Ons9NDZ_tFF#T`ZLxX9#HVwD=3Y5ir>mFo#58$+j0AiODO25H6^v#p=F(=Jm>+yLI3qb+4x"
    "Zjd)P{U5~<1$H%)N{`Z7aI46=<{Ib&WZ6PmUUC!eF)Y&lN4qGkQ8RY?6R#Il#1}YFHN!e)m$gU(y$LJ^o9yp!6^043We)n+HJ}W}!UlIxrQmT(&&wTUYYyU_"
    "KulnEzCCT`=zZ)Ep_%qvN12B5qz+KzayNrWP<Q0eL2%oO>NwF4Ux3QNq8{;EXa_uXCU()f`E1e`yUBZ7IDgXp)p(>RwOEkZ`45>M)LB_10_!vQ@zB(RX7j`s"
    "pHhJwo()+1g;fjh<>f)Z0SmLg8MO|(`*{`dKmSO=JTF`@OEv+WpS7)!T-tj#=A88ygZP+LQ1*WX&{!S4wJ|We)8-A|LuGG9+|J_-&ynLCm8!<fdB~A;;?pX%"
    "5U04wDl(_+g{AHtL#_GbcqoLosrq=;1$<3$yU=t|crEDo0DVdWd^EPZO0@$Hm7iIeHvK!j7rVs#$8$M0x?F-<rPnIQ6mlRWT>16Z=EPVgDasBIS2OwI=Is%0"
    "VP<gbZ1q1Hgf3)>)KJM&^o*CKm(SzC)mmV%`<XB22P9{dlmAT2q(YL~-86noziGBHMn_DUx_;!BI(hbY7W}1L9)l<x(GWbAlB44G5uebMau`8xdop0hy-pi&"
    "e?#Yr6LE)%=ZLCY>)g|TnjW(s96eCXje}fOk)-?7Q%{=e`T!lO1()({Iqud;TfDiFP~l;Z9+;vB?n4^R(?Q6cw{rH+!DoCFXsecoEz$RZ8dsaIBng6bz6GeI"
    "T?e1vwCj`U$TqZ%1Kr~Dv`vc)<t61i63fs!i_eM>H6IId6W<z`LEH?j_9^b+iS)Uy;B1|0-EV7=q`C8q2o6WDD9EOi|IF94bSq)Wv&VAw9wucQbTLrl4bVs;"
    "I5c*I%n_mHV=&jogHO;JGwrdG5>@x#sUH93`M8N=BwKYwCDB-6QT@pcB6B$M`)jsqyPR!=DBhlmu&lWuPj%mWXt5KD3cLh=P-4JowQNSO&p^*9^-y`VGAet`"
    "F$mMEkyF0R$0Q4$J~cBG*(=<E@%Wjn#efw-`|+S0X5S9$<at#BQ3p?%p}tIvphuE(lOTPiEevEmAqenDCqN)(`2%IZz`FXqgw}sGm61m>L`g!IUa%P?qi%3j"
    "2v%*OO!V%Z0n!{6;`h<b-T){mHDkG>1S$ub>9Gk=U$P<lpt$C~j}p-Nr_BeH&Y#Nk=~|%PrLzx0B1%xN7Gb93#rI$+U*l)0E}^}|uRbxSUf^@CKt5_e{?KHV"
    "Vc%H1g%Z-%bxaR;swT6PdI8=ym5MXLavuaptJAbB81+$ZhR5t279&e8J(oL2>bOuj>tg#k-R*AKIs-QPvtpl!N?W|aEpKpUz@=O6`pL41m_Eofh1eX7lhWYC"
    "8~x9-?l@yfN@nM2yx<K%1v=n*<GEn-t|MWBS=-lTL?ONHt)1N!9lPTXPEgH{6i}_Ytkt3yA-b@9fW91GLR=W;`Qnh?bB0ZHH=kPaW+&`vd^z1gwE<$RzIDjy"
    "5MKLigW#5nnP%z}bx-$%%fS_u1^wd;@1vS>t{(t@_<T|G;%thj1eFjs1Vm();qpce*E)Yx%zlTu-y2SYM)4!pdbPZR6r^<>QWAgX7+*Itm1`n+rRND162q(Q"
    "Sp@cYLkj)n%g30Dro%{wN`&DHE|`a)dEe~&<a%c1vE-zW@*F9UV5GywDvSjnr5Hoq6v@r&uj7M$vG?Pn2HSe<BGpKb4BXyJ;ORWQ!Q`6*$lQM?zi(AVr!L$}"
    "#DI}q;h~aST&!%Zm4{(1vfIR*=O@03bdwNa&jgAEXtPYrVz}B!-o7Fl(EL>|i}w0_D{s;14U_zH%zFV!{_PZ|l#2iRk(u&9gfrLXx~)Awyg}q@ba+4X0RF>T"
    "T2NN2p<dNXy>ePd0EM`;huVZ-HHV;lEC6+mQ7ezI8C1I0$dp>0w3c{fE?Hpg#XMClu1Q6k!q{u&-o4Z?cmkgn{wHMR!y=x$NHnXe`CD!>fv45_0#v971c-u!"
    "gzvpf((cVq@8byr)J+WM;AQxOn!M`qcX2`B_e7#CkA3QaEY!e-Jd(5m6j7*#E)dtg$iqh6$s~|_4@s&sHuNR_)S&cgW2OXvipuJ+a;Q?~HXpilDYxLekJe=-"
    "mQ)MVC34)a+X22s&IH2*T@4;uZ|B=lx4k+{B|?@XCQWW|h@dZ6D{p7$kptwRh>r2LaXdB>a4R(Z7NwslskN=v3=4zxfL*f%zO3jf)s$?_eyp_yrJRxxE+0-P"
    "QE(uBMTX?|s9#7w6L8u+_@TXG_El;NwRJUNQCmWK7DVToUXNd?i7wE9ipP(&uDhn`O!d@Y#o-0+6$r6LAzsuLD{~AWyVC;irYT09IeNsCzJ)LhM$2H<&zy@O"
    "LQ^KYw~tL$M;j_o^eiAJ_}Xosq&b+ztI!uq*+D8E>!Nq;jY0d~=-%&)_gLx2(Dxy)1wK$RB+&SBC}L}7!jwcMu_C*r9<y6aPIom>mwyIX$|0+GgMgv~o=J)<"
    "#0`qf7x^7gBYba(BD3h!^SmrS^Bh0C8~31V`3RUS4wq<V56=pWkWBVbI}m2|r``D+1ChKl{;udZ8#WC%N;Gvgr&(@a99J>Ya@~~>m!p*49KpX0A}1(w%(d91"
    "ZtO{phC1}`2@;>Y5y{~yt!E}xJ7IDQX^hr%<n@#1s2ike4hl<vSlHTcwzb)ToKy*G?51_)9K!ShwN)v?=9vj(*_Qc;+~INs&dlO){d+aBCGi5MlJzr^FDgD%"
    "hBqi*fnA;1omS`vlWl`|S;$t@Hzv<%1~1;;{ZdSb3XjC$^xTu*!?_h$iY1Cr2(bi}o~zW+$Vx^s2O+s`;Q(XEPkN~_;!5Xr%PZa<$Alq*L9M@(95kGGmj(B6"
    "04hcW1qyfj5_Y=3E+MaLfoxiw`RTf|vl?U~yt&*~vR96czbj_|J1nNxm#hegrvKX-ZztPJIFv(PcEdQFS~*}x{o>zgBQ!l`gwsm*-@4;o84>1B$&Rx<m0<ka"
    "mDgR5m<O3Bgw{Q7`I!~L7NoWfsYBvhJL6o)H|%G1W1`++n}0_C9t(pEvb2uT_yk5$O`6-FQ8N1pcgbtj@abfgE?yD{D8u-cRSZP^x_4m|P>efKr~!c}t5$Pf"
    "l4z5^19y{J+53~i@(k56+$qcbxyxdSM8W+y;aP;%liZp1NzE>v5W%3MjozQ*m!7*&`DT-m9m=K5NZmBpm<Aw8L?%70?)8_;F4F9;H3Ng=c(}_ffkvrn;CRwV"
    "va!`pIw^Y_7&n3)S+pweVPrwIs_0(jC5d$iCzO8+QU;6A<Vgl-cth}NtPqd2>PRsjEd<lCdSyb^GEDW%y@9DL97_YsxCz*n#=?vm)tejWfCyqxbWNO(&m=3p"
    "k-@yam7s|(TN{LGEref_yC^9*Mo!;rQLgHYrXBb{=bxeKHyu^zd`h~Z0m69d$6turm%YHML6jG9rsZL%YwKrsp_QJ!;gX0}Yf7+STr^7$yFx2<JcR4KKP_A("
    "{}}Om-&w9hIebFZaKsmB+iUejHhdQxXbG)FkN?gybX8~UaS@7e!{dgdm@9>GzY50J-9(&lXk5?~Hr~OqB!donjw}@tKaCc>E=~>ykLqEJaSQm|G&4S4#dD*r"
    "{43jc>`qFxYOf;lh*=}fyucvCN5z#HQuw8GX-ZAIuuMot+ylClW$-faeG#IbTg%g6>F8%XBa(2k?u$3C8#)f*Z+x$R{!b_-GDZM!s@w}Jx5h@ySXfqY*2}%_"
    "-4Me2v5qG)lfO=d5&sbY=D!;lry%3ZRGdIztp=<^TQ;KayNAe^)Vi`)@@(nLxWqpWW`#PzP~*K@#==tR7p8-hx$nU=@lF?zS&?HbwYstJOZ_STZH3zBXWj$6"
    "{^yXB3HEuY@#Ud-QKH%!Y$;pbrJSmLkJ>OeNl#)l`>GVr%+8Q+4y-S>JGh`*jgNzrb~Huk8QaBAUe)1mG{K2Ls`0*`o$f8w^;JFi*RDi^y`>Y5$DuEMTYN_&"
    "lsbtjMY&c(s8RZkAILR>X2dOXKjK8Yw_)sbsFI0_Q(0f-Uzkg+b(JRAebDP87x<cbkHD1&Q3VJbsHc#$-5qFiJ|VNDX^wG#JHP6)_0?RIG=JkWI%9BM2wkv5"
    "oR;|aFwV<Tud2e3`($N*RsRmkYoEKGAZkC1(o>_YQU(LK$q{QuJ?4vDefT|^=E*Tq@Lq>wc4(m~7d(0oDCXfvYd5L)UCtA!&F||$Uy4if=-3y?ApiA(lx)qs"
    "<52D#xL)umLek(&5cx~Q>hr~i17&#oU4;IEWss*jj|m2{rfEY+nAjCic=Jz){1kVOHo5N7?LqaGi>Zx3o`rJvZl^zcP!LYSWkAMQE=zM-m|uSU7jM~AlOtto"
    "W-69PM_AFK6&4w*J}dpvC<5V!KUZRm$G9~0Yp0lVQu%8|{_e-;u*f2%yHJzjTm1y~&USiCTb?YBUb&^ZTlca>B!ng}$c>cn_mF`4aIczwW*+8MAofukoXRfD"
    ")+7Wq6mc7}!%kOiYl5aaqedH(CrYDQR_f6d04~kVs#!^8b|Wwr-@`O@20!^WGtCr*l4&g@Ay%P+WE?MqbZbF3r5W?UfIv@Pf*ew=kXA&vfpU9|Uo?A`a(IK7"
    "U^9`*yp(^-RS9+Gvk=!>a1VuYmXwL{jKJ!a_Zwu@C;&LMz1298WbzEV!ka?ROyxb>{Atc>5OuBkhZW*lX&9{_QnpT|$FLS!yd{%+cuxzkYx<o~avcl9d2Qh6"
    "PPKRikgKGY!eqUIlv%A|Nm05x2sNmbC8eF239M_b2omaV2p{2OTD`4xMXKqI4l%ld&YwaOQYD>COtsMVz}ZO`hp^%h8m}36{#uS=iUlPNJ*q<nl$d#}IupV5"
    "StqJ(Fb)4GQZOBr3^Dd6P=UYHuFBWmd}FnI1#+KZo1KXlE#=?sUyZeHbV!2azgaa%2!~OR`eNnD4sau6n4W!#<ytj6$I^0PgCE0bihcrtVmxX)s7m(^_73QU"
    "m4F5~x-nL|wo{Nfd+hlp?l+&-nPPRExo(|7-A4x(S_WeJo`T81;qE3mf#N6oz$DfZu40fP|CUp6s_o|~h2~qG-}7K^WwjBsAhlqp+fjnqawH4cUV2>tSdmT<"
    "j_;33MRB&~Ii5b;S~0dZT8yZ0_@!sy1}ESl$puucw2G6&w<|5l$u!1Wu)qC@xD|($Mfmt1TaY!Ij>tX<bdhb|13)P)Rj7UUC<eQ1tPQ^zRp+MI-D+*ZBe0n<"
    "tDS`%xSH#n@ejtIxbX+e@ikrF#}wFWXu`kz%{e`Y>d48gx|r-+;EF&`ZQ`4{0J)@yt<ejD**RuEWdpKVJ$-|mb=p93>chWg#Q4*IXKzl4`Z50Ek`~xu+qCW`"
    "3aZ<B&J*`GoX+KL0pLU^a|?m{?8I<a+N>{KfRe3AF4)MGX9+JQ`qg=5X@8(rTlsP0+C)xWBHtolujL&}T&$o(Kilb-TNPL!vd+=AaJy@dZbT!pL@oaZN2I6#"
    "gDPv)Mv=(ZSXJz0o>0*FlaKTn1CAT4*G5bdk$e(8*x4JA7%=0ORjrfy4#5>^h7KrH|Bb4yAO~^&&Ts4h9D!7L=qi+8#$M<QVOi_U7#`x|Lucyf)3O#7{vZWR"
    "bOWd85b!sd*rk|bq_#73+uCOEzWKo-{q{7lMw4xD5o+Pazag>he2i|aVRv}<qDCNAG6#6RoXN1F1&3*a+wAVYQu$$Q{p(c<nMA)ePqd!NG%8<xiI(pY@pHbV"
    "-T-0%=hneHjtff_>AOE)XS{rfFWOd_DjO*0Y%wkHt6<9oN`R+jvgPab7&w&>Gw;A^x`*u|tS?YlO*C({Y{iU#Zq3>4)`vVR!apb4EbYu~Ice|P7QtRwt_NQq"
    "I-QL*)E%9y1~&hQ7XHdP=;)|_x&&bFr`oGeshF~EpSoqeQ<po_@^`Py!i^sqAy-MOUuz}=Efu*XMS-!^X5?8K)z4T?ck{xZk`@junjb79TXJ~&IFSQF6dY@*"
    "9cXKX9|MtcXyUDk8Mmx4p}LnpVk4o<y#9;))~bO02Uw%|nD9ELJ^mb+zUYK+66rcCGf8rgZ#!(5<8e^3xUrQO4M#-eESkY`#<@}W8a2*fjp=X8@QH-9T}k^j"
    "P~l)|v2e3<1>gCdKcPI#pL2T&K&Q5@^1cXJtk0G5))qNx{FMC(hhFak-wQGJ{r<$_Yy%G~gF%Y*?<7;%lXm6qK)0Cd)JS;|!mILL#P`B?c|Jhi$@q-#T_wuR"
    "^VMo;%pLjh0XmJ+hbx#(ZwqoWNC74j#HjW7jM}081=yMjkXnZr|5ZVRriJuDIndst)D&EnG>U*;zKdt&L+7IUTv(zuqVo~x{K%Sk7kk^3bw<1dBL-zdKob2r"
    "?xTZ8%M|*!?5=qzms|Jttfr06SM3-5--(W02XZi$fvd)0E+)2^%b`D`+=Z#(fMhAq1p2alo3D`Cok`<~`Hnr5vD5m=yyrJkL{szLWdNj5`!ysuIsGhBzYg>l"
    "J;aD5Xqz;ML_BOla<r@V<9$13dcA2oJE}Q7wI%%+b!dLikxN=DH^!WJa-%$x9?umT5=ilcEE%*W?tSo=`JfUiSbbCrH%~@q60zZQv5Ec6hEAq!{^@D0Lo=GE"
    "Q^HecgIHa$$TD59UM>)IZVrBo($RaM`jVw{Gf>PmzijzhXvzqeZ?nr9L#i5vVod=i4@7#uSrE7BxO4z{sJAZ|eX&qux`J+PvZ0{zf8o|^M(t5Y6%3{1;K6nF"
    "EYuVuwrZ~zBO78TqE;oj`2oXg<<p!J-UQT%k`|kwKf!*uYpEeyKFgOr?KOe*C6ALB+AqP))NETLoIvDjf)thJ;;5_PP}Yg&B}m>SNGH9$b0w&J#z*)Lh=t=-"
    "SXaC&&Cp0Ln&(DLCqIE!OOHmiX_<r02y7q?j}OHSR%0y{?{pxi^L<i}eF$Y_81K0qXg=S{@qve?dJ4cWIvYcTTF@&wKP5&(8k;`h_E;M)DoPa>K7xM05nq7Q"
    "hc!?8g5W9#Te8sboHY<gEeAvq8u~$C(wM2~3}j7O_)s;f<Kpa>kg?<<#Sf^kDAu4aC3E5p!PTKaqfu}+M&_}$X8TG{*)g$m`JnB@1CC4NgM{iT&;cHQ7et(x"
    "W{sg?pTm3%jhB~aQPEAp&f;!~qg1_s*9k$<c#?V9nwT%xvyH@TjoU^12@Q-P+UjgVo4t|OBJZsCxe5&UxZV|T`X4=#@bzUJCd7<UdM3wrir+9<Q1%YDL{#xQ"
    "r>f|h^=-t^24lCol9olR6j_}-3D!f`I}-{wt0ly~g4%{NFT=(G5T&=zO)z|PR9YVjt>7I~mGrs{=-kLU(0@pG+cFf1K;@69oF@%UV4F~g_*FMv0*MOBG)6H}"
    "9Jm@$FQ2dsw(2n`llosYTZql)JiKS@!-kdwbp$p8MNM$v&8~PqT++dcik3#E<8Tb7MgNar5hwsC*(HCfCJs{*CgA|*ceCmJfS7i^K`&u_!6>Pel^WRLccG#K"
    "1e=96kPjSS3xmOu?U)j4CW$~PYj<ECKcvM{<5LL9!*3{t=ovM0m<&$_C(f!?R;+^J9C%yVk&MEcZ`!H#9Mki3M7dD(JoS}OSCnk8a5|&6b>`lbF0EY0Z>Z?@"
    "VV6@_Y~`X)!S>dlz9{;_5saZ6+10Y=m{bLOU<`A#{P9T^+L!N{-<|ynRr@YKe45v!8B*1HfS%zQY_}+Q$s7Mff0n-#rW4V@Wo??YL$YB7=63oSq!uP{-5n`4"
    "+9?$MjTu<Ch_XM9$p|XZe&I5THCJ2oI?<M>tPxu&@sv)n)R`Pw@(VqGWrrj%$7cgGBjz=BS%W-MM8vJ0l(C9zgjnEiDl!7QAu)+|3D>m{04LMQCcUN+4b~Ni"
    "t>G>2@+TYjx7(dun|yaP+cQU^u2z&_gQk|*x4-*&&Yaw1%y2CUl9wENe|1TteKaMb9NQYRrrtllu<BpdDHr*Rn0-#<42)0IwIc*^z@dHXlhAvYFrgsOzWUIt"
    "K_d>)00y&r-u|rlvPw_3RGr~#jJKGCR(mS}hTOe&jN#9FoQK8jOM42L&|9q|eh~=*RJh8~*pOViBr(?g?ZzCgE+NB72_$m2fYTD~xkjQ}jTUL11eTj;@k-HQ"
    "&RmtmlwtcWIP{me_Ew{H)f&eWI0Em)4=8i8-cQj(_@knm&ST-6)5dM#A}ARVwIGL=!o86kl>U_<{&TAR>ZmJXnyMp-mq*Bd+LNchDFmR*aR&O3g(XxILdu8K"
    "lx1ekk??F^144{-GpLOJ;Xbs!?L~+13mn-1wG_A2%C&>w&9w2e35oGISYH=iY$A)VrXjeoo9aHopKuHCuJzubP2SRG^)GG_z)aV6qf4x;w)hHs4PW%iQ^w)|"
    "TgpuxkWEB9@hz_M<{{jbW&qBH4h<`o<ZwKH^fT5i%(=O-+1~yH?_u3r;683zB7k~}o$3cs5UncDE-mN?JjF}eeA2yl>}l>}LqDGRn6b#BN-oNMMGy7HqU4!f"
    "xfq57!{3O%uVtUh3y1IZ$Te{JwwmAQ)Jm9Hz3`Fq1aMppyVUJzB;)Y9;g5iaGFl@FaxJ;4Te0WR((cbw9e}6Vkw9_Yc)~+?14{jO$cR!Jwnk<Q{CM1Dhm%%S"
    "&xtLD%So2E7;f&P6Y&0_@yxhU%v<s*uz?XxbZB9KqYjD!zel({GxMn^s7Vh-OgZ8!-yR;VyvT$TV0w6sW|)Z|u-ZF#4hzwG8LwT;AQQ3a2$@Mx3?fPE{$sGp"
    "O&Ild)F`-@IQF^s>BU~dE9TPSUURj%nkI>@x@$VVE#2)V;!Q3}{GCuW{Rql;R)-x^)9wOe&MU!Qy$8VCS%Gexkb5=A2`DW%KMUnE&fIAM!3;BPilKZK=v6N3"
    "wb2LpgGSCjfY4UuRH5k6(V4e66;X2w_|Lp-Li|0AmKWw3M#E8Ta11>K1ELFMEY8S=S*Wq}t>4i!^>q9QWD1CcEBY0}AGdN6`5bn}yhCg&h;4l(bz$F2Cy)eb"
    "823rM8h%EO@2$h?F}%{&uP%cDHRaTOV%wD2f<&M<W=lH~`ac2;z+UzpC||0d7`Vr@GVn<k`2se1y4-jiDXBGY90&@eR({vy&)p8N2#HH<c@0G6&T~AnC+>QM"
    "?@mZVN^!iCgtXCdBX5a#U*Rb9%#RU~!3`(}@btF@nuBKx)Pyu2;3ZHmel(^Kng>6%>?2OyKRFbcY0k9OD4Gr;lJC(j#wjQ^W=bB_MyEt|&JNH-;Sc7tk$rT8"
    "ou>VUrEHM06=w`3WDs(<4YRFt&bK6fWgSyl67D`zWzg^yqN_XaSvokrDBVrlp8jInjYcMIG1Z3n7<0ukBDZ57<)tpoN4ID1LpG=%HmaHeU;IpdBg<xsN^K8Y"
    "7J>UeJAc1elYT(YV+M9PvLH7}!QM&FYC~6*I+^lu{Ee{t{piNDhLcEM_)2imltrae&dn-uV=r1es+?ZK3U*il=d-}*(|wApV0|E#%1u5|gzd)+5x<5NtMV?L"
    "e~O0D4>X3JZGtcXT((#q=vsEs02+Z7R_E3|xCJQnN&kLYnz_9T*@?XH%%@crd>mR08IoM$tV|lMpra+1!+$T|U*;5XWCYT>`s1Sln_~O%x~KHy{QPWONF<!&"
    "wZiI98%c{9BIE3o@^7ku<0J6N(7gYw70Z+SKk~_-jTb3$0?o>8a^qT8%?UjDqygV4B;<`dy$MH8FxXCAVhavF!?w^#p$C@FJ^#bBo*T7ow(iiiN>m{NX%@5W"
    "@`^Jr&~=G*2UQRZo!kyMqB)1hme0_6^Rh{qvOX-WN&9I7kypW}_?SNSo3>lT&!|i(I9rhEXRI2{hc$9&%mBNGsEvadN=P7NsBK6PENNk?6y~j$5ERHlUhv%1"
    "nOl8sS^z#^xJvWBQ9NK0uXt2M|KWNEz=Cnw)YtF{B+2034k$$#aCyi^Fkik?Q6wj#`LJ}dSBN)xA2Sn)n~#ApGTJrJVfGkPtbx+FyfRG`I6Swrz%PR!1Y7#w"
    "oid1n@N;rTC*`K?cVvFUxgU@3zXbc|c}ShePsbZJsto(sMcAEH;RJOvx>U;^d}ETYYQcaPUr&zEV_3EN$(~~|YXN+|d3glQemSr0syw8N@%#hoBhs~FWLe&9"
    "jlF(@Ov??67rr>YntZ&UN1%oxIcG9lL4Kr<J(wnp`9%M|j$d!*UCZ)QTSwMvTN=@j8h1Vy+xz4~U>kDJcYYQ5&2n)z_^4GLlf2-&pYpVo;b#HlWo`cfjBTN}"
    "LG|JQJiY*Njn7z>$>Za?4Gi@pT(o!HIl`DbXWyNs!)3Cho_xwfs|pxb(~CC;T=R?~0ldcZ7C!so#Z;ipM!|G5$_RMmPL93f456cvvXO7FzK(zlBn1_`Vrp)7"
    "Rg)tAdb=VO#8g!RUn}E}-*@naQAfnBT$rS^A8a75vF2a;oVvn4-0!WqIu4x$hqjiMoSq@=&?AWL1h9Mf&8CLfJwxCV=}2#WESA2;+QdK*{Xr5aRl3}tMR$$T"
    "CTM`{AQz_us~QLp`~v626ZXq@rY0~F<Xe!ei*A)M0z@o}gv%3;hQhj+fp-32JnrtxSRFf37aYPVJ7voSw`&ip*9!ZG#JTM6&ARhBn+&&$aLhf?Knquh7+>e+"
    "$^Xls14RqEcv!xRvVLBBW2Zpdo9~g^dPb~kueQ=(wmIHs+#6@+C_t-Hbg9<T71=Zfb@UR~L+sn;9;=K4&Xw6y2XXl-!?sTp)#PB2r4_=z?hAcd+U_fRY)1F2"
    "wX}p#Mp!DoyxqL8U6@Hq-EdX?D2mPL$H9M)DRBC8P*<K&)c+~gi@hFLnZn^3vF_PV-u6Ld9b??JM=AO~STbFeW?w)v<oT94wW~ii|07AZA=$8?5)K<pXZagb"
    "y*M_H)tIk2@{BJqGKDLR5z^Ds`K(n5goY&%RS>^PU1FrPSL={E(!%M{1IkBc%#&5R7D!)a1c(qOU_L@|UwC$b{E`L2og2JF$)QA<dd`fxfgrg~G_c5#bC1!c"
    "mZ5`xi)aUfn__q%gDUB%aG9#E<!-$_nLA4I=z6~`A6K@@mD?kpQ^v<<0%n&N3em?Of(ee(JqYD8RGUY;wxXU+DcrA|r`d-b0^6s(FV1)Z_TV1fVo+=3o9`gQ"
    "zNP?V1-v0lM?Qs^h>zJwBv)=+Q7kJ#&<;QXIWHNTu8TSi-A;CqOW*789DHAt8iF9Q!WA3pAqSMv+v2<F)LBp8^ZFHBZPPm9CBC6J<mv6jx>BrRK|1MMxwynI"
    "3BLhBeF1#OuojdQ*~C8iq@0Ls7dodocs+pi4*QfR6jU7K)P?R=uhqV0Me5;-t~;iV8S+mxB81>h0iWC~mv72X|7eBJ66ajM#$T^#X_U_Q+4^{f!e+xPQ}1jZ"
    "O*uq|Ol@dcYc<Id$-I_`B*lu*l0H`<#i~}n+_|kDwgCSTO>G<X4;hTxaM1z*fwH91or%=v2j*T}*CG8DpT{4kD%2RKD5<yQG|mdvxd5{U+Z(rRh$Tym6gWfA"
    "Hh>;kV(?_*C5wCC`bX1A0Na5}SBC(d1a`UCav5Yq8xNy`vK1=svz5PDLB==@;V@nI?qj*9>0Y45Fc|+;eah_i2<eRa_s?AV$2k;GNjP(DlA(BnK-V{5^+dE("
    "ZI_Rob<z~Sq+%W!&JysWCU#@~4{PRtP03#XlZOkVxGqr2_8s*Gla3o#`OpX8$N@otKz=jy<(6aOUS9YR2-HyGLL!I`zO~^ji_-9eCZK2z*96&2LUpYx<v^Ao"
    "%oHU2>oO9l$XBEkw9kx5oa<buB+pHAz;UDC#p4-%)`DBcWr)G4sXe<mmEszdZ(T6SPMdt>eSUbpy*NW1WdT+c&k8G_C!HuSeS1d@SEB?LX{mZM^Non$YvG*}"
    "Nv)a_+^%wd>%_0aJK!aZ$rUmpRdCQD?g9h0)W2>murUvMzEe#x2^>x;8@Jm;BESdB9d*>L4uZS$Y+uwqMo2gBNO@H%y&^>$=Dvphl9q>`B_=A;-#C^yfo|zt"
    "+K-R8s{UFy^4Tx>v+Tr9aE>uY0Q^$5V=_I*L~@oUdW0fLv;nFEin_e+G+Jl{Qc2ZA@+6Wrc$=3HVF7$l<W>ez;WYjNKz&c>Mrd;^*e+Kt)vycI-rK^It~p}|"
    "ZjLd}GbeP;3JM+%C9NX8;kmM<8Bg+islm}k1$K0BZCKkm!lC_AHvTE%8Xsm95(y`tJo4oW+`a0>{W!S~V+lwGu8d^nN9kbNUQM+2=S--WaWtgokR|g8KuUX5"
    "|J;}B0$U+~#eZ$ucZ%gwqa9Z+!!m0Hy<4M0w8j}?A`sQyXf=mTPlnDzx<LwNVo(eeBh-T>yp5U<HQLsPop$ED9|L?&dW|ygn&A2nNgswLYbMJ_PJnFZj(W<a"
    "8E>oDFMQNTj1uw(jGc8=4#mXqD{;i%$qB$>PfdXy!|sLHwRt!s+k$*JRGh83t!T2@rxzta{B=EzF+1RoLy)`VZ?v8|S60V)l!L<=FN3EsPao3+#W1*8&&eRW"
    "XRm`X5Qb2WdWa~uoqkEs%c|twpG-^SEs{~`bWHWDlih5Dy0?O7cINKfi-t^>E~Ij+d#Gt#Z4`S#akm5H1CSwEv3Y~0PLin{snc`mUD`4`x5p?qS$jKQ##aYQ"
    "aUa^{8Ucv6yCa|P)(9Z`pl`jPV;LQS3?id!L#QK_My|z2e%FQ9YNCv9!aY=`_Zx;vzdtwC_(jjS%{72|Fn<o-p!ZU;g=hsNCxq$dz#=#{uk?kf1S*LNb)<Jn"
    "2w%}vCUMn{bS-@KQm#y6ZAa)bk^aI1NY;u6zI9VdK47AiUXU}!{nKH^z@~noroS}n8B0wtXA^jsbXcbeE4!+HuLATp^HO~%c6Uzi%arHQj98d$u{nswn5x6+"
    "|B;9{hx?&$gfTrufouuyCEn3J*`-8JY3WjEm_f?!Wn@$bkuGQ2Vl)_>MkF;y=w@EfjSbj4nyAX;A2MYN%8@TxH4yOb-e<isTJyn&;bTkpe$FYh>Nmt$Y8s?-"
    "ZE(FE^#b0iMp5Jn%ezSiv$}tCpyj5?xJV1K1c?NrnjKD*b~F>#?2(Icm0%ukD`KJIxhNq*#X<d~=MrjMf4?tEj@8@d?G@1;ef)l+<tAcH%}~?f|IO&h@SqH^"
    "&+!?;(JQkGcl~5P-De3Ea}&gnLab`s@-TM$b8uQnqEI9#Gl!R)A^czU2z=^cqE%+4ZF0KtWIVaw>ZKjhilJqi3u5o6!VM-mkoOy$t3oYZP}SiBjN%70k%=_`"
    "0F0otka;&U^al2!NOsD&oS=h^MapMgFY3_dmNxVedzlbla(5gR)wAehn;n~gq7j$pz$9Lc_5JUZdlrp!NM=AVK8x?UTFm%o2<yFEdqAb%LNqx8^Lkf;xJ%l3"
    "9@|4Kib9BY%6^`UmF#r@G4P{n&})Q;?m0R>^0BVsq*+`uY^|NRuzLuVVsG-BdlE|Et@ypUV=~WO`}6&9sg0_!=QN_HhR8tsIZ_BoW`@ok!~4HTV}SS=zby8V"
    "?(8mQg0oTU-RzdtGBOCG#?$H$m~(lypn;yx(+zjWE|=je;H!-qzFxKBX7Rq2p5n*wpsG>464=xwqE;h5q0KAHYJZ3E<U7zz?2tf*FkBP6STWr0o&DEHUf~hP"
    "pp?glB^Hh>TnnHye6p!uoT&Ocua0)gkUQ2^9D*22wb*lx9>tRiOP>#$qG!nDTV&@xLP~uXjg|(FUuxWL+K0EAPa#-Bi}4P$BB$M|kIyk%{_hl+7zrFUhRDBj"
    "#;0=%fOPweeK}S(I=FzaIM(K@S?Y=Y!sl#M`gt_|x^DZEHw><mh-R8vt2FMN4-SJXtnlk^=3uu#+@cA+AGD4ZubOVMhA_|M%hHNGp^ENLPYFY9sIWc7BAboh"
    "KxTgprJ^AWaPk8vUaIM`+}*LhDbf0|%(myEeH4ij`D3T-^ABs+fW<1Smv#}B(M2=?L@Y&@Z-E>~=jN=$9MHrDMPfrLs*GeoF9g_TTa8UOFs$kgc^UJSV!5Ow"
    "B{c#AEAwO}rd&Ln8}J85V6ZqIP2Af;T%X5wfPf3`f{gqBIBT??k7u_>(Ur2@Aa<yK=k_DFJVH7bF5{_+7*1q@MuqALt371r%Xq@0@+&qvdwP;G>TW}GLSr2k"
    "1(b#0(=jWb$(g6DsRx(l26Gsg?y}akrdWE`<tEk|l$}=U>X;3g*CNYgVL{>Ha|NHsKYxXP*jmwyfs#x|f3mUIxR%K}w(uprPS7GS0m*>D*3T299CSgsKlv)T"
    "j?u08H6w9i5Z`OjZzPG>BwjrHJiZY)kbias1X}q1N|`g*Dfp297<MQ!1tCU@XOz>Wa`ygs$T3t2YYT-`uUAYLsKD?ib>CbI`8PWBZ!m3ENYd|fmU!FDGjfAZ"
    "^+9Z9McHwmXhc}OZ$gfwMyxBd<vXzzP^r)EI;d8-FDH$87JHn4lA>v~kDBcbO2pjjp;S0Ixh7wNOqF5%1)*Uc+KLyU3J5sCby}QLcc&4FTrHj8s<;^A(c?P^"
    "^|V?dL%6aimxSo7JbTXIQL^hl*_90gQ#9?NTY6Ji@E_g68~PaR(9F$mP;!3==-m#<_q=u5E5;Fo$eBKt0pu6conNK?aaKoOT$uAgA4)FhNkyJ9K}iaDdbk|9"
    "#J2#iv8IRv$a-wH4RF`y0n04iRcoio+fg_cgyV?wH#AAjc)b<O<%1P-*Ph4V!Z7P1(AVbR8tOVE++!GtpIQ?jlH)kRNKvL;4vt_pjmo?7M}+XlX~Xb&yTMNI"
    "V}4Wr_Bz*NrWh(R08)-`cBSptlvSVE{(YHB*LtD=D;`Oyl0mdGoV>Wh)U+>u!kWs3D7N@+%+CiwJ9g*`tHz}(^0Hyw|BVvTYr}sn*39$@t|6TL*i3(gM|Y49"
    "o)Y2KO<KkXVg&FtRIbC01itQQ?x-|rv#*dbQ*}E(O@v;WZI^=f9RKk9g%c+sa~FCiGJU_jj0dV+q7U|6y1>HyM#r`I-1(T?@t%8=yXEHlX{q4FQDN|Q&%mr&"
    "&!nwU=M0mw;s-c<T|_|;q=Kt5W`T{wrp*S=UC<K*mMq)P#6bi1u+WZ*8+H__lFYAZ#+XV5OCClF=qm}_C04Ko=~H<cZ}ZsRUo^q8vS;;2K84Mm%`FG>5Ux1c"
    ">AH<&`_)-(9QA#z5)eGJ?=-qYC<N4)#mO~QhWSDd=gC9~8)~gc@f^_K@>@9c0~$8_j|rF4hmhuetTSxeQQL*W4Dy}S{ncfI{=nQ7nb>r@IrE!KX0k{rrMT`7"
    "b5P>9Dx}BK4>+g|5Zc9Hh93AaD%+HWnJ@v?90ZZ1V@f`%Cb;kJ<n;)-i#4cI>CChRHe;?G!c(yGKP+C>5%5{;F|}^|2onRa8V`79%OY9Rf3fzlsw;jZDvpnB"
    "@Bv@_=xl5ULq!!hHaThxyE=@4dzEyq?+)1BMV1>?GWRP|;H{7oC-AJMBPwK4mHyAA3cL|$%cBUDk2>zBpHv<G+E5H%7yL{F$7Bc7fQ(3%b$*wgd-H92`~;f9"
    "ma+EU{0}`jMfV=PP0C3I-T)OkE(GNH`d-&8c__9nJ#0eQA8qzN9$=5g8qHt%JOfe<e>x9~+#&VHUR)5rVEjJ>i4c?|Ff&1p_8W#`h#x|3??>I0Ce?E&HkgzY"
    "xfNCxpB3J{wCwbRdEA`QVX@?B3GZ6s)f^JsMGvVhQ#_850;T4F$XrS4Z2XQ3HX2zsWDQKbB33#Oi|sfoE?gZ@WnfbEgU^9=KOr0h#X;JD0km%vk;o%YM?4=)"
    "7gG>EPl|%p%^NI#RBMpRPc%p1TEYfp$J_fI-+E!5?dll|QIma3NhGDNbC44>23{6>vpd!TutWY$b26Lx@NRW8_lUSg7z+$j^6$Pq9r~q%SsmpIYmKt(PNuTM"
    "V<o^FPFcY&DKx%k)d2dlFW8o0v<9ZCqb3?%&&manuw5-G&Z2NvDXZ@pQrdPmOoJ6ASLA-c(BpCRVn!w)5?bqUQ@o*v2hkTdqD$#P-ttAj9Q{9;x8)8`==1J5"
    "WmVz!wE|e9um_xla{o32mpgX3)q$^VrqP<z#I&t5SLuZzDe&~|lNyaIR}VSJ;aO68MQH@o1N@Y#^$+ObbA6fp($WQ|ds7JT>+5`?HL{fXU<zOz@KrmeIpFXw"
    "j#rjC?`pgV3rl1FJ?aLC-RACs9v-?2`SH*(IDKE`=Wf*LMCT?D`XE?#EF~UQGLP8LeLh|d@phsASpyT~))Fn-J1-c4al_|e-)vClCHit%1F>OpCh&IE52GYp"
    "oUwQ=bAR4o!s^X`&U3$NTPcuX?OQjKJLj&C$%vb~t3xchfPsRJJnOQ9Na$sLP1*xVE;|6(v>nQ(o(cbR_j3tGPh<)M^=t}((vUAf=(Rh14{!d@pw;ufh@AE="
    "KC&v=#Dd!WHJv(A^I!W@{cpDJv`?&lNlv%GJmgSn8@65eYpH(MD*T|uIh1QXi+icKvMF*Y4>lOikYzM6UBv!_wj!q&yp&#fM4}To+a7ldNpA;xtHT_HN=~Y&"
    "L?L`jy=pQw*)&eiHj7RcHZT0CU2DVy<9b1_C_~d7YJCBNO_3+v+>!GvR6ixIO~OA{TSs<8s%mYEj?8iHE9lEz0JRgl(DDTAf_fGh4$7M?;2JbDjI8%?F6(EL"
    "DJ(G66{QGq=_K;ThYfg6U0dl4!ImpRwcWPRW0b8}0?tsNnp-2>Q|pEkwzDo%f)v1HG?(%J4pI)()i3FlcQCte$?{2+o8(AZ%Fwul6RChQWdK6)KM6a7o9kdN"
    "&#e4q9v)|?@gZLfSRE)W*Y7^5BX0b+gyGi(?puiwkSx&ONU2cbiLdp{cP@+9gDNrOi&$gYZfoHFksPM=8cr~u0iL>+0+S}^=I1hk2?1w=^04rKXO`Ro;}6(w"
    "_$Cd}?pdAf($ybumNz;D7jDRGXoTc=aXrd-fnW7oLE9M`zUL_rs18v*hJC^<UOiqXHL6by!JjLR0~hem+yy62SZ_R?*O!Y;(ri}D4*H?*+e4o<e_SVKC3;b-"
    "{EAq<jq#>w_78EN3)xpm^HGR>1be*Ae%NO|B~qJ2u4`?!!VRfOQnL^%JyP!Z@Nr$z#Ty&KC$q32p1vI}IMntP^Nd`;pILR2qq<VVN=M5=K?~%nS8w-Ljn*XM"
    "q7w$Xgk11FkoVxL$Ya(O@a^k5i@_@7oQ7bFH*uqjsCrnjY+l>(Lknp<qa`dU+%ztgm9}Lq6<w0$IzBq+CH>k)1I(X=G5+XHuBJWVr_x!#AD`eF+Y(MEpCC?)"
    "Pa1q7;X@ObE&l%#{gH*nd<NxP^Egy@u{dM8M~`k*$gxOJ85aqI{5z7mEq6|<Quj;LW83L#3~EM-(F+S!jIpEnw~AShZ1#Ev2$aZ7t-ih$%4T1mjc)iiChFNi"
    "F5IyFSeBwTR2QqLQ&YNLr3)N=2RbE`m<m0tqxsCYjgQKqx1l=X_#WMn`dY@Iv4DWw;KE-r28K>@Dd}k<N2R!abyG7K({^CXZovFvDj|<c!H7s1M(`Xi*VDXX"
    "4R`f+gCAen0|>8zkZ_`dll7ZvJ<t+*%a(DIo6EG=ShLHW9ho6;26xSBd7z((?XA^?2@4~$z3n(n0l|V`6n%`?8_N69{zT~w<pzJysH*g4I8_h66Rx*2PtHUm"
    "Q3;%*!tu3mGBC~Q|3>g^Ezeev&^K9#^!<h3LrrGfmPw{Bo(+a2YJKjM1KGClN>p49LFu`{$^e|#T+C~sG>z<C$Rq_}&GsKBA?Wi|2Tlq5y|ArufpCK0l$5VD"
    "#HR`5vI?yfsPLTmks_|u9wS>tJb%aO^h$96A3w0z$5E=OP5o}mbRj+Js0|@68xq$Z9ckOpJxdxcWA_@~TVUZ&8dDqhsz=6J??QCD&EMUigZMCbQTqA1i7oW("
    "tZhSC=Zw-AyLZ67=Q#Se)AG-v@w6C+5Ih2L_><txf-8FEPqxqW4wRL4hW_+-*^*y1?B#}aUPuFDYe}FvE6wJL(knCcCdQAZ0S!aL4pKJD^+|EVG6fiRWH=50"
    "-K<keL5<jq2?A8vA}Pvy36ilYH;ce5Mb5(?tyW+P`F~9J&;UxK7KT+8p6#eM*V(V@&w!Oc`nP6V&0ic(-Rz4mO;9kJlDJT17gx`vz&r`d^-#-eU!gJnJ^)s1"
    "%9a+-AA&jy63m|<D^Wy!0-Df9K|}22!VPy51-A^Xm%{G=B(Qw9#P7Q>@XQ4dtxT}hTn>r|waS^tKvs!isvwUO2mxqBtC_YXdJY#sGBVPuFcG!p5(j0*=)m&n"
    "zLHTB-8Q-wVB*Sl{t>E*Yr0P?^~I3KjZala!^MxpEejtb_xPlODO57|Pa$_$uG62%#JQEg=QW4L{c}p{F7KqnQp)nhSzu70vwi&0>@L;?VeIZ=2C1f=$ABB^"
    "Cw;mHRG?2&*7N3%j<UB@BGK>qsW#32qiz&v`a&VW2A16r+%Xh_iVZhpq>M3-tG7=s`EKnMOiMW@L~ZoWSzN4Gb!EWS9W3(L=d$H+c?EC)lOx+<rvSaH!>C5P"
    "0VtaN=gzLSAp;jRp6CyM@*kMpw%uNdoi2#_wlhp~FkgtT`|T$xF?G^y^KqWab)TL*+UH`Aj9LYY0@k{`RnW6I8q5BKDuc09Q=bLVLq&2UrGfKNz85<g42?}A"
    "-qZGI^MaUg1e)5Jqhln;oiDn|qf3Pp;m06OzM@|AkOy^jJ^~C7xuG|<rF+>>+{XY3s4EvD2V&MU0LHrpa}P%;Qr80Fc2j1`z#?=q?@_-cZzd9f&r|`xcp~cB"
    "Sl)<&$j7qur=cb;?IIDGXp-w=O^9^FGC!*%rywEpdIq+tdx2{;>V`$XpOFu!l^solPh4Oz!Ple$8GW6rWI_D=AblGF#?)CPuWdyCbmzqEr1ic&L?B$o>7x-6"
    "w4I5-!q^Fgx(FY?s-3%lQp89xWb2+&hwNXsVaYYPt?MEYY=wE9Q!o2%Rx+I&(pGMRLK`jMaauw-T110vS+!qgN$KQH-Krv1LBbN6fA5M|=UK>Mzwa3#dFOBZ"
    "ocyyprPPD^>%yw;rHM+6rtfH~xkM?Z3x330+rT6e`^;+P4R87HrNy~bDT-#!&201+aaGm#6}5FD>PxOnXNefZluRD(e^-DTakA`dMWT%%%-W4h=_Hou6izR1"
    "P34ueR?sCw|4jJFTJvH>%^w)%W(Ydm@0ry&{yy5)yjABYmn?c-m(-R#vh=VowF=kDN=N2Nl1b4oJ1Ym<q_Cz^92lyPxvsmBRFI$>F!Doa0%rU9{`SUV^Np`m"
    "81v26+7y<7z(42-d^%@Y70zw22LSr|9hb*{{1Md^y9R-D@VbmVE8F!6jXmnVAeATTdNinj^0_!KwF1}7;)cGj&F=VFrlq;qg58gyBkTfLddggh7=OK<2}Bk^"
    "IIzhp*Z*eX*9RMu-I5D+{}u(LkmZhYnYX}FQzwTu!)E*S8RnzDExcIn|J?fJvR92HB01HXz}z<+T31=Ww)Y0+{*hSAMO$uZd;(k0bjjKe8(Y=XTqc1PRk}V4"
    "CLv_0WhPwK^@Kf?_Hd}LPrJ}$iGz)$R)aKNexMVT6`B(xF96v$O{an;2<SIi1lL=O7$3)C1yF0brGKaVL#x=8OSu2si#*;aYb7L+5iq{P_{0*DBaT?yNLLQ="
    "SXr42_LR2Y1JPp^)jF7^x1d~FhKYG{D~LoZI%nUz-~F?dZdnW<r1kdt=Xtx10>tDnH;8iDaTrJ&Lo<q|s(=ZNr0#N$O$+=MqNs3Jmz6)%U7vRThNkpb-!`#K"
    "*vzcNxf>cV=jEpPw0D92F`o+9!Oe|TXCO1s#dh`yXli~GVkc_&_vN-0#=l?rL~kiPUa+>_8XY*7Qb=Te4;$c3wa8m}7r;c6t6j~4SI>SQ%FTgGSjJWvcDR04"
    "4#ToZzGW72)4CmkzQ`vxW~xtN`m)n?9<G7s0yFk!64>{DDuLluaCWIKmUj8&`pwk5e$vl;xNqD#@F4;$(q>dN&&#I&NBps<j?Y($0+{n^u~-#s%1(rP1ym+F"
    "7&N4%k}-gbv9xsYpG{Z|!0&Wp#^GW?`d2y4qXudFMm+l0Zq2df7CB)XJt9rx4-7zbpMbC#@X&=GRRxL7)#P!qDLfy-ww*0EAe+Y`qhhD8CyJ5~%WNp7YG8{8"
    "#TqHp_r?v{MKeuKK0vkmuX-1ebesfimI-OSd45FoKZ=uHSZrX4ZgLh!LJKNuKR8Q%JvtM%26n3roJ*W&(5_L9yUo?S_|YR|^Y}fckDN{@!dX{YGB*d%(v$~<"
    "8nH;lcRmU`*qH=FfK+ErZwW&jz2BcU!VI7}cR9R;2V1M`Y#zJ!_R(K?JrmAZVvnmdLt~#XTt#%E(0B7>3$VtbOiv;0*QfZFkt9TQbR<3a-ITAPoErZ$E;51?"
    "Bc=a!=c#<F<gDfBi1nd=5T(Ga3rtv!x%>^~=;PXBxMtkZ_+b?X{Jzi06sDR)f<-Gqv2T;Efj=TRyFiH~o0e?#ZBU_VhQxk`o3)z6lq!lT&BM5|geFt2CmK2-"
    "dD5E;W&Hey<b)AH{dDM*er5OmoZa>-yM+>C#l(JR00gJyOU~j=+<Z*f{&V-b=#jZV{MsYC7GR>lNeRA_cuemhu^`K=##vvU<R&9XtlPXl*DfQJGXM_Q^r8F8"
    "`$-+9s25vKMUE>9+<_&xdCd&VF-X2q)Kte=uIs3ba*j7(ZYV%UL)dEK2Sk&=kI=(5&h#K$YUW+fvH0G}w@~WkKV1ZZBFSmw$;^!JSl79Cy3NIaCjTOv9BghW"
    "IJzJE3-Q{N&(~`9FHc6hd3wD&LpCP0$=w|&-z@JHmdouWK!f9)qnr$Y#PSd38*)ZJ1c6jrC_CW_Iztq>+MEeNs5Kn9_)w+>&_AshKDg-aM@WefL0%HtbWo3!"
    "x6y6S*BZMHmJ4Fna@f4!%>fw$4c1=Ov}#WL?58&sk`pw|y#NjfVJx?oq)xc;<O{*3DUv;DT)FznJxU1)T|T^7Xp6t<FbWLp`8Xg^wOw`p3hKRkRY_7+HA9}p"
    "2Fn~zJ5i55EJ=;5+38$Phx>U0Rt>fKQJ=tx$%K-h{PP+dp{46J9l;G&wSEGpom+0*BY+;i3zKq)ZVKYbd4hw}ANo&wGkx0cdljgNv8$z$yZ(zv;)uuywx4;}"
    "!0&GMMPp&Y>Au1gAA(MuLH!lMuQ{@|rTP3LiCUMcQZnOAjGH5l!HyK;!*%b?2pH=v;G-UGJQE06y^S>pgr199@JF-csb`(M8ZYGxE696mKGtyR(F0ExW*-l5"
    "euOUW1FP*zYiV&TQtHstj*RL}O-R~M;`OS`(V;tP5oK=>h+7Q!MVG$x7C*E0L=4nB0rUU!1+lUdWq`JhHbaiW0>xgwyj;>tBf{Orh`vXQImXk<#n?xa)i0N+"
    "jpW6~)%)>;AewEnO%ltDN<-RrwguFqBCjB5TYw{D@zQY#_W%L*>^0c{pwQ}1_4$L8krITOIOJy#L%w`5;vZI6*g})BC&z1Y!a{QZ6+F#Whxd7T8g#E6#u<RQ"
    "PpbzA<s0C&8jH_N%JK`Z$C*Pv8vsQTCWgzAzk)t5rw9Pe8J)bYBWXu}--a0;+m^ft!@BCk{v|my_5mU+FrJ^%_oxLqHh_TM9}WKlAEC-G%8F<#Wct@_w&j8n"
    "9705dZ`hR0>vHWPq$J%$v%^Lu_Im~dRP|8JapG;OQ!Z9#;pM%?tJF&3z-1U}Zt@hK5_O^3!X_a&2n@aiQX2uKG`(B}#38ql+UH<T@jAbg8pf!&nR1C?hJ{nK"
    "%a8~n(7S~g)u>`^G|KK}MiqW~AMeQFOJF~Y3`M5YqHixU6$8jY@QEHF*!(9#FQw1K)qH85q>zXW>(&*@!<biin0UA9fb%KP93}&I4LJNp_-SYds%Po56(_<5"
    "@h}16*HAIpL>j`i!HtBSEf1Cws3ZZDa*FKaMsd5>YPEPywBdiUutWThB$i-(4*FaeXR*3?3kekaAFx>>(-!BF4MNAW+QvjHiK^`R@*7TcKM`5VV}nu<y(UPJ"
    "B(6S|@$lvokF3NvzPZwEb`9b1=G4c;T_H-5;|6HlShVI?u{nLoyQRUZ*P^Wat(E5NJ;wf+26e~m%>TN!E=-O>n(h5+ts!O)(Ng}LGl7sl^zeN^oY+{G@(D(>"
    "IoxHj<T?RtVJh&0f+a4xGMRyD@u|jBceExgJwAc~F#|v&OS;WU-Y-<4z~a%t6J0)#V)w@)UCi^yY4md*&5-G)iu{Ed%?qTsWMDNTHLalYw1@r~BccTgG}b%>"
    "T0^MiHsA9XtbZ5gku~}%Fb51b?>QF@g;YUes@HIbgL?UHqenXWZ#qcJA5HT?Xzt@oFt%V6OdsK)oRv+UoXJ~pq)S^aeqP6!$ilq5js*wMO+2S|jOf{@=OeO7"
    "Ml=~cqhrnMN-Cn!e!8(n#hP%JgPAl|pJN!undA(k652&!a)AqZYu-cW1tnR}8XK(2{{2~*lQINQpk0>|W!w;JJ5%rL9s3@FZtAZS>$Fed&s*dQLeu5%&%O;Y"
    "Xv1o`Bit#qPfNBrrtv{j4ff#UM0kE5`mfEpw9)R8AnbZOgH{X;HpL7G>^zFgMMBB<$(*mCW&Vh}?{)qZjqM{@hE&Ssh?@(Z*i{DOq7o&JK(P|5^#cwDy6g;!"
    "%V&Pk`kT+3V__7?5nm96-BC3pH>aHaapW6)eZ7q30pm=|J%ewsIr``de5cJT;_Sqq9|UG8ix1%aQ+HO|h?(`$_>)xA+*0m7>0o^>(or~_E<bpmzx5;_1^Q3`"
    "P#AAEQD#NN7t|pW*&IQQgOjUH`c@jh84w*2PS;316L2A<pA|vdbWq0#ZBn=voQJ6I7S@v8NXno#hwR9AF>%-w$MLGiZsH>{3tBV7137$IuW(aP@_gaa%!W24"
    "S8)8&pw#WX@{(0=0qfw^%@KSg*jI|jTsS|^{EU{Vdz~^SUz%NJ-HT}~t3di@Yb&9ZD5IH8-dUe(QP~%6TofNI81|u#2M%ry&v-8(YhoTf**%d$&k6wCnZ={}"
    "Qp*jalVA9Ay7h#QXipT!x!O!m`a2at9y7@^!PM3)lnPOA09U5oorVBi7gZzvm;NrpsU`=d|0@Z~y5hLE75n^E&%~ilvdL3{kv#4nRw3Un%+%q13->yF^{a^Q"
    ";W#|k^m6AW9<~4F#@5LHvX){8=a=rc_la3P%8mtu+2_w5SOMQ^TjwcMeJr0fb*i!*ANlRkuH2g)%l0g>BU@P2$Z7O@hex*l<{%r=Nt(+rP*f_2OSgiSxF67r"
    "EO%x7inNk-!U+2;0Ssl%!4h^Rd4K~8w>pMtCfc&xyq>qr3)*Q=#Z*6HZ%w_DuwRm{Nc->iO1ber$uBj37L{#s@+xNx3=k^VT3h#56yxK?{UM27mvc}tGj1jI"
    "PSjU+d-wIIt=wgMyNGxagy-O2B4B(s3^fTZ)&5!cvx|NsR&wa|FO4_{u1ggv7-&HW9!J^^uaHgwph<{O=!&`Tq0{2<PgB!f=*4<FUq6uY=x;Hm?^7JvE>r5s"
    "9tS=_c%h(15cuh|4D!oOdZ*%IOPDl<Xecz>2jB%&8!OOEDx;TeVuefgXRRkVdhCDS435WSrrd4LHgDE7`nWzt%*ptUy&^{<6VicEgw}8*ZU*aSHPEl;%_wQ2"
    "Pc}xuN@_{llS$`{5d?v9yK|MrHxs8MTY4K~JLD~;aa5XLULw!t8ChCN6lGbwYY`0xWq`CB$q;$1h&a$)zJ%4w7bfbR8IeN!$B&Bt1wP6eMdKIIaq{4t%qX^("
    "T&N8vM)_DCF80)*oe9>v;Ow%sKt)|Br<Jdm8Ed4){yd)L=cf8X>-f+}2$Bdy_ZS`0>#Mhz7Ch1M)Ru%nXeBzaJ{DLb8n#U=B}(8T${ilBz`@mkMC^2>+M8at"
    "aIDtP$q_mD4<S%mq)p^gXmFN<_77nG?YqM7!oO=zcIY2woKaxJLEXC5``EgXD8J%!vGe*INceJW{^JvIV*R9b7}bwL!h@7~$iY`)%l|OGRWpAcUbrP}0E<h7"
    "TI}w6->Olm0~4FZLq2m^w|T=xP2TtIW^{!g6#;+t71F_TfGvD+FRukW+MD^apPIEt-8s|N>_wKB-jdxL@VKr(e06-~^sp&u4{}DIp>|&f&3D`;Rp}SV|FCPs"
    "R$dZwm{Rtzfcx;32Hjkfa9FRST=<z&Ejn{Gvq6sXTKuJG4WS&zh<EOIHa+uukY3s+3z`GauYipYp1N$V7~8Tgy(`s#LeqoUOZsyONP9B7_JpxxV$a~sZF{s4"
    "cdtAaY{JU9{#`BwDQ8ih9+<X^Rh4Cz7wcM0`F4)#OR9txzBzU6=EI|u_T0*}v0);WJ(Vo_*-!Wh&H6|?Gp@{qV(lpXjz~hP8A970W=Y)S>GiA%(B`0X@KY1m"
    "9BwBhm$f5!#|M4ih#}MWZxV*EaG@(Pma_m$ANH~OvUfvEQ(onJ0{5OM=$>vBE-5Th2LT3><hY0b{gW92{Y4i1=XD<Bcjw7KW4C8<GpRU-d|@1OLb{&%kr*pM"
    "PE9*c(?-)Xn!x?YGwYlI5p3SMdcWY<--$N_*!Z2Ptj7>Y#s~yDF6grCtc(h&%@Eku`$y0?K$Qna<CW48${I`goc}m}YQX}q>QvT@W?Z-?SK1vWsJV7F#vU%3"
    "Qfc^T6p8#Hgn&!yh<&F}o)^{;Ne8j>&r9Gu8?TeUm>ln(XHA0Tmn9)~m76WDu((wT8VlNL?nslC_vAxDgj<0HvHVI++J*PwjY;{y7hk|&%>+U~degm4XEBZM"
    "%n}pxUCi$^wi=@S3R{S)e)@v<rgKEl$;)f$)KxU#J9fN9sL?U|)<)4xW^bMb-Ej9~{A+e^7UI#T5tVeg;JjJ)J<p$1c3;3#(d$##0=|cVYl5kW&-SQNBphMH"
    "unQ0usIg(Gz1StwZgzVlSB49=!Zm|!E#2e!74gT#G;&G8g==nocHc?eS#4cj@#gWorIir=Rt||CbbK1JQ_gipNoO!j{##a`j3av#nG;lAK5n{NuC*}U*4u_m"
    "1_ujcYqRFH`1tHIn`WA6VvZM6!g@ox2&F7k3OD%>x|2TM<!lC}geimy0fx}Q2HB+*CAqaRcvxEXQRoX=Db4plg3w&}W!i%6SApP@)9vpawE$yPNk7Q-^dFQt"
    "dke(VsKoL;8l}`cvu0=uas%83Sq~%F;@sNeufJ<@@n~J8vay`MV?)*OB4#vh-X5ua0#nMf+)#~kWVlB~His#uM%0_w45ivmugCre?}`QtP3n!E9BwiZz7hU|"
    "8jF9}-Q|zU>%=b;8ANy9(-~y|QUb|tSYR>*Sw1;*O%33~HP2hS40rv!fN|(WOZ(1IOH~zB(gS?ps%th3cWESYv*_4IFC_Q9QZ~RO8tvjO2Sh43Cbn-;532gB"
    "9an?xN=}VL`ix8&_;NW;=j!KQv<n;mDtz!EHBEnb(LdhhQBNgbg*pCEWOO)){t^|D>~>`dX3%2MCzL_ZkpyTJj`T6a0P+6Oio5AsKoFk<t%yja|J+ywv;G^n"
    "aYsHR;S^>mT@+^|)Hy|<)`q2!Xz8(hyI!JjevT_xu82F4X+_IX?ChgIKByC{=wZXtPmE`O`6yYy(u#SJq6;Q$TmZB!n;|VB0H-A=x{N^IO3Aq)iaWHz#Bz>a"
    "O1O_Ae*OxVrGfKF*)PJk_8TTk=G=k&I$nqH<lg6HyB7AXLxkRHzt>ucmLivt?2_Hc`4N{k>yvx1T;HiVBM7KlWRyG^rB-CCfDJ)Da<S%d0e55P)=p^a^xHd("
    "U+5L4wvo#;Ah^sPF&n<&3T$$t`eQa#?}KWz*iX5gFj1W-Q5-B*5IjDov(3%$YZBb`I>@`k0YupEfF_CFwVw;4@@2LlZFs;fJ<+dJC*+<XpTU@WYS9@A7Ac>s"
    "3@(jaFpL@&HiZ*jPEsgh!7$XA0^_<=8_fk`z&!pjc|>N$!uD92e=)b+=n^@IVSbV1THLWn*4QYYTF{{gLm?&fxQb(Xc9$MA&eNM>a&?PH<zJ7ig&%ecTxCgv"
    "d}bNmTP0L>+d@<brgR<J7`A11Ohy#u8tI)Bu)MUNxV1Y<o3xN45HL(*s%2V(J^%pY8;Su_)dbYYBusAdr)<04@HK(NYCq|yqM2yNjRlvMaI-70$#(%M<Q`-7"
    "-vu1#HdWg?S$Xthy0R28!>i0f40meC5yyDdTSF;J%=+=qq?dmkuE5X7vIYLqXj-d|^IiVis^3jo<HPXZz5iNFOJ)LzVJxX!9Q7oYJLSd@!&E`(Fi0~MT^YHN"
    "35_Pnso#Pv(6gc=3oAa|o&Q&%K`1+pOfh;HU}*LD&9k=7c$p;-72Mx~jc39}AS|RxjpfF&+x3`GFyA{gKXy+TPu2{H3tAd835cELu`IN_P{Ozist6sWGv}TS"
    "uR%xAt@nYbl1a*DsIQd4v}&0lqWIMLnMFJ(|2zO>vU-{BB%0<g?7HNRGo?>elL-@`6lNB|_uCuZ_@@ngh_&XvXfs(TnsL5LNbZTr$nrg}61`OY;jqy7p(@*c"
    "xqbu|5N)_<4_D@f;7lA@6UpMj8$UT+_l2=~`?N2|)o<8eg`cg~5~&{g^%{yJ2g-Q@e|n=JioG}{>Ijhzwe{M#fbG{&oJQhy_Q&9n#dE_HY0wRXXHgpeg^SM~"
    "&{zw{Y=1{uRD<Gp+BlGNd3MNm&{Y8{-*dF&uKEKjfx%lp`gX0WY2;(QNutupEOSg@@7Hn4V*2%zeOS78cuI3uFPZDHgNpas;-<10?vnzfLk5{`PoCs7CMLj)"
    "mKc9o*(R3%W1irn60?{5K7ZF(bdsPm;LQiFbZidk?#(L~S8-fxam*B=PTI_qw_s|R`$*<j@5~JhIvqy;_>cIcuZ0B~yf5*lkXz^vvjd=|FUp_1Y#D#hkPYT`"
    "^KrhVJ(?cT-5HgE>X3(ZeW;rxTcDOa@A_nUKWaXyuIKh5$^;xV7nSjcIfXs_SHSo>s^4a5mNP!<UlLS<uLv(*HP!r<T~d1woF?OMnS0an0s&<R-uc(xcqgS~"
    ")z(~zWr)tFpJTE`?1HD6;;Q>Ypp!5O;!t|y*$0gr*+5vf4zgfRpMS-PGdDa7))CfAY_u1Ko>UffB~nkYmNhy6IdnvqyLi|Db<5vnE()p26Clp?7yGeFe6d)d"
    "N_E9X#0jc*a}GhDnMX-v#Ahqke~vGeZMD?Dh~^@@+Wo`+mYRY2V&wQ9_iSVtgc%C*07LQXd&Wa4<SQYXJVwlJHT{B7vix;WH>PGe+ee9Z#~`$lOuRy;#qDyB"
    ">fE(kQ9y0BZ6Z@57SNdlfmjYH@Swhru)xrM`Dw$mQ$i0=XD)X^H373lGiw1m<!>VMrGOCj%WRq8DxbXd`~QV3-siz{aG3GiI?YMuC^8yv0i<yw&6OBH9?cD^"
    "P=P#=zrgREpoUPpjSpl5EVb~ocRbxOj*Qdd<?_XwW6pcz9YjV;vVf8_FUR9)X+T12(3iy}4#PQ-NYC`iCfST7<8FIFQ2-eM_h-U^sh_v0o@#5}Fvge)Nqqb("
    "V)Wn}UFfFV9{`^GX-Dq+Eh-IzdOy>%n@5`hy|+iVPrFvlZ^88Xo!u1c{ZvJqM}Q)Yw9$Bfu>=Q?=GmpOLFCBpaybqrM3z;96M0?OyU+fe4E9(=<qvs24aenb"
    "r1mbRG0AVek<nU?-AJf{-HP7S%wp*B5cBChGpA_!Q7?95go6t8cxtp4SpvKFRsU<i-8Lp7!YM9RTqc1kvI7iUl7X-R%G8*N)0E2@)z4kiTQoj#<*MRYb)F{q"
    "ll_C2HcE|0MBAM_7vZT7R(bNpsnJr_|F`tM+>{sQ{`E-X!#rF(MCi&&c?Wv2eTKI{1XZJ1%j4Tpn!R5kv_;t#j!W&la8d;sUthT>D939Jfw_`UfKAzc2n<p{"
    "8maQ2LRuAw;7>VDOniu`+*8a40&7|NzR=Lk7TkzR&v&)Yf0H+`SBgycO;FHEJtr5Tmqk(!RwD}+?Wk>t^H4F=d_@baUPE7EA14PXA5PGM79=DeG(`V$(9l4Z"
    "hH1y|nwQ`adIw3f;bqSFR&~Q)#*VD+$&<o_EfP+~e{uZW$$kc%8!5lm3M?yK2{KM9V?t<WFaeyxJ0wBzKNOu4T=f--C9RvI#FH?o<YjOX`4*JnmuHOTN0)i7"
    "tOtH4FIy+*q)BPk>jE|no!h$(bl7ye3r2Lo$)d{)Xl%N!27lB@73FkWMbj23N;7wj#LH``jEW+5ckAmTSL$z(zx*yIiwy#>Y@0khz*X4-VtX1A;Y!VDQ%znz"
    "f~sRKOaz3_Zx4xsfjIL7kC|{`<D?RRKd1&`c*e(Akr8^AGbxPu+2#~odhh@I%;taOLesB&;oMVzu(ME`+xyAFmj{HJMWfdVMz&*Se828B%_h&6vbHMnK3;80"
    "QB&uzvVX68{BHNFy#*%*+~~x0$BT?NZz*t?#CA2gD0i$FZiEFV&y!#NT85YT@AU|w3rB)D-tMQrlxkKw*`Vjne}}Sbl)GPkluCiRq=G!A6i`uE!l+Zm7Wafe"
    "(*?Qj>O4BB4P~Gx$#MTqVhDv+gu9v5fV-SJu0MiM_UN>YymlG!J9R*u14D6~WG-lA=W*uw7Kvf=u1Ksj&;XuEI8@9F5*0oHKmxS-w!7e4;_k+}^g|4(mPerN"
    "Z_#c@w3*OmWu#MQ>BxUryCwVzBC*+&Bw1zvSu{4g;I?`f^;SV1SZrg+G|HvvBp|<Dw@0Y78`YW4%zc<k3?x)+gZf06LR8>|Sk!uZ)C2*@+902$9Js|%)H3fD"
    "lqlChi6DvO)3Fs4^sBbV`CuluDEl4|dqwG@$}@~o)TaiI-WC2G2!)IRb>5wFS%y}7m)0RG40*JU!K%=?KfN)RRMQVf4pu0>LyjeF27Ka;f)5TYw-$-@%tc0D"
    ">eBx^m*P0r9u~ce5SRB24IM}Nxa-?mvnO5+K1WI9kpz^oV~SLYo>Ap#Ftxv3=~+<2KCDAv@pjVB8T)j@Plts=jbx3WMTon?352KPKzlI&-P|GYVY1*rD?kLK"
    "I&I(v11c*0wJEqH<5)vH(9i5w8ugX2lS1ujCj!Q&*Kin|J7BDn#qtVte$IDhS$&S55?DKHs=n?-Be7}k?9#a}({8f4ggwqVTT*%4?01tU^yzc_6Tfd;km-9*"
    "8>0upz>1ZP$VG!FP3OD_8}3QNziIu-lehPdxChxf2!!+m?gNEGvPqZ{HLBx#mHCKGCEce=_kOe0MQZ6E-0on^+{7Az&eLSE@Kr!@R;*4*j(7rxhfdR9W$*+i"
    ")0AN`4SicJfb%?B^UxxcJ<u!tGUZ>&*@)aQ`A8k1tnrxDQLgIYvW;;*hCoLD{KgLi4JEP8rvNU$gBJA$H)uWYspmPBG<M3_4!0}U`!a)1l7RFEel(Hu+pyma"
    "OBPF6VqQp;HP|^ZAwN>*60l6&ZzKP}z`t4a%OVwxQ<{)Vc?D^oRf2SEf-T!TcZ)fH24w@5B!Wog97Jha{RdUM*P1jbb?{9s^xwHYk0gUx!vZn_ZmzV<gJ6Z;"
    "G7*LyplF3)-}SONl`ct{eKKlHw)mu3Z8IcS4&jzi{ayN1SOW1MnsvGBcg8umjuHAVIfC0GkDq5I*JQa@h(!K}y?V2oO_Ig~q0|f=lJ!8ssi#DOt6-i)6-ozw"
    "@f#o#IvkF}8xv^!HtkFFr@N1o1CV{Vn!#G7Rme(Dc_RL$--jdxt{aq8*)?%kOoy+kNb<TLL9x!2`0n4{&<8(Z$arg;;88ANpBhfpV>k~3I_*}Y2eGb}rb;G-"
    "+`jYDB^pgX2uQELPWz}7Ch{+#nj#t{Dn$cLi2|b#S*6?KqPo*M!-(Z7P&f~@7fG(X-WZnNXsZ(NzT$Q-N7)97E5?g@<s91JpR}7raFc+z*uN{)DhYk?(*fLM"
    "odwy88r06Z08nQ1T2*PhI&@T!_X#_RCV0e>#P$I2H}|0Lt#4N3m8~=!@M_MC<B?hyZbR)gt|~xpuV@*I3E;lvh&oS;<Jlipvc$Q)VOh%W_wnrT*f@FIsW3G1"
    "IODEFNM4=801{#j4?y2iyW|nLFmfC@8P6F!+OvK5$B(m10@OBz?eOOt3Bh))QVK@OU-%y!Zf3Go>5jTQh7u3~RR&6riY!cAgg)d8foml(glsCJY-t3(_;50F"
    "O;)y7vH18n2C?k}5{t%A1L=2jrSo$sckqQrUImmqTSElMjQe4~SD8MdBF}<pJA4om$aidt@NTipZ*RJFKpW%=hxHKJR=;BpQO?(_hH#Igk4FU<R-^IZV(%l("
    "-UbY>nqXO&CnX9ljI8m<izT%|iE06&u{iDw?CAGH&hbNub4#oD_%&%+UHKS?-I70Ml3gSzE4R9{FpON<7J>j)m%?#|V0Ey1Rx2ifaR%z@!paY*dGS@o|2*-h"
    "lQkys=s+uMtWV~Tzons;JE}1e&A)274ggjIFrHL59tMFlA8q)r&_cu&JQ0^WbC^E+3W3Uejj)z9ZaLJUQj2CA|3yF=32r%v_*wVqS_Awv3Q|<B2l%8ppirWD"
    "KJ-E1aHde8ty!VAaRga{It=8dcO;4^KVT8+{m!g9wMA?jG}lpZv7+Z~#gicc^-dr1vB?0Y^<f6%Fii_1q?yaoTBmg(6%}9WT@-f*(=sIhn@j2~CUK06DVyY}"
    "y;HyU{po~wY3b~`&TWOEP1~XaYezwKQOqM~-7TgW5i@BO3QBbeZc$xn1yN;THBGj&T5WiN0*CdHf!+xTYI^YSFG>^o8tg3{_33=yd85meKT;l7_y^qj!F<xz"
    "(WiL!`pf8gS~f^EF(>mUWS~u4ZlqVbGPzeDEfrMnqE2l#fxwJ~<QB`)OSC}7JI1#Tfm^$X)`3QZfyhHtz4B1EzD1dS!I<PQ6`_9XK<G+x^0UIw0!+%}PyOJx"
    "FhJ=FVNpYncGKqm_~Sp)WI=1hXS`@8`O!=bsuu~7(eY3z-C#LE(m3Zej{ig&>hPZnR13-WyE9U&p&0}!_5|XVhkh8Xx$+sK^(sUBHknMYsWtX3j6D0!BURM<"
    "1kzQ+1+S+taU9z7g$fr^{YNgpJf`F~w2$5)neinh^d}QCbp$s6q&$y&dz*)O%&|JwO=6dG8SECd`S}usCPwCi2<hBjiI$1d6=~0L88;x~I@&Ff)$Ez5r$d{;"
    "5&)4iRTVd5*!GXcuX?Vhl}9g6mez&OBbJ`ei{Hd^ftcpJYN8v?<l;OB;_~%{ZHm5&OgM<u**=UJrLTeNIpoV7*7$cnPC-aF)l~9CFZ|HycF!Y$PpZZbL{eii"
    "#E%a^C@D;o<!>c|RroqV>+J5n>EPiNOJBgh$ON+54w}Z@;Mskk0+}%7A55oVdpZ<g$!1z-g#Vu-0|<7YRgG&odBIo!Px5h*I+4;K;iXJrOVu`DE}?K7feuu~"
    "0-BRl-tP``hMy)|lf^xcb1smdW_D6NaPYfVroe%Q1V$psi<Z3Xkg|4pwjBbrWqKN!_z=tmU=U*|Xxf{dVK0|4Sw~TI6q$}Ml~mRW0$${@Siw{{?5LMbECfh$"
    "w=No+93gB%m-3TO{&93!7FWCTrt1r{Q~fe+wdfNb2is6GX?=^|8GRo}_Y;WJlod)SK6jO^q-X47!(~*D*`*fB5fhZ$hE6WvGx~(3w&Z00oUt6|VA34pttdt2"
    "MF#6&^PB8N1)d*?*6plVOTLLeRLXRD2RHgQ_sh>tgK5ssXr*2!|8q~yTjV{>a&EMuqBhgilgwC<FQ8qgqtUTVNHNL#7hNWUTryUw(ep;=bT65fWqcT%yPjLe"
    "j)q(#f;}CjlaHA)V+1Hp#XMyE@3daqSU_0luoU+{rFUG0WG~Qo$|ofcQoD4M%S<>Eodw1&VDwB}_(U|QnJDX?f1OF&Myr``V6YX|$R9B!sNGYG&a&FJv|Cx}"
    "(4Rt6z$VS*0@;*pX&L?OH0Nt5sxeg2G9#POh6+z{q;tbY!FD<FLM^+CK{zO1AD%8JYEmoM$9W&5P12KhP<v#<6Jn46>&O3sCC{-CZ_N$6S0E|nbR(~5fkh-Y"
    "DSzl!Vxv<>1upAZ(K}ZrE%d1Fwn4#atn~3|pcI!!K`9?<?IMi8t{(*4NvgQx*Qk_hR98&t)2Ws;Dg*Qz9*=OXN5_j_1!(M0R0u%F9Sea?B;UukV|;{uDl3D="
    ";c~I|Wy*5W(iU}cLt`?q3I9J3cp7^|Uz4anb-nZ^0Iu{y|H#M%bqFEnSI^)YVjfBgFtQ#M;>RdwP~JgmDVr6wa~jzImlcYE9us_9MCna2?FvQq8z^EoRC;^%"
    "=zYUw0z(wBU9>bvu;t-RARm0>0U{#sC(b{{#gi5AF;W8HcKo8+6MTE92>V+*mM`Zf51l2Kf%)f#^Qo(C1}~ob=q&QjsLvFHHQ69~zP1@1=EPz5y`T}4qpqec"
    "0P|77uL5V|6ozb!KXS#h^d`cSKWM9!cX+jfCq6!)l#*aurkn2ZF-Sd_i?)&C-K7K~a_hy3NITq#O&AM8lT*=&rRr(XBKNe%#*+A5t3c;R1A0Ppkj`AH&~*Yp"
    "qQ8#(YPR{xUV-U4VV2mv%;{(@0F(p>l_8x&T?VC#FH`_JnnCBGHRel^I()sxM)Hphk;5vqEnXiF#PPsvg;Ty_%)>a72t*)Y+$mM^67~$)gv&+<K!XiN)H#Xc"
    "Hm8T=ssg<`ZQb%{H1kvduMpMOe}>_u@i@d2`O({(Y{mgo>VFRj!|rTG64iXRmV-fbspbhL9u2m*y%Og}`X8C266~}h8?bMj1e~>EUZHYmg_@a9GrYCsTvWSQ"
    "Cba>=8m)q*$PAANr%cO8j2<f0dPbcy6IREZD()+X8iD0)Ub9%s9~CQxz$A8>MV5>#Z=M3|R1381)UxQCXKs{48@VDJo^ZpksxS+OilQntE2Jry>T29JtTJZp"
    "oClayfret{+jxvC^N?WhYYz%EG3#&<9`E<Rd(?{U9F2F$BsFdq)HPloGtGCmnoFnAKR~Os6`mF5kavwBah=6!>to+ZmQ()bpL*$eR)vJ^+alghe~#{IuGUk>"
    "hLNWb*zlbk&wTlmX`NTy(7?n9^{igQ-)OSd(#d@6N?s{NXa?1|#A>jWN>;23VEKO>i+?bxrMPz^et&=Xq}Mpx(Nv{3#2C~I%JS5s02$sX1J|p^SI8i;7DuIG"
    "oMRnW4uc?>3ebBX!rxe}CM}MBesHbY_3V#Z(!&QuLR_Is920}I(y+!o`D3j{<dEpR=bj-Hkr=`!qf7{mexlYiEpC6m3V<PWT36ZNXPWZ0x*Sb<LFf$<Q7`%A"
    "(;Wm@zD#Mzii9d&j#?!Yun*-y8K$Twacda)!}S7#;<jg?J%We-)cf`#RNc`fgxHK99fW{3((p#aty!HEDriqg(wTiKJQ9-@-!YR0Plo`YQSaE1j{fo-$&o}{"
    "2?}6X$9k*5jHm&&PL_v?{fB`-nVKeCf<>9;MBY3X5e__UGcWW0E;5WHfajN_!J}hz!mX-`Q_%2?TLaWx$V%NPrIW)S!a8`Qn9}?q3YxxxAqdo}CFP62WdchX"
    "K_Q%IIFXC6Op{qp3wwf5W5H52WM#V@+k#HU(rFyX1`+!-Q`kjing~M%KRfJ6)a69yw_`Q*O&e*(x+zG(6flB^n6iN!yTbr3QC_p;okGdyso1YcpQUeRt!JVO"
    "A9sTUYt8kiJamTnJOiKyeO}EJjE>c7OV)6M-z&R4qmf%S8{P@-QWYOi68n~3MXMD{Yx|`^P<;E4%gMstlBN*aW#4)?tUjc)P;uda%ef=WdAyFq4F+ZgeZ4ar"
    "eoSMyC%<scf`WhsF^SN_gcv;zg3YURjE^u;v+%y=ri}~xLi)vgf^uNrD}wD->kJiMESr`tzh2h3nULA0!<;<`R*qL(a$7}Dp>Fx^&N4v5{~zpvRB>40?9Bem"
    "0EKQN$?s*Ty8W#qVJc)yF9Ezh3@570dBp9(cUjt+S9_IZcbV9DaI*|6u`+ZA$Caye>Q#5=ZOGJPg;6l9u03Md(Vw@&lriCoi!4@^pnZvemims>=xz0X42ypm"
    "p*D?6ke?~OWTSS*Mack0Pl^Xj@(TLseStl>8Duxi?go7YBCV8fD~i617CA$*NbVc#YXQJSG~7SwTZ8m}3siOrvT@JFRiLwN&}~_7>oVL7$3OJ~rp(8|-U?XL"
    "38y;&<poT(Y0?BEIV7dGUj5@ptc)I5f<(t*J)3f_=p0=BDiPi>eZ7R};H$+Z=o+xn5v5KOjQD#b-ewuN6Ol!^q|<rh4Wnb48aoqr>_^0`v(0u^fz?maKM?I@"
    "Y#IDaBL)TeFqhsiEq4icMJ5R6?6O1SM7erd_&h@uK-J%-5!WH?31NsS*aGKfG}{%oW<L{udE$c>ioQdyV#L1%&EB11X<j>;zqGnzSqcnmGs+ob&Crm{3RCch"
    "_KKlB+?)ydXLUKerli~Ft$HSjtbg&mSP$%<R7_EJlWosUtr=td-A=P#D;6Rkby+jWyp`PQ{~kOr-oNJH!H*JwfELv@>*yaU-x(lx*^XPxje$yOyG+?L|HM_G"
    "Hc$8YJ>Id9-BH=OvFnzynZSH0@eP@DR@4k@hcPHeExfHiAqqW#cr-Z>&F;uQ^~`KZoPpb8pQGV7*pv5`V*%Y7f3Su9<J$k89s`zzkIh#i$bvqMV%T_~gw3JN"
    "y66GjpvV4pt1s>@4$-*$D_v#^Ste+@9$LP=ai=-3taxo^LIP{MUNh#2k0pJ;y)^VZi?Te##6ZT6Cqnwm=wO2RdXLc&XEKSMy})0<B;dj!Tqj9H_7ObUh)LV3"
    "OOPHgklP~jAgx^<clei<%tqO3o3c1kZ?cttt_U60_rbsywFj`5OodLPrhP|eRK)y44I=cMrYk0q7hM|1OKP;Meb8t=^Mrf+Uyu^Z1JAfTF?S$&86NHzyKVli"
    "u~}oc8$Qi$r21Fn@QTK{e|@O%<Tl}UiTJ@?M_Z0|eBSQOta@vh?s!|6%N7M%mxjAv_2*~1Znue_M2+*folL*w8aSqaE0`PLJrT{D!FaLdgbLtPTHt@90Q|*W"
    "apc^7HN(=3<rKN^;Fr1kGefl=C;mDYTcykquA;;Q;U;7)JY=X_S$}yXHQFp?$k~5UZMR!#H$nM?O!fnV`!n^8cj#c9YGGSz&=;&AV$$GeQ5PbI1Xdkdj_h8K"
    "3<@uWdkQV%HQ{3}Le@5FpoA+zWags~!gpg}$Fc`465K--9ag2KlkycfxVhuZ{-UIPRrnr#%IDS8eid~_vVlqZtfe%qbOS$^X!^W0rOCGt=>$@OQkk2)u^UAc"
    "*0)IV)Y-XuERI7tlMN-)gA}p@S$q^pE?%StG3Dy~$dR#sb+v(!9H&kX^G&SOqmQVw5O@}9*Djq`pye;R8X}q8Lbk8j?Z0gSbXGH_zDbX&<ge|8c1C;SG#qtb"
    "Q^lFyiJPAGzc&NH4cp`UaLy^-fN1ra?ab)Z-<hzghZ8#y-d8#`AKVJHvwD9dgQI}+m_Ir;f~e)9*145VS;=2<2PMnErIhJ!V=)!wDv3caBbwiF_a`Tm6)zqa"
    "bU=V$4W=&5;_3{~pC;*hikLmT+@)sk@Q60jKtCysDT|o)3)uBcAN{B-f*^~8{aISoWTvn@sh*=nSWn>fh8N!Sjy_}`&Fo1go^f7*m>C>1QSPCi2rVN@)q-Y>"
    "te4tPiq*2CBwM;(22$tv0UGl`VSp^_fV<)i&_tB5bUT3lkZ^4!?<0&)VEQkA3+$sJ*{N!b8d1}Bz<z{Rg5btWV)Qmi{;R4<*CSvCOJy|BPgEhg91vzQul#m)"
    "<34b|s$KNcbfNqZPc>|riVE!p^t|v!on}k>)kFvkkeH+debQu9d3T>Cd2CwmJZCa0{&+EZbtG$>+xr^B+rjDS+@6ipV`f!j3e`J-T=mAV?aNwpJ|GYDVFRZ$"
    ";YXe1g>>0;Encs=h@tx^kAnOyT^B0gz~|AlW(|LtTPP(<!|(%O{I(-XNdTFP={JyaU4O|sZ~IVUEr<S*knN8WqLPdikQoO)?yLDLXWL>i!3{YlAjOe_-dAMh"
    "blKW8<y0Fa(xz(#w6?x-O+gT~B+aTEnUReMa<K_X!=L_A?s)NE<|O#Xjd_~PTF5Ot0>htAqH$cZ#WN#Iun>bmY$`Fq?45+!w_1|J`R)rK@&*U*0twW57BZyP"
    "xy)tU1$dcWId$>lmT1O3BeLizJ(IX8+n1o>q_3B2xz?h^-cSReKg5_5uz;QOB{By^ykSkR0m5teal@)zwpJ}t9tPN40UEx4l*C5P6iY*5^S8F(-#m@F`5{pT"
    "Wlw6iI+5_T!Dt6%2_!B_IWYA4QRrF8xn2pH&mLO+<X9w}tQ?>0NI1(JQZR{iRD$5zefZ9-XWyH+g^oEJXSmCJKj&R?+^WjTgmDwCFu9JsnggYCL_~db0e*on"
    "x~OgR!B>{*lDz5$U!YD;(&7mK0NZ45HT0)v>=998Z_a3z>QAsG!3qBvW4Wrt2eD)}l~X&YBQ<uaXzX+DCjoin{l=%db7bsSgO>WD!P&_kcsnx=I@(ErK<2kb"
    "=l1qol1JZAk>LEI)KP(o4sx^v*Sn+yF(@AzdlPV4a|d`?sY+zP^Kh=Zc;;QJPKG2*uo*Il5rq>ld2>kckQ(AO#%QZzsj}*gvD1?mVAqxw%1Y!BD_FG9O!AEF"
    "b+D+e+B@uNWnv}O8MQ7+u%Ds3As>?wf*~BKsy+FEQdSlnrPvrnc4ns<RQWEXs|S$pwYqPxmnyIBSDzdAR0TufwPkV=F}mQp;eCLQMtS~Q=S-mR1j=7UW!MV>"
    "#ch;WqegB=n*j!Sd{uj2hY3&_=_9nL@q3v(zGTs^eeOGyQhGI7k%r%43lV%ux@D(6@9k;-)j^%XJ4nYLzbilwVyD1Ik~)Ht-EmQ@c+djY(%Kkruzkxg_qvHP"
    "dKErxJtr&b=@1^nvSJqEp^4nD+eg<VS@B+M4WvjL&t;hxT8jXf2~7<aSP!dR89XIl0uJ2N;4H$%#D~a~u?D+K^$z|bx9&do!j8)hbSi<=HFapxKPeCwa~brO"
    "5W#1~I+@$z6xijy%k{Q{JG{aP(kys&0x}T(PE@mxzRrP}TV*O^bD(`4{SI6@#zh4}SYJdRDNp*J2!H2X^I7?r7td3Li;1)*wiR1;V&t$GOFdSl#yo8;Ff4e{"
    "x9;EJE}tt!{~Psra_$bkr;Ld3AoO#@aP7FuYM9z*;L#Db`tUA7g#$^8>Cn4uLpZ>;@Iwae9)~>c2J0hd#)Av)UG%zI$T(0w34mp2QM5J^ie}+_s<5!+-TVsz"
    "g{hiIG53XWV%o!6(X04D^q1A$9@;s){nh@?k{%#)+Fhd!D;S014oe~E-PtpU=6}Q~gwyZ1?CWi=J1ARMJnCIJnBE!eQyRe><-NoV#QG<_tg%kA0{Ji6<pi!e"
    "mM&8lQ6JMXbMs66gbd$KQ-~;25U9I;VswF@=}0nXdJ?MxPSK5Xny#UbVFr)i|Au?maSOcZ_~#F00jsZ%ViS<hlp$UWhg@*Hc6Y>{!n8KjdMky*b6)v-2Eawp"
    "lmAv2ee$<QS5J}wghC+f!Kfb*zk^{WS=n%9<S_c`Pj0#R=>(eWgB_4~b^bBoi!Sf{yeC^^tVAD*Nf?i1YB3&!WxizWz_=%&h-3Q`(Lg5gc@8_gk!Fm5BfMH|"
    "kT}=8?^-ZnWrh#MGUKI5Jb@PSA?NIaIAX=85!+0o0v`K;mbb+>>@F+e-}EyUl19lc-)Vfncc`l?GyJ2(fp;U+L@16%9D@YzC@8K8cpSW6Sg`#}_EQF3kZ>?f"
    "RmexJS+x{~=9}1FP3OLw1f=FrX-Thm!~LQlHq(*g_mqeZjyN`N5Wi8A2>hL(^!MArbhj|v`=o<l%0Ak-v5cjG-{ItYg-C;Jxa;{31qebXU9xYrXXC&Di&ouo"
    "hc6y@rCxYD>uOXy#aXS;u1q^?l?CIQ7U08)<U^qh{gft<7`7zVIyl*u@=W%r*uKG*o%v;->j1H~cWP1;;v@`!j^NKmYTV>xAE(5W`o8E2N;}|-GfcrL_*ltT"
    "8S&&a5FD|Cj!)DiU~)ayq~uM~az2ZrNi@jY3bYn*2Fp1-e*{UkpQSiRi*wjvYQ%vB|5f@ZVSVmf1fYEr75m&UW0obsNbzGCBfSQk&l`7?4`QawhKWPY!Uk|p"
    "ARlSm%;yzfEQEqWzBJ}3BgZ`Q_m8FX7RzLb|HMi@tnPu2k}20qV4E`aY&BwC=jU%$JCJ+;8Om*Pf76av8|AChT)-ZfxeuZwL=6+;8=WqeKQirA0AFzU2sBp}"
    "P~VXC?!N0Y#0s)tZ<#>g)3bK+B$RZYY_8Hm$G)qBL4`ZS$!*XJGI$$I&M@b4S6eaSUbcNl-G7eO@y;6y4_xMxi*jXalqj1j)X;XN5k4#Uq^QWfvm<Qmq=_#2"
    "bR#5Y{I<9j)RWYGu3=S0)9p&)G)63^Ui3GQ8F#xmC_}9NCfKgC+bW2w6mKLXp782Kw5TRieBA4>U?``>0VG5dNz9~$fsmUX@@q&ZuW>&UP>&PGVI-~u!!zzI"
    "N}DH=E?#Xyh-j%Nr&9Xktra!q9^+r+@3FM*B_CjuskDXwj!d(G#o}IpnX^lchmE^ud+|=NwyntUHeH@4W_xuE6cG$srAfK^^<{s+N4#uYHc0<wvwR`gi&;|}"
    "DIB%q!|&c@ZTd7cKh*W9kC+kr18qvl=y^>Zc6e_La>qE#QQEfGa|6N8Y0l#n$WB<C*Fvps)56w2j@@qS^}JuYCE5W!s|_Fly>6SYS8FmBaO`_pP~6?7p_#OR"
    "g6X}H<6Q1X`zJ`PxVxPVO+ydP9-c99Jh*d&OIWF`#_^k2&ggV>aCBJ94@eZ@dKw&#GRM}*3Mx_m*3vKp6<5HmXTAu^6#Ua@vBf#rca>VvqoK@o#{SJ6<rS)E"
    "k9E(GS*gta%Ha80Q+Mp0yAG#4vEo_VqXN|eJtpYBuk7%;MTKGYo=68=gQR)4LYav1nH3uel+lcLN7}e>MmW&Lb_q=J3p7mJxban@=InKN@m>?&#U>FyRPC||"
    "#})zi!FYb)>ao~FRk=!W61e~n5v1C7NDV&rb>|7KBGc(iqe+e00?ouyOI<y!O%mh!$%erVXzQPNe`y-XThYy{-{w!&1iPM35!`C8V^ktQY(jZc>5FWxm%F=N"
    "tI4OOQj^#crAI45Bo^fSI(#Pt#;w3_v8`-Z&cAitB$P;I|Afm@EemQnf9wbmnOhY`DM@Gme(_=#a5X=ZKX)D)nTbMRsY%stmUTn*9UxLcsjh+u4V|njhP)+K"
    "Nz^ZFiZz9Mvgg}Wv-!BjxM7!-mozdnr~K1x_;5-M^Wo*&TnM{BQmM}3MrB-UE{BAszaYw;U3x`}U%u9{IxI3V8aK_XFI?hUtx`(-^0Uvq$`pum2)oRDc!1F("
    "3i-)4sN1qF@sHPaJ2gRNnA{BXJ44VM+Efw;Y)aBbFEcvFU5&8h|5}UBf9iL9fX4>a@moolc-sSIW@L5YN`1#rwQ2xH*s6K^b4jb);iYH8g}k7b=D4M!1Dk>q"
    "_pjMTpLHXlJ@w{ZzpWu_0SzJCy(twLmM~y(#lt9DFN;+FBNySovaUR17^3+7GX&t0H#l<QY_eGqtxqM)16rTU?><2v?{5}R?!S3!d6)QCKeI=hc>GI$Rm!oq"
    "WyoFiGeKzGE&#YK8o$=&zY$<6O<8Lrl)AaMelJy4_}>I*gn)4TT=?2E<i&c*<sL%EH#B2#>qNT<0aQQ%esmZnbFv%)Ww#1{49B=m0q>>HXfQVD6foGz=EcCu"
    "zvQz<an2$K7;xI0ivezG^xzZa@_DT<wc`~R-Hd8AB2wh2qpLiaZr!=|tp_jhESgAM!z%n~Jn><BgWt);%m4QgS^_ag4pD>Wq*o;24^$<(3kV*p^I9~z?vEud"
    "aq(9OMQ$&hCdjM!;Jh_+ZD(#7rrz_A^5Ycq@{+ANt|-zep(s6-4i6$DK+g+I9GEQ#g;mZ-@i83*1FR?ZFT7TX#{K~akI4T}@#M5_Kka}zji3?cfjTXfx=PFs"
    "E~UVZ5X41g`&N`k^D#!wGll9~0@i|IlTk29%P#raqX%)?Zg9j|L8<!pcm`W{GA%nf!7rO$B|l`V$JanMCt}RKHFu)dVfqx~W=58XQYO>Nk|&&!E?z!T1TN^4"
    "y`UzYw^~Y<5TwN<FEL8b91B249OPX9vs+@6*ijkvrfV)ym**j8yfDVoX<dvi_6BkLk8A<ZoWn+19>`3%yejD)qKboKuBJ4lBd$e4lTJ%is0G#n(a34Oe8JFA"
    "cGUnY0#ZDRNN$EBsVO+f>xyD5Gtze00xgQ_P8_?lIX$S?0GgY)iYml2j7VB}$*wWI#AFheN~un1Mrjg99*KE>ZYH-xq~XvHpPLH+5|R#e(q;N<5ZTgdpVokj"
    ";Wz<JVLG;28i_DZ`<8pR#%Ypwd3s8;SFg0tFFXR#vyOVeeR-T#7|-?_`#F4~=Ki?R67mxI0HPF(18F(_AIHdgaH>Ekh``R)I!k0>kneYg<#nu(->lxWI10hr"
    "gBQSq?H`mra5nCym?1hg|0A<rBg+Pf;^If(UZPUy*v038vIvzv{5a&D$xfRya6xG=*=NFq73-O6^P?BahIhXSs_#$y<msF9l&m1(T#`7BF}B<H$^l6ESPolm"
    "*0Or~L?Lh}llJp@Utu>9f>!L3otT%GHZjP@_6~d1@fYyQ_-RKHJ~uag6{1J~^IWR|#g9|2RZ)@k5!wb&l<70NVRz(E1SJ#=@#+$Vdt;irRS~`=BITVG8}`X7"
    "1sVh>kwk=zXqHxoWWzLJ>!Tx)E<Ohq%Nd5bGGs<nK{?MV2yBcN4pig)8+MVb(<QCh*#d0C&8S3weuT1mVV<_T&?4!~&lr`BFs&kA%b3_<3*`Kf5IzaeGECKo"
    "1X1NPJ4}{y03ZU9x+Oq{`}I`JnxztGqTYsA)pluNd0K2KI6Mw^8ufm-P%4E7Pj`-($xt4ZNuU1wP~s;=L`O;lNw1mr?>ia%z18}EWq{YvQK&T<nHa&;+n=cW"
    "Zim{pGY&iB0b-)LfheN=^30yahSRT<cWXnZ?}JKKJymeWao{7&&9XoU(~92m)Y`jH`|L(D#s6C<A_$Z?cL+b{bDrBSFNrisu{Lw%C8_}W^pCX^ru*4Ns6Q*u"
    "<hqXId*f{J5rF_dh-nB+c-uwF6{(Xa18fC;fQ85H6u8hEX1s+h{!3tXx=H&uR-P;f=-i+5VXfgnW++<+rv|BvB5lN?7O?HV<^hUs&4xeeKmA!0JJz=nZJkY0"
    "h4I2;kL3;j*1&tTEAAzTNY*?x)+}vpw_}g4*y~vt|B0<2q%t|f&ZPQ}suqQw;eLQc?v&+Ba~T&9tI54dTCxA52HXzT9n>Mmg-pVh5<c4$hpJB6<kz{{HQD&>"
    "y1vP5Y<Sm>+W(Q#mpIRuhD~iG42qRPgc4QIL1PQ{6G6V+P44u>M6%I}GR*(!B@>c|@-}2yY-wRgRTzJ0S8?g}7*)9Cu~&Z!l$KAfeK@3=e%*==*nQKok~rdF"
    "(}3?nl5A6ZI*j$QT>T*T<QG^&_f5=W{D(bsS}YCj#V+%7#gBYu=iqY2>S2R=Rjdvy-#;h$BVBU>n0Nc_GX_JNY|qTbU`8qB;VZMbzbf7w*fIGby$(bj!ngpf"
    "tFY>Nk6s0qWuG#9n~oTg%691EB+-x3y=x>~v=5R<dH;ZP!8v9xBVqUq^Qwzg`}tjo7?uDz){uC<?SWUihCt8>M=&pshOn}ioA`TBEn3CiGE#+Is6v_G!4bSL"
    "81Ni9p&|r)fRZIxF_CF7ft*UicxVoH+EN0(X>D@7X=zM|<epKvI+lVUxau_2^+9edDDbZJm?cKB_lExMUPc|Ac#+RlQ{5sSV*}Z<e1`?!_$!|?&b4nKse4iH"
    "$hYDUD`3PA$2Q4)6;V*1)Pjn29XV;TXi-mgZwxu;8tkURtK?zN>`kop`B;BiSY{PuMTYC>DYhZ^%9z|xn5F4(FYG?i&#Yyf^s?8Y0CP0J-Sk6rgNpHvyKDjI"
    "zbXJmwERaE$=viA-n334F@(Mky~ld|66Q&6q_}fl?S;_Fjw(6D%P@&%il`rSy?V2bCkJ!E?A#ygK2<)eU+F*(oUKlK#Q3ap*3sdO3JSWsYg_6!WcT;kHJmN)"
    "y1{Q0X**BlSG8BIb~SGnjt9^@-GIK*L2`dBPjzR|!Ez<5GYIMFqDTVWh78zEA*(cH1u7lWG!cZR&H(4NmpbYdtuFVEM|)9r?A;d3IlC>}tgn77U>)AkWt_J1"
    "4N8|6U){x_?vM8Zl9Y7tc%m4}V7c69i=k74+%%f!{N2K?3fPw#wqCo~R9a&dCQ&1-1aKl2q`I3;W3&#1Wc?l+veAeGyte;zDzWbiG`PvVd5i}IYd)jsCyovJ"
    "R*8%*q)8V0dGlzp{5N#(VfDLG%k3<Calh&)ONGIZf$8QrOEM80y9#Dn?AN#Ikzv`IUwr~kh%%MvWc2*)JnAP1#3sBv2Inw_p$L8-Jph~kJPE{p)-8lwiSufa"
    "DOtd)#LK>&vMmWcA;m3e9sUD2nt$QAztRqr*<xA15|oo+x}q=tpNL~BE6Z8Eu|mWN$~p9*j4yfGTbs};J(iSs+eG4G^VB%6W8_D`(v81JO+hiNtEX>O1#B|("
    "f-;j2)g<JHqLIVg_;1Q^Lt1u0O+l7zcf|kMEhu}NqcY}{wyo0D4-HsQ!{i8d_<{)c|JS_n?$HWE&XET$t1OQPUw{A5>AP1f@zmvI?CYA*1KgKT=N=i=1+up("
    "lD|JdT9)NAZow$<e=!v=h3I;F0Qkh%x7nllISL*=EeJC-xQx(kZ1%fsjMr3JtJfc+`@Um;Y290^Z@kZWnt=*fsN*&V!F`Qxh1o$_u>A5+6{yU{<~R*wsOnby"
    "7HK@a`#mw?HeUhiDQlJP?sroVgl;M}9!rQ$krV3xC3enqXgD(+W=kn=x(W)L_(DxZdK+kPrs3%Dy>5JjUe?{_m8qzBQYH944CL+8+q?Q5H&7M4Cz6ZSPI`F<"
    "gIj`+EglpBoM7A>C&*4h!21lLxqg*`za1HkxKHD}6@umxC%J*+W$2mx5F%35G6a(me)iQpzHoI|P;<xq^f@{McP*Shmu7L51f9<52R~&U-8&;*9AwjQp~Ep*"
    "Rh@Iy&zn?v?;Uy!CcqM_*~bJqJ)D+YxFpJbL-0PDgoa-y&&4!BOa$&APLT<@@%q)N?2?2CV`vX_nG(enXN3hGRb0Eh9p`-7kd~KLrogGnp=I#naHtVQ_&D%n"
    "Jv%rl5UxXU?});UM#-sgruB1GqD&d0XX|>|eNoLYg>rpRKu{syERw<991-O}oA+6^=8s-w;ekZybd$QfTyOZ#EdRn1+O#M{IG+!IoQr<fRcRtrm&fMqUGY!?"
    "n}xrO6xb{@VUk&G#XYdNt{m%E@`l<E|3qcIM#(zasBHf>3O-@k>z*asJV1r)=yEjGJBAhRdEb~z=R?wfjNqgESzGJKQ*!SLYt^jiN%grXqb2xRKeY=ef<d_m"
    "*fxm0pbR~oG?@2ZD52)HKdYJdJAjXLJl?%`-XFuN(c}SRPOA*4#ri<@58TihRgarfo>`Q?rYY*QJXh7qOiPf%F27Y@_W9%GerA%R^&Yx~;t?{1Tv8yKeU#o!"
    "+;a(~sI*uDn)@5*fF3<;EjblZ)c6jjOESw0=aM{7Uxw9e>7KL?d2GMvxlzJM-Tzg9hTAoa?m}OX09A=V5T*!x|Apxa9eS0Pk^>oZQzmqn#S2OL+bzQU<Ibja"
    "l5Z|VMNTjoyLP|{um#HsuWcUVu2EJd49wFy#9V7kA0V}(CC%sh$c2)C7Tu5lXvPcc@2wrt_?<W85%A|nIKf?~qheQn%^+_iFEfTF)I;M7MhvNzLQaDZkQaQm"
    "7EBRVT>qLT0>HMj02ml0UkoB?uQW!!T-<KEbw22Dt{>ck%iKl`n`5h3!SRFD<oT3ogCFZH;e;$`5F~X7Jdj=w#9&WH>+_HZKJPC*RxZ|KhpP!$V=kXMTCJuh"
    "_9zk_HVPae-B?}mFkCRMq_LZH9El}LK;Yw3<th-!EvS8=Qoq;hKj<J+F#XkFg1RNqag1LwlZ40<8&u}q5H{$;2w4;U;d<>r>?hpUAvu(M_{l(;M$a815|eGs"
    "!jMxNE&ze=n7K<R9)wYnQ^e<jzPr!N>Ea%Xxau{~$??iKW%9~f6a9E(nvlNGLj<czmyD&Km`E;Ozrx!JZ(+oR>+Nnwv%tfOGSxwH4B?4B&P1=vTC*&&>`i4C"
    "4F)mkl!@tZnUxc|b`VU|(F<^CXV{3PqAlG>zR-5j;bhY@Ud2j6-a%EdYl72jJk<?S?nzfy(a3Fb;WgBYBX81dFL~{uahXNC#!yhgm77hip|`X2u0C0Q&cUm3"
    "ORBBZr_%&85jc$yJvwo?{i{A3MWy`B0ect_`E>C*qdislG5pK38b(`Q`Hp0NFe>ra;R_;KlmK2l-{>WT_uy=(a1ZQKKvY5!ARq?(E5B$hP02d$%Q2ODGHhgT"
    "XX7uw$iso$zp`5~JGZ;=Fh?T)uBuC4Agb2fsco*wg72nWT6F6_f=!z`(le~7(HF<trG5zxY+siBeacYpzwR)>QVy+{Ur>5zoH?m<?cXAzEDJp-vIbpb^RW9n"
    "VpPcGRQku;zAiHZZUbAaziQGE&tu9y{b0U&9xx_tcJ?8J*Li)LpNu*6Y|NrC1L=Kq)zsZotMewisGIX#JomHl@QPK6#@pO&6cF&SS6CIN*$K$1zYfgCeC3|z"
    "(QrVnQWHs%Bgno*?9Cl!EDLdTD|sc!MK@7>%E)%2aw#l*xs=}$G5S?fjhkEA;Cr=Jc!xu_x8u`0edOtYw{#2ew)t%o*j7aL1!$HbjFoHE7d;>31#35|e?T&k"
    "b(SPJYj6Au%GS73!+=Zdw8%OyI{R!t(CmA#V7XyjycAuk15FL0_@|$L!TI4RU8@gFcP2oWR?_FHalV}06#^j+b@1|>(5elDMtg3sYNA{NCR$-yjKR(;NE`x!"
    "X?SInfcL%a*K757NfyA$(a|Iio9tCi6t@t+AJCHP3gO$uzi!)2lQDf`8Wf|}**%%l_8-m-!&CW|ms#hyQVSeiKYAK0h=|Q{zMR7|r>VX$wdbZAi!B>@H3#Ow"
    "W;tH)J#H>F)b6?2wN~?5;;uy|TjAWzRlNt1%J^LpIk`}}!Ipn2n~iECZ=IE&GLauZk6>mM*I560f{=(}JUBjzqEDSJ6Py~S)JH4^W%0{)Y|!`r&as>;a)hT;"
    "OSK?@u@GuGR{UD=^FXYAPjYET0Dt5dww<rNh$<{AV7j>x%Dv3BBp_o{FANWay+YAC6*h&)h@$2O|1X=By61h?wC6t4)yM=B0Df(rDY0#9AxtmHST^(;^)96!"
    "b=5}C@i=WE!|(^Gng|*#{+&1=X#-9`{8i=Idjw))IwKF`8W%us;p4kDfx-xugNh2YAz)4~aE$Y?Y9m2f*RZvrSBsm3Wh&(5gi6p61dvn9_Cj*`{&4zol8_nD"
    "ne6|i^~bhKS5tZ3H3twlfL59%PJEgCHbb6k`J5fsm5?P>-FiOP$AI4oVz}60x{cVOR-l`vKLOl<E=i2%miI~h=roh-+6Q$F7*s^9;jiFL=w}x)d2P;V8pkz&"
    "+t7R43-cJrgNIA|=5i~@qL8Cw#F;YKOBsnhkFPj6Sysi8yyNr65`K_yz0!3$^=S0@WZ#?QQzf#W4sN?zl;N?2CHLey-S&bSqVt*zQt5)OMgrN5HJ7z-C?rjW"
    "$4E#?swf%lN9X3&PU_t1FcB5FART7B3%UWr;)7xt=QYoXtV8?x2AshZir|!9e{q!<;X8}eLe4U!mx$iQgwFp&%KZ3opYt6PLOalVCL}eRmY^PjA5TRbmFJdp"
    "vM0|>W7)&4hAJ)NSxD6Z)rI44#uGo{w7@7XI8%&+$25_T!!Gi(2gcOhq?6A`2e{9Tu?DPJKro4&p-xM24R2A3Yn|6tq3^VJl{xJEodEJw_Ee$CA@AUP18g$?"
    "g(w}SlLsUkhbCWM&a+<`73^YN?nis>QU3pi%@Hy&5#5l2oL&=y0If#}3?vr^dqyxyaGf)Ln`pI~-!^WZluIhdQ1X91a>&itdk?AsMAPS;)1{hh&Ou#KBRhuO"
    "b~Y4J%F>|rvd+Dv@0MU_`k$94JXIU!&@b0;$aBUUVAN=<lDUG$Vu#f>uBnCNfU(DaS>&)+8vRoT%I6=QYw`}s`V$<G_`dv0xTw5h63I!}Xa=AJ$Pyz8qGs&O"
    "V@wri!6@wJe)XNDM_qX5II>+<R2P<9u~wt`RyPFN7Rw!}{F+9>E9ZPPTDctXe4uM*q*kyWqvh@^2=Cv+9SO<4*L_E1wF%JN$7(iNLOD(sWDX;Vq!YtV5{rXY"
    "%HTvZJyg0mgdy$?%+K-zTn_E5>}7^yCNK8DWm3eSk5#416(DpeiD93KmyAU}g{_j%hiU9D2x|Y4jvG~`!ONEv@B-6985s`0Z$^5urD)Z!?7+m^zsk89E10$7"
    "1%K~0FFvih0)0q^qGX#FS*1`|>HMZPZxvnqcFFc4zb%vNF$c1dUH;SxF&fz~W(<MKsBPFaS9;E>zYN_=)YDnM24v0DE9BO!7ppCIv|f(<%EPK<^$;Ptnjfn}"
    "m2fWk2;>E()bz_0dy6uH^A~W?b7@(3fu)vWV6_3Mj~I6<J}*c)@_vV?RWzX+GB!$nNHcvt(Y!aTL$$1GHhbr*0E%S4#HZMz86@o1nf+i@oB$wX5?^?JW6`=h"
    "7e-E<X;B6E6SCBq%2^_c2yr*0R~XjZ?cN=>KwpH}J<ol#3_$bwm$_UtUMFo7tYc8d48yeaB4%LgYx<KG0v^0m&<qoP{J~SbJA@}kzyVykMddaX+#Hi9qwj(y"
    "YrGeNp7|PAMhzPq8n~<*I26TX0N7jowtXk)CZJUbk5>L0{HlPQ3PWZ72oKcmF9%<K*OP)iZ8NSVun7kW03wM!b2-M~YxzGC$@}B<cVn<g3FlmQQ8>HEvL)k5"
    "S(aItxS|is)b}<!XN&Knh#IuQC2wTf@LUhmxl)tw_yp3*Pcb#o6&mzQM>4ZbTTxP|b|@hqZKa!;3<_$a&$4MZQ0Kob-~+DMhzn8lBfm!7my54LFtR8|vvh$J"
    "rK|m8J*hD9q`vs>%1(kyySNNI8Q*o@!E>mPt(60sdS}Q2adjc7Uxlr^CdD3d26A2(f|L|xl~OXx<sHB<fb5g|8KdEWA;sA-t&+n-_Kw!Obg0{ZOPQ-ibrC_U"
    "qS#}^KT@<GozD9E`dmmHC-p*5_dpCOA?Cw;OC7);9zRN>P^FGo|4CT<QTpzghK9zh6r>lVZ=<rCMBIwOw1im#A`3hh;$>pZtN^-v(gAJTU8JI5si~AxDiPhE"
    "br+G42sTW5pxu=ju)41igjoK>OK%YX`<fz3BN8O>V_2DRyq65K*iU=}?BD%A)VPhxHfK6BmE|to0x>&i?|0Sicz%TcC&)GyT;@<ti-dnyCuNDZ!_5jLwLoV@"
    "oC%$L{!zBj%2;G+6F;2tm7M1axBw+_HK6BWnPHpRp3FK|U%iWr<IE&Y{FFGCLGNmAod8bAVvI=hs<KRpiMUAaaZIQCvf~Zv712m>V9sjnqKtfM#|8wo+BTdE"
    "`xQZ)RqiSO=)jnUJ%+VQZ>Z;GRtQ<zjD(pd--;;&;fLIp);P<2wUH@b-3=ZqB7>E~!N!4pQ}9Yc*cTWX{)RRGh=TAahb3MpMsSw&x9QqoG63D@T`Ky3PIp2x"
    "LAGz9NxPL{uHrGeO8voexC*pDYGdir7+V5I(hl_(%nvTlvzaRe(xPi4M;??78P5>q%XAAc%r5yOVF~|6KbfVpvdkiPJ{h73DgG>y9zrmJ7YCdRABQ`}Re9d!"
    "imji}!s81))qEg9<sV{3U;b}aF6^LY!CP~b%h(y>JzW86{H(3KGgO}}9AeXI$SaGa4<^Q*(?`O*LMfQz>UrVaqeLa4D!7c?wah5UAJ-`rc8f5=3xxxt5tK&("
    "+M4Mdx^~#h?VZ5Qi%}Tx0nzo>Fr=!#VV^4C48eFTY@jvnyAH={>d-*Uzq|Z{XIp7m*ls|u^<!Chc#`gxyylyTtCaK5N!8yp_F|ZI9ZX3n$inir$Eu5mL~zKd"
    "e`ml}^=r&&9Lb`p%0X&nH{sco)-<|#DOpE|`Z6Z-epIWh9RT%(TdaT2tk5^^@KKoGmP*(GV#vg<!JVA=_XGrN4WMm+(7}W3v-OKzpffm`@PH|b2vFvDjZaC!"
    "a{h1APqt{S1T!T(*LvOytporeft9Ttb#K=J;C-rBFEuE5HiUuJ+D7Rh2{)}q3sIGE@LEXR`$%Tz{H9`bc4rD2o9KA4GDs46o5{|#KcHh{q|-$l){XrpEQ>-Y"
    "FVaUUBb^bPh#a>J6UVP7QQzlrKQyZkCnnCs33$WP)FDfdOmtkCF)}L`j6}?AiVzu=Va!68S=oh{FVy=9^xBx)4VXXHhLqoG;T2~hcR-e#PqN8R*nKHgJ)9Bf"
    "7_D!}8Dnl<ih#Y+IV<u05vZ{#FRWzwMW>~`8mZ_9sFqg+%vBhD{gdL$mI!XZ)|@9Bfq~;ar!Y&R_|pHFmFst;9g75@ZygPQL{4TrR5IhfOG{>9oozwSE4h#%"
    "PcS6CBjPk{J)DHpvf4RNnTl%%5SIYmx@Y-RoaWVScJuWtrIx3Swd>V5PAh$fqU$cse)kmFHeee>$S8BF9>=wq2(L=mj+gC}?W=+^<Tde9^MWx{8<aT^&^Y(Q"
    "pPhtF0m$L;r+7JMSsq5MYqezvm}UDb{z_VEBv=fAu#~g0lz4nQiKnCY`aE~<>Vj^4y=4tZ9pfuk3KQ+maB6cohso$$31JIL1MRdg?M5N(H$kkeNv&=y+Is~t"
    "wtbHT!B40ixYZj#?(MCxvyBR+h>EMewr~qLai-PMz}vwaT3)|F&5NQjULeuQ?TBLJM8<@no2rT11Tqy6ti`;Hn6+S@!b6?t1&OOB!DFP#Ia0;0#+cS?)lgB>"
    "leuFR%&*4|8Y->aS$=qX?R+owVge%_GSkCE+<VnRfP)R#wrJmv-h~G5A&e<>D1?{YKyGzJQ&7&N<ycO+vHUap7U`P|1kf`T{e_iXOTlafX{SN>5#1~0i51lr"
    "EIdgL8=hl=N*m0hlx@WtBe7f|H@m}Y(ZU>l8LP3=6IWY=Sdc&1KFN4=R_YtESU?oy>|xw8wY^X*B;QMg6I%pWIWys_JFzS=bI@X+YwR09GD!+V4`i9|)WQ_~"
    "d_+;=Fk%EMroVj#iL`F?nN+cJETG^P$+u5iY*&p6w=KhYga6TvtjN@_yNyFOEHkI37(HE~<Z?F+oLv}EgGmnDXn*O=Cis;I#2NLzbVgVjca%FYPCmqmlYAtT"
    "OCtdBp-bTVZnAywlhq^@Wn&+@6q%bI?0=O>SG(?quAiXJNIYJ4aEo^YBih>`(W|0&iD2i<06zT`o+)PXCZHxq81)&Ylg&0ty=t8BXzuX*9{S5xd4?9kJFIOG"
    "7=Va3yHvD9)Hpd%{!|8T7K=L4@9i9bSw+>x<6T!xxODDK0a2R=IXI&?P5MZ~gY2#IWt8}AdYsmzDrYw#sMUcD0s<W}M$RYxtT$lt*zOl%7S+7?))1?pK#Y`0"
    "SBuyzV6FA07ID@mmviN>{YFI?aohq`xWVY)(VxySYxW_~`EBVri(ZACJY~6KsdaB!kIy&YGq)o_s2_eMev6~+6Y5&;Z!rLBCVOdWL}Y)t0m&TVxSWE1G74i<"
    "VAqmoD&pj@D!<#+0fs8GF&t2;AD0e=3eZZ_9``zaXmWRqxC0mVIlEOYK0U^k&Jt?3og%#IdKV!afg|G}TbXA6c?rql!XUtQot55Vb={1{o0M_WqIfJ{_`55F"
    "ywyg3r3dF;DCoy5(7?=^wio?svzUGsiMG4KZy7@xVnlgy@uT~*X(hCO-iJ~pp*T6U11H$Ky=wmONh$7IKbx1aa3ImXU1D4586~?x@7?%axWS?wbnt&xy@>Sf"
    "YX{kAZ6f4Sz3KP-cAYnB<j_;b;~jqih0kLqk5Lq5Hf?GQTdr^!A=@%wy2$^IsWf4x4SMn!NCJbDyIl|Xn;~R~j_9s=8>x)|7WVbWtY$FXDSPL<S$F$+I4~Sy"
    "PIebDYfc^?3Or%ErqTmToSsory!#4O%;RDXb|8Coxv26I1LlPOT}<pV`yi{eleaqK%}eG>zXtaR&6}t<iGq}697a^Gb2JaGy#{iUh>>DUTA(B~824gU%F&it"
    "E#K3KAf16Ztuxi@^dA+nV^&auBs0+vM<a4?s*@Rcm~Pk`)fRexYFkg942>9~*BJ*aAD&H-DKRd0ZrcEYZ)r@ROyv_Lpfh62ABVMsP<O!lHI`G8dnPafYPz;O"
    "Ms!|ar&cSuS*tYn;w^nOvzV|fQahTJKJ0h0B2eoS*d%~>anVQ|U&O{S&682Lwi6e-{r3qNFyt6cGkj4=ISgUsYqRHlHO{zm;4nY!(3oN;hzw<=g#`$%lFmK~"
    "jH@JKYT0Zaf+s6CABFNkW%oCwWuY5{{B%=kFCp{Y1HQAw>+e>(n+)_a&WVRXlVp@1bu2(GA?MlW7w*q#RC%^!EEm+N#1*v}?CY^&lrcTI<x_SUHOD8|QuIAr"
    "nv_~Ci|}EHA;NQJsO`dSN@VLdAfii(FBo0dDeCz5vFvKhpd&g%qC6ihOTXb8Io$5R3qOk~Y41kh+PDFqp~OvSc!}eE844KA*$7>5(%v;uRl!^xcmw4BjNhbG"
    "m4*5GJ+``n3D<$YaiLmK0us>yl?7<}r$Ql{c+g*4h`Z~Vj64UTYh6+q%0<zvK{E?(wZA+j0i9__EW6zL;~D53U$&6ZaB+1L(W#*EOu)#EYBQU?caK0TJ|MOC"
    "rv1g;A|v!iGnI}9E?%-nx|~f-mICst)oNz42xtY36n9`CZP+isUIx|R(PnWGQd+m)xvB{8LwUMu6Jvyl!Ls`5XRpNIP5Wj~kJD+TH}==dP5@qOD|(~A<*PgR"
    "1sYJjCuNqj^}fI?B3O8Bv+vO9da#;t%{TZWb@I;hRgBuL-l$;5=R_${1VUe}JT*mh6Kt_N3xKpTVF^&p?H{4dy?!K8C;p9$xgeSkvVi>lbT;Kzt%$&p#GL(7"
    "M}mc(>j}}+WSOvl^~Eo05{4zd!wGILSx}>C+|hC^)z~H4ZK6;a@oQ$bDVnqfA*bYnk*N6+(Tp~1CDjSgujggRadB>)#WkCF^&RKrTH?^aeyAt&mYF5mily4}"
    "Bli#u#IMfl$JB^b4(s%}hWIlgsG}om6HG9emtmIAhDCRZT}_MfdWJ1^)-aB6mQp=+hBcv>xjOL)0`_2wO0i4gemW@rtS>H9wM`yivyO836J0{LLY^??O7sBS"
    "bft{}8k06aWS_e?PjFK*k;Gr)XA2$Cl3`Xs+bHmTA|L6&bDpTjglb~571J7ei!LK$Q||kxI8ZyW5_{)3gFaOk(!v4>0T2yA(#@0aL2VmwB+-D{6E7>uJW?-y"
    "<(yS39xM6lty$sb4t35%`-sX!N1JUC*!5F0O*JQ)3YFW|%7T?i4jD%0{0Wu<=}lZcXsNq-GizGLM|H7b=*~T*Z+C^vbUcxFDPx%6407fJ$i+((;pXK1#{4oW"
    "$4JqX59&C=ATx`{`-URSTi&S-Wx;vic`K03rr)RW2zbivN`+gp7#@w-^AtQ?#vAy~%^5YRA>tmkpqMNUzb3CbAHy-`?S}VUj+>hZcU%zkR0>yq?QA4(kvU3@"
    "psqgvtCxqI;<o^D(&9QPV;q;kl~URvcaD~SIS_x^uo|>q2M#7sGQQZIIYi=GhweEw|AkT?ya9P{JK#ueoiL41(0?U#{^jZa@9_PTBI{zJEE{CLrVnT%Jdwsi"
    "H>fyA<3wF0mznnkJ#_kB($Yx6v8${-25N>E)H{$xNJdtJigd5si;FIER5O7x1>wm>%i(Oaez<x$ru7w<)l1*nh0--O@|Iy+DmdygX+Uw*Q58@hPnG%@++(&I"
    "H~fxr;xoz@71d~`H`2#c-Ha};Vf?@o^L1@fkMjs#l#sMScfT{a?A*<U`@lqUX7se4>?0S_Dg5`^`g8S0F*tO!2FVtk@JAtjmVnhMM5hu2RFS83?2JMSn?#70"
    "1nwGY_!lm4;Wz_us~{EtEhuNUQEgG9m&sj9ae`^6qmaFAU!k;7W$z6@LyKRczC6IaQDru%MeCumlj;+Gf>MmfySheD+}UR9ttA*!-%YM|pL@MDEf>o)W}k7x"
    "c6xxZ%vIvCV0TH+w^znVL~_t1G<xMgacQ6h0Lk)4pQ0S&IP|=EVZX``33Qbi;C!vNuecDqoEn~bvPhDXp+%DP_!jUiF7f7e5Bi0)WZ~=<ij*Oj>|2n4BMiGh"
    "Q&6n<oC7Ta=i(uy#=|_!r5sU7CxJ5_PD_e!IxKqSTV2A;<7HKu4WGvDwOb*`_?=bbAROLM{+PQj=0Lta$98CNWiSZ9TD(g<ViCiC3u>~iSV}^l*#f~czw|%H"
    "0(7-ouIrYogJV(0FCO4u4D4nJ4G)Am8KsU40tp3osE|JMKqyvix_?Ke$K{?_vLaua4B?(vJr<x;%9lpJ55j44(z>r5H&da6X7JD%#O`eVDmD{_r)z?mjtd|*"
    "p$6$;(tu%AwRB!z-OcFpqrj4@dnXFsUsq7*omC}N22u7D+M2-4v-~_Nb7bYr%cJ*;5z{7f=p>Ie$5`R*6A1m*V+pXz34ag~&s=(I7&~Y=7u{F`{*V&m36jKA"
    "(I@Tv@I8&w;F?~d=ux=PpJTQX%lqa7k;}ZlXZH<sjBMmVQyreO1`5-rqF>WRj8N9!oC73Y*UP%a{fM|E*_!a+q1`x{^-%D-x4=bLojwGZ2JVJGR#+>&oz-!F"
    "zKO}tkrKleZlBmnP_oXBwI9^L%2gWNxL`OQZTv@;&5M8LtZ&uj8_<Q)#L)nMaUsR2TodOo42HcRo<DWYlqvX4z{$0<D(a)bHy4S2%B!+(4xtUiGwsM1OpkOQ"
    "#33V0J%F%W9V|w3(%N5UE{tc6aFDlKc7eF*=<0`WvEY)T#&0y<RNwsFs3q|=cj-?ODBsN^0y=nCj|KrRRXaq1XbFJk_OwkSt7##Q&~b<d4<&cqVi{32ZRWHS"
    "uG?w2ko`8k(RkJ7lY@g>dMYNV=ng>HgZPnqWz$0@;8*8##kaAQZEmb_ETOkH)brfvSuigeiFr7frQOVHJeA)6R-(V|Cs`+<W0{rTD+=$5o?TzJV;$s<4+%2F"
    "cyWYa;$(6BYd~x*G9~4}N(@XfVM=ru1lxIfRc6=lSSzF45B`WcszdDj6?<X>1)b817~OS&7)|kuz5Sg&$srat)HXNR1(kZ4`I|bRN@`0dp)jOIj__EC4rKR&"
    "{h;TBBpW-odOH9RB5c?}{Tqy7Jm^AkST5rb55+K^`3KNS5iTc@E-?gwbcJ5uajG>wL-=CcMDjs(e|XNwjr)s6*!^5E$mhCtnWSfTGjYYoL%0{5<Y+ny)=w3D"
    "=ozOgUG7{_*tr7-+;j}le==&g7kcV3(Rl->`kt<tGc=|J^IL(|%8Zck^k;Tr*^_YLD5jBVF`zmF8wkV?Ikn7*=6FIkAMX;3;6RRo-66!*vI@|&*{APa4Zc2n"
    "!?<kMgs*AL59IyUBAYGgL$0M|qVuA`9_F@V3v)_p3mWnN5QxCF>j)&P7s!LM_pfdWA9u;9MtXTH)*DyPQ|Wh%w7whDljY%-B%mmuBDE!ZBylU0%Xe7{`Fwtr"
    "BtM0!!%#pA<rCi<xnt=T;y@cSCe(<@R-wVMeE92O&Gn|kxrWDZ+@WJ$!=1d~K6lpcH?gV-{>I`u&_DMg+fb<UqGct>YL!<e@8t`n=|uiZJxSf$u+Y2lOa*Lu"
    "!+`KBN#b7xna8v8fTGp5LFfn;YBZ4AR^*gcc#=KWTtyJq%Hy5oJ{2Q*mV8C!{<vIg$ch!t;lIJ*mQQ81^ar$HU{gR3cO%(GzK*>0O>IywdLkTTgHag;?#7eD"
    "z{uLbBk`iNC^GKXmxn}QnsQo&6ZMGi@_O6}q@m=a=DEZ{KJ1N_%!MqS#@ayR%_vk`5zvmAh0%C)f9Ytrbuzv-e^Cr@V9bYlIv1I*3*1~mlRl27S6gkD2fG4N"
    "b7W6NDaJp~9tGs#2OdJI{W)wjMPE#veL9#S_)rFHXZCg<@hv`|sjJT`%~IbE(vkE7ZHhgq(#`q%(B-+PeM$P<>9&D*RukM6IdAsP7^KdpQJ?Zwd}$v0n7{yE"
    "lvR74Esg$PmgIAK&z>4f@P=mU9I$cuj34pD_y`U2WL>^1VZWFSCEP>W97GsJQdx^No7xrGZWOKR=dN83WMItFN;41j<^cmgCQLn?D(ew7Y8F3Z(WT(i5+dJp"
    "Qdz!!ZM&i7wfG2TQg1J!rNZt=Y%5NBXu70#p&vassZ<{WH-Z=+k>Yk#7hM?2hZkd*pU@7S!JxIhm;Hsp>GaBXM$o(`f3R5yIk_sk*N^_F@+t3`*=a?8fLf4;"
    "ea%yFoB7_IZ*+|f@ev#hHqooZOE2iEF2~*IXylUYa)5Uis2kq%d6k+Yw3{r>JQ1fegnXd4jhjPQpiFDM##cGg1H-L=r<<gVCJMfLYgFOb5&WX9C~&85)+XiK"
    "`hbX0P9iJhSgs_vl$S0zC9wxB<SayoptPVHNz*JlucwRD$#I!bzOT!gSbRj=#$G%-1`G!@_&9gg^6D76CpA_@8+DJ<@KUAH*le;Hc&$xBFf*Vpi$=h8ch=xM"
    "LyhWtFc^yhjfOi~^?^FLHHX)#@EtXg#=a*B-(89eroYug;9@!eWUc9ium*nFWmubF#re5^qeg+9kBrNKbrGMLax&SJP)FlV7p`v3e~<idIr&BjI9}OPqw*Pf"
    "W+vK-9+c=S6qar5r9q9SkUxF6jVgEpT?3PFgT^;__A%n>)dY)mHD~YuX?2x}BP`pjaQyAER+q}d0;M?}HBLru-=K$;2(Oj&-UdQEwX2TTIg3B(Q33e7-#mNb"
    "n>j^B`vj2nfu0>sUDTMTWmns@g*{jFoJUYlDI{uPL9kZzxFE_nhYisCc9`y!?8i<u+AHe1x$Uoq7HcCc{n~FaSt9)8HAO4$8rY4z>`T&EU}3CXHF}|{fjp7e"
    "=J2F#b2G#q7c<%uxpRQu6dh(JYE;^DuH?V;cSEzCmgzh=IIj&SSt*#M<i!ccB1JF5+0`0Be)ZcnZw}KGR%j`umWOs&^<-pKL`$M)ueI&N^_c9XtLa9SUr>{v"
    "(r(dH;1gb)&JTv&GfC2W?`;F?)!Di+`kNYvX}FLBc0H@_TPzX=#4HToXNJ1L{wygaSfeaWL1)rjM={6z`5qLOK)Om`JSrvF!<l5`O0^7-wsDZ4zoEo=x;)uX"
    "ekPh}-kFeta(mZL@8_9TXYB)6_lO0LFa6zlwk~i}XEFqU62-!{uStAaj;YrLG`u)^bK@jZhcOnvM_}qQ(@#dj_8>&g%|+G(=D}w96yLB9a)Kyto_q#(2j8Ca"
    "S@{1Xoh`nw`I_y2-Nr(f`9(gLMR)FOnOKz~5wA`5Eo@bOS#fkqdjsUY@a6TIAzkwfhaP3aAF!$R1V~ODg@3L!wx@IN!YIfZBZfkK+6S0b)nM)TX6#iYmmPed"
    "-*S0`og9jaX9+0Ag7!B#DUbG|0=(Ucj0OYg6j}#t*2m{GQX1!!cLp_`gW$pTk(_8X;dp!wUbs9h{GON+C#YAN>zL8F#fkhc>PoQPk3oIYAS_7s3$CxZ4lQ>)"
    "g*aBX8|a1J{6Cb9!(fC~MeIT=sEAcoRHpW~>TF?q3ihobB&n2T+J?MOp<rt)(TBs14k<+?Ky6A;U5hdh%p<Cn4(huD)#}L@L^*B&R;AA{^&{IEv^zYyQ`R!D"
    "T-TSJsgmAVeneajJ|dNI2kDOu73aMzV_I7BsRtw&=W-JK-7_j$VE!4GCq(?ut}3@m)05bk{rkC}rt<1l+MMX}UZTHI@o-Ohcc_V1I#E(ozkU7p%hMK)3E9!Y"
    "iza3a|B&(4lcU&LezRyLH!-2EXY56hMsXc&g*?GZRwGgOzLf<uJZ<lNLH(5lt%vFA^q0z1z$6!j7yiXln_}hZB)l0bMW<38I~ROs=)Bv$-EeBha*Da@O(>h#"
    "6y#w*Tb$8^=c?zEzzBk>nnYH1`kF^SuowG;fJBH)>Zf@R$d*mZ@X0jT$H`>nXG1wGIwsJ`+RWgX^ez5?^Cy>Wc`<!zB76>((Z@#hBmQqvh%V@|+;d$L`Vvow"
    "e-9f|(I{K;K31fBaS_72H=vGKiy$5YJFE62RRo&@K{t8Y8+5G(o+=}%LobPKz<JMXHcmV7k;<Cw2}W+=3gzYYKASol{Gnvw+LcrI3%j3$FDDpo-@a9Vk^bOk"
    "5Tf2LW~T)jZyLY(DttEYn|>%%YYv-=CRwWWrh=E7r91D5;e-JNlwWz@On>WVL)1l8sP*X5pNzmG1W-Uum`Br)LtdL{G*o1NG9tDS(5>>XkU<h7g|l##AZ6af"
    "B0V5wTImU7%J@?debF5Yng}RqO)-81S&Z&R^RqCmV(eJEQUn@lk9}e)StrQ3ZOEB<0`*9A+6U3vK^60ibgiE<C6HBrLe0nPO@qu65*ej>MAQKG%U^RR^pm7-"
    "LI;MZiq18}-ll~`XUKo0oau=xKyhgkm~g%sE(bG_u;Qmpe~~oN!zI*>RU{r)3YOdwKLjoIqr%Qj<AC$XJ+yLa7FGcU$`UrP?nQn~4xmsb%R2l2U7pYgSUz&Y"
    "F~3?+JLYhmE~7^3QyxDn7py&eT%xsuOR<2l-W9nW%`NrNVfb!K?^@Misy_;*G8ywZv*Y-3(SvKlv|z(sn2U7EB4`qbJd3L=cYc6W1{Fs7o{<LXsTZei?qN<|"
    "?qjEs#D=KX<=KeCtE))&p<pZ{ejE#qUu!-{hEcYO!GNsV0mw`OlJ@<uGA&l%iu)U!*VFB@Lg#|euU1Q>WpzzkrJO@_<3M1ZQ#o>hrYAfHi8?&tk`W{%+(?3B"
    "%+)Vf9ul1tJM=%P!GDT@J5`F{6kql9)Crfpjl(~LE=I_jYQ655Sy*Ab5YpY$!qKBII2dv}=LL}NJ9Yr5r3sS$@XdF=B!~H_Fvww8NC9vTki<~!*%L@NFGtYk"
    "%gbyjoi%(nj^cPW;ZPFk<Gb}*!yZ5lz>Se<$_r8BAbAVum2@1-4@~I$G;Rl#xRjt36EB44MpAI&ljKf#_<FEk(bbhd6C<SH<(Ccp4L7H;m=@Cx(mZYb;Vq3?"
    "4S=PWrd;YW=Asd!lnjo)o)-pGRwJV!vBmBwQH-bgGg07%00^P&ZmN0)AkD0;aQk5??7Ue-rAa%JDlSe@4T)liLWKKMhzy^JRgbv<?J$ie!*jqMH}BULJDkd;"
    "VZDqt1S*>OC;y3{*?*E}%XWmWpPiqlIZRb?4`i{f#J`?@ke~IpL!Eb^$IZu4<pGg2c_P@9=Qe)PZT45g!R7|<H-Q_XV*ne2ppg?1Ky^e#te0G!f<~YA-?XJ0"
    "_cATn?}|$RUDb+v(JYConwu06yh`x}l;E83X#Mp%rq^L%#`v=ADh^6G+d%)Y$5G%{>2p|`xDe4@9Ng;Q`17s(aQQ;KE^bc28B3UqasnTk`|Qk|#6qUF;Y}>&"
    "LLz1OmxRssF2nOWENoZ;dO@Y-0T#ICoP<B&To8nGI%=Q66(6;)T8n*Pk&X$rY=>cC>+TmNUwjO>0Je#3^RO{BclW_A5Mh!8C(Ub_F8T3Pq}=0YEpCd4@ttG7"
    ";B*uJLLg0%w;9gcZGY~>FHj!0UUNTs2DeAkFGGrrfyOvjrfgV7%H`HZ)d@tj=F7{pY30=p18@Ni*ITD3r(gX=V#$G>1|xMfo?h>o*LKeFvLtL6#HmMj)n?gD"
    "gwc4=CPLpjdQp1TGJ#N~7;VY_u86L8@Px*ld|fU+#UzY0cHvO_6RbqjG_K%6sGBHa+G_YMZk9)ov4)r^Uzn#SlCVZeW+aw*k#!OP(F{+i0@LhYH3mMuqfeIg"
    "PG-X<eAMC}4-npl>`qdFws0d>Rwb;t#?g1#lX?qvRVhcn^T>47INTW0N7%L|G!8$27-`QUU8yrpRK+eSq$Zl)*<az6@j$i?6C+UlUH(F(UxIGH`h3AwH0nx5"
    "b!o24{eGr5N|!lnDb;EZuS8ILNZ9HE?j0+UxD_GJ&_7Fn6du}~q%g(=U&MPaA87Duc+S&W9+`(!Metd~D$?o*`f3;h&V%{K$K91gnB_#-X8fzKly&6|c1ss`"
    "<c6<hZ9W<5huO{w()$hr!HC8^^F6MFvK*pv+pP6$Mz?C0(R7G=9OnwquC2s?jp(V=2w%vDArdIDf#;uvLKwo}dZFE9z`3ckeVnHp#N0~#^luL&UDOPRBdG)b"
    "Gg)0L2UD_E`PFn#nN%*;p}EMze#-k-PcpX2IFK~CkQ5=v7@h-iah0OpcGDmI#LEh@Z$;|gvUeEcZEz$<m^^9Fdw=X;UlEEJL#C8-L%GGVl9Gyb1(D%DZk2)I"
    "=C@%<7@X{tEZ}b-C0uZJyrJD>hBYLI@<ab%qFEET3pkJ3(YlFN!@ak$v%!319ny#tIwEUm!D@pnjtT=vd)wcFlWB7yk<aH3*om?ne)WiOB{KeH;%7xFs0M#u"
    "zqoe0!vciG&slx(wfhqP&Rp?kwZYd!%+NNJV92<xK|e*LB5~r_5<bv>NEoqZIJ2T3tzESVu$Sov?Sq_J+Yne-EY(9fj^S)@g5ZKo*m>dS(ujaI;D@4%@9J~?"
    "|GzojfxJd(fz`I}dIcfWEYxpI3>-8qR*|k!JUYaTVjs*ZhbEB^l%aJg$Tr|Ec*c^wSWh(o_KO2bralr)Rsv0m$*<wh9181%uugijujI!o37Y1U@war)_6I%5"
    "KVJ8sOa57AmDpC7X=v-Cg0U}=Z=c(Vq*SWPgr_6}J!{A*zHs|N{4*tiYWXeHXL$&eY~<`KEbNhyy6&EuPuFy|phYNJppU}L!kJt2v!}$f1u&9i^eH2k)$>k&"
    "0P|B*AWgN+-MS=nQr_nq*UjPZY}DCpbM%6D6p=XS>QNcygH)7;sDSSPpi_k3CUA5}V9U4tr;Df7ca?rL&A5+`m8D2CQ2aK3j!!;j;MJT0ekVwX2sOI=5Azg9"
    "A8BQW4ddPGDsnWf`#P_E&K7ynVe+r<(#<-B@35#kZf6{ulKv^z7%aS@<qW}E_YzpayF6UgN762Rt&%nK@1d+ED!Kg3FabHlTqU^w7-(U0vuD6oSP!uEs>GIs"
    "^HyO{KFAE=cTo7bi<;c_JZd@>-ni<`=2CxQBGQ<6!7e}jCoe*I`oB<gMFg2J8MK!$xnb4oK_$2@O{Xir1FKw2`8k%+OA00u)#<O~FX+K{I2{E?$iHud<riD="
    "9uj1u3&5?T*?hgRoL6!a0Ms>sP#Xl^CsL8|!#$sFpn3epxcV0&UrD0Hb4JFLvSvvf?EIdK|62Ux(jNYcx!2$9BK5&Yf11fxQ$@s|_=+9-Wc=-g;lRfS)fLPG"
    "pEA9Vq+H7{a`}8!R+;k4i79#RqvgzlhTXt%q&F=Dfw{XtyaUefKA}uygAj<R?}60aP>tjyN8zM7&Dm6NZEu|?G4uE2Xr4>~nn${CkE#NqA329|*qv#AeNLg@"
    "2U_S^MySMf?I>8v7>4GxTK}5G+ffuDiVj6VLJcazK!j2FTr2p*91L|-XjXT1^zh%8LMueY@81eAca)@dZ*4~dL{}}R->!DiU>?-vq+6k)Dw-@_Jhq7qjy>BV"
    "3rGhi&sDwoM!)gPI7P3GUS=RkJJ@&P*r0Fa=g~~6+-oCMAs9>PZML!<k!>UELzNUse4L_-b?-<{WNG`zxY+xr5GJpWC0&B^#kPLg7oA+eckkGU!&lFnF)49^"
    "<y?#A<n2$2*;)**&~E1PTH<&IT1|eT;)ZkT@-}2{ld}$|V-^SZi$Nv8Z2Nrt+eJwLDk~&j2;ziuFEMd(yUSNMU^`efY@>c3=!vHUDpZO4Z{u^hccdD<A&JYg"
    "@oLZhT65O@%eTYwgd%Bfp5yl84>z1FBSk&M;uRKIxgqt6deRF@Lr8oGa!C++1zd6|EeJ0cr7SJC&Nit&VWACyqzbpJiXm8ER1-inLtgI9D1h_@vPiQ1&oY}e"
    "_yazA9a&er!t86yp{TNI?QJTM)(1W8Hn(9Fj`<ayJ6Hp3s^0b|Yu~qFaCKi<m25W?yG0twaq7tTwd~kn*JLWP-)28&WI)rVCF6z2)ITtb6j6h|kxXn&2YtF6"
    "H-Evq<SAvN-~v2&pK?FN=uU^+ZfABiEP!j+RQm33a5FiEIx>F6+(;vB^~^5`I^EVshTA;+B@RVGNjQaF6l9Wy)VS0OT5?_Aren8w<c)*tkReWB;KY4=e{P$1"
    "C+ojNo-^NPt22OgX`=)DAJ@S0E|a*2lLN_Z33|qNgk)S4<f7KBg5|IvvkmCxNBYKCAkyhu!lv~X_$B2fMC@wuNZ?cm>8Z1q^2*H)t$y9}(@hhLkjODmm}e1s"
    "#8hqo+>-gJax9823!3nmd@V#|`D0MN=$t~b@MmZc%5UU8MXX?3uS53s8q_RN^Wb(#mlq3sgFFwR7kOYII?v0a@$mF4TB&#$hN74kZ#2Jj6UCW5UDBCBzLgZK"
    "8w*Y*(gx1!Z|y~|;U$_yzh_8kKnf?17VTKfnenaC@{Qpg4_Of7Yc2n7WXAeP+xIhx&eNer&gr>YfAvjV4ksY{FQ3yMOF2!%ic?o~q%_L{YrNeF(e{xC&H9F>"
    "JUs+QkFgl(!jBiQ=4Jd~&Hp5ogbb1+Gm4)}A^}n|9y|%hQhieRpVH!fFS}fMDOf}O{;Pln4UsJxSoRguu*n1AD4cuYzA~BtZ$4?cS`9d+PV$d{*T=kmN|=>%"
    "ucUS4*gZbAdJRJZ3zpPqr#qANWhl-CFi9?~>T5pfwcPq$S!)%kO{pq#%Y8wmCo%+n$h{vhX8f%q6IYr$HY-K17q?3JX3ws!G<a6A?uNOZGomRIRzPgGTlDz%"
    "_nZr!Iy-%O0C#s~h6#9_Mfj5d`z84?nD4OrTwnH#D4MDeKKqPl4pIb<z;AH%f%Jl|(^B*s*Jx1q1nOEKcFb$%XbCUEB-WCv&RA+Nq*c~rBp*(D*J8+0eyx!v"
    "FWb-zspC=-%xNAdVr9TKPJmbrxgA~D(g4jg2Vjs%535uhpo1mE344?&baljS^Ym2S!DA<b|8I+M`K*L>63^TS-K>QhJvH=aewc8}&snS_EcjD<w7(oQ+zI#d"
    "`e~Dqg0%NsMCBVV1S6)(r_pcNAFBVS_ic;!{HoUdnZxl+v8D3l*wP?h<sc7=EE?Tbwx7{~00#8)lH;-K&_RMc$wg2}(*vUqhDj7|!s%ICDh8dg8SCcNH2`iy"
    "j~XEkd_YO$+N$$^$A~EMWGz~S!H6b1zl+Ums4HV+H}}KtE+Vzw?!A0B|JgQCra5%1&Zc$;dq#npf$si&hr4lT*$N95a!PH(miZ<5T|5Kp(3rq}oF703Oiq<#"
    "gFLKEUX<)!rpP6p`%;0k6T(Jse+fn(@CpLZ8F1FTe<bWytTO1*`(I)-qpMlL3`$LNygVD27qA#n15L~3jYK)}8C#RQP-y7xqmcxMmYvcs2eA|^R#6eix}D0A"
    "bkI*sbA_VOhw)T(uw3wfwtfp1fU!*Kj5k2M!)1g9D>T#496B$o^t81N2?8E**SH5vd?z+)WH<tJAzrvgC)~ZGoIx*3a<O=j&>tX~kx7Qj2Q2bK9B_1iYPBQ+"
    "%9*6YfSBwjruU`HGeUUjK?bj{x`v}xn#y$_+H<6By70{QhGV9L#TCmS(yAF6%oQmoZ}7XOK+X$XH5rA92j6H;0dsuekj$M|!ske|BZ2U42ZpimP4uPpdG`f4"
    "d*EL&`OO@!y6I+XPt~R7y+C$k<<MA;JMJrhFXW6a=^>h=g$01f#`CzJ*Yfl`>=)Myhs_w5S-b4p<mP@RVV_m3)y$$W1ko)q-lYF28Bb&@^^9WS$R^(NXQTld"
    "E;qeaHWGyMlb@_n6FFn%_H`PDKs44KI{XXE#Y<=4ApAp1;(g4LJQej{*ZCQ*@1j2J!!2Wrlrb-0K|4^3PYf4dyc_T=yS;J9-c$i%7cI6BK<yuEas6Dq%qk~a"
    "a{9sf&k{>VV$ol2th7cRt!nIh7YEeh-Iyf+SoZt6Wgwch2iq7}Zmvd_MrtjOAEG(?O|Y1&>~N=C78z<f{`LP`lUx|cW*~-2L;+0;R$Oor6%>V}1%gLR2S2Ap"
    "v7nZc3u_2KI`ZI#>a5W!v|NJ%5)ElLqUS`@oiV`U=MFClNCIdpRv^7vPO%U&FNp$mIJ(cK6a|b>BauBLT%B<ruTp(qd@8fS9km*v6|f7bx&O#*39<yXduB;L"
    "eBezT-lgrPL(Hc;TBU@KC<&2ZCW<s4mbL6jX>Lu`>}`0FJ{?qK3^Q#Zv}zMEpkB*}4EXn-0*<~PwO{;{^zQ|RX&qBiOKfu$Q7^8>gM10|m_t%xaVPB%;bC&S"
    "LX<w;mv#qxOuxE>e_EN!#0}=}zXqSw=5~bPL9GrB+<{gXs3rj~A@hHLQ)vflCP9z!acaek@+(t&&!uytI0ZBG{_gfJ^Uw51C5w4)=MheH!Jw4Pv6_hj*?OBC"
    "GA_75faCAAk4Di2s}54c5=T+!c5`tJ)H`@!TXyy<k*a!A^nn4YX_~MxjY{lxYOTL%m7A`a((|fVfQh&;JCq-EMx^J|hS<Ir*;;4)Bd@y}aiB?)11gOEa1<O@"
    "K`nfrhs{W-hr_q{ErRWB?*BF-j`?Mo!MmrrD6O9tjC>|j$tmF%(l{HqQ*$pcQj<Ol>9aB!ar}c5Led<q;>mVe?1v=x6$F#wK%;?NCC<raUaB`ZG5JU&4~|HD"
    "{XkLT_t{>vqDlCa7s@7J@~S^)suHv;s2S)?+%sXO_H&Bt3q}M<jhA4!@NA*1?G@z<b969Y#h8J|u(AyPdhl~n47ZOmtgiBD1CY3b7Lq_Hlx>)A?`A}!?Q)3="
    "bnH&88;%0GSgdE-SD*fH6yN{6QHZ=UH9S20J3|o8VL!-BQ~?$4W`_bxN{`4`mSG&<%uzY5AfK7P0RV6`$g<J@s%F9%&=B)etne4ZRU%5>EKH2K=-LZ_7dQ2{"
    "L8#v7uEnXLK-DA`81AWFhp~11OG9!ES#yC&{i~`{eM)5Kn*Wo_uG>Dx|B*_djJPb91%Wz<Xuczb?pGj2l$P{{G_o<})(>$st}BbC?fljd7%kKhQD*;Xx0fCF"
    "d((+XvA2vtZWRhco6leyJ5uFb*?0-KcohQK)P#=H@UFSt@{4eUz#e{42NOxOIe&-mw=~S2x_j*3kldh+<pPWA$Y=Hzv&3@6BBOA-U*!WOIxk5ykkGJ48ep^a"
    "t;liG|G^o<u>QtivNaoynX1tfgTW+&3M*+Dhmi%UfY_>`;Q!S#ZnLN{M043Gk7?r!s665SMlZ4%FXK|Os#}Tb0ZOmSpHZSCIn13CjTHe0CSe0(LDi<-9V^b6"
    ">s@2tu<fY{QvtSi$^@=3Z(he$vXdfKv%^J`7ulD)?p=+g3Rqub@h47%Ftt7G>qQ%Js^QSBTC}QAgb|!IcRE8HSjqNLyst>137+}yo018xv<cVtWg#kYaoama"
    "`5=%*F1}IerK(Ae9A7cq|6KylNbL>}V-JDc)Gyz6jG=&_9qzLG3_l~Iv^*F{L22ivS}HO8=NV%Bfs&O%1K!`Pq^c@f4{<%Z7zEm3D-vX2m?@&5j4+ZNcjuQC"
    "ytPF&;>pwc<09>+)!&CAhqsn)E23uiaK?jB8n|B6*h9`xv^J4n%q!A1g1t^nYC&--E09B7^}*1=DG>H+r(ZhG8Bqe$%|06minHvKO%^oyC<rTgyXG5Wj497>"
    "f!^`LgB|x7+c0vOcI-Yf{@Im#(I!V@oNp)*QaQ`JmSS8?V!S!4N9>oS`pRYrxHe#${2WaxZ`czp){w({DXh^h0-X>n#_gqCcFH(ukEqsjjVog7@av8x82P)x"
    "halzdWdYHUA;ZGT6ISKE@p`_b+NUl_pU*hdmnqp!(catgfQ6#d9yyAQScH0#6NKMz$a#J<3fA=-dsY!`irj@pEfV#1-23-LhK2HLt^a-wi3@!0llDDT-B|$Q"
    "7SE%@1QiVZGNbI(MqD%%?hQ&)Ud-qHo=1IUzb}KxR}sXbI-8MU*d=Q{dcQnE0BBGGs%|26nIuNw*$~J7v7|$?&op#DSUCF3Zi#MX8STLtn8I)l^s-gzn=-Tb"
    "KB0Kp%iQYE!%#1Rn0+KqxqA>tWwYUQd1ye{<f;bSVse+yyj8Avk;ZyJ{w6^Khs%xwb)BG%c_+zM1a}e*x3W;(%I%Ter@ry1WSzcNG9Rxew<=Vu2y9ag7EJ1a"
    "P4L}IIIfU)1^wP?Zi+;Tqq1@U#aB&6zE#zy)E6vs@z%z;U&5j;D#+=F$l-|WKZ$BsyPos94s9}TvO+GGI@xoycW0t+(|JapP$LJ=8Xgz%{V>@P!#L-)yr0MA"
    "27SMVX54mc&JDbU1|)%|B+|B^GZblOy~o@*CmlsFrFEiYHq@Cn>cvBs#V-n9hmg6diStPvoKT5OlfqisJ0b<IZ$QHj27U^Zed}V{I7L}s00tl>`rvYOMuk`G"
    "ZNB9W^r^W-LPp&)kfZ|}0tV3&q&sh9IzJ<@vd=E&Xg9c0lHct=KzZu!@mLlMo7g?(v~1<6W7mP`B^|oPSF;XQ%wX=W_XnhNscuP%L}bIK#{*wO@Q@5CS#VlO"
    "65h<xBscN?IJ8lW@nubSO^9q6;i$~%;KTkCp=Zx<Pl^DDk=_-55VDi{Zeyz+wWz|QU3Fv>%AMZ_O~1v-ZlOg~cY&a~yana`dJ|@X4v0<3OPiG)Y-2wb*-J3b"
    "stRZCY#3dmBK<Qd;aPI@4!Y=cHN2!1#4`}XB1mP)>}3CVu=Olod@;3haih>0K@?cv$DuD*@e4O1)fH|4dj52=0PbQ6VYG&K;DArYXVaL!2^dJ8wG)!a?&{QP"
    "ef=^nE)$A4-LzV)Fzj6He7)a1pm?oZMbA)390J>s%k`(a-$w#N&_qBGJbIja%|8?;WYFQ}Y@+GY(-j9)|5un_M;7-?obwAXUMPveM7E2rpM5+4nmC0#`js90"
    "2h;c-U;kcwxzy-J8G4~U6DH;+xQ~AEWpgiPKt*(m12N~9?+~_j5tTq{O3=SOVa9$_M75|S%LPiRFg2TaT#;`+fRtu#&H#!rRcfM|Xb5(&nCu$|ECtT$Cz1n8"
    "!)op7R>rBFwgL;WRrDoryZB*6*Rr73$^tEVV&BVGk+zVs+8xgojXjfuUn#TX5VZ;EzVm)CK7t~O*ng`1O5BXhd}2&%{f3T{UQuc*#rVBei8592Be3XqHPZws"
    "L<Di$yTYW$f^(A0`NJiw375WPq|0iu$w{hQWLVn`kfYFLfY8|HJGF8<NuO--ZpkU=ngGPnlbEyOEju~kHsteVlKYM>2y6<!9L<@_YH0VMNk7q$D9B<g^!Nol"
    "{b5`#qQQxlq}*l_aDa!WAzveikt5CH5i(2f2yXEp?9H4tqK5xI?(j_ADoPy{hRmLh@4@r~)?i>o8T3Mu#)f$}uK69f3pv!&<zI!eD02YEift$0@0oe;jSsk|"
    "_{`P5{l1cr^_32nI(QsY{X{vo&@R1mn=RbP)7}k6GHq-&f@O%XWEKQp_R`;98VD*+9EqRQcyfbW&}2OA8RpwzfKux=L5Zo1JVcCIrL8LUR6~_cv4y-BG748)"
    "7!Uf-AH=U`4HJrK29CPZ>0bWb{W{FM;c3p(qiJzCiG=5wxrnS|G?<tCK82&U$nrt_=FvlBcF>1z;qkQXQh8d1eFrn);?u)ioIkQlF+rcTTL1+a_P&=J-R(}="
    "l4~_rHJnQbcpmI!<17eVW;FkLE6hC7^;|!pj-oA@^eH!eYNg1hT{XUpal(KCKzzAfIny$KG!9&A()?q@@K@NxA+G~h4x#t@IdGL8Rckdw4{C-8<a7%>^0g@@"
    "-(1NEip2Xp&4algh=k1>0|ma|=xCR2!ZZHq8f<BYRSC`bdsN>=D`?C^XDnJs&M$m-1w|7-){+`Q$=L^Gg|urb3Tau$hqU-f3q4THNgKqP@$qSfM$#*ztWS)x"
    "ck;<M4<Qh*UG8X`VTg?mqDd*#TI)<VF?R%3TJ9&o4%^Y1jv<f7Ws<YQkm6Lew;akcZ)~Ji(BSkTDT_<TU|Bx$-J|ooe7ZXS)lx_udQ4A)RdtXPCqsK--#-1M"
    "4v5u0hMNF*Z8vVk>B0~rHlwY-^n<?G+;wRRUJKQ&slirccSGd<eO<sj>3|#LpU1YG(oDXIs_@kKVK;q1h(24IVCx$)qA;6;pH&=RwO>bMSK|UJUG4bRz{f;J"
    "IRu&&Z$?UIz(NOD<3s9<quX-<;TS0pyg~_fjdG;bFG7aRY;&HsIwBXR|HWX`dF|dxS`vazMp6KgA~*fIFafk~#9E!RC4FugrGglZw79lUqA)r0zwkacy7(K{"
    "LJyMcJXQ+GMuQ9XDepB|C<xyv%0s2zFylHIP8D`|nrXafAc3>h9wK=`akv7&g^#1aq7iGFRzjXW)N2J;toZ<irO_#k@aHy{q7T306I&k+T-b415o$|bQOo)h"
    "y1ha?y&$hiPvK-#<Opb$g9I1*MYp5~cq@_`gNB_%8Qk%bWz4A|a$N%A_M5EKwq!|pLR<wk^`p@Gc?7?5-w-4Qwv4SI!Ek2{a5}kGRi8TY9tkq*GKoynE(%Fn"
    "DKKze0yfPhdnn_keo>CO>S#(2%}G)h?416l8#hSkdW0UI(7G#t=)B@x5TnkB37bEya|f0Vow^>?ZY-`v+przg=t^m`?wfK5w0`<NQQ7WBlo>A+aZdZhNX|H6"
    "0T>S)94mnO;yLS)0pq%#EyRZ^j#ji`kb(_mZ^KF&PH763MH!n>L4)iVRf4a{`%e<8aDdIHZ(+GKF<x^~&LFXf+`%V&1Hs53eCU#g{Sx&~ZK^Ifg^zD(%j?nE"
    "az05h2|-(fooWjL5(evb*pxWe(+Il`0~BD+{S>KrK{EdrUNF8$d=GurMWrlV%@fbP9r3z#2T2JG$Kc}45c&MI`w4H4-xu<J_q7C?-HQ_-=(3G?v1-&eQMmFV"
    "sj$VL_vS_oc~qO)%pOU_A!>;m;U2n{KoErr&W(LHR`9Nvp@T00s|di+&1~DX%mx%B&981<1%A{l63DZ8G}~e2!6>zyF$>gdk3P!P1rQ(gHqLA~c3HK}x)E!Q"
    "sD9FP0y7SQ3vf*Ng~GLyR2dOY>C18-KE><xWua>><z_QP-ARixC-wG}a$TQsIJm=;)?bjcMKZ*mr2E8of3At3!)AwwSnsj)V2EIv@8nDMmFr<8JlUu(ml>RA"
    "Tq4+F(T=l5<d~_DqQ4Qy2T9l1v&xHsO#my;@psEUybVFSLkebAuE<`p4#DSwQeJ-Fo^UmMiNFPKDkaDKN#afsM6sP(JS8|ou8nbRB;d}EL&vVv6QHG_Lg>I;"
    "7<K3mn>Wo+MqDVzwE9^F1l&ue^%7G?XOSdEHim;m@UTRke&SB&&einUrJ|D^cy0M75W2pbsLxf&1VLVu->R>W7(UI;@NE25S^d*m#$*D@=0hHwe026w5l=J#"
    "|FG6iU)hW%Qj}h;BR`F*vAoZs$S3wP=Q6{(@tB#>h3b{rYmJ=h*z~2zt}1dKS-WnaWKgiOt$`!p?^2hM+(`2E^1eO=1%-c<<j<7UU#h+np!lvoj}~G+IcUAS"
    "LM7f$%jNJq?AZH#t;|Ei*Ta1dmnq$P2=k!B2TN5@)E~Hvbrm`Bwy3Fy+|z0b(fvybXtGxW|1#Z{3uk&;<bs5~mkTV{C&*j<P{9{EQ2Gh$e<2n#_Ii-E7?EJ2"
    ")8`;H-owZOnP8a-(3oU6ie7e=OiQ4-QZJm4HFZ45w-H+YhdKHy4UfA|0a(wwiFCq9tcUuV<%dp$t*J-Ce<B$4{z7Z4ux8Ca!$vo5&pi8Dm%(U7rP{%;qFQCj"
    "oLq#P_nF@l)Vl>qe^6vT!fKT+otNKGca{m(Gm(8r8B3TaEpVoOoFP}oxt@<@o)ycHg^kUzjlDPq&TjI?Kbn64f_;uRS(-4sWr12O^DgORdojcMzFb@vVbV&@"
    "ss{)L_9IHco?OI{WEzy;AN>N>%l>+iGfbjND9<6kIL;nPeNZxOsCU*#P<nYxxdv-NJ`^aFrY1e5xE!|Ch+dVBsz-AI!PKd2_MM2`PV3y|8*NA!c8Xu3GkQV@"
    "p(!&{Ndv3IawXbFh>jinb(ce(!TK{(BqK!&&Mi*9kZ4g~{6r$t0p~}!foXKkfGlD!-=2WP?{S2-&!7y$YQEKhZiMOH$O8<CxSCVPTo@%&wRxqJ<KsSGhDe&9"
    "ZFPz{M!P!0eaU6Ab@0Py_KD=K(i$P?#TMB8mq9fBv^MTQBGf^0Od63p@uNto60eY;2OF>Huz&#t9*T(wm*wJ?Fp8Pd;o`{o<ehMm=n3$f6A~cZJrM+GthtMK"
    "XO^dH<Mf2r9de_^%Ir9`oU-id&hnTT5V_LvC#)2^wKO(2vEw!HV3M;QE@@y3sB*k_Be$(})0>z1-5m8r5~<f&cQJ0~gyV*{k(t}v5*xCsJ3&g9kN82w9X~8%"
    "oLlFc$8b+c{+NUT3kT5|P3VM9z~f6yUxrUrX>#w=J-t<Efup>J{5Ds)`ZE8R^R9UWT_A>@qZ;hjS%LR%Dc%nIpt`+0SQ?w<pchYS_b_KA^)Sk2f7SjUiwI-J"
    "A*)rRKy#5-FulhI9&*$+6+02po)u@_rby_WeJbVC$8Tv26UQXxKExKqZ{(+&1iaOCU1ZBqNyJi4uyuOuq(Vebw(muGi34{(Flyx06w@(w%!oJKz7sEk1MzVy"
    "%KIin_Umi>=i2j8cT|fQcMp62%{DMsCiGblS<U{-x@Rkn(5_{dZiGqF4#ZR4?h&nbV$2DlABAFX(iQK7Z{_)DI%qqhi>3?Mw<gxNH^B+j;K-~9U4nPZLAisu"
    "P$qrR4XmhNojq8|FooCg&TqtwC2f_V&@9-hC3t27x!XtL9_rQs{)<WYsSu@SmL)URtb74Skw0KsApOt9Pba&mMVu|X&M6>PNZNrl@<uooKKbC3X`l#+vxRYu"
    "vSjik=^!!@&72OMCxC7M!2U4T%5~bY#sCc&1__nIFlvANICBdK@lU6u6ZR8J;0fBZkX+348HM(0PFJylfl}WATOmvin`g+L`b*dx$3CB#(VODGRP`Iq5JW*L"
    "5c{G>NO0RoU8(bQQs+1UD0$MiTxiW)Q~B~xISt{R#;0W{Xxx0`oIhW$kD=k<cWF_OoUB~wH;W24hM+nWEG3l6?4Ln%!PJB4B^0)$F|s`;1mdUD9FVW2LftZb"
    "rYUR00jGg0eX5Tnzb>hPC{=5ZmC5bIFP$j}9p8dF$1ffeOc@*@1u|kBdxjv?iAV5o;~G$y-X1m_HJsVeWQa3B@`@v|Zpo`dM*}x5oPy%cO_>L_jGMDW#fGJ7"
    "aZjT9EB77nV}g^F_Fz0wo0{O=0pz2=T~z59mnjC07Wk8g$AHm{T{5uZX<@^Okb#ltJHClK=f8xP@K<TNVRfRIHLW1R%d9Fzc2tb37y}UI|D39upo$6d++#bb"
    "ngH+{a|ewsZ0+5l+I*{k!Bz;}N71=1XJF@4+f_`H!lPfjL{$@XZXPMY#b^=Mlw%R1IoFDV$IQNaN~1QsKj*-RA&{(l+%2Lt-jP)8#p}t!4vU#>tnS74N1AX5"
    "o69AAv9CbD<6?dL=Y2(D8rja$bCNJ-R}wLcbz#!@#tk50Z;WfQ<V(O>Ybf^MLr#mi$vLAtzoyVGR=f>~L>s66OU@P$o1`(E<yL0qLi^@*cmO`wmJJ1-!N0JM"
    "E0j#Uj!$^?TL&(axrWK$)P;xw`r*{5LMn-zx22ey6@Z|}w;#fo>N(9VTI$J&v<!YoZ}sjLE_4o&YcB-%CiQ6#k5&DI(Y~s=`|yG$XI}-2GI+)$@pg!?6tIJ%"
    "m&eSP9zpSlm=!6yq4z^>WhA&+Wmz%<;OXu=AoYJgE@T%Ji0rlW=DvIj3%3YsJg+#m2~`_XvQ}+-SutCwD6rdw6|@oFKhuZ0OV>;y!&&jfS|G!qwa&*4_^-?y"
    "^8!TJ{jy}!wtQQ9OMe`HFJ<<80`Z;qD({%t3WRe8e->nPDgTJruDM3wd~WBb`%S2~sJ!0Yl$>l^_sgE^8pA9SV5RI+8e}z|p~CMnrnedT8}@@Ab>TRwB2*I6"
    "dtob**~F&0kw}cCHkd;W>RIM#o;qc1@U&lgMIw!+n1POxpJFQhNle|ay$vbKA$KJk&J7DYBZLw<Lr1H))I>^^(Z*|k``#CoB*%v?VJluDb1p<e1Da$(vd-MS"
    "symWn2vsWslG-QjbLOY+F|7PgK^#@btrU0z^6=_f8;kARFQ%jH{<;=SA>D@XSkQz)?$o(p&|j!h`45ZE&QtT&L+ETpT8QDiOX#HMpRN|n^GMIe>s;LS@9&@f"
    "QhcVOl{lq4<b6UFI5QwrCcOX{&c0jZtNqoU8UDP}p=t&e78D>5j$lV>Z#R2f7N>0Dc~)L+v}}ColMZ4n00awcKu7Uk=Eu9sSkczPwJT_cjhG~M<s!Jy)y51<"
    "bT-sJlmkefCNH+u-!WReW0nu>5GpAil63mzc2BOnXytTj=^pI=+x$&Y7K^K?+))CGd?E83#ba7}!c2plVuO#{1fY;q3HsZ^KjrCn3(DSY<sMKY1pQQtu6ahS"
    "?)ITer3SKU$|X4hUD%$2wGur;#78|{I-BA<pJ3x7l-|a{c^L}dd|FxCA)?B6`Xfdq)wjYtMjM<g7ZX1gt8ioY<LRWTQ~s+nup@n6N3O}{e`SmBB36)Xl!a7G"
    "y6pUj;@q&VV~|ygRESxAp$upSGfCS(-U4De*x<*sTOpRYR`}yD(vzrJ`W|LO$r+OgD6;l_eVQ5D;~&gffdFwkUqhHK#KM+!5<!VdzMho*d0%W5S{Eqt-e?kE"
    "nG=Pc`k=hale53calE@iK5s?lDA(vKpNBY7*t8m*bu}w?v*S)^A0ZZJuEE8BtiH4gcJ8wu9_0E(MvPMUi)L+ZqPan+fjvZ&8z0(QsLPN3=HWJDSrYu`)<p7v"
    "y#dS?Uj7}_;44irTE(V%WZXu}qZC(Rg9N0|nhLx<d#q{ZB?7-9$_|W#XPURNHfaWcsQ#?1_c<>!FlIi>FNEw}`u~e#jdPHaFNM9sokuV8?I~{X776Qy1nxRk"
    "j@w66{PVazK_AA!7_dYGVnep`0jdmpM%D^f&R=MD5Q$`?n$hp6;4Ec2zt`Q)mI1xV==72><$Dd#U(t^5?qDv~kUC>*q4#5gQ%qDaM-1QTA?`cR$l|&!kEf;4"
    "?(m*5xq$7!7;sK@O+N6rw-@4*+DXeu@dUmaIKkdW7fv@Ms?>*SCeycz@JKvf#t)!H(ag+$f*4C_iURlvGQ<>@hBB5at^1d$Dr#pE6Ksf@gDgFl(OiMxR2Tu2"
    "R#$u0d<(zc)9P5NVt?KKMg4n6@h@t5+ZthCMdP>aU3N_;PLqlbsUf+Mo|6+2B#3o@2~CysL>XYobj-rk{wK$h4pYY@m<K{%6Q{gSfyh;&%KJ&rDI>OH$wohe"
    "UU|6C?g-e=R;r%aNsHTQb<~?<c42ls3nEwmo|jFFjNck>p!%y0F>XFtunQAuedzGM^|qF1Sr>JV1YMUNd4kX@g{>m(_UyzVO8L+1Yyb^=E=Q4GX4awzS>G<0"
    "=xOLtd~=~09!OA>ffdWYX<5%dm1&X@=R=<b?eTN9jteYIq+$zC8NF(A`_y$?u2$@D{0I09+@5bd4tl0PT>;-uP2w*U&=8@--a$1(Mqbu4UGo{9GT)lzK(-^2"
    "l^;IvR@||ub&)k@dLuxTPxjt5R*UNdY`2=yRG@EYaa~IEf=)&3J%{Vl`K%pfPWr6I4_K3Jt+fAh{H{4K$RE_b4eoi5(Zsv(`~#RJhjoY<7qdeFx0?+3WD~z!"
    "Q|jCiDhCrWvkJ0DfN(BBxL`_B)6elJQ4=z;QLsBi)TeC-Da!v_Ff@2{DTW~Gg%I8_^%B6Lh%(f>X>AAtU$iHB_Ouks|LX+Nk7+7ab=oEtJ)|_HU+=Re7yPao"
    "nc>rpNXgrbK9_gOa1j0OTSA!_7|YnkfT#dPpPU5lkrF1{Sao*K*17trfCRvlizyDcZo7s$gEg8MmYh}RMDwh6w3Jf)dBk5kEn*hS7R`-zQ^a`zSF;vvCRN@N"
    "I1Y6(*4?nhi$u35Xg{V6qnSKvywyQ^wZZi|WA>2+E+zzEUnHEHsY>VdOd!@hEEld!=~*vrpiN5-LWX)MgIYf`k{1cGJC?n}2qm&$@tp6als?0lKqLZYC!gK~"
    "bQL#FU$sAXJ)@-LUl0J?R*Tq}Nuu07p6@wc<dq*|3hh?b3zG^Zo-=BGLwHsTQcHoNM!H>|O=pk8W1<FmgHP(^lYD2=h9bnTz8#_L5MsTJLN|JPs^fCZTOZ#r"
    "b?hcd4Ce*Dzh){!zN5>g4L5?K=GMgDeIYF60FxCcu6`5TsC8&`aGjZrhS%>H5}+X=bHy|pf|mPER-;J|ml<`MSL=NVx4^VIKVi>VLVT!nn?5HrtZL}$R*IUw"
    "Z`YSPU{vM~4<jXIfA|v{<J(#Zr`kI$U-k)W27vB3^HERr2vOu(vJH(u+QRx^;8h1gYOzt>RFkg^BEojlIT|k#&SRas;m&dKDnqXC;-i>cWRNVlR9jh`<(ANa"
    "Tb67k`Rtf64yOf<+otQ>M^yTzAVStk-qy~YSO(+TZ(fDYc|O}xByu5vF83-;{77&=IOTZF*I7a&ov>UWnxMd(MNS|_M%V??yQ$kyq7BH9?6)q9^olcIo6TmI"
    ")x|Uv&twl^yb!4P0l?QZD}nUtC(9IJpkxjaCdVxy(U;a)M?V{N*Bu54&3rF6lP2`j2O*%mw10^j#VInJkvddSH`PfGAramTM@Agrk(nRvd#^gzX0!zqHrhET"
    "NB;Xn8}?6#P*83brh_daw8Sb7^Q9G>;FJ%L(4q%!wT+JOGFtQN!iOhdNx0yI`X#7f_Q#VaNn`-Y2r7Jse%wzThUh%vjgqG4Z%6Eysii?ku=*K{QLC3_n*xrW"
    "Lwpal6GXD<3x}pw5Id%H5P!cF9(Y_4<XsIk42%np&Q$m)3;s#;g_E$m>TKB2pMm(&#Y(bYlG22r=fEG4VtXgd$7HcGLclUwZ^r;>D8fa=1A=c;7Ah*$l69O@"
    "@u-nV_X~>;cx2~S!qi42Wg|DU&GEZ7iz=C0mVKFwxVF_KcS+^u-I1T{jeqGz`DH=ZnZB!8E81diIr8rgWKaS~WPH2oM{fLe)B{ALYc7dpB-pPu@1azk-ydTE"
    "q<z6KF{6!ufxyzH{nvcrh#h#2!#4|_lGZ9ae>Uo;h8o4P^BlHNE8ORDBTs7bs|4_Vz>$+8b<7sb8Hx`Zis!+$&067@NPWBvj7lL6WDKO4x`Aax`4Jf~8R<u@"
    "kotH!qAw9BlrcvvT4Ug1p0JQ@V50#?pm})2dl<`DCwJtQv8KY5&=iimv;fTTGmPrtEW&S?%R4bNNYV9NF=roHp5yE`iq)SRSB^LFHWNb5zgg3gWUI;T70WEJ"
    "ESl&2%2A>XSw|D%2)TBXSP(j0{W39hKauAvT8I&7?;fQd&9|-Oqa}fn9oVugXmUu7KTo?;LkBB0`T2v&K%{nPyyVTq0ceg#5DF)s_k~33s`poVA}Jmt;}vKO"
    "0QRd>6$|I^>@F<e?%j`bMQU|W=O-Trp$!R#NvfYLzKrd<i4@OC6_u6usB0{*SKaK^aml8735(Xzx97XR&0(I{IN1xT0-MCtxAn!=CE7ard~Q;(Yq0L5D7SE*"
    "Ud?3{xnZniiK2Tjn#rC4!S}Kt)G>=OY*udB+QTavgG4wba5V7r;=F69-tfgi0YF@<xI=rDCHH?E2j*6JDRheK<-Tu7ODG{4n(X5NC)912cgKZ-X8)Ay94+!|"
    "Ao@xJpboPN)OkT=!Ne<#PjXp~C2L7=7AbT~_ALJ7OlSc7*Ej9fvJc;BK|T87!O5Hn3(##Irp)vt-c%wrn)lY|@G?;2zRZx%oRunX`E$wxu2=K4rr#S_<ly-P"
    "{44mVzd2VyqrF{QMFG(8J#r<Pjy{gsp5}shO)*uEnR~7X+dARFw`*&=0j!@-z7eLv_4JaV$RAsa*9@%=cZfEPrGXGVNP&iMRtqqTO`AR;WH^NMUr4G90=L#U"
    ";PW8%GYPbHW7WO>g<}NECMb}_bJ=K0#Iao-kLdX(+QIXTKEx2fE=Y=bem8+<xD%D&YunsbC-eLi8}@s1XUB`nS4Asqim95ueA2a9Ngc`I6kMnbWU+q^!hFWg"
    "Nukt{<`m<rZi{WkS;Ea`&-!(?(S7>paB3<wsQbQqZjBt{QY6sr@Q*cY8oVFj8w~w5baazBJhK_we!yi=VTv}IR4z3~U6!I$Rm4~9e{yv@Q_0LDuaOfO19yo>"
    "0`ap{V}+_euOLI2*91Z2BCGBeNK_NV-Y_OWbt4{M9DOaGfQLk*&FTf}mdbiti%fb>M+~7MCUKqndOA#MEOJJ|v@&k+pLOGGC>Ta{ji^LYQ05O?5b6PGxr80Y"
    "=etMW8g=il4J`3xjfrH1E7*b~X=ea0O3H8{AGP?Ik-3WngHMxq@N6tYcwpN&V3Z5Go=m8)32{E@2pE_zZ&!KZDoneDxs3IN`!yY9>8r^(+zjzaF!PJilxZuG"
    "-Ho_hQSOEbZRZq5cqXphOe!WBPsj(p&gu9m``6S<P1hbI#>-}?O&lQ=j57X75ZfY5-Odd2BP_^2(IucIm!E*P#lfvtjv4C^Ou@KKv=m@P!?qwY(;9K}F136r"
    "otWSls?#_8fYPqSz+gIF;Ep!4FA$8wN8fn-jmw}s7V-XB0_iGepJM}#5w-@CaiQTZD3u|WE4e5fo}Z75xZ@evh(cGYbdMGPL*{BU@q`-v!K9jjdG7P)H7t}@"
    "xK8zqx59(8i>O6_;r>Jc9#1$H!C)Uke>;$811JV^O2=P?;F7}>tpOM9N3Sbaq!`PH$=ER?mgdxC?W}!6Kf@7dKK%NI8d_=?JIZt6sIy`~gy&xdj#0|rH>D($"
    "Wg82;=gM-er;BE<e5tERWkE)!fRj33P5doJyYcbbrWZNkQ_k=~(6d}4FP%Q~mU&g|?@03r!;I4LDN6FSx{t%Ry6aVr`Jrh}v47z_&TBX3RR*y4yxM=(gjBb>"
    "2N*G(hZLs$NeC%TwCC;EGH|&ybY@CpR6Kqb_{}cg!w&ZRyPf8if1)0g+AhSCm3Qe&+e+CWd1e9BZ^2etcS+v_>;X7Aj%bTpuSTn4INtU?w`Ol-2rHUvBz!Y3"
    "SAoM)>Xx&{MT}U&9yB$u7;VZXg+Dl7{MJ?dOK&f}?8ONzh#;dgAv`B|73lX-Y*oHwo0`mP!l9J6>f^h>&<`MT%9|)NNQ}PF<z#{COZwmdu|~!jxC!NZmy`&("
    "_IpB^W{hAb3n9vxbrgPi(Y*tP<<r$D=|vv-J90GAVd|mzg@uvg@~SJDkOIPaX|9nmKWaD2Q#s_-v8Tp4uS=VNF#=Il?}8FR8wn}qhR_a%`Z~S8*gWn^FCS{%"
    "5_`=EVk$;ltYw2JWX8WnMz+`d1a3%VxBXZnP+}ye#w)GQ0_<Zr>ISC9DG+4M%*_##f7Kn}y^eFg*^t=zQpnTA`=@d%i4TD&NJ;xAscUrf-DS%}V}&2NjZ>Er"
    "5YfQ3zy_*#b0XjoFAe%}Whmm%X1M^iKZx+jNe)-;J-s@hkt~i=b8LvzxRs=0DHCIJx=5w@xJ$f#yYtasP+L4TWzSb<v)c&ya|pTQtP6%~YJR94qmbCRNOX6+"
    "tkRdHc9)Om6bM(L@pm6#2G`ydn&A+KYa;%kh{kH_0t!k~M#2RQzkK6QQ#EHU)jEo%5dwmdq6XR-$WWYQ)}dZe{wtuK-SkTFF4LD(3t5ESmkAFLV=FfpL;Xg7"
    "X$s+m#nH?1hc*5BdT42+{j`LRjGfO6T5hz?^{ecp3u!ROtm^-QENOczPF(-byRhdcec=EGEzQaIiW_3|Z^8!s0f&wS)u){JLXr73&tar`=JrqWTEbj7Nuc4~"
    "y@zX0Z+Y%^yPH*iOk8Yv=GGO&js_Ep$>%w8>yy}~P-BPX(#yM^0ROe}HUB<O>~%CB?w$goV`bjB;*Rbh=cQa|-z!&y<6UYVe1o4w;I_Uy_9pM`h^k%DMqBt7"
    "i}E0BbRwF9<ju15Fyq72&PVgRjoU8)qxTG?<U(?5P!F8|P#JzN6lk9a)R2<hsrwm<G02(aeg>WUuBEDKR&gz6LD}!;vJuHOw%jLOLAtLFrv|cHJ0AKS9ZFAF"
    "wX{2RF1gTpOZs+<TCKj&l}t`6@kU$pl+do?(KxuU6NIUiTu@9}<qZikcbyGs2DDg|nYjfzTC?ceHIzFSpqy%6x;jv=^A3H~dJBC0oMNXMI%Z3dmA>Yq;1^HT"
    "3$Q3d@1=9snyOmr{v)Jh&!6k5;VR97)x##8=CXn>NyEj*NlH2*ZuwecH<CoGvn56X+LtK#cNV(pV~A@78fUCb-;Ez{X-kty`7$agiS<%i(haM;7S)Ab0=5h>"
    "h%Kr-{DwK)H5u%{c46z;?@}$BeHhZ&B@q|m5Dp-d`MKPplM>c-KKXrQ{Cx-aI+8QS7S0vTKvx{}l_6#j@`iTPsw0#Hz?h&N@@3c8BCQqGJzsGm&vB4TR95>g"
    "b{I&S4CvF7x0<n$Oj=#{c@R_<4gq`7Ozek?ALI7s^-qt-q23{3aS=rs>4%RtGZ;Zo><XnKa^On7c|-#Qb&M&BAVv!;Pdp0EI3EqsSYXr_856oUf|h4D6<08("
    "g-3w}N_^wFEC12k?@kG)G58Uec{v>3+9pof%Yxq+bv!0JI~W+e-+{F9`WrG30rqV5%bSHWeeB2Eyb93rYss%jvCzIs2Irf2HHIm)<s`cMI$H<5rb5bW`D`yd"
    "<stAu7RU%LrFm?m>Zk1jOcbfRt8Hdux>mUS0&>4prd}E%#%gk5jwc5kX}4V3+U~NQ2ejd$cEVKk_HYR1sWx`Yl|70F1LQ5FJ9obY@54kppI&?Rsciq1(vwZ>"
    "AXg6UdUVI1{9aKA7cjLCRk0|v7IeWsPg0Z%ABLb;b&!Sv`)4_M=Nwz?6~}VD2>b`#!)|FN4M&sW<NBcL#Xe?ZvLi|l?N&Sh2EB_+tHIK000F43288VyNU!0w"
    "vBYQl0ssI200dcD"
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
