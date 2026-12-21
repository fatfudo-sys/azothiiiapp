"""ROG AZOTH II Guitar Tuner.

Listens to the PC's default recording device (microphone or line-in) and shows the pitch of what you play: the nearest note
(AUTO, chromatic) or the target string of the chosen tuning (STRING), the frequency, how many cents sharp (+) or flat (-),
a needle on a gauge, a signal level capsule, and a green "in tune" state within the tolerance (default +-5 cents).
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS toggles AUTO / STRING   INS+LEFT / INS+RIGHT previous / next string (STRING mode; it then stays on that string)
  INS+UP / INS+DOWN previous / next tuning   INS+ESC quit
  Spare keys: F9 AUTO / STRING   F10 next string   F11 next tuning   F12 quit
  Previous string and previous tuning are the chord-only key names F13 and F14, so no other key is swallowed.
Audio: winmm waveIn* through ctypes (16-bit mono, 22050 Hz, four 0.1 s buffers, polled: no callback, no window) in a background
thread that keeps the last 0.2 s. About every 0.12 s the window is analysed in pure Python: it is low-passed and decimated by 4
(5512 Hz), a normalized square-difference function (McLeod pitch method) finds the period (35-800 Hz) and the lag is refined on
the full-rate signal over several periods with a parabola. Readings pass a median of the last five (three must agree within
80 cents) and note / string / in-tune hysteresis. Nothing is recorded or sent anywhere. Where winmm is missing (not Windows)
there is no capture and the screen says NO MICROPHONE.
Needs Windows + Python 3 (stdlib only), a microphone or line-in as the Windows default recording device, keyboard attached
to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, array, itertools, json, math, operator, os, queue, random, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "guitartuner"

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
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13", 0x7D: "F14"}      # F13 / F14: chord-only names (no such keys)
REPEAT = ()
# INS = mode, INS+LEFT/RIGHT = string, INS+UP/DOWN = tuning; the kit's other defaults are removed so nothing else is taken
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F13", "INS+DOWN": "F11", "INS+UP": "F14", "INS+ENTER": None,
            "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None}
ACCENT = SYS_TEAL
RATE, DEC = 22050, 4                      # capture rate and decimation for the coarse period search
WIN = 4410                                # analysis window: 0.2 s, 5 periods of the lowest bass string
HOP = 0.12                                # seconds between analyses
FMIN, FMAX = 35.0, 800.0                  # search range in Hz (bass low E is 41.2 Hz, guitar E5 is 659 Hz)
CLARITY, KEY_K, KMAX = 0.5, 0.9, 6        # min NSDF peak, MPM key-maximum factor, max periods spanned by the fine search
HIST, NEED, NEAR = 5, 3, 80.0             # median of the last HIST readings; NEED must agree within NEAR cents
NOTE_HYST, TARGET_HYST, TOL_HYST = 0.08, 0.25, 1.5     # semitones, semitones, cents
HOLD_S, STALE_S, QUIET_S = 2.5, 0.8, 1.5  # keep the last note this long, show it dimmed after STALE_S, NO SIGNAL after QUIET_S
RETRY_S, POLL_S, OPT_EVERY = 4.0, 0.03, 3.0
HINT_S, MSG_S = 6.0, 2.2
A4_MIN, A4_MAX = 415, 466
GATES = {"low": 0.02, "normal": 0.008, "high": 0.003}     # RMS gate as a share of full scale: low sensitivity = high gate
NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
# id, name on the screen, strings as MIDI note numbers in the order they are listed (low to high; ukulele is re-entrant)
TUNINGS = (("standard", "STANDARD", (40, 45, 50, 55, 59, 64)), ("dropd", "DROP D", (38, 45, 50, 55, 59, 64)),
           ("dadgad", "DADGAD", (38, 45, 50, 55, 57, 62)), ("openg", "OPEN G", (38, 43, 50, 55, 59, 62)),
           ("opend", "OPEN D", (38, 45, 50, 54, 57, 62)), ("halfdown", "HALF STEP DN", (39, 44, 49, 54, 58, 63)),
           ("fulldown", "FULL STEP DN", (38, 43, 48, 53, 57, 62)), ("bass", "BASS EADG", (28, 33, 38, 43)),
           ("ukulele", "UKULELE GCEA", (67, 60, 64, 69)))
TUNING_IDS = tuple(t[0] for t in TUNINGS)
DEFAULTS = {"tuning": "standard", "a4": 440, "mode": "auto", "sens": "normal", "tol": 5}
MODES = ("auto", "string")

# ---------------------------------------------------------------- pitch maths
def midi_of(freq, a4=440.0):
    """The (fractional) MIDI note number of a frequency; 69 is A4."""
    return 69.0 + 12.0 * math.log2(freq / a4)

def freq_of(midi, a4=440.0):
    return a4 * 2.0 ** ((midi - 69.0) / 12.0)

def note_name(n):
    """(name with '#', octave) of a MIDI note number: 69 -> ("A", 4)."""
    return NAMES[n % 12], n // 12 - 1

def level_of(rms):
    """RMS (16-bit units) -> 0..1 on a -60 dB .. -10 dB scale for the level capsule."""
    return max(0.0, min(1.0, (20.0 * math.log10(max(rms, 1e-9) / 32768.0) + 60.0) / 50.0))

def vertex(a, b, c):
    """Parabola through three samples at -1, 0, +1 around a maximum -> offset of the peak (-0.5..0.5) and its height."""
    den = a - 2.0 * b + c
    if den >= 0:
        return 0.0, b
    off = 0.5 * (a - c) / den
    return off, b - 0.25 * (a - c) * off

# ---------------------------------------------------------------- pitch detection (pure Python, ~15 ms per analysis)
def decimate(x):
    """Low-pass with two 4-sample box filters (a triangle, null at RATE/4) and keep every 4th sample."""
    c = list(itertools.accumulate(x, initial=0.0))
    b = [c[i + 4] - c[i] for i in range(len(x) - 3)]
    c = list(itertools.accumulate(b, initial=0.0))
    return [(c[i + 4] - c[i]) * 0.0625 for i in range(0, len(b) - 3, 4)]

def coarse(d):
    """McLeod pitch method on the decimated signal -> (lag in decimated samples, clarity) or (None, 0)."""
    m = len(d)
    cs = list(itertools.accumulate((v * v for v in d), initial=0.0))
    tmax = min(int(RATE / DEC / FMIN) + 2, m // 2)
    ns = [1.0]
    for t in range(1, tmax + 1):
        den = cs[m - t] + cs[m] - cs[t]
        ns.append(2.0 * sum(map(operator.mul, d, itertools.islice(d, t, None))) / den if den > 0 else 0.0)
    i, n = 1, len(ns)
    while i < n and ns[i] > 0:                         # the first lobe is the lag-0 peak
        i += 1
    peaks = []
    while i < n:
        while i < n and ns[i] <= 0:
            i += 1
        best = 0
        while i < n and ns[i] > 0:
            if not best or ns[i] > ns[best]:
                best = i
            i += 1
        if best >= RATE / DEC / FMAX and best + 1 < n:
            peaks.append(best)
    if not peaks:
        return None, 0.0
    # heights after parabolic interpolation: a narrow peak between two samples is otherwise too low to be a key maximum
    pk = [(p,) + vertex(ns[p - 1], ns[p], ns[p + 1]) for p in peaks]
    top = max(h for _, _, h in pk)
    p, off, h = next(q for q in pk if q[2] >= KEY_K * top)       # the first key maximum: the shortest period, not a multiple
    return p + off, h

def fine(x, cs, period):
    """Refine a period (full-rate samples) on the whole-rate signal: correlate at k periods and divide by k, so the error
    of the parabolic peak shrinks k times. -> frequency in Hz, or None when the peak is not inside the search range."""
    n = len(x)
    k = max(1, min(KMAX, int(0.4 * n / period)))
    centre, hw = int(round(k * period)), max(2, min(2 * k + 4, int(period / 2) - 1))
    lo, hi = max(2, centre - hw), min(n - 256, centre + hw)
    vals = []
    for t in range(lo, hi + 1):
        den = cs[n - t] + cs[n] - cs[t]
        vals.append(2.0 * sum(map(operator.mul, x, itertools.islice(x, t, None))) / den if den > 0 else 0.0)
    if len(vals) < 3:
        return None
    j = max(range(len(vals)), key=vals.__getitem__)
    if j == 0 or j == len(vals) - 1:
        return None
    return RATE * k / (lo + j + vertex(vals[j - 1], vals[j], vals[j + 1])[0])

def analyse(x, gate=0.0):
    """One analysis of the last window of 16-bit samples -> (frequency in Hz or None, rms, clarity 0..1)."""
    n = len(x)
    if n < 1024:
        return None, 0.0, 0.0
    mean = sum(x) / n
    x = [v - mean for v in x]
    cs = list(itertools.accumulate((v * v for v in x), initial=0.0))
    rms = math.sqrt(cs[n] / n)
    if rms < gate or rms < 1.0:
        return None, rms, 0.0
    tau, clar = coarse(decimate(x))
    if tau is None or clar < CLARITY:
        return None, rms, max(0.0, clar)
    f = fine(x, cs, tau * DEC) or RATE / (tau * DEC)
    if not FMIN * 0.95 <= f <= FMAX * 1.05:
        return None, rms, clar
    return f, rms, min(1.0, clar)

# ---------------------------------------------------------------- reading -> note, string, cents
class Tracker:
    """Turns a stream of readings (a frequency or None per analysis) into what is shown, with hysteresis everywhere:
    the median of the last HIST readings (NEED must agree within NEAR cents), the note changes only 8 cents beyond the
    boundary, the target string only when another one is 0.25 semitone closer, "in tune" is left 1.5 cents later."""
    def __init__(self):
        self.hist, self.freq, self.t_ok = [], None, -1e9
        self.note, self.target, self.ok = None, None, False
    def push(self, now, f):
        self.hist = (self.hist + [f])[-HIST:]
        v = sorted(x for x in self.hist if x)
        if len(v) >= NEED:
            med = v[len(v) // 2]
            near = [x for x in v if abs(1200.0 * math.log2(x / med)) <= NEAR]
            if len(near) >= NEED:
                mid = len(near) // 2
                self.freq = near[mid] if len(near) % 2 else math.sqrt(near[mid - 1] * near[mid])
                self.t_ok = now
    def clear(self):
        self.hist, self.freq, self.note, self.target, self.ok = [], None, None, None, False
    def rearm(self):
        self.note, self.target, self.ok = None, None, False
    def measure(self, a4, strings, pin, tol):
        """-> (MIDI note shown, cents, target string index or None), or None while there is no reading. `strings` is
        None in AUTO mode (cents against the nearest note) or a tuple of MIDI notes (cents against the target string)."""
        if self.freq is None:
            return None
        m = midi_of(self.freq, a4)
        if self.note is None or abs(m - self.note) >= 0.5 + NOTE_HYST:
            self.note = int(round(m))
        if strings is None:
            note, tgt, cents = self.note, None, (m - self.note) * 100.0
        else:
            d = [abs(m - s) for s in strings]
            best = min(range(len(d)), key=d.__getitem__)
            cur = self.target
            tgt = pin if pin is not None else best if cur is None or d[cur] - d[best] > TARGET_HYST else cur
            self.target = tgt
            note, cents = strings[tgt], (m - strings[tgt]) * 100.0
        self.ok = abs(cents) <= tol or (self.ok and abs(cents) <= tol + TOL_HYST)
        return note, cents, tgt

# ---------------------------------------------------------------- capture: winmm waveIn through ctypes
WAVE_MAPPER, CALLBACK_NULL, WAVE_FORMAT_PCM, WHDR_DONE = 0xFFFFFFFF, 0, 1, 1
CHUNK, NBUF = 2205, 4                      # 0.1 s per buffer

class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1                             # mmsystem.h packs it to 1 byte: 18 bytes
    _fields_ = [("wFormatTag", ctypes.c_ushort), ("nChannels", ctypes.c_ushort), ("nSamplesPerSec", ctypes.c_uint),
                ("nAvgBytesPerSec", ctypes.c_uint), ("nBlockAlign", ctypes.c_ushort), ("wBitsPerSample", ctypes.c_ushort),
                ("cbSize", ctypes.c_ushort)]

class WAVEHDR(ctypes.Structure):           # natural alignment: 48 bytes on 64-bit Windows, 32 on 32-bit
    pass
WAVEHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", ctypes.c_uint), ("dwBytesRecorded", ctypes.c_uint),
                    ("dwUser", ctypes.c_void_p), ("dwFlags", ctypes.c_uint), ("dwLoops", ctypes.c_uint),
                    ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_void_p)]

class WaveIn:
    """The default recording device (WAVE_MAPPER) as 16-bit mono at RATE Hz. open() / read() / close() are all called from
    the capture thread. read() returns the new samples (maybe an empty list) or None when the device failed."""
    def __init__(self):
        self.dll, self.h, self.hdrs, self.bufs, self.idx = None, None, [], [], 0
    def open(self):
        if self.h is not None:
            return True
        try:
            dll = ctypes.WinDLL("winmm")                  # not on other systems: AttributeError
            ptr, uint = ctypes.c_void_p, ctypes.c_uint
            dll.waveInGetNumDevs.restype = uint
            dll.waveInOpen.argtypes = [ctypes.POINTER(ptr), uint, ctypes.POINTER(WAVEFORMATEX), ctypes.c_size_t,
                                       ctypes.c_size_t, uint]
            dll.waveInOpen.restype = uint
            for name in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
                getattr(dll, name).argtypes = [ptr, ctypes.POINTER(WAVEHDR), uint]
                getattr(dll, name).restype = uint
            for name in ("waveInStart", "waveInStop", "waveInReset", "waveInClose"):
                getattr(dll, name).argtypes = [ptr]
                getattr(dll, name).restype = uint
        except (AttributeError, OSError):
            return False
        if not dll.waveInGetNumDevs():
            return False
        fmt = WAVEFORMATEX(WAVE_FORMAT_PCM, 1, RATE, RATE * 2, 2, 16, 0)
        h = ctypes.c_void_p()
        if dll.waveInOpen(ctypes.byref(h), WAVE_MAPPER, ctypes.byref(fmt), 0, 0, CALLBACK_NULL) != 0:
            return False
        self.dll, self.h, self.idx = dll, h, 0
        try:
            for _ in range(NBUF):
                buf = ctypes.create_string_buffer(CHUNK * 2)
                hdr = WAVEHDR(ctypes.addressof(buf), CHUNK * 2, 0, None, 0, 0, None, None)
                if dll.waveInPrepareHeader(h, ctypes.byref(hdr), ctypes.sizeof(hdr)) != 0:
                    raise OSError("waveInPrepareHeader")
                self.bufs.append(buf); self.hdrs.append(hdr)
                if dll.waveInAddBuffer(h, ctypes.byref(hdr), ctypes.sizeof(hdr)) != 0:
                    raise OSError("waveInAddBuffer")
            if dll.waveInStart(h) != 0:
                raise OSError("waveInStart")
        except Exception:
            self.close()
            return False
        return True
    def read(self):
        if self.h is None:
            return None
        out = []
        try:
            for _ in range(NBUF):
                hdr = self.hdrs[self.idx]
                if not hdr.dwFlags & WHDR_DONE:
                    break
                a = array.array("h")
                a.frombytes(ctypes.string_at(hdr.lpData, hdr.dwBytesRecorded // 2 * 2))
                out.extend(a)
                if self.dll.waveInAddBuffer(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr)) != 0:
                    return None
                self.idx = (self.idx + 1) % NBUF
        except Exception:
            return None
        return out
    def close(self):
        h, dll = self.h, self.dll
        self.h = None
        if h is not None and dll is not None:
            for call in (lambda: dll.waveInStop(h), lambda: dll.waveInReset(h)):
                try: call()
                except Exception: pass
            for hdr in self.hdrs:
                try: dll.waveInUnprepareHeader(h, ctypes.byref(hdr), ctypes.sizeof(hdr))
                except Exception: pass
            try: dll.waveInClose(h)
            except Exception: pass
        self.hdrs, self.bufs, self.dll = [], [], None

# ---------------------------------------------------------------- the app
def clean(o):
    """Options as the app can use them: unknown or out-of-range values fall back to the defaults (a4 is clamped)."""
    d = dict(DEFAULTS)
    d.update({k: v for k, v in o.items() if k in DEFAULTS})
    if d["tuning"] not in TUNING_IDS: d["tuning"] = DEFAULTS["tuning"]
    if d["mode"] not in MODES: d["mode"] = DEFAULTS["mode"]
    if d["sens"] not in GATES: d["sens"] = DEFAULTS["sens"]
    if d["tol"] not in (3, 5, 8): d["tol"] = DEFAULTS["tol"]
    try:
        d["a4"] = max(A4_MIN, min(A4_MAX, int(round(d["a4"]))))
    except (TypeError, ValueError, OverflowError):
        d["a4"] = DEFAULTS["a4"]
    return d

def tuning_of(tid):
    return next(t for t in TUNINGS if t[0] == tid)

class App:
    def __init__(self, clock=time.monotonic, source=None, options=None, persist=True):
        self.clock, self.persist = clock, persist
        self.source = source or WaveIn()
        self.get_options = options or (load_options if persist else dict)
        self.lock, self.halt, self.thread = threading.Lock(), threading.Event(), None
        self.opt = clean(self.get_options(DEFAULTS))
        saved = load_settings({"mode": "", "tuning": "", "pin": -1}) if persist else {"mode": "", "tuning": "", "pin": -1}
        self.mode = saved["mode"] if saved["mode"] in MODES else self.opt["mode"]
        self.tuning = saved["tuning"] if saved["tuning"] in TUNING_IDS else self.opt["tuning"]
        n = len(tuning_of(self.tuning)[2])
        self.pin = saved["pin"] if self.mode == "string" and 0 <= saved["pin"] < n else None
        self.trk, self.meas = Tracker(), None
        self.buf, self.last_an = [], -1e9
        self.live, self.open_t, self.loud_t, self.level, self.cpu = False, 0.0, -1e9, 0.0, 0.0
        self.t0 = clock()
        self.msg = ("", 0.0)
        self.next_opt = self.t0 + OPT_EVERY
    # ---- capture thread
    def start(self):
        self.t0 = self.clock()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
    def stop(self):
        self.halt.set()
        if self.thread:
            self.thread.join(2.0)
            if not self.thread.is_alive():
                self.source.close()
    def _loop(self):
        retry = 0.0
        try:
            while not self.halt.is_set():
                now = self.clock()
                if not self.live and now >= retry:
                    retry = now + RETRY_S
                    self.set_live(bool(self.source.open()), now)
                if self.live:
                    data = self.source.read()
                    if data is None:                      # the device went away: close it and try again later
                        self.source.close()
                        self.set_live(False, now)
                    else:
                        self.ingest(data, now)
                self.halt.wait(POLL_S)
        finally:
            self.source.close()
    def set_live(self, live, now):
        with self.lock:
            self.live = live
            self.buf = []
            self.trk.clear()
            self.meas, self.level = None, 0.0
            if live:
                self.open_t = now
    def ingest(self, data, now):
        """New samples in, and an analysis when one is due (the thread calls this; the sim calls it with a fake clock)."""
        self.buf.extend(data)
        if len(self.buf) > WIN:
            del self.buf[:-WIN]
        if len(self.buf) < WIN or now - self.last_an < HOP:
            return
        self.last_an = now
        gate = GATES[self.opt["sens"]] * 32768.0
        c0 = time.process_time()
        f, rms, _ = analyse(list(self.buf), gate)
        self.cpu = time.process_time() - c0
        with self.lock:
            self.level = level_of(rms)
            if rms >= gate:
                self.loud_t = now
            self.trk.push(now, f)
            self._measure()
    def _measure(self):
        """(lock held) The note, cents and target for the current reading with the current settings."""
        strings = tuning_of(self.tuning)[2] if self.mode == "string" else None
        self.meas = self.trk.measure(self.opt["a4"], strings, self.pin, self.opt["tol"])
    # ---- keys and options
    def _save(self):
        if self.persist:
            save_settings({"mode": self.mode, "tuning": self.tuning, "pin": -1 if self.pin is None else self.pin})
    def _say(self, text):
        self.msg = (text, self.clock() + MSG_S)
    def _current_string(self):
        if self.pin is not None:
            return self.pin
        return self.meas[2] if self.meas and self.meas[2] is not None else 0
    def on_key(self, key):
        strings = tuning_of(self.tuning)[2]
        with self.lock:
            if key == "F9":
                self.mode = "string" if self.mode == "auto" else "auto"
                self.pin = None
                self.trk.rearm()
                self._say("STRING MODE" if self.mode == "string" else "AUTO MODE")
            elif key in ("F10", "F13"):
                if self.mode != "string":
                    self._say("INS: STRING MODE")
                else:
                    self.pin = (self._current_string() + (1 if key == "F10" else -1)) % len(strings)
                    self.trk.rearm()
                    self._say("STRING %d: %s%d" % ((self.pin + 1,) + note_name(strings[self.pin])))
            elif key in ("F11", "F14"):
                i = (TUNING_IDS.index(self.tuning) + (1 if key == "F11" else -1)) % len(TUNINGS)
                self.tuning, self.pin = TUNING_IDS[i], None
                self.trk.rearm()
                self._say(TUNINGS[i][1])
            else:
                return
            self._measure()
        self._save()
    def _apply(self, new):
        old, self.opt = self.opt, new
        with self.lock:
            if new["tuning"] != old["tuning"]:
                self.tuning, self.pin = new["tuning"], None
            if new["mode"] != old["mode"]:
                self.mode, self.pin = new["mode"], None
            if (new["a4"], new["tuning"], new["mode"]) != (old["a4"], old["tuning"], old["mode"]):
                self.trk.rearm()
            self._measure()
        self._save()
    def snapshot(self):
        now = self.clock()
        if now >= self.next_opt:
            self.next_opt = now + OPT_EVERY
            new = clean(self.get_options(DEFAULTS))
            if new != self.opt:
                self._apply(new)
        tid, tname, strings = tuning_of(self.tuning)
        with self.lock:
            if self.trk.freq is not None and now - self.trk.t_ok > HOLD_S:
                self.trk.clear()
                self.meas = None
            live, meas, level, ok = self.live, self.meas, self.level, self.trk.ok
            freq, age, loud = self.trk.freq, now - self.trk.t_ok, self.loud_t
            mode, pin, opened = self.mode, self.pin, self.open_t
        if not live:
            state = "mic"
        elif meas is not None:
            state = "note"
        elif now - loud < QUIET_S or now - opened < QUIET_S:
            state = "listen"
        else:
            state = "nosig"
        name, octave, hz, cents, target = "", 0, 0.0, 0, -1
        if state == "note":
            name, octave = note_name(meas[0])
            hz, cents, target = round(freq, 1), int(round(meas[1])), -1 if meas[2] is None else meas[2]
        elif mode == "string" and pin is not None:
            target = pin
        text, until = self.msg
        hint = text if now < until else HINTS[int((now - self.t0) // 2) % len(HINTS)] if now - self.t0 < HINT_S else ""
        return dict(state=state, mode=mode, pinned=pin is not None, tuning=tname,
                    strings=tuple(note_name(m)[0] for m in strings), target=target, name=name, octave=octave, hz=hz,
                    cents=cents, ok=bool(ok and state == "note" and age <= STALE_S), stale=state == "note" and age > STALE_S,
                    level=int(level * 20 + 0.5) if live else 0, gate=int(level_of(GATES[self.opt["sens"]] * 32768) * 20 + 0.5),
                    tol=self.opt["tol"], a4=self.opt["a4"], hint=hint)

HINTS = ("INS  AUTO / STRING", "INS+< >  STRING", "INS+UP/DN  TUNING")

# ---------------------------------------------------------------- the screen
GW = R - L + 1                                  # the gauge spans the whole text width, +-50 cents
GMID = L + GW // 2

def cents_color(c, ok, stale):
    if stale:
        return GRAY1
    return SYS_GREEN if ok else SYS_YELLOW if abs(c) <= 15 else SYS_ORANGE if abs(c) <= 35 else SYS_RED

def signed(c):
    return "%+d" % c if c else "0"

def render(s):
    cv = Canvas()
    right = "AUTO" if s["mode"] == "auto" else "STRING LOCK" if s["pinned"] else "STRING"
    header(cv, "TUNER", ACCENT, right, LABEL2)
    note = s["state"] == "note"
    col = cents_color(s["cents"], s["ok"], s["stale"]) if note else GRAY2
    # level capsule with the gate mark
    bar(cv, L, 46, GW, 3, s["level"] / 20.0, SYS_TEAL if s["level"] > s["gate"] else GRAY2)
    cv.rect(L + int(GW * s["gate"] / 20.0), 45, 1, 5, GRAY1)
    # gauge: track, in-tune zone, ticks, needle
    cv.rrect(L, 53, GW, 6, 3, GRAY5)
    zone = int(s["tol"] * GW / 100.0)
    cv.rrect(GMID - zone, 53, 2 * zone + 1, 6, 3, tuple(v // 4 for v in SYS_GREEN))
    for c in (-50, -25, 0, 25, 50):
        cv.rect(GMID + int(c * (GW - 1) / 100.0), 60, 1, 3 if c else 2, GRAY2)
    if note:
        x = GMID + int(round(max(-50, min(50, s["cents"])) * (GW - 3) / 100.0))
        cv.rrect(x - 1, 50, 3, 13, 1.5, col)
        text = signed(s["cents"])
        # left: the note, big, with its octave
        draw_smooth(cv, s["name"], L, 13, 24, col, 0.17)
        nw = smooth_width(s["name"], 24, 0.17)
        draw_smooth(cv, str(s["octave"]), L + nw + 2, 26, 11, LABEL2 if not s["stale"] else GRAY2, 0.15)
        # right: frequency, cents, what to do
        hz = "%.1f HZ" % s["hz"]
        rsmooth(cv, hz, R, 13, fit_size(hz, 54, (8, 7)), LABEL2, 0.15)
        rsmooth(cv, text, R, 23, 14, col, 0.17)
        if s["stale"]:
            todo, tc = "", GRAY2
        elif s["ok"]:
            todo, tc = "IN TUNE", SYS_GREEN
        elif s["cents"] < 0:
            todo, tc = "\u25b2 TUNE UP", col
        else:
            todo, tc = "\u25bc TUNE DOWN", col
        rsmooth(cv, todo, R, 38, fit_size(todo, 56, (7,)), tc, 0.15)
    else:
        msg, sub = {"mic": ("NO MICROPHONE", "CHECK WINDOWS MIC"), "nosig": ("NO SIGNAL", "PLAY A STRING"),
                    "listen": ("LISTENING...", "HOLD ONE NOTE")}[s["state"]]
        csmooth(cv, msg, 17, fit_size(msg, GW, (14, 12, 10, 9), 0.17), SYS_ORANGE if s["state"] == "mic" else LABEL2, 0.17)
        csmooth(cv, sub, 35, fit_size(sub, GW, (7,)), GRAY1, 0.15)
    # bottom row: the strings of the tuning (STRING mode) or the direction captions (AUTO)
    if s["mode"] == "string":
        n = len(s["strings"])
        slot = GW // n
        x0 = L + (GW - slot * n) // 2
        for i, nm in enumerate(s["strings"]):
            hit = i == s["target"]
            fill = (SYS_GREEN if s["ok"] else ACCENT) if hit and not s["stale"] else GRAY3 if hit else GRAY5
            cv.rrect(x0 + i * slot + 1, 65, slot - 2, 11, 4, fill)
            csmooth(cv, nm, 67, 8, BLACK if hit else LABEL2, 0.17 if hit else 0.15, x0 + i * slot + slot // 2)
    else:
        draw_smooth(cv, "FLAT", L, 66, 7, GRAY1, 0.15)
        rsmooth(cv, "SHARP", R, 66, 7, GRAY1, 0.15)
    footer(cv, s["hint"] or "%s  A4=%d" % (s["tuning"], s["a4"]), LABEL2 if s["hint"] else GRAY2)
    return cv

def shot(**kw):
    """A snapshot made from fixed sample data (previews and render checks)."""
    d = dict(state="note", mode="auto", pinned=False, tuning="STANDARD", strings=("E", "A", "D", "G", "B", "E"), target=-1,
             name="E", octave=4, hz=329.6, cents=0, ok=False, stale=False, level=12, gate=7, tol=5, a4=440, hint="")
    d.update(kw)
    return d

def previews():
    return [("1_in_tune.png", shot(cents=-2, ok=True, level=13)),
            ("2_sharp_needle.png", shot(name="G", octave=3, hz=200.6, cents=23, level=15)),
            ("3_string_flat.png", shot(mode="string", name="D", octave=3, hz=144.1, cents=-18, target=2, level=10))]

# ---------------------------------------------------------------- tests
GUITAR = (0.3, 1.0, 0.5, 0.3, 0.15)          # a weak fundamental under a strong 2nd harmonic: the classic octave trap

def synth(f, n=WIN, amps=(1.0,), level=0.3, snr=None, decay=0.0, t0=0.0, rng=None):
    """n samples of a tone (harmonic amplitudes `amps`, peak about level * full scale, exponential decay per second),
    optionally with white noise at `snr` dB below the tone's RMS."""
    sp = level * 32767.0 / sum(amps)
    sd = sp * math.sqrt(sum(a * a for a in amps) / 2.0) / 10 ** (snr / 20.0) if snr is not None else 0.0
    w = 2 * math.pi * f / RATE
    out = []
    for i in range(n):
        t = t0 + i / RATE
        v = sum(a * math.sin(w * (h + 1) * (i + t0 * RATE)) for h, a in enumerate(amps)) * sp * math.exp(-decay * t)
        out.append(int(round(v + (rng.gauss(0, sd) if sd else 0.0))))
    return out

