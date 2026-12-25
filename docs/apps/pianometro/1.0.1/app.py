"""ROG AZOTH II Piano Metronome.

A metronome that ticks with a synthesized piano tone: a high C on the first beat of the bar, a lower C on the others and
a softer one for the subdivision. The screen shows the BPM in big numbers, the tempo word (LARGO ... PRESTO), the time
signature, one dot per beat and a small piano keyboard whose keys light with the beats.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS start / stop   INS+LEFT / INS+RIGHT slower / faster by 1 BPM (hold: it speeds up)   INS+ESC quit
  Spare keys: F9 start / stop   F10 slower   F11 faster   F12 quit
Sound: three tones are rendered as 16-bit mono WAV files (stdlib wave / struct / math), written once to the app's data
folder (AZOTH_DATA, else a temp folder) and again only when volume or timbre changes. They are played with
winsound.PlaySound(SND_FILENAME | SND_ASYNC | SND_NODEFAULT), so nothing blocks (CPython refuses to play from memory in
the background). A new beat cuts the tail of the one before. Beats are scheduled on absolute times of the performance
counter, so the tempo does not drift. The screen refreshes only ~1.8x/s: the beat dots flash once per beat and skip beats
at high tempos; the sound is the reference. Time signature, subdivision, volume, timbre and default BPM are options on
the store page and apply within a few seconds. Where winsound is missing (not Windows) the screen runs silently.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, io, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, wave, zlib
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
APP = "pianometro"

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
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x79, 0x7A)
# INS alone starts / stops, INS+LEFT / RIGHT change the tempo; nothing else is taken (the kit's other defaults are removed)
INS_KEYS = {"INS": "F9", "INS+LEFT": "F10", "INS+RIGHT": "F11", "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None, "INS+UP": None, "INS+DOWN": None}
BPM_MIN, BPM_MAX, BPM_DEFAULT = 20, 300, 100
SIGS = {"2/4": 2, "3/4": 3, "4/4": 4, "5/4": 5, "6/8": 6, "7/8": 7}
SUBS = {"none": 1, "eighth": 2, "triplet": 3, "sixteenth": 4}
SUB_LABEL = {"none": "", "eighth": "EIGHTHS", "triplet": "TRIPLETS", "sixteenth": "16THS"}
RATE = 44100
START_LEAD = 0.05                 # seconds between the key press and the first beat
OPT_EVERY = 3.0                   # the store page's options are read again this often
# Presses handled closer together than this count as one held key. The first repeat comes ~0.5 s after the press, and the
# main loop only sees keys between frames (a send blocks ~0.55 s), so the gap has to be well above one frame.
REPEAT_GAP = 1.0
ACCENT_C = SYS_ORANGE
# timbre -> (frequency factor, [(harmonic, amplitude, decay per second)], seconds, attack seconds)
TIMBRES = {
    "piano": (1.0, [(1, 1.0, 5.0), (2, 0.5, 8.0), (3, 0.25, 11.0), (4, 0.12, 14.0)], 0.5, 0.003),
    "wood": (1.5, [(1, 1.0, 30.0), (2, 0.35, 45.0), (3, 0.15, 60.0)], 0.14, 0.001),
    "clave": (2.0, [(1, 1.0, 45.0), (2, 0.2, 70.0)], 0.09, 0.0005),
}
C5, C6 = 523.25, 1046.5
# kind -> (frequency, loudness 0..1)
TONES = {"accent": (C6, 1.0), "normal": (C5, 0.8), "sub": (C5, 0.4)}
DEFAULTS = {"sig": "4/4", "sub": "none", "bpm": BPM_DEFAULT, "vol": 70, "timbre": "piano", "autostart": False,
            "accent": True}

def make_wav(freq, level, timbre="piano", volume=70):
    """One tone as the bytes of a 16-bit mono WAV file: the fundamental plus harmonics, each with its own exponential
    decay, a very short attack and a short fade at the end. The peak never exceeds level * volume% * 0.9 of full scale."""
    fac, parts, dur, attack = TIMBRES.get(timbre, TIMBRES["piano"])
    f0 = freq * fac
    n = int(dur * RATE)
    norm = sum(a for _, a, _ in parts)
    gain = 0.9 * 32767.0 * max(0.0, min(1.0, level)) * max(0, min(100, volume)) / 100.0 / norm
    fade = int(0.006 * RATE)
    frames = bytearray()
    for i in range(n):
        t = i / RATE
        v = 0.0
        for h, a, dec in parts:
            v += a * math.exp(-dec * t) * math.sin(2 * math.pi * f0 * h * t)
        v *= min(1.0, t / attack) if attack > 0 else 1.0
        if i >= n - fade:
            v *= (n - 1 - i) / fade
        frames += struct.pack("<h", int(round(v * gain)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes(bytes(frames))
    return buf.getvalue()

def make_tones(timbre, volume):
    return {k: make_wav(f, lv, timbre, volume) for k, (f, lv) in TONES.items()}

class Player:
    """Plays the pre-rendered tones from .wav files with winsound; silent (and harmless) where winsound does not exist."""
    def __init__(self, folder=None):
        self.folder = folder or os.environ.get("AZOTH_DATA") or ""          # empty: a temp folder, made when needed
        self.temp, self.paths, self.key, self.snd = False, {}, None, None
    def prepare(self, timbre, volume):
        """Write the tones for this timbre and volume. The names carry both, so a file that may be playing is never
        rewritten with other sound."""
        if (timbre, volume) == self.key:
            return
        paths, self.key = {}, (timbre, volume)
        try:
            if volume > 0:
                if not self.folder:
                    self.folder, self.temp = tempfile.mkdtemp(prefix="azoth_pianometro_"), True
                for kind, data in make_tones(timbre, volume).items():
                    path = os.path.join(self.folder, "tone_%s_%s_%d.wav" % (kind, timbre, volume))
                    with open(path + ".tmp", "wb") as f:
                        f.write(data)
                    os.replace(path + ".tmp", path)
                    paths[kind] = path
        except OSError:
            self.key = None                                    # not written: try again at the next change
        self.paths = paths                                     # swapped in one step: the beat thread reads it
        self._sweep(paths.values())
    def _sweep(self, keep):
        """Remove tone files of earlier settings."""
        try:
            for name in os.listdir(self.folder) if self.folder else ():
                path = os.path.join(self.folder, name)
                if name.startswith("tone_") and name.endswith((".wav", ".wav.tmp")) and path not in keep:
                    os.remove(path)
        except OSError:
            pass                                               # still in use: it goes at a later change
    def play(self, kind):
        path = self.paths.get(kind)
        if not path or self.snd is False:
            return
        try:
            if self.snd is None:
                import winsound
                self.snd = winsound
            self.snd.PlaySound(path, self.snd.SND_FILENAME | self.snd.SND_ASYNC | self.snd.SND_NODEFAULT)
        except ImportError:
            self.snd = False                                   # no winsound: stay silent
        except Exception:
            pass                                               # e.g. no audio device just now: the next beat tries again
    def close(self):
        """Stop the sound and remove the temp folder if one was made (files in the data folder stay)."""
        if self.snd:
            try:
                self.snd.PlaySound(None, 0)
            except Exception:
                pass
        if self.temp:
            self.paths, self.key = {}, None
            self._sweep(())
            try:
                os.rmdir(self.folder)
                self.folder, self.temp = "", False
            except OSError:
                pass

def timer_resolution(on):
    """Windows timers tick every 15.6 ms unless 1 ms is asked for, which matters to Event.wait (and to time.sleep before
    Python 3.11). Elsewhere this does nothing."""
    try:
        getattr(ctypes.windll.winmm, "timeBeginPeriod" if on else "timeEndPeriod")(1)
    except (AttributeError, OSError):
        pass

class Engine:
    """The beat schedule, with no clock of its own. Tick n happens at t0 + n * step, an absolute time, so a late wake-up
    never moves the following ticks. A tempo change starts a new schedule at the next tick, so it never interrupts."""
    def __init__(self, bpm=BPM_DEFAULT, num=4, div=1, accent=True):
        self.bpm, self.num, self.div, self.accent = bpm, num, div, accent
        self.running, self.t0, self.n, self.beat, self.sub = False, 0.0, 0, 0, 0
    def step(self):
        return 60.0 / self.bpm / self.div
    def next_time(self):
        return self.t0 + self.n * self.step()
    def start(self, now, lead=START_LEAD):
        self.running, self.t0, self.n, self.beat, self.sub = True, now + lead, 0, 0, 0
    def stop(self):
        self.running = False
    def set(self, bpm=None, num=None, div=None, accent=None):
        if self.running and ((bpm is not None and bpm != self.bpm) or (div is not None and div != self.div)):
            self.t0, self.n = self.next_time(), 0              # new schedule from the next tick, timed with the old step
        if bpm is not None:
            self.bpm = max(BPM_MIN, min(BPM_MAX, int(bpm)))
        if div is not None and div != self.div:
            self.div = div
            if self.sub:                                        # in the middle of a beat: go on with the next beat
                self.sub, self.beat = 0, (self.beat + 1) % self.num
        if num is not None and num != self.num:
            self.num = num
            if self.beat >= num:
                self.beat, self.sub = 0, 0
        if accent is not None:
            self.accent = accent
    def due(self, now):
        """Every tick whose time has come, as (scheduled time, kind, beat, sub). A long stall is skipped, not caught up."""
        out = []
        if not self.running:
            return out
        if now - self.next_time() > max(0.3, 2 * self.step()):
            self.t0, self.n = now, 0
        while self.next_time() <= now + 1e-9 and len(out) < 64:
            kind = "sub" if self.sub else "accent" if self.beat == 0 and self.accent else "normal"
            out.append((self.next_time(), kind, self.beat, self.sub))
            self.n += 1
            self.sub += 1
            if self.sub >= self.div:
                self.sub, self.beat = 0, (self.beat + 1) % self.num
        return out

def clean(o):
    """Options as the app can use them: unknown or out-of-range values fall back to the defaults."""
    d = dict(DEFAULTS)
    d.update({k: v for k, v in o.items() if k in DEFAULTS})
    if d["sig"] not in SIGS: d["sig"] = DEFAULTS["sig"]
    if d["sub"] not in SUBS: d["sub"] = DEFAULTS["sub"]
    if d["timbre"] not in TIMBRES: d["timbre"] = DEFAULTS["timbre"]
    d["bpm"] = max(BPM_MIN, min(BPM_MAX, int(d["bpm"])))
    d["vol"] = max(0, min(100, int(d["vol"])))
    d["autostart"], d["accent"] = bool(d["autostart"]), bool(d["accent"])
    return d

class App:
    def __init__(self, clock=time.perf_counter, player=None, options=None, persist=True, load=None, save=None):
        self.clock = clock                 # perf_counter: monotonic() only steps every 15.6 ms on Windows before 3.13
        self.load = load or (load_settings if persist else dict)
        self.save = save or (save_settings if persist else lambda d: None)
        self.player = player or Player()
        self.get_options = options or (load_options if persist else dict)
        self.lock, self.halt, self.wake = threading.Lock(), threading.Event(), threading.Event()
        self.thread = None
        self.opt = clean(self.get_options(DEFAULTS))
        self.s = self.load({"bpm": 0, "run": False, "opt_bpm": 0})
        # The remembered tempo wins at start, unless the BPM option was changed since it was saved (opt_bpm: the option's
        # value at that time, 0 if unknown).
        remembered = BPM_MIN <= self.s["bpm"] <= BPM_MAX and self.s["opt_bpm"] in (0, self.opt["bpm"])
        bpm = self.s["bpm"] if remembered else self.opt["bpm"]
        self.eng = Engine(bpm, SIGS[self.opt["sig"]], SUBS[self.opt["sub"]], self.opt["accent"])
        self.lit = -1                      # the beat that sounded last, -1 while stopped
        self.next_opt = clock() + OPT_EVERY
        self.press = (None, 0.0, 0)        # last tempo key, when, how many presses in a row
        self.autostart = bool(self.opt["autostart"] or self.s["run"])
    def start(self):
        self.player.prepare(self.opt["timbre"], self.opt["vol"])
        if self.autostart:
            self._go()
        if self.s["opt_bpm"] != self.opt["bpm"]:      # note the option this run started from; "run" stays as it was saved
            self.save({"bpm": self.eng.bpm, "run": self.s["run"], "opt_bpm": self.opt["bpm"]})
        timer_resolution(True)
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
    def stop(self):
        self.halt.set(); self.wake.set()
        if self.thread:
            self.thread.join(1.0)
            timer_resolution(False)
        self.player.close()
    def _go(self):
        with self.lock:
            self.eng.start(self.clock())
        self.wake.set()
    def _loop(self):
        """The timer thread: wait on the wake event (a key ends it early) until 20 ms before the tick, then time.sleep
        (a high-resolution timer on Windows from Python 3.11) until 2 ms before it, then spin."""
        while not self.halt.is_set():
            with self.lock:
                nt = self.eng.next_time() if self.eng.running else None
            if nt is None:
                self.wake.wait(0.25); self.wake.clear(); continue
            d = nt - self.clock()
            if d > 0.02:
                self.wake.wait(min(d - 0.02, 0.25)); self.wake.clear(); continue
            time.sleep(max(0.0, d - 0.002))
            while self.clock() < nt and not self.halt.is_set():
                time.sleep(0)
            self.pump()
    def pump(self):
        """Play every tick that is due now (the timer thread calls this; the sim calls it with a fake clock)."""
        with self.lock:
            evs = self.eng.due(self.clock())
            if evs:
                _, kind, beat, sub = evs[-1]
                if not sub:
                    self.lit = beat
        if evs:
            self.player.play(evs[-1][1])               # after a stall only the last tick sounds, never a burst
        return evs
    def _apply(self, new):
        old = self.opt
        self.opt = new
        changed = new["bpm"] != old["bpm"]
        with self.lock:
            if changed:
                self.eng.set(bpm=new["bpm"])
            self.eng.set(num=SIGS[new["sig"]], div=SUBS[new["sub"]], accent=new["accent"])
            if self.lit >= self.eng.num:
                self.lit = -1
        if changed:
            self._save()                              # outside the lock: the beat thread must not wait for the disk
        if (new["timbre"], new["vol"]) != (old["timbre"], old["vol"]):
            self.player.prepare(new["timbre"], new["vol"])
    def _save(self):
        self.save({"bpm": self.eng.bpm, "run": self.eng.running, "opt_bpm": self.opt["bpm"]})
    def on_key(self, key):
        now = self.clock()
        if key == "F9":
            if self.eng.running:
                with self.lock:
                    self.eng.stop(); self.lit = -1
            else:
                self._go()
            self._save()
        elif key in ("F10", "F11"):
            k, t, n = self.press
            n = n + 1 if k == key and now - t < REPEAT_GAP else 1
            self.press = (key, now, n)
            step = 1 if n < 8 else 2 if n < 20 else 4          # holding the key speeds it up
            with self.lock:
                self.eng.set(bpm=self.eng.bpm + (step if key == "F11" else -step))
            self._save()
            self.wake.set()
    def snapshot(self):
        now = self.clock()
        if now >= self.next_opt:
            self.next_opt = now + OPT_EVERY
            new = clean(self.get_options(DEFAULTS))
            if new != self.opt:
                self._apply(new)
        e = self.eng
        return dict(bpm=e.bpm, sig="%d/%d" % (e.num, 8 if e.num in (6, 7) else 4), num=e.num, sub=SUB_LABEL[self.opt["sub"]],
                    running=e.running, beat=self.lit if e.running else -1, accent=e.accent, vol=self.opt["vol"])

TEMPO = ((60, "LARGO"), (66, "LARGHETTO"), (76, "ADAGIO"), (108, "ANDANTE"), (120, "MODERATO"), (168, "ALLEGRO"),
         (200, "VIVACE"), (10 ** 6, "PRESTO"))

def tempo_word(bpm):
    return next(w for lim, w in TEMPO if bpm < lim)

WHITE_ORDER = (0, 2, 4, 6, 5, 3, 1)      # which white key (C D E F G A B = 0..6) the beats light: C, E, G, B, A, F, D
BLACK_AFTER = (0, 1, 3, 4, 5)            # a black key sits between white keys 0|1, 1|2, 3|4, 4|5, 5|6

def render(s):
    cv = Canvas()
    run = s["running"]
    header(cv, "METRONOME", ACCENT_C, "RUN" if run else "PAUSED", LABEL2 if run else SYS_ORANGE)
    # big tempo number, then the tempo word under it
    txt = str(s["bpm"])
    size = fit_size(txt, 54, (28, 26, 24, 22, 20), 0.17)
    draw_smooth(cv, txt, L, 13, size, LABEL if run else LABEL2, 0.17)
    nw = smooth_width(txt, size, 0.17)
    draw_smooth(cv, "BPM", L + nw + 3, 13 + size - 7, 7, LABEL3, 0.15)
    draw_smooth(cv, tempo_word(s["bpm"]), L, 13 + size + 4, fit_size(tempo_word(s["bpm"]), 56, (8, 7), 0.15), LABEL2, 0.15)
    # beat dots, right side; the one that just sounded is lit, the downbeat in the accent colour
    n = s["num"]
    for i in range(n):
        cx = R - 3 - (n - 1 - i) * 8
        if i == s["beat"]:
            cv.dot(cx, 19, 3.4, ACCENT_C if i == 0 and s["accent"] else LABEL)
        else:
            cv.dot(cx, 19, 2.4, GRAY3)
    rsmooth(cv, s["sig"], R, 29, 12, LABEL, 0.17)
    if s["sub"]:
        rsmooth(cv, s["sub"], R, 44, 7, LABEL2, 0.15)
    # the keyboard strip: seven white keys, five black ones; the key of the current beat lights
    lit = WHITE_ORDER[s["beat"] % 7] if s["beat"] >= 0 else -1
    col = ACCENT_C if s["beat"] == 0 and s["accent"] else SYS_CYAN
    ky, kh, pitch = 54, 20, 17
    for i in range(7):
        cv.rrect(X0 + i * pitch, ky, pitch - 1, kh, 2, col if i == lit else GRAY2)
    for i in BLACK_AFTER:
        cv.rrect(X0 + (i + 1) * pitch - 5, ky, 8, 12, 1.5, BLACK)
    footer(cv, "INS " + ("STOP" if run else "GO") + "  INS+< > TEMPO", GRAY2)
    return cv

class FakeClock:
    def __init__(self): self.t = 5000.0
    def __call__(self): return self.t

class FakePlayer:
    def __init__(self): self.log, self.prepared = [], []
    def prepare(self, timbre, volume): self.prepared.append((timbre, volume))
    def play(self, kind): self.log.append(kind)
    def close(self): pass

class FakeWinsound:
    """winsound as CPython behaves where it matters here: it refuses to play from memory in the background."""
    SND_ASYNC, SND_NODEFAULT, SND_MEMORY, SND_FILENAME = 0x0001, 0x0002, 0x0004, 0x20000
    def __init__(self):
        self.played, self.failures = [], 0                   # played: (path or bytes, flags, the WAV's bytes)
    def PlaySound(self, sound, flags):
        if sound is None:
            return
        if flags & self.SND_MEMORY:
            if flags & self.SND_ASYNC:
                raise RuntimeError("Cannot play asynchronously from memory")
            data = bytes(memoryview(sound))
        elif not isinstance(sound, str):
            raise TypeError("sound must be str or None")
        if self.failures:
            self.failures -= 1
            raise RuntimeError("Failed to play sound")
        if not flags & self.SND_MEMORY:
            with open(sound, "rb") as f:                     # a path that does not exist is a failure
                data = f.read()
        self.played.append((sound, flags, data))

def sample(bpm, sig, sub, running, beat, clock=None):
    o = dict(DEFAULTS, sig=sig, sub=sub, bpm=bpm)
    a = App(clock or FakeClock(), FakePlayer(), options=lambda d: dict(o), persist=False)
    a.eng.running, a.lit = running, beat
    return a.snapshot()

def previews():
    return [("1_downbeat.png", sample(120, "4/4", "none", True, 0)),
            ("2_compound.png", sample(72, "6/8", "triplet", True, 3)),
            ("3_paused.png", sample(88, "3/4", "none", False, -1))]

def dft_peak(samples, lo, hi, step, rate=RATE):
    """The frequency (Hz) with the most energy between lo and hi: Goertzel on a Hann-windowed block."""
    n = len(samples)
    x = [samples[i] * (0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1))) for i in range(n)]
    best, bf = -1.0, 0
    for f in range(lo, hi, step):
        w = 2 * math.cos(2 * math.pi * f / rate)
        s1 = s2 = 0.0
        for v in x:
            s1, s2 = v + w * s1 - s2, s1
        p = s1 * s1 + s2 * s2 - w * s1 * s2
        if p > best:
            best, bf = p, f
    return bf, best

def goertzel_power(samples, f, rate=RATE):
    n = len(samples)
    x = [samples[i] * (0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1))) for i in range(n)]
    w = 2 * math.cos(2 * math.pi * f / rate)
    s1 = s2 = 0.0
    for v in x:
        s1, s2 = v + w * s1 - s2, s1
    return s1 * s1 + s2 * s2 - w * s1 * s2

def read_wav(data):
    with wave.open(io.BytesIO(data), "rb") as w:
        ch, sw, fr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    return ch, sw, fr, n, list(struct.unpack("<%dh" % n, raw))

def poll(e, t0, t1):
    """Ask an engine for due ticks every 5 ms from t0 to t1, like a timer thread would."""
    out, t = [], t0
    while t <= t1:
        out += e.due(t); t += 0.005
    return out

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # --- WAV validity, volume, spectrum
    for tb in TIMBRES:
        for kind, (f, lv) in TONES.items():
            ch, sw, fr, n, smp = read_wav(make_wav(f, lv, tb, 100))
            fac, parts, dur, _ = TIMBRES[tb]
            check("wav format %s %s" % (tb, kind), (ch, sw, fr, n), (1, 2, RATE, int(dur * RATE)))
            peak = max(abs(v) for v in smp)
            check("peak in range %s %s" % (tb, kind), 0 < peak <= 32767 and peak <= 0.9 * 32767 * lv + 2, True)
            want = f * fac
            got, _ = dft_peak(smp[:2048], 200, 4400, 8)
            check("dominant frequency %s %s (%.0f Hz)" % (tb, kind, want), abs(got - want) < 26, True)
    s0 = read_wav(make_wav(C5, 1.0, "piano", 0))[4]
    check("volume 0 is silent", max(abs(v) for v in s0), 0)
    p100 = max(abs(v) for v in read_wav(make_wav(C5, 1.0, "piano", 100))[4])
    p50 = max(abs(v) for v in read_wav(make_wav(C5, 1.0, "piano", 50))[4])
    check("volume scales the peak", abs(p50 * 2 - p100) <= 2, True)
    p_sub = max(abs(v) for v in read_wav(make_wav(*TONES["sub"], "piano", 100))[4])
    p_acc = max(abs(v) for v in read_wav(make_wav(*TONES["accent"], "piano", 100))[4])
    check("subdivision is softer than the accent", p_sub < p_acc, True)
    smp = read_wav(make_wav(C5, 1.0, "piano", 100))[4][:4096]
    h1, h2 = goertzel_power(smp, C5), goertzel_power(smp, 2 * C5)
    check("piano has a 2nd harmonic", 0.001 < h2 / h1 < 0.5, True)
    # --- schedule: no drift over 10 minutes, with a late wake-up on every tick
    for bpm, div in ((120, 1), (97, 3), (300, 4), (20, 2)):
        e = Engine(bpm, 4, div)
        e.start(100.0, 0.0)
        step, worst, cnt, now = 60.0 / bpm / div, 0.0, 0, 100.0
        while now < 700.0:
            now = e.next_time() + (cnt * 37 % 9) * 1e-4        # wakes up 0..0.8 ms late, varying
            for t, *_ in e.due(now):
                worst = max(worst, abs(t - (100.0 + cnt * step)))
                cnt += 1
        check("no drift %d bpm /%d" % (bpm, div), (worst < 1e-3, cnt >= int(600 / step)), (True, True))
    # --- accent / normal / subdivision sequences
    names = {"accent": "A", "normal": "n", "sub": "s"}
    for sig, num in SIGS.items():
        for sub, div in SUBS.items():
            e = Engine(120, num, div)
            e.start(0.0, 0.0)
            got = "".join(names[k] for _, k, _, _ in poll(e, 0.0, (2 * num * div - 0.5) * 0.5 / div))
            want = ("A" + "s" * (div - 1) + ("n" + "s" * (div - 1)) * (num - 1)) * 2
            check("sequence %s %s" % (sig, sub), got, want)
    e = Engine(120, 3, 1, accent=False); e.start(0.0, 0.0)
    check("accent off", "".join(names[k] for _, k, _, _ in poll(e, 0.0, 1.4)), "nnn")
    e = Engine(60, 4, 1); e.start(0.0, 0.0)
    check("a stall is skipped, not caught up", len(e.due(500.0)), 1)
    check("stopped engine has nothing due", (e.stop(), e.due(900.0))[1], [])
    # --- a tempo change does not interrupt: the next tick keeps its time
    e = Engine(120, 4, 1); e.start(0.0, 0.0)
    poll(e, 0.0, 0.52)                                  # ticks at 0 and 0.5 are played
    e.set(bpm=60)
    check("next tick keeps its time after a change", e.next_time(), 1.0)
    check("then the new step", [round(t, 3) for t, *_ in poll(e, 0.52, 3.1)], [1.0, 2.0, 3.0])
    # --- the app: keys, bounds, repeat, options, start / stop
    c, pl = FakeClock(), FakePlayer()
    opts = {"sig": "4/4", "sub": "none", "bpm": 100, "vol": 70, "timbre": "piano", "autostart": False, "accent": True}
    a = App(c, pl, options=lambda d: dict(opts), persist=False)
    check("starts stopped", (a.snapshot()["running"], a.snapshot()["bpm"], a.snapshot()["beat"]), (False, 100, -1))
    a.on_key("F9")
    check("start", a.snapshot()["running"], True)
    c.t += START_LEAD; a.pump()
    check("first beat is the accent", (pl.log, a.snapshot()["beat"]), (["accent"], 0))
    c.t += 0.6; a.pump(); c.t += 0.6; a.pump(); c.t += 0.6; a.pump(); c.t += 0.6; a.pump()
    check("four-four bar", pl.log, ["accent", "normal", "normal", "normal", "accent"])
    a.on_key("F9")
    check("stop", (a.snapshot()["running"], a.snapshot()["beat"]), (False, -1))
    c.t += 5; n = len(pl.log); a.pump()
    check("no sound while stopped", len(pl.log), n)
    for _ in range(400): a.on_key("F11")
    check("upper bound", a.snapshot()["bpm"], BPM_MAX)
    for _ in range(900): a.on_key("F10")
    check("lower bound", a.snapshot()["bpm"], BPM_MIN)
    c.t += 10
    a.on_key("F11")
    check("one tap is one BPM", a.snapshot()["bpm"], 21)
    c.t += 10
    for _ in range(30):                                         # a held key: ~30 repeats a second
        c.t += 0.033; a.on_key("F11")
    check("holding accelerates", a.snapshot()["bpm"] > 21 + 30, True)
    c.t += 10; b0 = a.snapshot()["bpm"]; a.on_key("F10")
    check("accel restarts after a pause", a.snapshot()["bpm"], b0 - 1)
    # live option changes
    c.t += OPT_EVERY + 0.1
    opts.update(sig="6/8", sub="triplet", vol=30, timbre="wood", accent=False)
    s = a.snapshot()
    check("signature live", (s["num"], s["sig"], s["sub"]), (6, "6/8", "TRIPLETS"))
    check("timbre and volume live", pl.prepared[-1], ("wood", 30))
    check("bpm kept when the bpm option is unchanged", s["bpm"], b0 - 1)
    c.t += OPT_EVERY + 0.1; opts["bpm"] = 140
    check("bpm option change applies", a.snapshot()["bpm"], 140)
    c.t += OPT_EVERY + 0.1; opts.update(sig="bogus", sub="bogus", vol=999, timbre="bogus", bpm=9999)
    s = a.snapshot()
    check("bad options are clamped", (s["num"], s["bpm"], pl.prepared[-1], a.opt["sub"]), (4, BPM_MAX, ("piano", 100), "none"))
    # autostart option
    opts.update(sig="4/4", sub="none", vol=70, timbre="piano", bpm=100, autostart=True)
    b = App(c, FakePlayer(), options=lambda d: dict(opts), persist=False)
    b.start()
    check("autostart", b.snapshot()["running"], True)
    b.stop()
    # held key as the main loop sees it: the repeats arrive in one batch per frame, 0.65 s apart
    h = App(c, FakePlayer(), options=lambda d: dict(DEFAULTS), persist=False)
    for _ in range(3):
        c.t += 0.65
        for _ in range(10): h.on_key("F11")
    check("batched repeats keep accelerating", h.snapshot()["bpm"], BPM_DEFAULT + 7 * 1 + 12 * 2 + 11 * 4)
    # the BPM option against the remembered tempo, across restarts
    disk, opts = {}, dict(DEFAULTS, bpm=100)
    def launch():
        a = App(c, FakePlayer(), options=lambda d: dict(opts), load=lambda d: dict(d, **disk), save=disk.update)
        a.start(); a.stop()
        return a
    a = launch()
    check("first start notes the option", (a.eng.bpm, disk), (100, {"bpm": 100, "run": False, "opt_bpm": 100}))
    c.t += 10; a.on_key("F11")
    check("the tempo set with keys is remembered", launch().eng.bpm, 101)
    opts["bpm"] = 140
    check("an option changed while closed wins", (launch().eng.bpm, disk["opt_bpm"]), (140, 140))
    c.t += 10; a = launch(); a.on_key("F10")
    check("and then the keys again", launch().eng.bpm, 139)
    disk.clear(); disk.update(bpm=90, run=False)
    check("a save from 1.0.0 keeps its tempo", (launch().eng.bpm, disk["opt_bpm"]), (90, 140))
    locked = []
    opts["bpm"] = 100
    a = App(c, FakePlayer(), options=lambda d: dict(opts), persist=False, save=lambda d: locked.append(a.lock.locked()))
    opts["bpm"] = 120; c.t += OPT_EVERY + 0.1; a.snapshot()
    check("an option change is saved without holding the lock", locked, [False])
    # the timer thread really runs (real clock, short): a few beats at 300 bpm
    pr = FakePlayer()
    r = App(player=pr, options=lambda d: dict(DEFAULTS, bpm=300), persist=False)
    r.start(); r.on_key("F9"); time.sleep(1.0); r.stop()
    check("thread plays ~5 beats a second", 3 <= len(pr.log) <= 7, True)
    check("thread: bar starts with the accent", pr.log[:1], ["accent"])
    # the real Player against a winsound that refuses what CPython refuses (the module the app imports is replaced)
    had, old = "winsound" in sys.modules, sys.modules.get("winsound")
    fw = sys.modules["winsound"] = FakeWinsound()
    folder = tempfile.mkdtemp(prefix="azoth_sim_")
    try:
        try:
            fw.PlaySound(b"RIFF", fw.SND_MEMORY | fw.SND_ASYNC); refused = False
        except RuntimeError:
            refused = True
        check("the fake refuses memory + async", refused, True)
        flags = fw.SND_FILENAME | fw.SND_ASYNC | fw.SND_NODEFAULT
        opts = dict(DEFAULTS, bpm=100)
        a = App(c, Player(folder), options=lambda d: dict(opts), persist=False)
        a.start(); a.stop()                                      # writes the files; the beats are pumped by hand below
        a.on_key("F9"); c.t += START_LEAD; a.pump(); c.t += 0.6; a.pump()
        check("every beat is played", len(fw.played), 2)
        check("from a file, in the background", [f for _, f, _ in fw.played], [flags, flags])
        check("a real .wav path in the data folder",
              [(os.path.dirname(x) == folder, os.path.isfile(x), x.endswith(".wav")) for x, _, _ in fw.played],
              [(True, True, True)] * 2)
        check("with the right tones", [d for _, _, d in fw.played],
              [make_wav(*TONES[k], "piano", 70) for k in ("accent", "normal")])
        first = fw.played[0][0]
        a.player.prepare("piano", 70)
        check("written once: three files", sorted(os.listdir(folder)),
              ["tone_%s_piano_70.wav" % k for k in ("accent", "normal", "sub")])
        for timbre, vol in (("piano", 30), ("wood", 30)):
            opts.update(vol=vol, timbre=timbre); c.t += OPT_EVERY + 0.1; a.snapshot()
            check("rewritten for %s %d" % (timbre, vol), (sorted(os.listdir(folder)), os.path.exists(first)),
                  (["tone_%s_%s_%d.wav" % (k, timbre, vol) for k in ("accent", "normal", "sub")], False))
            a.player.play("accent")
            check("and played %s %d" % (timbre, vol), fw.played[-1][2], make_wav(*TONES["accent"], timbre, vol))
        fw.failures, n = 1, len(fw.played)
        a.player.play("accent"); a.player.play("accent")
        check("one failed beat does not end the sound", len(fw.played), n + 1)
        a.player.prepare("wood", 0); a.player.play("accent")
        check("volume 0: no files, no sound", (os.listdir(folder), len(fw.played)), ([], n + 1))
        own = Player(); own.folder = ""                          # without AZOTH_DATA: a temp folder, removed on exit
        own.prepare("clave", 20); own.play("sub")
        made = own.folder
        check("temp folder used", (os.path.isfile(fw.played[-1][0]), os.path.dirname(fw.played[-1][0]) == made), (True, True))
        own.close()
        check("and removed", os.path.exists(made), False)
        sys.modules["winsound"] = None                           # importing it now fails, as away from Windows
        q = Player(folder); q.prepare("clave", 20); q.play("accent"); q.play("missing")
        check("no winsound: silent, no crash", q.snd, False)
    finally:
        if had: sys.modules["winsound"] = old
        else: sys.modules.pop("winsound", None)
        for name in os.listdir(folder):
            os.remove(os.path.join(folder, name))
        os.rmdir(folder)
    # screens: every state renders and stays inside the safe area
    snaps = [x for _, x in previews()]
    for sig in SIGS:
        for beat in (-1, 0, 1, SIGS[sig] - 1):
            for run in (False, True):
                snaps.append(sample(20, sig, "sixteenth", run, beat if run else -1))
                snaps.append(sample(300, sig, "none", run, beat if run else -1))
    for sn in snaps:
        cv = render(sn)
        out = [(x, y) for y in range(H) for x in range(W)
               if (x < X0 or x > X1) and any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
        if out:
            check("inside the safe area", out[:3], [])
            break
    check("tempo words", [tempo_word(b) for b in (20, 60, 100, 119, 130, 180, 250)],
          ["LARGO", "LARGHETTO", "ANDANTE", "MODERATO", "ALLEGRO", "VIVACE", "PRESTO"])
    print("pianometro sim:", "ok" if ok else "FAILED")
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