def cents_between(a, b):
    return 1200.0 * math.log2(a / b)

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

class FakeSource:
    """A capture device that plays one tone in real time: new samples for the time that has passed since the last read."""
    def __init__(self, f=196.0, fail_open=False, fail_read_after=None):
        self.f, self.fail_open, self.fail_read_after = f, fail_open, fail_read_after
        self.opens, self.closes, self.reads, self.is_open, self.last, self.n = 0, 0, 0, False, 0.0, 0
    def open(self):
        if self.fail_open:
            return False
        self.opens += 1; self.is_open = True; self.last = time.monotonic()
        return True
    def read(self):
        self.reads += 1
        if self.fail_read_after is not None and self.reads > self.fail_read_after:
            return None
        now = time.monotonic()
        k = int((now - self.last) * RATE)
        self.last += k / RATE
        out = [int(9000 * math.sin(2 * math.pi * self.f * (self.n + i) / RATE)) for i in range(k)]
        self.n += k
        return out
    def close(self):
        if self.is_open:
            self.closes += 1
        self.is_open = False

def drive(app, clk, x, step=441):
    """Feed samples to the app in 0.02 s pieces with a fake clock running along."""
    for i in range(0, len(x), step):
        clk.t += step / RATE
        app.ingest(x[i:i + step], clk.t)

def make_app(**kw):
    clk = FakeClock()
    o = dict(DEFAULTS); o.update(kw.pop("opt", {}))
    a = App(clk, kw.pop("source", FakeSource()), options=lambda d: dict(o), persist=False)
    a.set_live(True, clk.t)
    return a, clk

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    rng = random.Random(7)
    # --- structure sanity of the winmm types (WAVEFORMATEX is packed to 1 byte, WAVEHDR is not)
    p = ctypes.sizeof(ctypes.c_void_p)
    fm = tuple(getattr(WAVEFORMATEX, n).offset for n, _ in WAVEFORMATEX._fields_)
    check("WAVEFORMATEX size / offsets", (ctypes.sizeof(WAVEFORMATEX), fm), (18, (0, 2, 4, 8, 12, 14, 16)))
    hd = tuple(getattr(WAVEHDR, n).offset for n, _ in WAVEHDR._fields_)
    want = {8: (48, (0, 8, 12, 16, 24, 28, 32, 40)), 4: (32, (0, 4, 8, 12, 16, 20, 24, 28))}[p]
    check("WAVEHDR size / offsets (%d-bit)" % (p * 8), (ctypes.sizeof(WAVEHDR), hd), want)
    check("WAVE_MAPPER is -1 as an unsigned int", WAVE_MAPPER, ctypes.c_uint(-1).value)
    fmt = WAVEFORMATEX(WAVE_FORMAT_PCM, 1, RATE, RATE * 2, 2, 16, 0)
    check("format block", (fmt.nAvgBytesPerSec, fmt.nBlockAlign, fmt.nSamplesPerSec), (RATE * 2, 2, RATE))
    # --- where winmm does not exist nothing is captured and nothing breaks
    if not hasattr(ctypes, "WinDLL"):
        w = WaveIn()
        check("no winmm: open fails, read is None", (w.open(), w.read()), (False, None))
        w.close(); w.close()
        a = App(persist=False, options=dict)
        a.start(); time.sleep(0.15)
        check("no winmm: NO MICROPHONE", a.snapshot()["state"], "mic")
        a.stop()
    # --- pitch maths
    check("A4 is 69", (note_name(69), note_name(40), note_name(28), note_name(61)), (("A", 4), ("E", 2), ("E", 1), ("C#", 4)))
    check("midi of 440 / 432 at a4 432", (round(midi_of(440.0), 6), round(midi_of(432.0, 432.0), 6)), (69.0, 69.0))
    check("reference shift 440 vs a4=432 is +31.8 cents", round(cents_between(440.0, 432.0), 1), 31.8)
    check("a4 415 puts A4 at 415 Hz", round(freq_of(69, 415.0), 6), 415.0)
    check("freq_of / midi_of round trip", abs(midi_of(freq_of(52.3, 447.0), 447.0) - 52.3) < 1e-9, True)
    for a4 in (415, 440, 466):
        check("E2 at a4=%d" % a4, round(freq_of(40, a4), 3), round(a4 * 2 ** (-29 / 12.0), 3))
    check("standard E2 is 82.41 Hz, bass E1 is 41.20 Hz", (round(freq_of(40), 2), round(freq_of(28), 2)), (82.41, 41.20))
    # --- accuracy: clean tones (1 cent), also detuned, every string of every tuning, the whole E2..E5 range
    notes = sorted({n for _, _, ss in TUNINGS for n in ss})
    worst, miss = {}, []
    for label, amps in (("sine", (1.0,)), ("guitar", GUITAR), ("plain", (1.0, 0.5, 0.3, 0.2))):
        for n in notes:
            for d in (0, 10, -10, 30, -30):
                f = freq_of(n) * 2 ** (d / 1200.0)
                r = analyse(synth(f, amps=amps))[0]
                if r is None:
                    miss.append((label, n, d)); continue
                worst[label] = max(worst.get(label, 0), abs(cents_between(r, f)))
    check("clean tones all found", miss, [])
    check("clean tones within 1 cent (worst %s)" % {k: round(v, 3) for k, v in worst.items()},
          all(v <= 1.0 for v in worst.values()), True)
    octave = []
    for n in range(40, 77):                                   # E2 .. E5
        for amps in ((1.0,), GUITAR):
            f = freq_of(n)
            r = analyse(synth(f, amps=amps, level=0.1))[0]
            if r is None or abs(cents_between(r, f)) > 1.0:
                octave.append((n, amps[0], r))
    check("no octave errors, E2..E5, sine and weak-fundamental", octave, [])
    for f in (41.0, 41.2, 82.4, 262.0):
        for amps in ((1.0,), GUITAR):
            r = analyse(synth(f, amps=amps))[0]
            check("%.1f Hz found within 1 cent" % f, r is not None and abs(cents_between(r, f)) <= 1.0, True)
    # --- accuracy: noisy (3 cents) and decaying plucks
    bad = []
    for n in (40, 45, 50, 55, 59, 64, 28, 33, 38, 43, 60, 67, 69):
        for amps, snr in ((GUITAR, 12), ((1.0,), 20), (GUITAR, 20)):
            f = freq_of(n) * 2 ** (rng.uniform(-30, 30) / 1200.0)
            r = analyse(synth(f, amps=amps, snr=snr, rng=rng))[0]
            if r is None or abs(cents_between(r, f)) > 3.0:
                bad.append((n, snr, None if r is None else round(cents_between(r, f), 1)))
    check("noisy tones within 3 cents (SNR 12 dB guitar-like, 20 dB)", bad, [])
    bad = []
    for n in (40, 45, 50, 55, 59, 64, 28):
        for dec in (3.0, 6.0):
            f = freq_of(n)
            r = analyse(synth(f, amps=GUITAR, decay=dec, t0=0.3))[0]
            if r is None or abs(cents_between(r, f)) > 1.5:
                bad.append((n, dec, r))
    check("decaying plucks within 1.5 cents", bad, [])
    # --- silence and noise are not notes
    g = GATES["normal"] * 32768.0
    check("digital silence", analyse([0] * WIN, g)[0], None)
    check("a constant (DC) is not a note", analyse([1234] * WIN, g)[0], None)
    check("a tone below the gate is ignored", analyse(synth(110.0, level=0.004), g)[0], None)
    check("the same tone above the gate is found", analyse(synth(110.0, level=0.05), g)[0] is not None, True)
    for lvl in (0.01, 0.05, 0.3):
        hits = sum(analyse([int(rng.gauss(0, lvl * 32767 / 3)) for _ in range(WIN)])[0] is not None for _ in range(12))
        check("white noise at %.2f is no note" % lvl, hits, 0)
    y = [rng.gauss(0, 3000) for _ in range(WIN + 8)]
    check("low-passed noise is no note", analyse([int(sum(y[i:i + 8]) / 2) for i in range(WIN)])[0], None)
    check("clicks are no note", analyse([20000 if i % 3000 == 0 else 0 for i in range(WIN)])[0], None)
    # --- measured cost of one analysis
    xs = [synth(freq_of(n), amps=GUITAR) for n in (40, 45, 52, 64, 28, 69)]
    c0 = time.process_time()
    for _ in range(5):
        for x in xs:
            analyse(x, g)
    cpu = (time.process_time() - c0) / 30
    print("guitartuner: CPU time per analysis %.1f ms (window %d samples = %.2f s, every %.2f s)"
          % (cpu * 1000, WIN, WIN / RATE, HOP))
    check("an analysis takes less than 60 ms", cpu < 0.06, True)
    # --- the tracker: needs three agreeing readings, no flicker, cents sign, no octave jump from one reading
    t = Tracker()
    t.push(0, 440.0); t.push(0, 440.0)
    check("two readings are not enough", t.freq, None)
    t.push(0, 440.0)
    check("three are", round(t.freq, 3), 440.0)
    t.push(1, None); t.push(1, 220.0); t.push(1, 440.0)
    check("one octave-wrong reading does not move the note", round(t.freq, 1), 440.0)
    t = Tracker()
    for f in (440.0, 220.0, 880.0, 440.0, 330.0):
        t.push(0, f)
    check("readings that disagree are not shown", t.freq, None)
    t = Tracker()
    for _ in range(3):
        t.push(0, freq_of(69.0) * 2 ** (10 / 1200.0))
    n, c, tg = t.measure(440.0, None, None, 5)
    check("10 cents sharp of A4 is +10", (n, round(c, 1), tg), (69, 10.0, None))
    t = Tracker()
    for _ in range(3):
        t.push(0, freq_of(69.0) * 2 ** (-23 / 1200.0))
    n, c, tg = t.measure(440.0, None, None, 5)
    check("23 cents flat of A4 is -23", (n, round(c, 1)), (69, -23.0))
    t = Tracker(); flips, last = 0, None
    for i in range(60):                                       # jitter of +-4 cents around the A4 / A#4 boundary
        t.push(i, freq_of(69.5 + rng.uniform(-0.04, 0.04)))
        r = t.measure(440.0, None, None, 5)
        if r:
            flips += r[0] != last and last is not None
            last = r[0]
    check("no flicker at the note boundary", flips <= 1, True)
    t = Tracker(); seq = []
    for m in [69.40 + 0.02 * i for i in range(20)] + [69.8 - 0.02 * i for i in range(26)]:   # up through 69.5 and back
        for _ in range(HIST):
            t.push(0, freq_of(m))
        seq.append((round(m, 2), t.measure(440.0, None, None, 5)[0]))
    up, back = [m for m, n in seq[:20] if n == 70][:1], [m for m, n in seq[20:] if n == 69][:1]
    check("up: switches only past +8 cents, back: only past -8 cents", (up, 69.40 <= back[0] <= 69.44), ([69.58], True))
    t = Tracker(); strings, flips, last = TUNINGS[0][2], 0, None
    for i in range(60):                                       # between the A and D strings (midpoint 47.5)
        t.push(i, freq_of(47.5 + rng.uniform(-0.1, 0.1)))
        r = t.measure(440.0, strings, None, 5)
        if r:
            flips += r[2] != last and last is not None
            last = r[2]
    check("no flicker between two strings", flips <= 1, True)
    t = Tracker(); oks = []
    for c in (4.0, 5.2, 6.0, 6.8, 5.5, 4.9, 3.0):
        t.push(0, 440.0 * 2 ** (c / 1200.0)); t.hist = [t.hist[-1]] * HIST; t.freq = 440.0 * 2 ** (c / 1200.0)
        t.measure(440.0, None, None, 5); oks.append(t.ok)
    check("in-tune state is left only past tol + 1.5 (6.5)", oks, [True, True, True, False, False, True, True])
    # --- string mode: the target of every tuning, and the nearest string
    for tid, tname, ss in TUNINGS:
        names = [note_name(m)[0] for m in ss]
        check("%s has 4 or 6 strings" % tid, len(ss) in (4, 6), True)
        for i, m in enumerate(ss):
            for d in (0.0, 0.2, -0.2):
                t = Tracker()
                for _ in range(3):
                    t.push(0, freq_of(m + d))
                n, c, tg = t.measure(440.0, ss, None, 5)
                check("%s string %d (%s) target at %+.1f" % (tid, i + 1, names[i], d),
                      (tg, n, round(c)), (i, m, round(d * 100)))
            t = Tracker()
            for _ in range(3):
                t.push(0, freq_of(m + 3.0))
            check("%s string %d pinned: cents against the pinned string" % (tid, i + 1),
                  round(t.measure(440.0, ss, i, 5)[1]), 300)
    check("standard tuning names", [note_name(m) for m in TUNINGS[0][2]],
          [("E", 2), ("A", 2), ("D", 3), ("G", 3), ("B", 3), ("E", 4)])
    check("ukulele is G C E A (re-entrant)", [note_name(m) for m in tuning_of("ukulele")[2]],
          [("G", 4), ("C", 4), ("E", 4), ("A", 4)])
    check("drop D, DADGAD, open G, open D",
          [[note_name(m)[0] for m in tuning_of(k)[2]] for k in ("dropd", "dadgad", "openg", "opend")],
          [list("DADGBE"), list("DADGAD"), list("DGDGBD"), ["D", "A", "D", "F#", "A", "D"]])
    check("half / full step down, bass",
          [[note_name(m)[0] for m in tuning_of(k)[2]] for k in ("halfdown", "fulldown", "bass")],
          [["D#", "G#", "C#", "F#", "A#", "D#"], list("DGCFAD"), list("EADG")])
    check("nine tunings", len(TUNINGS), 9)
    # --- the whole app through ingest(): states, AUTO and STRING readings
    a, clk = make_app()
    check("startup shows listening", a.snapshot()["state"], "listen")
    drive(a, clk, synth(110.0, n=RATE, amps=GUITAR, level=0.3))
    s = a.snapshot()
    check("A2 read in AUTO", (s["state"], s["name"], s["octave"], s["ok"], abs(s["cents"]) <= 1), ("note", "A", 2, True, True))
    check("frequency shown", abs(s["hz"] - 110.0) < 0.3, True)
    drive(a, clk, synth(110.0 * 2 ** (23 / 1200.0), n=RATE, amps=GUITAR, level=0.3))
    s = a.snapshot()
    check("23 cents sharp: not in tune, positive", (s["name"], s["cents"], s["ok"]), ("A", 23, False))
    clk.t += 1.0
    check("the note is dimmed after a moment", a.snapshot()["stale"], True)
    drive(a, clk, [0] * (3 * RATE))
    check("silence long enough: NO SIGNAL", a.snapshot()["state"], "nosig")
    drive(a, clk, [int(rng.gauss(0, 4000)) for _ in range(RATE)])
    check("loud noise: LISTENING", a.snapshot()["state"], "listen")
    a, clk = make_app(opt={"mode": "string"})
    drive(a, clk, synth(freq_of(50) * 2 ** (-18 / 1200.0), n=RATE, amps=GUITAR, level=0.3))
    s = a.snapshot()
    check("STRING mode: the D string, 18 cents flat", (s["mode"], s["target"], s["name"], s["octave"], s["cents"]),
          ("string", 2, "D", 3, -18))
    drive(a, clk, synth(freq_of(59), n=RATE, amps=GUITAR, level=0.3))
    check("the target follows to the B string", (a.snapshot()["target"], a.snapshot()["name"]), (4, "B"))
    a, clk = make_app(opt={"a4": 432})
    drive(a, clk, synth(432.0, n=RATE, amps=GUITAR, level=0.3))
    s = a.snapshot()
    check("A4 reference 432: 432 Hz is A4 in tune", (s["name"], s["octave"], s["cents"], s["ok"]), ("A", 4, 0, True))
    a, clk = make_app(opt={"a4": 432, "tol": 3})
    drive(a, clk, synth(440.0, n=RATE, amps=GUITAR, level=0.3))
    check("440 Hz against a4=432 is +32 cents", a.snapshot()["cents"], 32)
    a, clk = make_app(opt={"sens": "low"})
    drive(a, clk, synth(110.0, n=RATE, level=0.02))
    check("low sensitivity ignores a quiet tone", a.snapshot()["state"] != "note", True)
    a, clk = make_app(opt={"sens": "high"})
    drive(a, clk, synth(110.0, n=RATE, level=0.02))
    check("high sensitivity hears it", a.snapshot()["state"], "note")
    # --- keys
    a, clk = make_app()
    a.on_key("F10")
    check("string key in AUTO only explains", (a.mode, a.pin, a.snapshot()["hint"]), ("auto", None, "INS: STRING MODE"))
    a.on_key("F9")
    check("F9 switches to STRING, then back", (a.mode, (a.on_key("F9"), a.mode)[1]), ("string", "auto"))
    a.on_key("F9")
    seq = []
    for k in ("F10", "F10", "F10", "F10", "F10", "F10", "F13"):
        a.on_key(k); seq.append(a.pin)
    check("next string wraps (0 1 2 3 4 5 0 ...) and previous goes back", seq, [1, 2, 3, 4, 5, 0, 5])
    check("pinned shows LOCK and the target", (a.snapshot()["pinned"], a.snapshot()["target"]), (True, 5))
    a.on_key("F9"); a.on_key("F9")
    check("changing the mode releases the string", a.pin, None)
    seq = []
    for k in ("F11",) * 9 + ("F14",) * 2:
        a.on_key(k); seq.append(a.tuning)
    check("tuning cycles through nine and back", seq[:9], list(TUNING_IDS[1:]) + ["standard"])
    check("previous tuning wraps to ukulele", seq[9:], ["ukulele", "bass"])
    a.on_key("F14"); a.on_key("F14"); a.on_key("F14")
    check("... and keeps going down", a.tuning, TUNING_IDS[-5])
    a.tuning = "ukulele"
    for k in ("F10",) * 3:
        a.on_key(k)
    check("ukulele has four strings", (a.pin, a.mode), (3, "string"))
    a.on_key("F10")
    check("... and wraps after the fourth", a.pin, 0)
    a.on_key("F13"); a.on_key("F13")
    a.on_key("F12"); a.on_key("F99")
    check("unknown keys do nothing", (a.pin, a.tuning), (2, "ukulele"))
    check("the key table names only known keys", sorted(set(KEYS.values())), ["F10", "F11", "F13", "F14", "F9"])
    check("INS chords", {k: v for k, v in INS_KEYS.items() if v},
          {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F13", "INS+DOWN": "F11", "INS+UP": "F14"})
    check("persist=False writes nothing", os.path.exists(SAVE), False)
    # --- options
    check("clean defaults", clean({}), DEFAULTS)
    check("clean clamps a4", [clean({"a4": v})["a4"] for v in (300, 415, 440, 466, 900, 441.6)], [415, 415, 440, 466, 466, 442])
    check("clean rejects junk", clean({"tuning": "x", "mode": 3, "sens": "max", "tol": 4, "a4": None, "zzz": 1}), DEFAULTS)
    check("clean keeps valid", clean({"tuning": "bass", "mode": "string", "sens": "high", "tol": 8}),
          dict(DEFAULTS, tuning="bass", mode="string", sens="high", tol=8))
    o = {"v": dict(DEFAULTS)}
    clk = FakeClock()
    a = App(clk, FakeSource(), options=lambda d: dict(o["v"]), persist=False)
    a.on_key("F11")
    o["v"] = dict(DEFAULTS, tuning="dadgad", mode="string"); clk.t += OPT_EVERY + 0.1
    s = a.snapshot()
    check("a changed store option applies", (a.tuning, a.mode, s["tuning"]), ("dadgad", "string", "DADGAD"))
    # --- screens: every state inside the safe area
    snaps = [x for _, x in previews()]
    for st in ("mic", "nosig", "listen"):
        for mode in MODES:
            snaps.append(shot(state=st, mode=mode, level=0, gate=7, name="", hz=0.0, cents=0, target=-1))
    for tid, tname, ss in TUNINGS:
        names = tuple(note_name(m)[0] for m in ss)
        for mode in MODES:
            for tgt in range(len(ss)):
                for cents, okk in ((0, True), (-50, False), (49, False), (-250, False), (300, False), (-12, False)):
                    snaps.append(shot(mode=mode, tuning=tname, strings=names, target=tgt if mode == "string" else -1,
                                      name=names[tgt], octave=note_name(ss[tgt])[1], hz=freq_of(ss[tgt]), cents=cents,
                                      ok=okk, pinned=bool(tgt % 2), stale=cents == -12 and tgt % 2 == 0, level=20 * (tgt % 2)))
    snaps += [shot(name="A#", octave=4, hz=466.2, cents=-50, tol=8), shot(name="F#", octave=-1, hz=1000.0, cents=-9),
              shot(a4=466, hint="INS+UP/DN  TUNING"), shot(hint="HALF STEP DN"), shot(hint="STRING 6: E4", mode="string")]
    for h in HINTS:
        snaps.append(shot(hint=h))
        check("hint fits: " + h, smooth_width(h, 7, 0.15) <= GW, True)
    for msg in ("NO MICROPHONE", "CHECK WINDOWS MIC", "NO SIGNAL", "PLAY A STRING", "LISTENING...", "HOLD ONE NOTE"):
        check("message fits: " + msg, smooth_width(msg, 7, 0.15) <= GW, True)
    for tname in [t[1] for t in TUNINGS]:
        check("footer fits: " + tname, smooth_width(tname + "  A4=466", 7, 0.15) <= GW, True)
    for sn in snaps:
        cv = render(sn)
        out = [(x, y) for y in range(H) for x in range(W)
               if (x < X0 or x > X1) and any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
        if out:
            check("inside the safe area %s" % sn, out[:3], [])
            break
    # --- the capture thread with a fake device: starts, finds the note, stops, leaves nothing behind
    before = threading.active_count()
    src = FakeSource(196.0)
    a = App(source=src, options=dict, persist=False)
    a.start()
    s, t_end = a.snapshot(), time.monotonic() + 4.0
    while s["state"] != "note" and time.monotonic() < t_end:
        time.sleep(0.05); s = a.snapshot()
    check("thread: G3 found from the fake microphone", (s["state"], s["name"], s["octave"], abs(s["cents"]) <= 2),
          ("note", "G", 3, True))
    check("thread: opened once", (src.opens, src.is_open), (1, True))
    check("thread: analysis cost measured", 0 < a.cpu < 0.06, True)
    a.stop()
    check("thread: stopped, device closed once, nothing left", (a.thread.is_alive(), src.closes, src.is_open,
                                                               threading.active_count() == before), (False, 1, False, True))
    a.stop()
    check("thread: a second stop is harmless", src.closes, 1)
    src = FakeSource(fail_open=True)
    a = App(source=src, options=dict, persist=False)
    a.start(); time.sleep(0.2)
    check("thread: a microphone that cannot be opened -> NO MICROPHONE", a.snapshot()["state"], "mic")
    a.stop()
    src = FakeSource(fail_read_after=3)
    a = App(source=src, options=dict, persist=False)
    a.start(); time.sleep(0.4)
    check("thread: a device that fails while running is closed -> NO MICROPHONE", (a.snapshot()["state"], src.closes),
          ("mic", 1))
    a.stop()
    check("thread: no leak after the failures", threading.active_count() == before, True)
    print("guitartuner sim:", "ok" if ok else "FAILED")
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
