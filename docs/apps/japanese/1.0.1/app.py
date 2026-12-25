"""ROG AZOTH II Japanese Flashcards (日文字卡).

Flashcards for Chinese speakers learning Japanese: hiragana and katakana (basic, voiced and combined sounds, with
romaji), about 480 words of beginner (N5 level) vocabulary and about 140 elementary (N4 level) words, each with its
reading, romaji, Traditional Chinese meaning, part of speech and a short example sentence. Cards go through spaced
repetition (Leitner boxes: a card you knew comes back after 1, 2, 4, 8, then 16 days; one you did not know yet stays
in today's session). Views: the card, a stats screen (learned, due today, streak, boxes) and a kana table.
Everything is built in, nothing is fetched. The levels are an approximate grouping, not an official list.
Japanese is drawn with a Windows font ("Yu Gothic UI", else Meiryo, MS Gothic) through GDI, Chinese with
"Microsoft JhengHei"; without GDI the cards show romaji only.
Keys (only these are swallowed, normal typing is untouched):
  INS show the answer / next   INS+RIGHT knew it   INS+LEFT not yet   (INS+ENTER, INS+BACKSPACE: the same)
  INS+UP next view   INS+DOWN previous view (card, stats, kana table)
  in the kana table: INS next page   INS+RIGHT / INS+LEFT move the selection
  spare keys: F9 show   F10 knew   F11 not yet   F8 next view   F7 previous view   F12 quit
Keeps azoth_japanese_save.json: the cards learnt, their boxes and due days, the days you practised.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, datetime, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "japanese"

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
KEYS = {0x76: "F7", 0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F11", "INS+ENTER": "F10", "INS+BACKSPACE": "F11",
            "INS+UP": "F8", "INS+DOWN": "F7"}
VIEWS = ("card", "stats", "table")
INTERVALS = (1, 2, 4, 8, 16)            # days until a card in box 1..5 is asked again
TOP_BOX = len(INTERVALS)
OPT_S, HINT_S, IDLE_S = 5, 5, 180       # options re-read every 5 s; back to the card after 3 idle minutes
KEEP_DAYS = 400
DECKS = ("hiragana", "katakana", "kana", "n5", "n4", "all")
DIRECTIONS = ("jp2zh", "zh2jp", "read")
PER_DAY = (5, 10, 20)
OPT_DEFAULTS = {"deck": "hiragana", "direction": "jp2zh", "per_day": 5}
ACCENT = SYS_PINK
DECK_NAME = {"hiragana": "HIRAGANA", "katakana": "KATAKANA", "kana": "KANA", "n5": "N5", "n4": "N4", "all": "ALL"}
DECK_SHORT = {"hiragana": "HIRA", "katakana": "KATA", "kana": "KANA", "n5": "N5", "n4": "N4", "all": "ALL"}
POS = {"n": "NOUN", "v1": "VERB 1", "v5": "VERB 5", "vs": "NOUN+SURU", "irr": "IRREGULAR", "i": "I-ADJ", "na": "NA-ADJ",
       "adv": "ADVERB", "pron": "PRONOUN", "num": "NUMBER", "ctr": "COUNTER", "conj": "CONJ", "exp": "PHRASE",
       "kana": "KANA"}
WIDE = R - L + 1                        # the width text may use
AREA_TOP, AREA_H = 13, 63               # the card area between the header and the footer

# ---------------------------------------------------------------- kana
# Columns of the gojuon chart (rows are the vowels a i u e o); "・" is a gap. n sits under U, wo under O.
BASIC_COLS = ("あいうえお", "かきくけこ", "さしすせそ", "たちつてと", "なにぬねの", "はひふへほ", "まみむめも", "や・ゆ・よ",
              "らりるれろ", "わ・ん・を")
BASIC_HEAD = ("-", "K", "S", "T", "N", "H", "M", "Y", "R", "W")
ROW_HEAD = "AIUEO"
VOICED_COLS = ("がぎぐげご", "ざじずぜぞ", "だぢづでど", "ばびぶべぼ", "ぱぴぷぺぽ")
VOICED_HEAD = ("G", "Z", "D", "B", "P")
COMBO_ROWS = ("きゃきゅきょ", "しゃしゅしょ", "ちゃちゅちょ", "にゃにゅにょ", "ひゃひゅひょ", "みゃみゅみょ", "りゃりゅりょ",
              "ぎゃぎゅぎょ", "じゃじゅじょ", "びゃびゅびょ", "ぴゃぴゅぴょ")
PAGES = ("BASIC", "VOICED", "COMBO 1", "COMBO 2", "COMBO 3", "COMBO 4")
COMBO_PAGE_ROWS = ((0, 3), (3, 6), (6, 9), (9, 11))
# every unit with its Hepburn romaji, written by hand; sim() checks it against the converter below
KANA_ROMAJI_TEXT = (
    "あ a い i う u え e お o か ka き ki く ku け ke こ ko さ sa し shi す su せ se そ so た ta ち chi つ tsu て te と to "
    "な na に ni ぬ nu ね ne の no は ha ひ hi ふ fu へ he ほ ho ま ma み mi む mu め me も mo や ya ゆ yu よ yo "
    "ら ra り ri る ru れ re ろ ro わ wa を o ん n が ga ぎ gi ぐ gu げ ge ご go ざ za じ ji ず zu ぜ ze ぞ zo "
    "だ da ぢ ji づ zu で de ど do ば ba び bi ぶ bu べ be ぼ bo ぱ pa ぴ pi ぷ pu ぺ pe ぽ po "
    "きゃ kya きゅ kyu きょ kyo しゃ sha しゅ shu しょ sho ちゃ cha ちゅ chu ちょ cho にゃ nya にゅ nyu にょ nyo "
    "ひゃ hya ひゅ hyu ひょ hyo みゃ mya みゅ myu みょ myo りゃ rya りゅ ryu りょ ryo ぎゃ gya ぎゅ gyu ぎょ gyo "
    "じゃ ja じゅ ju じょ jo びゃ bya びゅ byu びょ byo ぴゃ pya ぴゅ pyu ぴょ pyo")
KANA_ROM = dict(zip(KANA_ROMAJI_TEXT.split()[0::2], KANA_ROMAJI_TEXT.split()[1::2]))
# shown for the few kana whose Hepburn romaji is shared, so that "romaji to kana" has one answer
KANA_ALIAS = {"を": "wo", "ぢ": "di", "づ": "du"}

def to_kata(text):
    return "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in text)

def to_hira(text):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)

# ---------------------------------------------------------------- hiragana/katakana -> Hepburn romaji
# Written independently of the tables above: sim() converts every kana unit and every word's reading with it and
# compares. Long vowels are written out (ou, oo), n before a vowel or y is n', a small tsu doubles the next consonant
# (tch before ch), the long-vowel mark repeats the vowel.
MONO = {k: v for k, v in KANA_ROM.items() if len(k) == 1}
STEM = {"き": "ky", "し": "sh", "ち": "ch", "に": "ny", "ひ": "hy", "み": "my", "り": "ry", "ぎ": "gy", "じ": "j",
        "ぢ": "j", "び": "by", "ぴ": "py"}
SMALL = {"ゃ": "a", "ゅ": "u", "ょ": "o"}
SPECIAL = {"こんにちは": "konnichiwa", "こんばんは": "konbanwa"}      # the greeting's は is read wa

def romaji(reading):
    """Kana text -> Hepburn romaji (lower case); ValueError for anything it does not know."""
    t = to_hira(reading)
    if t in SPECIAL:
        return SPECIAL[t]
    out, i, double = "", 0, False
    while i < len(t):
        c = t[i]
        if c == "っ":
            if double or i + 1 >= len(t):
                raise ValueError(reading)
            double, i = True, i + 1
            continue
        if c == "ー":
            if not out or out[-1] not in "aiueo" or double:
                raise ValueError(reading)
            out, i = out + out[-1], i + 1
            continue
        if c == "ん":
            if double:
                raise ValueError(reading)
            out += "n'" if i + 1 < len(t) and t[i + 1] in "あいうえおやゆよ" else "n"
            i += 1
            continue
        if i + 1 < len(t) and t[i + 1] in SMALL and c in STEM:
            syl, i = STEM[c] + SMALL[t[i + 1]], i + 2
        elif c in MONO:
            syl, i = MONO[c], i + 1
        else:
            raise ValueError(reading)
        if double:
            syl, double = ("t" if syl[0] == "c" else syl[0]) + syl, False
        out += syl
    return out

def table_cells(script, page):
    """One page of the kana table: [(column, row, kana, romaji)] in the order the selection moves. Page 0 is the
    5x10 gojuon chart, 1 the voiced and half-voiced kana, 2-5 the combined sounds (ya yu yo after a consonant)."""
    conv = to_kata if script == "k" else (lambda s: s)
    cells = []
    if page in (0, 1):
        for c, col in enumerate(BASIC_COLS if page == 0 else VOICED_COLS):
            for r, ch in enumerate(col):
                if ch != "・":
                    cells.append((c, r, conv(ch), KANA_ALIAS.get(ch, KANA_ROM[ch]).upper()))
    else:
        a, b = COMBO_PAGE_ROWS[page - 2]
        for r, row in enumerate(COMBO_ROWS[a:b]):
            for c in range(3):
                u = row[c * 2:c * 2 + 2]
                cells.append((c, r, conv(u), KANA_ROM[u].upper()))
    return cells

def kana_units():
    """All 104 units in teaching order: the chart, then voiced, then combined sounds."""
    basic = [ch for col in BASIC_COLS for ch in col if ch != "・"]
    voiced = [ch for col in VOICED_COLS for ch in col]
    combos = [row[i:i + 2] for row in COMBO_ROWS for i in (0, 2, 4)]
    return basic + voiced + combos

# ---------------------------------------------------------------- the vocabulary
# word | reading | romaji | meaning | part of speech | example | example translation -- written for this app
WORD_TEXT = """
#n5
おはよう|おはよう|ohayou|早安|exp|おはよう、元気？|早安，你好嗎？
おはようございます|おはようございます|ohayougozaimasu|早安（禮貌）|exp|おはようございます。|早安，您好。
こんにちは|こんにちは|konnichiwa|午安|exp|こんにちは、先生。|午安，老師。
こんばんは|こんばんは|konbanwa|晚上好|exp|こんばんは、皆さん。|大家晚安。
さようなら|さようなら|sayounara|再見|exp|先生、さようなら。|老師，再見。
おやすみなさい|おやすみなさい|oyasuminasai|晚安（睡前）|exp|おやすみなさい。|祝你好眠。
ありがとう|ありがとう|arigatou|謝謝|exp|本当にありがとう。|真的謝謝你。
ありがとうございます|ありがとうございます|arigatougozaimasu|謝謝（禮貌）|exp|ありがとうございます|非常感謝您。
どういたしまして|どういたしまして|douitashimashite|不客氣|exp|どういたしまして。|不客氣。
すみません|すみません|sumimasen|不好意思|exp|遅れてすみません。|抱歉我遲到了。
ごめんなさい|ごめんなさい|gomennasai|對不起|exp|ごめんなさい。|對不起。
いただきます|いただきます|itadakimasu|我開動了|exp|いただきます！|我開動了！
ごちそうさま|ごちそうさま|gochisousama|謝謝招待|exp|ごちそうさまでした。|吃飽了，謝謝。
いってきます|いってきます|ittekimasu|我出門了|exp|いってきます！|我出門囉！
いってらっしゃい|いってらっしゃい|itterasshai|路上小心|exp|いってらっしゃい！|慢走，路上小心！
ただいま|ただいま|tadaima|我回來了|exp|ただいま！|我回來了！
おかえりなさい|おかえりなさい|okaerinasai|歡迎回來|exp|おかえりなさい！|歡迎回家！
はじめまして|はじめまして|hajimemashite|初次見面|exp|はじめまして。|初次見面。
よろしく|よろしく|yoroshiku|請多指教|exp|どうぞよろしく。|請多多指教。
お願いします|おねがいします|onegaishimasu|拜託了|exp|お願いします。|麻煩你了。
どうぞ|どうぞ|douzo|請|exp|どうぞ、座って。|請坐。
いらっしゃいませ|いらっしゃいませ|irasshaimase|歡迎光臨|exp|いらっしゃいませ！|歡迎光臨！
お元気ですか|おげんきですか|ogenkidesuka|你好嗎|exp|お元気ですか。|你好嗎？
はい|はい|hai|是|exp|はい、分かりました。|是，我明白了。
いいえ|いいえ|iie|不是|exp|いいえ、違います。|不，不是的。
おめでとう|おめでとう|omedetou|恭喜|exp|誕生日おめでとう！|生日快樂！
いくら|いくら|ikura|多少錢|pron|これはいくらですか。|這個多少錢？
私|わたし|watashi|我|pron|私は学生です。|我是學生。
あなた|あなた|anata|你|pron|あなたは先生ですか。|你是老師嗎？
彼|かれ|kare|他|pron|彼は私の友達です。|他是我的朋友。
彼女|かのじょ|kanojo|她|pron|彼女は日本人です。|她是日本人。
人|ひと|hito|人|n|あの人は誰ですか。|那個人是誰？
男の人|おとこのひと|otokonohito|男人|n|男の人が歩いている。|有個男人在走路。
女の人|おんなのひと|onnanohito|女人|n|女の人は先生です。|那位女士是老師。
子供|こども|kodomo|小孩|n|子供が公園で遊ぶ。|小孩在公園玩。
友達|ともだち|tomodachi|朋友|n|友達と映画を見る。|和朋友看電影。
先生|せんせい|sensei|老師|n|先生は優しいです。|老師很溫柔。
学生|がくせい|gakusei|學生|n|学生が教室にいる。|學生在教室裡。
医者|いしゃ|isha|醫生|n|医者になりたい。|我想當醫生。
会社員|かいしゃいん|kaishain|上班族|n|兄は会社員です。|哥哥是上班族。
店員|てんいん|ten'in|店員|n|店員が親切です。|店員很親切。
大人|おとな|otona|大人|n|彼はもう大人です。|他已經是大人了。
男の子|おとこのこ|otokonoko|男孩|n|男の子は元気です。|男孩很有活力。
女の子|おんなのこ|onnanoko|女孩|n|女の子が歌っている。|女孩正在唱歌。
外国人|がいこくじん|gaikokujin|外國人|n|外国人の友達がいる。|我有外國朋友。
みんな|みんな|minna|大家|pron|みんな元気です。|大家都很好。
誰|だれ|dare|誰|pron|誰が来ましたか。|誰來了？
家族|かぞく|kazoku|家人|n|家族は四人です。|家裡有四個人。
父|ちち|chichi|家父|n|父は医者です。|家父是醫生。
母|はは|haha|家母|n|母は料理が上手です。|家母很會做菜。
お父さん|おとうさん|otousan|爸爸|n|お父さんは家にいる。|爸爸在家。
お母さん|おかあさん|okaasan|媽媽|n|お母さんは優しい。|媽媽很溫柔。
兄|あに|ani|家兄|n|兄は大学生です。|家兄是大學生。
姉|あね|ane|家姊|n|姉は銀行で働く。|家姊在銀行工作。
弟|おとうと|otouto|弟弟|n|弟は十歳です。|弟弟十歲。
妹|いもうと|imouto|妹妹|n|妹は犬が好きです。|妹妹喜歡狗。
お兄さん|おにいさん|oniisan|哥哥|n|お兄さんは背が高い。|哥哥個子很高。
お姉さん|おねえさん|oneesan|姊姊|n|お姉さんは親切です。|姊姊很親切。
両親|りょうしん|ryoushin|父母|n|両親は台北に住む。|父母住在台北。
兄弟|きょうだい|kyoudai|兄弟姊妹|n|兄弟は三人です。|兄弟姊妹共三人。
奥さん|おくさん|okusan|太太|n|奥さんは先生です。|太太是老師。
赤ちゃん|あかちゃん|akachan|嬰兒|n|赤ちゃんが寝ている。|寶寶在睡覺。
一|いち|ichi|一|num|一から十まで。|從一到十。
二|に|ni|二|num|二に二を足す。|二加二。
三|さん|san|三|num|三時に会いましょう。|三點見面吧。
四|よん|yon|四|num|四時に起きる。|四點起床。
五|ご|go|五|num|五分待ってください。|請等五分鐘。
六|ろく|roku|六|num|六月は雨が多い。|六月雨水多。
七|なな|nana|七|num|七時に寝る。|七點睡覺。
八|はち|hachi|八|num|八百円です。|八百日圓。
九|きゅう|kyuu|九|num|九時に家を出る。|九點出門。
十|じゅう|juu|十|num|十人が来ました。|來了十個人。
百|ひゃく|hyaku|百|num|百円のパン。|一百圓的麵包。
千|せん|sen|千|num|千円です。|一千日圓。
万|まん|man|萬|num|一万円です。|一萬日圓。
零|れい|rei|零|num|零度は寒い。|零度很冷。
円|えん|en|日圓|ctr|五百円です。|五百日圓。
半|はん|han|一半|n|三時半に会う。|三點半見面。
何|なに|nani|什麼|pron|何を食べますか。|你吃什麼？
幾つ|いくつ|ikutsu|幾個|pron|いくつありますか。|有幾個？
一つ|ひとつ|hitotsu|一個|ctr|りんごを一つ買う。|買一個蘋果。
二つ|ふたつ|futatsu|兩個|ctr|ケーキを二つ買う。|買兩個蛋糕。
三つ|みっつ|mittsu|三個|ctr|卵が三つある。|有三顆蛋。
四つ|よっつ|yottsu|四個|ctr|みかんを四つ食べた。|吃了四顆橘子。
五つ|いつつ|itsutsu|五個|ctr|五つで千円です。|五個一千圓。
六つ|むっつ|muttsu|六個|ctr|六つに分ける。|分成六份。
一人|ひとり|hitori|一個人|ctr|一人で行きます。|一個人去。
二人|ふたり|futari|兩個人|ctr|二人で食べる。|兩個人一起吃。
枚|まい|mai|張（薄物）|ctr|紙を三枚ください。|請給我三張紙。
冊|さつ|satsu|本（書）|ctr|本を二冊買った。|買了兩本書。
台|だい|dai|台（機器）|ctr|車が二台ある。|有兩輛車。
個|こ|ko|個（小物）|ctr|卵を六個買う。|買六顆蛋。
歳|さい|sai|歲|ctr|私は二十歳です。|我二十歲。
階|かい|kai|樓層|ctr|三階に行く。|去三樓。
匹|ひき|hiki|隻（小動物）|ctr|猫が二匹いる。|有兩隻貓。
時|じ|ji|點鐘|ctr|今は三時です。|現在三點。
何時|なんじ|nanji|幾點|n|何時に起きる？|幾點起床？
何人|なんにん|nannin|幾個人|n|何人家族ですか。|家裡有幾個人？
今日|きょう|kyou|今天|n|今日は暑いです。|今天很熱。
昨日|きのう|kinou|昨天|n|昨日は雨でした。|昨天下雨。
明日|あした|ashita|明天|n|明日は休みです。|明天休假。
今|いま|ima|現在|n|今、何時ですか。|現在幾點？
朝|あさ|asa|早上|n|朝は六時に起きる。|早上六點起床。
昼|ひる|hiru|中午|n|昼にパンを食べる。|中午吃麵包。
夜|よる|yoru|晚上|n|夜は早く寝る。|晚上早點睡。
午前|ごぜん|gozen|上午|n|午前九時に始まる。|上午九點開始。
午後|ごご|gogo|下午|n|午後は雨が降る。|下午會下雨。
毎日|まいにち|mainichi|每天|n|毎日、日記を書く。|我每天寫日記。
毎朝|まいあさ|maiasa|每天早上|n|毎朝コーヒーを飲む。|每天早上喝咖啡。
毎晩|まいばん|maiban|每晚|n|毎晩本を読む。|每晚看書。
今朝|けさ|kesa|今天早上|n|今朝は寒かった。|今早很冷。
今晩|こんばん|konban|今晚|n|今晩は家にいる。|今晚我在家。
今週|こんしゅう|konshuu|本週|n|今週は忙しい。|這週很忙。
来週|らいしゅう|raishuu|下週|n|来週、旅行に行く。|下週去旅行。
先週|せんしゅう|senshuu|上週|n|先週は雨が多かった。|上週常下雨。
毎週|まいしゅう|maishuu|每週|n|毎週日曜日に走る。|每週日跑步。
今月|こんげつ|kongetsu|這個月|n|今月は暑い。|這個月很熱。
来月|らいげつ|raigetsu|下個月|n|来月、台湾に行く。|下個月去台灣。
先月|せんげつ|sengetsu|上個月|n|先月は寒かった。|上個月很冷。
今年|ことし|kotoshi|今年|n|今年は何歳ですか。|你今年幾歲？
来年|らいねん|rainen|明年|n|来年、大学に入る。|明年上大學。
去年|きょねん|kyonen|去年|n|去年日本に行った。|去年去了日本。
時間|じかん|jikan|時間|n|時間がありません。|沒有時間。
分|ふん|fun|分鐘|ctr|五分かかる。|要花五分鐘。
日|ひ|hi|日子|n|いい日ですね。|真是個好日子。
月|つき|tsuki|月亮|n|月がきれいです。|月亮很美。
曜日|ようび|youbi|星期|n|今日は何曜日ですか。|今天星期幾？
月曜日|げつようび|getsuyoubi|星期一|n|月曜日は忙しい。|星期一很忙。
火曜日|かようび|kayoubi|星期二|n|火曜日に会います。|星期二見面。
水曜日|すいようび|suiyoubi|星期三|n|水曜日は休みです。|星期三休息。
木曜日|もくようび|mokuyoubi|星期四|n|木曜日に買い物する。|星期四去買東西。
金曜日|きんようび|kin'youbi|星期五|n|金曜日は楽しい。|星期五很開心。
土曜日|どようび|doyoubi|星期六|n|土曜日に映画を見る。|星期六看電影。
日曜日|にちようび|nichiyoubi|星期日|n|日曜日は家にいる。|星期日在家。
春|はる|haru|春天|n|春は暖かいです。|春天很暖和。
夏|なつ|natsu|夏天|n|夏は暑いです。|夏天很熱。
秋|あき|aki|秋天|n|秋は涼しいです。|秋天很涼爽。
冬|ふゆ|fuyu|冬天|n|冬は寒いです。|冬天很冷。
誕生日|たんじょうび|tanjoubi|生日|n|今日は私の誕生日。|今天是我的生日。
休み|やすみ|yasumi|休假|n|休みの日は寝る。|假日我都睡覺。
夕方|ゆうがた|yuugata|傍晚|n|夕方に帰ります。|傍晚回家。
週末|しゅうまつ|shuumatsu|週末|n|週末は何をする？|週末做什麼？
いつ|いつ|itsu|什麼時候|pron|いつ行きますか。|什麼時候去？
もう|もう|mou|已經|adv|もう食べました。|已經吃過了。
まだ|まだ|mada|還沒|adv|まだ来ません。|還沒來。
ご飯|ごはん|gohan|飯|n|ご飯を食べる。|吃飯。
朝ご飯|あさごはん|asagohan|早餐|n|朝ご飯はパンです。|早餐是麵包。
昼ご飯|ひるごはん|hirugohan|午餐|n|昼ご飯を食べる。|吃午餐。
晩ご飯|ばんごはん|bangohan|晚餐|n|晩ご飯は魚です。|晚餐是魚。
パン|ぱん|pan|麵包|n|朝はパンを食べる。|早上吃麵包。
肉|にく|niku|肉|n|肉が好きです。|我喜歡肉。
魚|さかな|sakana|魚|n|魚を焼く。|烤魚。
野菜|やさい|yasai|蔬菜|n|野菜は体にいい。|蔬菜對身體好。
果物|くだもの|kudamono|水果|n|果物が好きです。|我喜歡水果。
卵|たまご|tamago|蛋|n|卵を二つ食べる。|吃兩顆蛋。
牛乳|ぎゅうにゅう|gyuunyuu|牛奶|n|牛乳を飲みます。|喝牛奶。
水|みず|mizu|水|n|水が好きです。|我喜歡喝水。
お茶|おちゃ|ocha|茶|n|お茶を飲みます。|喝茶。
コーヒー|こーひー|koohii|咖啡|n|コーヒーが好きです。|我喜歡咖啡。
ジュース|じゅーす|juusu|果汁|n|ジュースをください。|請給我果汁。
ビール|びーる|biiru|啤酒|n|ビールを飲む。|喝啤酒。
お酒|おさけ|osake|酒|n|お酒は飲みません。|我不喝酒。
紅茶|こうちゃ|koucha|紅茶|n|紅茶に砂糖を入れる。|紅茶裡加糖。
料理|りょうり|ryouri|料理|n|料理が上手ですね。|你很會做菜。
食べ物|たべもの|tabemono|食物|n|好きな食べ物は何？|喜歡的食物是什麼？
飲み物|のみもの|nomimono|飲料|n|飲み物は何がいい？|要喝什麼？
りんご|りんご|ringo|蘋果|n|りんごは赤いです。|蘋果是紅的。
みかん|みかん|mikan|橘子|n|みかんを食べる。|吃橘子。
バナナ|ばなな|banana|香蕉|n|バナナは黄色い。|香蕉是黃色的。
塩|しお|shio|鹽|n|塩を少し入れる。|加一點鹽。
砂糖|さとう|satou|糖|n|砂糖は甘いです。|糖是甜的。
お菓子|おかし|okashi|點心|n|お菓子を作る。|做點心。
ケーキ|けーき|keeki|蛋糕|n|ケーキを食べたい。|我想吃蛋糕。
アイス|あいす|aisu|冰淇淋|n|アイスは冷たい。|冰淇淋很冰。
弁当|べんとう|bentou|便當|n|お弁当を食べる。|吃便當。
米|こめ|kome|米|n|米を洗う。|洗米。
寿司|すし|sushi|壽司|n|寿司が好きです。|我喜歡壽司。
天ぷら|てんぷら|tenpura|天婦羅|n|天ぷらを食べる。|吃天婦羅。
カレー|かれー|karee|咖哩|n|昼はカレーです。|午餐吃咖哩。
お腹|おなか|onaka|肚子|n|お腹が空いた。|肚子餓了。
レストラン|れすとらん|resutoran|餐廳|n|レストランで食べる。|在餐廳吃飯。
喫茶店|きっさてん|kissaten|咖啡廳|n|喫茶店で会う。|在咖啡廳見面。
コップ|こっぷ|koppu|杯子|n|コップに水を入れる。|把水倒進杯子。
食べる|たべる|taberu|吃|v1|パンを食べます。|我吃麵包。
飲む|のむ|nomu|喝|v5|水を飲みます。|我喝水。
見る|みる|miru|看|v1|テレビを見る。|看電視。
聞く|きく|kiku|聽|v5|音楽を聞く。|聽音樂。
読む|よむ|yomu|閱讀|v5|新聞を読む。|看報紙。
書く|かく|kaku|寫|v5|名前を書く。|寫名字。
話す|はなす|hanasu|說話|v5|友達と話す。|和朋友說話。
言う|いう|iu|說|v5|もう一度言って。|請再說一次。
行く|いく|iku|去|v5|学校に行く。|去學校。
来る|くる|kuru|來|irr|友達が来る。|朋友要來。
帰る|かえる|kaeru|回家|v5|うちへ帰る。|回家。
買う|かう|kau|買|v5|靴を買う。|買鞋子。
売る|うる|uru|賣|v5|車を売る。|賣車子。
会う|あう|au|見面|v5|友達に会う。|和朋友見面。
待つ|まつ|matsu|等|v5|ここで待つ。|在這裡等。
持つ|もつ|motsu|拿著|v5|かばんを持つ。|拿著包包。
取る|とる|toru|拿取|v5|塩を取ってください。|請把鹽遞給我。
使う|つかう|tsukau|使用|v5|ペンを使う。|使用筆。
作る|つくる|tsukuru|製作|v5|ケーキを作る。|做蛋糕。
立つ|たつ|tatsu|站|v5|ここに立つ。|站在這裡。
座る|すわる|suwaru|坐|v5|椅子に座る。|坐在椅子上。
歩く|あるく|aruku|走路|v5|駅まで歩く。|走到車站。
走る|はしる|hashiru|跑|v5|公園で走る。|在公園跑步。
泳ぐ|およぐ|oyogu|游泳|v5|海で泳ぐ。|在海裡游泳。
遊ぶ|あそぶ|asobu|玩|v5|友達と遊ぶ。|和朋友玩。
働く|はたらく|hataraku|上班|v5|会社で働く。|在公司上班。
休む|やすむ|yasumu|休息|v5|少し休みます。|休息一下。
寝る|ねる|neru|睡覺|v1|十時に寝る。|十點睡覺。
起きる|おきる|okiru|起床|v1|六時に起きる。|六點起床。
出る|でる|deru|出去|v1|八時に家を出る。|八點出門。
入る|はいる|hairu|進入|v5|部屋に入る。|進房間。
開ける|あける|akeru|打開|v1|窓を開ける。|開窗。
閉める|しめる|shimeru|關上|v1|ドアを閉める。|關門。
着る|きる|kiru|穿|v1|シャツを着る。|穿襯衫。
脱ぐ|ぬぐ|nugu|脫|v5|靴を脱ぐ。|脫鞋子。
洗う|あらう|arau|洗|v5|手を洗う。|洗手。
習う|ならう|narau|學（技藝）|v5|ピアノを習う。|學鋼琴。
教える|おしえる|oshieru|教|v1|英語を教える。|教英文。
覚える|おぼえる|oboeru|記住|v1|名前を覚える。|記住名字。
忘れる|わすれる|wasureru|忘記|v1|傘を忘れた。|忘了帶傘。
分かる|わかる|wakaru|懂|v5|日本語が分かる。|我懂日文。
知る|しる|shiru|知道|v5|彼を知っている。|我認識他。
思う|おもう|omou|認為|v5|そう思います。|我這麼認為。
住む|すむ|sumu|居住|v5|台北に住んでいる。|住在台北。
乗る|のる|noru|搭乘|v5|バスに乗る。|搭公車。
降りる|おりる|oriru|下車|v1|駅で降りる。|在車站下車。
借りる|かりる|kariru|借入|v1|本を借りる。|借書。
貸す|かす|kasu|借出|v5|ペンを貸す。|借筆給人。
返す|かえす|kaesu|歸還|v5|本を返す。|還書。
呼ぶ|よぶ|yobu|呼叫|v5|タクシーを呼ぶ。|叫計程車。
歌う|うたう|utau|唱歌|v5|歌を歌う。|唱歌。
降る|ふる|furu|下（雨雪）|v5|雨が降る。|下雨。
切る|きる|kiru|剪、切|v5|紙を切る。|剪紙。
送る|おくる|okuru|寄送|v5|手紙を送る。|寄信。
吸う|すう|suu|吸|v5|空気を吸う。|吸空氣。
押す|おす|osu|按、推|v5|ボタンを押す。|按按鈕。
引く|ひく|hiku|拉|v5|ドアを引く。|拉門。
置く|おく|oku|放置|v5|机に置く。|放在桌上。
消す|けす|kesu|關掉|v5|電気を消す。|關燈。
出す|だす|dasu|拿出|v5|財布を出す。|拿出錢包。
入れる|いれる|ireru|放入|v1|砂糖を入れる。|加糖。
つける|つける|tsukeru|開啟|v1|電気をつける。|開燈。
する|する|suru|做|irr|宿題をする。|寫作業。
ある|ある|aru|有（物品）|v5|お金がある。|我有錢。
いる|いる|iru|在（人）|v1|部屋に猫がいる。|房間裡有貓。
かかる|かかる|kakaru|花費|v5|時間がかかる。|要花時間。
死ぬ|しぬ|shinu|死|v5|魚が死んだ。|魚死了。
勉強|べんきょう|benkyou|學習|vs|毎日勉強する。|每天讀書。
散歩|さんぽ|sanpo|散步|vs|公園を散歩する。|在公園散步。
旅行|りょこう|ryokou|旅行|vs|台湾を旅行する。|在台灣旅行。
結婚|けっこん|kekkon|結婚|vs|姉は結婚した。|姊姊結婚了。
大きい|おおきい|ookii|大的|i|大きい犬がいる。|有一隻大狗。
小さい|ちいさい|chiisai|小的|i|小さい花を見る。|看小花。
高い|たかい|takai|高、貴|i|この山は高い。|這座山很高。
安い|やすい|yasui|便宜|i|この店は安い。|這家店很便宜。
新しい|あたらしい|atarashii|新的|i|新しい靴を買う。|買新鞋子。
古い|ふるい|furui|舊的|i|古い本を読む。|讀舊書。
いい|いい|ii|好的|i|いい天気ですね。|天氣真好。
悪い|わるい|warui|壞的|i|天気が悪い。|天氣不好。
暑い|あつい|atsui|炎熱|i|今日は暑い。|今天很熱。
熱い|あつい|atsui|燙的|i|お茶が熱い。|茶很燙。
寒い|さむい|samui|寒冷|i|外は寒いです。|外面很冷。
冷たい|つめたい|tsumetai|冰涼|i|水が冷たい。|水很冰。
長い|ながい|nagai|長的|i|道が長い。|路很長。
短い|みじかい|mijikai|短的|i|鉛筆が短い。|鉛筆很短。
多い|おおい|ooi|多的|i|人が多い。|人很多。
少ない|すくない|sukunai|少的|i|水が少ない。|水很少。
早い|はやい|hayai|早的|i|起きるのが早い。|起得很早。
速い|はやい|hayai|快速|i|電車は速い。|電車很快。
遅い|おそい|osoi|慢的|i|歩くのが遅い。|走得很慢。
強い|つよい|tsuyoi|強的|i|風が強い。|風很強。
重い|おもい|omoi|重的|i|鞄が重い。|包包很重。
近い|ちかい|chikai|近的|i|駅は近い。|車站很近。
遠い|とおい|tooi|遠的|i|学校は遠い。|學校很遠。
明るい|あかるい|akarui|明亮|i|この部屋は明るい。|這房間很明亮。
暗い|くらい|kurai|昏暗|i|夜は暗い。|晚上很暗。
忙しい|いそがしい|isogashii|忙碌|i|父は忙しい。|爸爸很忙。
楽しい|たのしい|tanoshii|愉快|i|旅行は楽しい。|旅行很開心。
面白い|おもしろい|omoshiroi|有趣|i|この本は面白い。|這本書很有趣。
つまらない|つまらない|tsumaranai|無聊|i|映画はつまらない。|電影很無聊。
難しい|むずかしい|muzukashii|困難|i|漢字は難しい。|漢字很難。
優しい|やさしい|yasashii|溫柔|i|彼女は優しい。|她很溫柔。
美味しい|おいしい|oishii|好吃|i|ケーキは美味しい。|蛋糕很好吃。
甘い|あまい|amai|甜的|i|このお菓子は甘い。|這點心很甜。
辛い|からい|karai|辣的|i|カレーは辛い。|咖哩很辣。
若い|わかい|wakai|年輕|i|彼女は若い。|她很年輕。
白い|しろい|shiroi|白色的|i|白い猫がいる。|有隻白貓。
黒い|くろい|kuroi|黑色的|i|黒い靴を買う。|買黑色鞋子。
赤い|あかい|akai|紅色的|i|赤い傘を持つ。|拿著紅傘。
青い|あおい|aoi|藍色的|i|空が青い。|天空很藍。
黄色い|きいろい|kiiroi|黃色的|i|黄色い花が好き。|喜歡黃色的花。
可愛い|かわいい|kawaii|可愛|i|その犬は可愛い。|那隻狗很可愛。
痛い|いたい|itai|痛|i|頭が痛い。|頭很痛。
欲しい|ほしい|hoshii|想要|i|新しい車が欲しい。|我想要新車。
好き|すき|suki|喜歡|na|猫が好きです。|我喜歡貓。
嫌い|きらい|kirai|討厭|na|野菜が嫌いです。|我討厭蔬菜。
上手|じょうず|jouzu|擅長|na|歌が上手です。|歌唱得很好。
下手|へた|heta|不擅長|na|料理が下手です。|不太會做菜。
元気|げんき|genki|有精神|na|兄は元気です。|哥哥很有精神。
静か|しずか|shizuka|安靜|na|図書館は静かだ。|圖書館很安靜。
賑やか|にぎやか|nigiyaka|熱鬧|na|町は賑やかです。|城鎮很熱鬧。
綺麗|きれい|kirei|漂亮|na|花が綺麗です。|花很漂亮。
有名|ゆうめい|yuumei|有名|na|この店は有名だ。|這家店很有名。
親切|しんせつ|shinsetsu|親切|na|彼は親切な人です。|他是親切的人。
便利|べんり|benri|方便|na|電車は便利です。|電車很方便。
大丈夫|だいじょうぶ|daijoubu|沒問題|na|大丈夫ですか。|你還好嗎？
大切|たいせつ|taisetsu|重要|na|家族は大切です。|家人很重要。
簡単|かんたん|kantan|簡單|na|この問題は簡単だ。|這題很簡單。
同じ|おなじ|onaji|相同|na|同じ色が好き。|我喜歡同樣的顏色。
いろいろ|いろいろ|iroiro|各種|na|いろいろな店がある。|有各式各樣的店。
暇|ひま|hima|空閒|na|今日は暇です。|今天很閒。
家|いえ|ie|房子|n|新しい家です。|這是新房子。
うち|うち|uchi|家|n|うちは台北です。|我家在台北。
部屋|へや|heya|房間|n|部屋の窓を開ける。|打開房間的窗。
学校|がっこう|gakkou|學校|n|学校は八時に始まる。|學校八點開始。
大学|だいがく|daigaku|大學|n|大学で日本語を習う。|在大學學日文。
会社|かいしゃ|kaisha|公司|n|会社は駅の近くだ。|公司在車站附近。
銀行|ぎんこう|ginkou|銀行|n|銀行はどこですか。|銀行在哪裡？
郵便局|ゆうびんきょく|yuubinkyoku|郵局|n|郵便局で手紙を出す。|在郵局寄信。
病院|びょういん|byouin|醫院|n|病院に行く。|去醫院。
駅|えき|eki|車站|n|駅で友達を待つ。|在車站等朋友。
空港|くうこう|kuukou|機場|n|空港まで電車で行く。|搭電車去機場。
店|みせ|mise|商店|n|あの店は安い。|那家店很便宜。
本屋|ほんや|hon'ya|書店|n|本屋で本を買う。|在書店買書。
公園|こうえん|kouen|公園|n|公園で犬が走る。|狗在公園跑。
図書館|としょかん|toshokan|圖書館|n|図書館で勉強する。|在圖書館讀書。
映画館|えいがかん|eigakan|電影院|n|映画館は駅の前だ。|電影院在車站前。
教室|きょうしつ|kyoushitsu|教室|n|教室に先生がいる。|老師在教室裡。
国|くに|kuni|國家|n|あなたの国はどこ？|你是哪個國家的人？
町|まち|machi|城鎮|n|小さい町に住む。|住在小鎮。
道|みち|michi|道路|n|この道は長い。|這條路很長。
山|やま|yama|山|n|あの山は有名だ。|那座山很有名。
川|かわ|kawa|河川|n|川で魚を見る。|在河裡看魚。
海|うみ|umi|海|n|海は青いです。|海是藍色的。
日本|にほん|nihon|日本|n|日本に行きたい。|我想去日本。
中国|ちゅうごく|chuugoku|中國|n|中国は大きい国です。|中國是大國。
台湾|たいわん|taiwan|台灣|n|台湾は私の国です。|台灣是我的國家。
アメリカ|あめりか|amerika|美國|n|アメリカへ行く。|去美國。
韓国|かんこく|kankoku|韓國|n|韓国の料理が好き。|我喜歡韓國菜。
外国|がいこく|gaikoku|外國|n|外国へ旅行する。|去外國旅行。
トイレ|といれ|toire|廁所|n|トイレはどこですか。|廁所在哪裡？
庭|にわ|niwa|庭院|n|庭に花がある。|庭院裡有花。
窓|まど|mado|窗戶|n|窓から海が見える。|從窗戶看得到海。
ドア|どあ|doa|門|n|ドアの前に立つ。|站在門前。
入口|いりぐち|iriguchi|入口|n|入口は右です。|入口在右邊。
出口|でぐち|deguchi|出口|n|出口はどこですか。|出口在哪裡？
階段|かいだん|kaidan|樓梯|n|階段は右にある。|樓梯在右邊。
ここ|ここ|koko|這裡|pron|ここは学校です。|這裡是學校。
そこ|そこ|soko|那裡|pron|そこに座って。|請坐在那裡。
あそこ|あそこ|asoko|那邊|pron|あそこに駅がある。|那邊有車站。
どこ|どこ|doko|哪裡|pron|どこに行く？|你去哪裡？
こちら|こちら|kochira|這邊|pron|こちらへどうぞ。|這邊請。
本|ほん|hon|書|n|この本は高い。|這本書很貴。
ノート|のーと|nooto|筆記本|n|ノートに名前を書く。|在筆記本寫名字。
鉛筆|えんぴつ|enpitsu|鉛筆|n|鉛筆で書く。|用鉛筆寫。
ペン|ぺん|pen|筆|n|ペンを貸して。|借我筆。
紙|かみ|kami|紙|n|紙に書く。|寫在紙上。
辞書|じしょ|jisho|字典|n|辞書を買う。|買字典。
時計|とけい|tokei|時鐘|n|時計は三時です。|鐘是三點。
傘|かさ|kasa|雨傘|n|傘が一本ある。|有一把傘。
鞄|かばん|kaban|包包|n|鞄は机の上にある。|包包在桌上。
靴|くつ|kutsu|鞋子|n|黒い靴です。|是黑色的鞋子。
服|ふく|fuku|衣服|n|服を洗う。|洗衣服。
帽子|ぼうし|boushi|帽子|n|帽子は白いです。|帽子是白色的。
眼鏡|めがね|megane|眼鏡|n|新しい眼鏡です。|是新眼鏡。
財布|さいふ|saifu|錢包|n|財布にお金がある。|錢包裡有錢。
切符|きっぷ|kippu|車票|n|切符を買う。|買車票。
写真|しゃしん|shashin|照片|n|写真を見る。|看照片。
電話|でんわ|denwa|電話|n|電話が一台ある。|有一支電話。
テレビ|てれび|terebi|電視|n|テレビは古いです。|電視很舊。
ラジオ|らじお|rajio|收音機|n|ラジオを聞く。|聽收音機。
カメラ|かめら|kamera|相機|n|新しいカメラです。|是新相機。
パソコン|ぱそこん|pasokon|電腦|n|パソコンが古い。|電腦很舊。
携帯電話|けいたいでんわ|keitaidenwa|手機|n|携帯電話を忘れた。|我忘了帶手機。
車|くるま|kuruma|汽車|n|車で会社に行く。|開車去公司。
自転車|じてんしゃ|jitensha|腳踏車|n|自転車で学校に行く。|騎腳踏車去學校。
電車|でんしゃ|densha|電車|n|電車が来た。|電車來了。
バス|ばす|basu|公車|n|バスで学校へ行く。|搭公車上學。
飛行機|ひこうき|hikouki|飛機|n|飛行機は速い。|飛機很快。
タクシー|たくしー|takushii|計程車|n|タクシーで帰る。|搭計程車回家。
地下鉄|ちかてつ|chikatetsu|地下鐵|n|地下鉄の駅は近い。|地下鐵站很近。
机|つくえ|tsukue|桌子|n|机は小さい。|桌子很小。
椅子|いす|isu|椅子|n|椅子が二つある。|有兩張椅子。
ベッド|べっど|beddo|床|n|ベッドで寝る。|在床上睡覺。
鍵|かぎ|kagi|鑰匙|n|鍵を持っている。|我有鑰匙。
箱|はこ|hako|箱子|n|箱の中に猫がいる。|箱子裡有貓。
手紙|てがみ|tegami|信|n|友達に手紙を書く。|寫信給朋友。
花|はな|hana|花|n|花が好きです。|我喜歡花。
木|き|ki|樹|n|大きい木がある。|有一棵大樹。
犬|いぬ|inu|狗|n|犬と散歩する。|和狗散步。
猫|ねこ|neko|貓|n|猫が寝ている。|貓在睡覺。
鳥|とり|tori|鳥|n|鳥が歌っている。|鳥在唱歌。
天気|てんき|tenki|天氣|n|今日はいい天気だ。|今天天氣很好。
雨|あめ|ame|雨|n|雨が降っている。|正在下雨。
雪|ゆき|yuki|雪|n|雪は白いです。|雪是白色的。
風|かぜ|kaze|風|n|風が冷たい。|風很冰。
空|そら|sora|天空|n|空に鳥がいる。|天上有鳥。
お金|おかね|okane|錢|n|お金がありません。|我沒有錢。
色|いろ|iro|顏色|n|好きな色は何？|喜歡什麼顏色？
名前|なまえ|namae|名字|n|お名前は何ですか。|你叫什麼名字？
電話番号|でんわばんごう|denwabangou|電話號碼|n|電話番号を書く。|寫電話號碼。
映画|えいが|eiga|電影|n|映画を見に行く。|去看電影。
音楽|おんがく|ongaku|音樂|n|音楽が好きです。|我喜歡音樂。
歌|うた|uta|歌|n|日本の歌を聞く。|聽日本歌。
スポーツ|すぽーつ|supootsu|體育|n|スポーツが好き。|我喜歡運動。
テニス|てにす|tenisu|網球|n|テニスをする。|打網球。
サッカー|さっかー|sakkaa|足球|n|サッカーが好きだ。|我喜歡足球。
宿題|しゅくだい|shukudai|作業|n|宿題は難しい。|作業很難。
授業|じゅぎょう|jugyou|課|n|授業が面白い。|課很有趣。
仕事|しごと|shigoto|工作|n|仕事は九時までだ。|工作到九點。
テスト|てすと|tesuto|測驗|n|明日はテストです。|明天有考試。
買い物|かいもの|kaimono|購物|n|買い物に行く。|去買東西。
薬|くすり|kusuri|藥|n|薬を飲む。|吃藥。
風邪|かぜ|kaze|感冒|n|風邪で休む。|因感冒請假。
英語|えいご|eigo|英語|n|英語の先生です。|是英文老師。
日本語|にほんご|nihongo|日語|n|日本語の本を読む。|讀日文書。
中国語|ちゅうごくご|chuugokugo|中文|n|中国語で話す。|用中文說話。
切手|きって|kitte|郵票|n|切手を買う。|買郵票。
お風呂|おふろ|ofuro|洗澡|n|お風呂に入る。|洗澡。
新聞|しんぶん|shinbun|報紙|n|毎朝、新聞を読む。|每天早上看報紙。
手|て|te|手|n|手が冷たい。|手很冰。
足|あし|ashi|腳|n|足が痛い。|腳很痛。
顔|かお|kao|臉|n|顔を洗う。|洗臉。
頭|あたま|atama|頭|n|頭がいい。|很聰明。
目|め|me|眼睛|n|目が大きい。|眼睛很大。
耳|みみ|mimi|耳朵|n|耳が痛い。|耳朵痛。
口|くち|kuchi|嘴巴|n|口を開ける。|張開嘴。
鼻|はな|hana|鼻子|n|鼻が高い。|鼻子很挺。
体|からだ|karada|身體|n|体は大切です。|身體很重要。
歯|は|ha|牙齒|n|歯が痛い。|牙痛。
髪|かみ|kami|頭髮|n|髪が黒い。|頭髮是黑的。
電気|でんき|denki|電燈|n|電気が明るい。|燈很亮。
上|うえ|ue|上面|n|机の上に本がある。|桌上有書。
下|した|shita|下面|n|机の下に猫がいる。|桌子下有貓。
中|なか|naka|裡面|n|箱の中にある。|在箱子裡。
外|そと|soto|外面|n|外は雨です。|外面在下雨。
前|まえ|mae|前面|n|駅の前で会う。|在車站前見面。
後ろ|うしろ|ushiro|後面|n|私の後ろに立つ。|站在我後面。
右|みぎ|migi|右邊|n|右は郵便局です。|右邊是郵局。
左|ひだり|hidari|左邊|n|左は銀行です。|左邊是銀行。
横|よこ|yoko|側邊|n|机の横に椅子がある。|桌子旁有椅子。
隣|となり|tonari|隔壁|n|隣の部屋は広い。|隔壁房間很大。
近く|ちかく|chikaku|附近|n|近くに駅がある。|附近有車站。
東|ひがし|higashi|東邊|n|東に海がある。|東邊有海。
西|にし|nishi|西邊|n|西は山です。|西邊是山。
南|みなみ|minami|南邊|n|南は暖かい。|南方很暖和。
北|きた|kita|北邊|n|北は寒いです。|北方很冷。
これ|これ|kore|這個|pron|これは私の本です。|這是我的書。
それ|それ|sore|那個|pron|それは誰の傘？|那是誰的傘？
あれ|あれ|are|遠處那個|pron|あれは図書館です。|那是圖書館。
どれ|どれ|dore|哪一個|pron|どれがいいですか。|哪個好？
どう|どう|dou|如何|adv|どうですか。|怎麼樣？
どうして|どうして|doushite|為什麼|adv|どうして休むの？|為什麼請假？
どんな|どんな|donna|什麼樣的|adv|どんな人ですか。|是什麼樣的人？
どちら|どちら|dochira|哪邊|pron|どちらが安い？|哪個比較便宜？
とても|とても|totemo|非常|adv|とても暑いです。|非常熱。
少し|すこし|sukoshi|一點點|adv|少し高いです。|有點貴。
たくさん|たくさん|takusan|很多|adv|たくさん食べる。|吃很多。
全部|ぜんぶ|zenbu|全部|adv|全部食べた。|全吃光了。
いつも|いつも|itsumo|總是|adv|いつも歩いて行く。|總是走路去。
よく|よく|yoku|經常|adv|よく本を読む。|常看書。
時々|ときどき|tokidoki|有時|adv|時々映画を見る。|有時看電影。
あまり|あまり|amari|不太|adv|あまり食べない。|吃得不多。
全然|ぜんぜん|zenzen|完全不|adv|全然分からない。|完全不懂。
ちょっと|ちょっと|chotto|稍微|adv|ちょっと待って。|請等一下。
一番|いちばん|ichiban|最|adv|一番好きな色は赤。|最喜歡的顏色是紅。
一緒に|いっしょに|isshoni|一起|adv|一緒に行きましょう。|一起去吧。
また|また|mata|再、又|adv|また明日。|明天見。
でも|でも|demo|可是|conj|でも、行きたい。|可是我想去。
そして|そして|soshite|然後|conj|そして、帰った。|然後就回家了。
それから|それから|sorekara|接著|conj|それから、寝た。|接著就睡了。
だから|だから|dakara|所以|conj|雨だから行かない。|因為下雨不去。
じゃあ|じゃあ|jaa|那麼|conj|じゃあ、行こう。|那麼走吧。
ください|ください|kudasai|請給我|exp|これをください。|請給我這個。
#n4
始まる|はじまる|hajimaru|開始|v5|授業が始まる。|課開始了。
終わる|おわる|owaru|結束|v5|仕事が終わる。|工作結束了。
開く|あく|aku|開（自動）|v5|店が九時に開く。|店九點開門。
閉まる|しまる|shimaru|關（自動）|v5|ドアが閉まる。|門關上了。
運転|うんてん|unten|駕駛|vs|車を運転する。|開車。
掃除|そうじ|souji|打掃|vs|部屋を掃除する。|打掃房間。
洗濯|せんたく|sentaku|洗衣服|vs|毎日洗濯する。|每天洗衣服。
練習|れんしゅう|renshuu|練習|vs|ピアノを練習する。|練習鋼琴。
説明|せつめい|setsumei|說明|vs|先生が説明する。|老師說明。
心配|しんぱい|shinpai|擔心|vs|母が心配する。|媽媽很擔心。
質問|しつもん|shitsumon|提問|vs|先生に質問する。|向老師提問。
予約|よやく|yoyaku|預約|vs|席を予約する。|預約座位。
準備|じゅんび|junbi|準備|vs|晩ご飯を準備する。|準備晚餐。
笑う|わらう|warau|笑|v5|みんなが笑う。|大家都在笑。
泣く|なく|naku|哭|v5|赤ちゃんが泣く。|寶寶在哭。
飛ぶ|とぶ|tobu|飛|v5|鳥が空を飛ぶ。|鳥在天上飛。
登る|のぼる|noboru|攀登|v5|山に登る。|爬山。
曲がる|まがる|magaru|轉彎|v5|右に曲がる。|向右轉。
渡る|わたる|wataru|越過|v5|橋を渡る。|過橋。
止まる|とまる|tomaru|停住|v5|車が止まる。|車停了。
止める|とめる|tomeru|使停止|v1|車を止める。|把車停下。
変わる|かわる|kawaru|改變|v5|天気が変わる。|天氣變了。
集まる|あつまる|atsumaru|聚集|v5|人が集まる。|人們聚集起來。
決める|きめる|kimeru|決定|v1|日を決める。|決定日期。
考える|かんがえる|kangaeru|思考|v1|よく考える。|仔細想想。
答える|こたえる|kotaeru|回答|v1|質問に答える。|回答問題。
迷う|まよう|mayou|迷路|v5|道に迷う。|迷路了。
間に合う|まにあう|maniau|來得及|v5|電車に間に合う。|趕上電車。
着く|つく|tsuku|抵達|v5|駅に着く。|到達車站。
出かける|でかける|dekakeru|外出|v1|朝、出かける。|早上出門。
見える|みえる|mieru|看得見|v1|山が見える。|看得到山。
聞こえる|きこえる|kikoeru|聽得見|v1|音楽が聞こえる。|聽得到音樂。
伝える|つたえる|tsutaeru|轉告|v1|先生に伝える。|轉告老師。
調べる|しらべる|shiraberu|調查|v1|辞書で調べる。|用字典查。
運ぶ|はこぶ|hakobu|搬運|v5|荷物を運ぶ。|搬行李。
拾う|ひろう|hirou|撿起|v5|財布を拾う。|撿到錢包。
捨てる|すてる|suteru|丟棄|v1|ごみを捨てる。|丟垃圾。
治る|なおる|naoru|痊癒|v5|風邪が治る。|感冒好了。
払う|はらう|harau|支付|v5|お金を払う。|付錢。
続ける|つづける|tsuzukeru|繼續|v1|勉強を続ける。|繼續讀書。
比べる|くらべる|kuraberu|比較|v1|二つを比べる。|比較兩個。
選ぶ|えらぶ|erabu|選擇|v5|好きな色を選ぶ。|選喜歡的顏色。
動く|うごく|ugoku|移動|v5|機械が動く。|機器在運轉。
壊れる|こわれる|kowareru|壞掉|v1|時計が壊れた。|時鐘壞了。
落ちる|おちる|ochiru|掉落|v1|鍵が落ちた。|鑰匙掉了。
疲れる|つかれる|tsukareru|累|v1|今日は疲れた。|今天好累。
太る|ふとる|futoru|變胖|v5|食べると太る。|吃了會變胖。
痩せる|やせる|yaseru|變瘦|v1|運動して痩せる。|運動變瘦了。
生まれる|うまれる|umareru|出生|v1|台湾で生まれた。|我在台灣出生。
勝つ|かつ|katsu|贏|v5|試合に勝つ。|比賽贏了。
負ける|まける|makeru|輸|v1|試合に負ける。|比賽輸了。
建てる|たてる|tateru|建造|v1|家を建てる。|蓋房子。
喜ぶ|よろこぶ|yorokobu|歡喜|v5|母が喜ぶ。|媽媽很高興。
驚く|おどろく|odoroku|驚訝|v5|私は驚いた。|我嚇了一跳。
狭い|せまい|semai|狹窄|i|道が狭い。|路很窄。
低い|ひくい|hikui|低的|i|机が低い。|桌子很低。
弱い|よわい|yowai|弱的|i|体が弱い。|身體很弱。
暖かい|あたたかい|atatakai|溫暖|i|今日は暖かい。|今天很暖和。
涼しい|すずしい|suzushii|涼爽|i|朝は涼しい。|早上很涼爽。
汚い|きたない|kitanai|骯髒|i|手が汚い。|手很髒。
怖い|こわい|kowai|可怕|i|犬が怖い。|我怕狗。
うるさい|うるさい|urusai|吵鬧|i|隣がうるさい。|隔壁很吵。
眠い|ねむい|nemui|想睡|i|とても眠い。|我很想睡。
危ない|あぶない|abunai|危險|i|その道は危ない。|那條路很危險。
苦い|にがい|nigai|苦的|i|薬は苦い。|藥很苦。
嬉しい|うれしい|ureshii|高興|i|会えて嬉しい。|能見到你很高興。
悲しい|かなしい|kanashii|悲傷|i|悲しい映画を見た。|看了悲傷的電影。
寂しい|さびしい|sabishii|寂寞|i|一人は寂しい。|一個人很寂寞。
正しい|ただしい|tadashii|正確|i|答えは正しい。|答案是正確的。
詳しい|くわしい|kuwashii|詳細|i|説明が詳しい。|說明很詳細。
珍しい|めずらしい|mezurashii|稀奇|i|珍しい花を見た。|看到了稀有的花。
細い|ほそい|hosoi|細的|i|道が細い。|路很窄細。
太い|ふとい|futoi|粗的|i|この木は太い。|這棵樹很粗。
丈夫|じょうぶ|joubu|結實|na|この靴は丈夫だ。|這雙鞋很耐穿。
必要|ひつよう|hitsuyou|必要|na|お金が必要です。|需要錢。
安全|あんぜん|anzen|安全|na|この町は安全だ。|這城鎮很安全。
特別|とくべつ|tokubetsu|特別|na|特別な日です。|是特別的日子。
自由|じゆう|jiyuu|自由|na|時間は自由です。|時間很自由。
十分|じゅうぶん|juubun|足夠|na|これで十分です。|這樣就夠了。
無理|むり|muri|不可能|na|それは無理です。|那是不可能的。
大変|たいへん|taihen|辛苦|na|仕事が大変だ。|工作很辛苦。
残念|ざんねん|zannen|可惜|na|それは残念です。|那真可惜。
立派|りっぱ|rippa|出色|na|立派な家です。|是氣派的房子。
真面目|まじめ|majime|認真|na|彼は真面目だ。|他很認真。
祖父|そふ|sofu|祖父|n|祖父は元気です。|祖父很健康。
祖母|そぼ|sobo|祖母|n|祖母は料理が上手。|祖母很會做菜。
親|おや|oya|父母親|n|親に電話する。|打電話給父母。
趣味|しゅみ|shumi|興趣|n|趣味は音楽です。|興趣是音樂。
意味|いみ|imi|意思|n|この言葉の意味は？|這個詞什麼意思？
言葉|ことば|kotoba|語言|n|新しい言葉を覚える。|記新的詞。
病気|びょうき|byouki|生病|n|病気で休んだ。|因病請假了。
試験|しけん|shiken|考試|n|来週は試験です。|下週有考試。
会議|かいぎ|kaigi|會議|n|会議は三時からだ。|會議三點開始。
運動|うんどう|undou|運動|n|毎朝運動する。|每天早上運動。
食事|しょくじ|shokuji|用餐|n|食事の時間です。|是用餐時間。
野球|やきゅう|yakyuu|棒球|n|野球を見に行く。|去看棒球。
旅館|りょかん|ryokan|旅館|n|旅館に泊まる。|住旅館。
地図|ちず|chizu|地圖|n|地図を見る。|看地圖。
季節|きせつ|kisetsu|季節|n|好きな季節は春。|喜歡的季節是春天。
事故|じこ|jiko|事故|n|事故があった。|發生了事故。
工場|こうじょう|koujou|工廠|n|兄は工場で働く。|哥哥在工廠工作。
空気|くうき|kuuki|空氣|n|山の空気はいい。|山上空氣很好。
雑誌|ざっし|zasshi|雜誌|n|雑誌を読む。|看雜誌。
荷物|にもつ|nimotsu|行李|n|荷物が重い。|行李很重。
約束|やくそく|yakusoku|約定|n|友達と約束した。|和朋友約好了。
返事|へんじ|henji|回覆|n|返事を書く。|寫回信。
例|れい|rei|例子|n|例を見せる。|舉個例子。
理由|りゆう|riyuu|理由|n|理由を聞く。|問理由。
場所|ばしょ|basho|地方|n|いい場所です。|是個好地方。
景色|けしき|keshiki|風景|n|景色がきれいだ。|風景很美。
自分|じぶん|jibun|自己|n|自分で作る。|自己做。
台所|だいどころ|daidokoro|廚房|n|台所で料理する。|在廚房做菜。
玄関|げんかん|genkan|玄關|n|玄関で靴を脱ぐ。|在玄關脫鞋。
計画|けいかく|keikaku|計畫|n|旅行の計画を立てる。|擬定旅行計畫。
文化|ぶんか|bunka|文化|n|日本の文化が好き。|我喜歡日本文化。
社会|しゃかい|shakai|社會|n|社会の勉強をする。|學習社會科。
池|いけ|ike|池塘|n|池に魚がいる。|池裡有魚。
橋|はし|hashi|橋|n|橋の上を歩く。|走在橋上。
島|しま|shima|島|n|台湾は島です。|台灣是一座島。
港|みなと|minato|港口|n|港に船がいる。|港口有船。
村|むら|mura|村莊|n|小さい村に住む。|住在小村莊。
地震|じしん|jishin|地震|n|地震が起きた。|發生地震了。
船|ふね|fune|船|n|船で島に行く。|搭船去島上。
牛肉|ぎゅうにく|gyuuniku|牛肉|n|牛肉を焼く。|烤牛肉。
豚肉|ぶたにく|butaniku|豬肉|n|豚肉が好きです。|我喜歡豬肉。
ずっと|ずっと|zutto|一直|adv|ずっと待っている。|一直在等。
すぐ|すぐ|sugu|馬上|adv|すぐ行きます。|我馬上去。
きっと|きっと|kitto|一定|adv|きっと来るよ。|他一定會來。
必ず|かならず|kanarazu|務必|adv|必ず電話して。|請務必打電話。
特に|とくに|tokuni|特別是|adv|特に魚が好き。|特別喜歡魚。
たぶん|たぶん|tabun|大概|adv|たぶん雨だ。|大概會下雨。
やっと|やっと|yatto|終於|adv|やっと終わった。|終於結束了。
だんだん|だんだん|dandan|漸漸|adv|だんだん暑くなる。|漸漸變熱了。
もっと|もっと|motto|更加|adv|もっと食べて。|多吃一點。
ほとんど|ほとんど|hotondo|幾乎|adv|ほとんど分かった。|幾乎都懂了。
初めて|はじめて|hajimete|第一次|adv|初めて会った。|第一次見面。
急に|きゅうに|kyuuni|突然|adv|急に雨が降った。|突然下雨了。
例えば|たとえば|tatoeba|例如|conj|例えば、りんご。|例如蘋果。
本当に|ほんとうに|hontouni|真的|adv|本当に楽しい。|真的很開心。
"""

def parse_words(text):
    """The list above -> ([card dict], problems)."""
    out, bad, level = [], [], ""
    for ln in text.strip().splitlines():
        ln = ln.strip()
        if ln.startswith("#"):
            level = ln[1:]
            continue
        p = ln.split("|")
        if len(p) != 7 or not all(x.strip() for x in p) or p[4] not in POS or level not in ("n5", "n4"):
            bad.append(ln)
            continue
        out.append({"id": level[1] + ":" + p[0], "kind": "vocab", "word": p[0], "reading": p[1], "rom": p[2],
                    "mean": p[3], "pos": p[4], "ex": p[5], "exz": p[6], "deck": level})
    return out, bad

VOCAB, VOCAB_PROBLEMS = parse_words(WORD_TEXT)

def build_cards():
    cards = []
    for script, deck in (("h", "hiragana"), ("k", "katakana")):
        for u in kana_units():
            k = to_kata(u) if script == "k" else u
            other = u if script == "k" else to_kata(u)
            cards.append({"id": script + ":" + k, "kind": "kana", "word": k, "reading": k,
                          "rom": KANA_ALIAS.get(u, KANA_ROM[u]).upper(), "mean": "", "pos": "kana", "ex": "", "exz": "",
                          "deck": deck, "partner": other})
    return cards + VOCAB

CARDS = build_cards()
BY_ID = {c["id"]: c for c in CARDS}
POOLS = {"hiragana": [c["id"] for c in CARDS if c["deck"] == "hiragana"],
         "katakana": [c["id"] for c in CARDS if c["deck"] == "katakana"],
         "n5": [c["id"] for c in CARDS if c["deck"] == "n5"], "n4": [c["id"] for c in CARDS if c["deck"] == "n4"]}
POOLS["kana"] = POOLS["hiragana"] + POOLS["katakana"]
POOLS["all"] = POOLS["kana"] + POOLS["n5"] + POOLS["n4"]
RANK = {cid: i for i, cid in enumerate(POOLS["all"])}

def pool(deck):
    return POOLS[deck]

def card_label(c):
    """The footer caption of a card's front: its deck and what kind of word it is."""
    if c["kind"] == "kana":
        return DECK_NAME[c["deck"]]
    return "%s - %s" % (DECK_NAME[c["deck"]], POS[c["pos"]])

# ---------------------------------------------------------------- Leitner boxes and the saved state
def iso(day):
    return datetime.date.fromordinal(day).isoformat()

def ordinal(text):
    try:
        return datetime.date.fromisoformat(text).toordinal() if isinstance(text, str) and len(text) == 10 else 0
    except ValueError:
        return 0

def grade(card, knew, today):
    """Leitner: a card you knew moves up a box and comes back after that box's interval; one you did not goes back
    to box 0 and stays due today."""
    box = card[0]
    if knew:
        box = min(TOP_BOX, box + 1)
        return [box, today + INTERVALS[box - 1]]
    return [0, today]

def clean(d):
    """Saved data -> a complete, sane state; anything unknown or out of range is dropped."""
    d = d if isinstance(d, dict) else {}
    cards = {}
    raw = d.get("cards") if isinstance(d.get("cards"), dict) else {}
    for k, c in raw.items():
        if k in BY_ID and isinstance(c, list) and len(c) == 2 and all(type(v) is int for v in c) \
                and 0 <= c[0] <= TOP_BOX and 700000 < c[1] < 800000:
            cards[k] = list(c)
    day = d.get("day") if ordinal(d.get("day")) else ""
    new = [k for k in d.get("new", []) if isinstance(k, str) and k in cards][:max(PER_DAY)] \
        if day and isinstance(d.get("new"), list) else []
    active = sorted(set(k for k in d.get("active", []) if ordinal(k)))[-KEEP_DAYS:] if isinstance(d.get("active"), list) \
        else []
    done = d.get("done") if type(d.get("done")) is int and d.get("done") >= 0 and day else 0
    deck = d.get("deck") if d.get("deck") in DECKS else ""
    pd = d.get("pd") if type(d.get("pd")) is int and d.get("pd") in PER_DAY else 0
    return {"cards": cards, "day": day, "new": new, "active": active, "done": done, "deck": deck, "pd": pd}

DEFAULTS = clean({})

# ---------------------------------------------------------------- Japanese and Chinese text (the same approach as the news app)
PUNCT = "，。、！？：；）」"
JP_FACES = ("Yu Gothic UI", "Meiryo", "MS Gothic", "Microsoft JhengHei")   # kana and kanji, in this order of preference
ZH_FACES = ("Microsoft JhengHei", "Microsoft YaHei", "MingLiU")             # Traditional Chinese forms

def wrap_px(measure, text, width, maxlines):
    """Break text into lines of at most `width` pixels: Japanese and Chinese between any two characters (never before a
    punctuation mark), other text at spaces. More than `maxlines` lines: the rest is left out."""
    toks, word = [], ""
    for ch in text:
        if ch == " " or ord(ch) > 0x2E7F:
            if word:
                toks.append(word); word = ""
            toks.append(ch)
        else:
            word += ch
    if word:
        toks.append(word)
    lines, cur = [], ""
    for tk in toks:
        if tk == " ":
            cur += " " if cur else ""
        elif cur.strip() and measure(cur + tk) > width:
            if tk in PUNCT and len(cur.rstrip()) > 1:         # take the last character down with the mark
                lines.append(cur.rstrip()[:-1]); cur = cur.rstrip()[-1] + tk
            else:
                lines.append(cur.rstrip()); cur = tk
        else:
            cur += tk
    if cur.strip():
        lines.append(cur.rstrip())
    return lines[:maxlines]

def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; the first of `faces` that is installed and has the `probe` glyphs is
    used, and any failure leaves the app without Japanese."""
    WB, HB = 256, 72
    def __init__(self, faces, probe):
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
                              ("GetTextFaceW", ctypes.c_int, [wt.HDC, ctypes.c_int, wt.LPWSTR]),
                              ("GetGlyphIndicesW", wt.DWORD, [wt.HDC, wt.LPCWSTR, ctypes.c_int, ctypes.POINTER(wt.WORD),
                                                              wt.DWORD])):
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
        verdicts = [(self._check(face, probe), face) for face in faces]
        # a face that is certainly good, else one nothing could be said about; a face known to lack glyphs is not used
        picked = next((f for v, f in verdicts if v is True), None) or next((f for v, f in verdicts if v is None), None)
        if picked is None:
            raise OSError("no usable Japanese font")
        self.face = picked
    def _check(self, face, probe):
        """True: the font is installed and has every probe glyph. False: it is not, or lacks one. None: unknown."""
        try:
            self.g.SelectObject(self.dc, self.g.CreateFontW(-16, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, face))
            name = ctypes.create_unicode_buffer(64)
            self.g.GetTextFaceW(self.dc, 64, name)
            if name.value.lower() != face.lower():            # GDI substituted another font
                return False
            idx = (wt.WORD * len(probe))()
            if self.g.GetGlyphIndicesW(self.dc, probe, len(probe), idx, 1) == 0xFFFFFFFF:
                return None
            return all(v != 0xFFFF for v in idx)
        except Exception:
            return None
    def _use(self, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4): grey edges, no colour fringes
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, self.face)
        self.g.SelectObject(self.dc, self.fonts[px])
    def width(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows).
    A size missing from the table is measured as full-width (Japanese) or half-width characters."""
    def __init__(self, table):
        self.t, self.missing = table, set()
    def width(self, s, px):
        g = self.t.get(str(px), {})
        return sum(g[ch][0] if ch in g else px if ord(ch) > 0x2E7F else px // 2 for ch in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for ch in s:
            if ch not in g and ch != " ":
                self.missing.add((px, ch))
            adv, rr = g.get(ch, (px if ord(ch) > 0x2E7F else px // 2, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_engines():
    """{"jp": text, "zh": text} drawn by GDI, or both None when there is no usable font (not Windows, GDI refused)."""
    jp = zh = None
    try:
        zh = GdiText(ZH_FACES, "電腦")
    except Exception:
        zh = None
    try:
        jp = GdiText(JP_FACES, "あア漢字")
    except Exception:
        jp = zh
    return {"jp": jp, "zh": zh or jp}

def trim(rows):
    """Rows of a raster without the blank ones above and below the ink."""
    blank = "0" * (len(rows[0]) if rows else 0)
    top, end = 0, len(rows)
    while top < end and rows[top] == blank:
        top += 1
    while end > top and rows[end - 1] == blank:
        end -= 1
    return tuple(rows[top:end])

class Fonts:
    """Japanese ("jp") and Chinese ("zh") text for snapshots: rasters (width, rows of coverage digits) from GDI on
    Windows or from a glyph table (previews), cached. Given no text object it builds GDI lazily, once; any failure
    turns Japanese off for good (ok() is then False and the cards show romaji)."""
    def __init__(self, text=None, ready=False):
        self.eng = {"jp": text, "zh": text}
        self.ready = text is not None or ready
        self.cache, self.fits = {}, {}
    def ok(self):
        if not self.ready:
            self.ready = True
            self.eng = windows_engines()
        return self.eng["jp"] is not None
    def _drop(self):
        self.eng = {"jp": None, "zh": None}
    def width(self, kind, s, px):
        try:
            return int((self.eng.get(kind) or self.eng["jp"]).width(s, px))
        except Exception:
            self._drop()
            return len(s) * px
    def raster(self, kind, s, px):
        key = (kind, s, px)
        if key not in self.cache:
            if len(self.cache) > 600:
                self.cache.clear(); self.fits.clear()
            try:
                w, rows = (self.eng.get(kind) or self.eng["jp"]).raster(s, px)
            except Exception:
                self._drop()
                return None
            self.cache[key] = (w, trim(rows))
        return self.cache[key]

def fit_text(fonts, kind, text, width, height, sizes, maxlines=1, gap=2, strict=False):
    """The text as lines of rasters at the largest of `sizes` (largest first) where it needs at most `maxlines` lines
    of `width` pixels and they fit `height` pixels. Nothing fits: the smallest size with the text cut (None if strict).
    None also when the font failed."""
    key = (kind, text, width, height, sizes, maxlines, gap, strict)
    if key not in fonts.fits:
        chosen = None
        for px in sizes:
            lines = wrap_px(lambda t: fonts.width(kind, t, px), text, width, maxlines + 1)
            if len(lines) <= maxlines and len(lines) * px + gap * (len(lines) - 1) <= height:
                chosen = (px, lines)
                break
        if chosen is None and not strict:
            px = sizes[-1]
            chosen = (px, wrap_px(lambda t: fonts.width(kind, t, px), text, width, maxlines))
        rs = tuple(fonts.raster(kind, ln, chosen[0]) for ln in chosen[1]) if chosen else ()
        fonts.fits[key] = rs if rs and None not in rs else None
    return fonts.fits[key]

def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y, clipped to the safe area."""
    x = int(x)
    for dy, row in enumerate(r[1]):
        for dx, ch in enumerate(row):
            if ch != "0" and X0 <= x + dx <= X1:
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

def cblit(cv, r, cx, y, color):
    blit(cv, r, int(cx - r[0] / 2.0 + 0.5), y, color)

# ---------------------------------------------------------------- what a card looks like
# A face is a column of items drawn from the top of the card area, or centred in it:
#   ("r", lines of rasters, colour, gap above, 0)  or  ("t", text in the kit typeface, colour, gap above, size)
COLORS = {"w": LABEL, "a": ACCENT, "d": LABEL2, "f": GRAY2, "g": SYS_GREEN, "o": SYS_ORANGE}
BIG1 = (48, 44, 40, 36, 32, 28, 24, 20)                 # one line, as large as fits
BIG2 = (26, 24, 22, 20, 18, 16, 14, 13, 12, 11)         # a long text over up to three lines
SMALL_JP = (12, 11)
EXAMPLE_PX = (11, 10)

def card_mode(c, direction, ok):
    """How a card is asked: jp (word, recall reading and meaning), zh (meaning, recall the word), rd (kanji, recall the
    reading), kf (kana, recall romaji), kr (romaji, recall the kana), lt (no Japanese font: romaji only)."""
    if not ok:
        return "lt"
    if c["kind"] == "kana":
        return "kr" if direction == "zh2jp" else "kf"
    if direction == "zh2jp":
        return "zh"
    if direction == "read" and c["word"] != c["reading"]:
        return "rd"
    return "jp"

def big_jp(fonts, text, height=60):
    return fit_text(fonts, "jp", text, WIDE, height, BIG1, 1, 2, True) or fit_text(fonts, "jp", text, WIDE, height, BIG2, 3, 3)

def card_face(fonts, c, mode, shown):
    """(alignment, items) of a card, or None when the font failed while drawing it."""
    def jp(text, h, sizes, col, gap, ml=1):
        r = fit_text(fonts, "jp", text, WIDE, h, sizes, ml)
        return None if r is None else ("r", r, col, gap, 0)
    def zh(text, h, sizes, col, gap):
        r = fit_text(fonts, "zh", text, WIDE, h, sizes, 1)
        return None if r is None else ("r", r, col, gap, 0)
    def tt(text, size, col, gap):
        return ("t", text, col, gap, size)
    rom = c["rom"].upper()
    rsize = fit_size(rom, WIDE, (8, 7))
    if mode == "lt":
        items = [tt(rom, fit_size(rom, WIDE, (24, 20, 16, 14, 12, 10), 0.17), "w", 0), tt(POS[c["pos"]], 8, "d", 6)]
        if shown:
            items.append(tt("NO JAPANESE FONT", 7, "d", 6))
        return "mid", items
    big = None
    if mode in ("jp", "rd", "kf") and not shown:
        big = big_jp(fonts, c["word"])
        return ("mid", [("r", big, "w", 0, 0)]) if big else None
    if mode == "zh" and not shown:
        m = zh(c["mean"], 24, (24, 22, 20, 18, 16, 14, 13), "w", 0)
        return ("mid", [m, tt(POS[c["pos"]], 8, "d", 8)]) if m else None
    if mode == "kr" and not shown:
        return "mid", [tt(rom, fit_size(rom, WIDE, (40, 36, 32, 28, 24), 0.17), "a", 0)]
    if mode == "jp":
        items = [jp(c["reading"], 12, SMALL_JP, "a", 0), tt(rom, rsize, "d", 1), zh(c["mean"], 12, SMALL_JP, "w", 2),
                 jp(c["ex"], 12, EXAMPLE_PX, "d", 3), zh(c["exz"], 12, EXAMPLE_PX, "d", 1)]
    elif mode == "zh":
        items = [jp(c["word"], 22, BIG2[1:], "w", 0, 2)]
        if c["reading"] != c["word"]:
            items.append(jp(c["reading"], 12, (12, 11), "a", 2))
        items += [tt(rom, rsize, "d", 2), jp(c["ex"], 12, EXAMPLE_PX, "d", 3)]
    elif mode == "rd":
        items = [jp(c["reading"], 22, BIG2[1:], "a", 0, 2), tt(rom, rsize, "d", 3), zh(c["mean"], 12, SMALL_JP, "w", 3),
                 jp(c["ex"], 12, EXAMPLE_PX, "d", 3)]
    elif mode == "kf":
        other = "KATAKANA" if c["deck"] == "hiragana" else "HIRAGANA"
        items = [tt(rom, fit_size(rom, WIDE, (28, 24, 20), 0.17), "a", 0),
                 jp(c["partner"], 18, (16, 14, 13, 12), "w", 6), tt(other, 7, "d", 3)]
    else:                                                      # kr, answer: the kana and its other script
        items = [("r", fit_text(fonts, "jp", c["word"], WIDE, 40, BIG1, 1, 2), "w", 0, 0),
                 jp(c["partner"], 18, (16, 14, 13, 12), "d", 6)]
    return None if None in items or (items[0][0] == "r" and items[0][1] is None) else ("top", items)

def item_height(it):
    return sum(len(r[1]) for r in it[1]) + 2 * (len(it[1]) - 1) if it[0] == "r" else it[4]

def stack_height(items):
    return sum(item_height(it) + (it[3] if i else 0) for i, it in enumerate(items))

def render_stack(cv, items, align):
    total = stack_height(items)
    y = AREA_TOP + (max(0, (AREA_H - total) // 2) if align == "mid" else 0)
    for i, it in enumerate(items):
        if i:
            y += it[3]
        col = COLORS[it[2]]
        if it[0] == "r":
            for line in it[1]:
                cblit(cv, line, CX, y, col)
                y += len(line[1]) + 2
            y -= 2
        else:
            csmooth(cv, it[1], y, it[4], col, 0.17 if it[4] >= 14 else 0.15)
            y += it[4]

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, today=datetime.date.today, mono=time.monotonic, fonts=None, options=None, persist=True, saved=None):
        self.today, self.mono, self.persist = today, mono, persist
        self.options = options or ((lambda: load_options(OPT_DEFAULTS)) if persist else (lambda: dict(OPT_DEFAULTS)))
        try:
            raw = saved if saved is not None else load_settings(DEFAULTS) if persist else DEFAULTS
            self.d = clean(json.loads(json.dumps(raw)))
        except Exception:
            self.d = clean({})
        self.fonts = fonts or Fonts()
        self.deck, self.direction, self.per_day, self.opt_at = "hiragana", "jp2zh", 5, -1e9
        self.view, self.queue, self.shown, self.faces = "card", [], False, {}
        self.t_script, self.t_page, self.t_cur = "h", 0, 0
        self.note, self.note_until = "", 0.0
        m = mono()
        self.key_at, self.hint_until = m, m + 8
        self._opts()
        self._day()
    def start(self): pass
    def stop(self):
        self._save()
    def _save(self):
        if self.persist:
            save_settings(self.d)
    def _opts(self):
        m = self.mono()
        if m < self.opt_at:
            return
        self.opt_at = m + OPT_S
        try:
            o = self.options()
            o = o if isinstance(o, dict) else {}
        except Exception:
            o = {}
        deck = o.get("deck") if o.get("deck") in DECKS else OPT_DEFAULTS["deck"]
        if deck != self.deck:
            self.t_script, self.t_page, self.t_cur = ("k" if deck == "katakana" else "h"), 0, 0
        self.deck = deck
        self.direction = o.get("direction") if o.get("direction") in DIRECTIONS else OPT_DEFAULTS["direction"]
        n = o.get("per_day")
        self.per_day = int(n) if type(n) in (int, float) and int(n) in PER_DAY else OPT_DEFAULTS["per_day"]
    # ---- days and today's cards
    def _day(self):
        """Today's ordinal. A new day, or a new deck or number of new cards, picks today's new cards."""
        t = self.today().toordinal()
        d = self.d
        if d["day"] != iso(t) or d["deck"] != self.deck or d["pd"] != self.per_day:
            self._pick(t)
        return t
    def _pick(self, t):
        """The new cards of today: those already picked today that are in this deck, then the next cards of the deck not
        learnt yet, or, once the whole deck is learnt, its weakest cards again."""
        d = self.d
        ids = pool(self.deck)
        inside = set(ids)
        keep = [k for k in d["new"] if k in inside][:self.per_day] if d["day"] == iso(t) else []
        fresh = keep + [k for k in ids if k not in d["cards"] and k not in keep][:self.per_day - len(keep)]
        if len(fresh) < self.per_day:
            old = sorted((d["cards"][k][0], d["cards"][k][1], k) for k in ids if k in d["cards"] and k not in fresh)
            fresh += [k for _, _, k in old][:self.per_day - len(fresh)]
        for k in fresh:
            if k not in d["cards"]:
                d["cards"][k] = [0, t]
            else:
                d["cards"][k][1] = min(d["cards"][k][1], t)
        if d["day"] != iso(t):
            d["done"] = 0
        d.update(day=iso(t), new=fresh, deck=self.deck, pd=self.per_day)
        self.shown = False
        self._rebuild(t)
        self._save()
    def _rebuild(self, t):
        """The cards to ask today (of the chosen deck), the longest overdue first, then the weakest."""
        new = self.d["new"]
        cards = self.d["cards"]
        rank = lambda k: new.index(k) if k in new else len(new) + RANK.get(k, 0)
        self.queue = sorted((k for k in pool(self.deck) if k in cards and cards[k][1] <= t),
                            key=lambda k: (cards[k][1], cards[k][0], rank(k)))
    def streak(self, t):
        days, k = set(self.d["active"]), 0
        start = t if iso(t) in days else t - 1
        while iso(start - k) in days and k < KEEP_DAYS:
            k += 1
        return k
    # ---- keys
    def _tell(self, text):
        self.note, self.note_until = text, self.mono() + 2.5
    def _answer(self, t, knew):
        k = self.queue.pop(0)
        d = self.d
        d["cards"][k] = grade(d["cards"].get(k, [0, t]), knew, t)
        if not knew:
            self.queue.append(k)                               # it comes round again in this session
        d["done"] += 1
        if iso(t) not in d["active"]:
            d["active"] = sorted(d["active"] + [iso(t)])[-KEEP_DAYS:]
        self.shown = False
        self._tell(("GOT IT - NEXT IN %dD" % INTERVALS[d["cards"][k][0] - 1]) if knew else "AGAIN LATER TODAY")
        if not self.queue:
            self._tell("ALL DONE FOR TODAY!")
        self._save()
    def _go(self, view):
        self.view, self.shown = view, False
        if view == "card":
            self._rebuild(self.today().toordinal())
        if view == "table":
            self.t_cur = min(self.t_cur, len(table_cells(self.t_script, self.t_page)) - 1)
    def _step(self, n):
        self._go(VIEWS[(VIEWS.index(self.view) + n) % len(VIEWS)])
    def on_key(self, key):
        self._opts()
        t = self._day()
        m = self.mono()
        self.key_at, self.hint_until = m, m + HINT_S
        v = self.view
        if key == "F8":
            self._step(1)
        elif key == "F7":
            self._step(-1)
        elif v == "card":
            if self.queue and self.shown and key in ("F10", "F11"):
                self._answer(t, key == "F10")
            elif key == "F9":
                if not self.queue:
                    self._go("stats")
                elif not self.shown:
                    self.shown = True
                else:
                    self._tell("KNEW IT? INS+> OR INS+<")
            elif self.queue:
                self._tell("%s TO SHOW THE ANSWER" % ins_label("F9", INS_KEYS))
        elif v == "stats":
            if key == "F9":
                self._go("card")
            else:
                self._step(1 if key == "F10" else -1)
        else:                                                   # the kana table
            n = len(table_cells(self.t_script, self.t_page))
            if key == "F9":
                self.t_page, self.t_cur = (self.t_page + 1) % len(PAGES), 0
                if self.t_page == 0:
                    self.t_script = "k" if self.t_script == "h" else "h"
            else:
                self.t_cur = (self.t_cur + (1 if key == "F10" else -1)) % n
    # ---- the picture's data
    def _card(self):
        k = self.queue[0]
        c = BY_ID[k]
        ok = self.fonts.ok()
        mode = card_mode(c, self.direction, ok)
        key = (k, mode, self.shown, ok)
        face = self.faces.get(key)
        if face is None:
            face = card_face(self.fonts, c, mode, self.shown)
            if face is None:                                   # the font failed while drawing: romaji instead
                face = card_face(self.fonts, c, "lt", self.shown)
            if len(self.faces) > 60:
                self.faces.clear()
            self.faces[key] = face
        box = self.d["cards"][k][0]
        title = "NEW" if k in self.d["new"] else "REVIEW"
        if self.shown:                                         # the answer: where the card is in the boxes, no footer
            title, cap = ("BOX %d OF %d" % (box, TOP_BOX) if box else "LEARNING"), ""
        else:
            cap = card_label(c)
        return dict(left=len(self.queue), shown=self.shown, align=face[0], items=tuple(face[1]), caption=cap, title=title)
    def snapshot(self):
        self._opts()
        t = self._day()
        m = self.mono()
        if self.view != "card" and m - self.key_at > IDLE_S:
            self._go("card")
        d = self.d
        base = dict(view=self.view, hint=m < self.hint_until, note=self.note if m < self.note_until else "")
        if self.view == "card":
            if self.queue:
                base.update(self._card())
            else:
                mine = set(pool(self.deck))
                nxt = sorted(c[1] for k, c in d["cards"].items() if c[1] > t and k in mine)
                base.update(left=0, done=d["done"], next=(nxt[0] - t) if nxt else 0)
        elif self.view == "stats":
            ids = [k for k in pool(self.deck) if k in d["cards"]]
            boxes = [0] * (TOP_BOX + 1)
            for k in ids:
                boxes[d["cards"][k][0]] += 1
            base.update(learned=len(ids), total=len(pool(self.deck)), due=sum(1 for k in ids if d["cards"][k][1] <= t),
                        streak=self.streak(t), boxes=boxes, deck=DECK_SHORT[self.deck])
        else:
            px = 10 if self.t_page < 2 else 11
            cells = tuple((c, r, rom, self.fonts.raster("jp", kana, px) if self.fonts.ok() else None)
                          for c, r, kana, rom in table_cells(self.t_script, self.t_page))
            base.update(script=self.t_script, page=self.t_page, cur=self.t_cur, cells=cells)
        return base

# ---------------------------------------------------------------- drawing
def hint_line(s):
    v = s["view"]
    if v == "card" and s["left"] and s["shown"]:
        return "%s KNEW  %s AGAIN" % (ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS))
    if v == "card" and s["left"]:
        return "%s SHOW  %s STATS" % (ins_label("F9", INS_KEYS), ins_label("F8", INS_KEYS))
    if v == "card":
        return "%s STATS  %s VIEW" % (ins_label("F9", INS_KEYS), ins_label("F8", INS_KEYS))
    if v == "stats":
        return "%s CARD  %s TABLE" % (ins_label("F9", INS_KEYS), ins_label("F8", INS_KEYS))
    return "%s PAGE  %s PICK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

def bottom(cv, s, caption="", color=GRAY2):
    if s["note"]:
        footer(cv, s["note"], LABEL)
    elif s["hint"]:
        footer(cv, hint_line(s))
    elif caption:
        footer(cv, caption, color)

def render_card(cv, s):
    if not s["left"]:
        header(cv, "DONE", ACCENT, "")
        cv.ring(CX, 33.0, 13.0, 3.0, SYS_GREEN)
        cv.polyline([(CX - 6, 33.5), (CX - 1.5, 38.0), (CX + 6.5, 28.5)], 2.6, SYS_GREEN)
        csmooth(cv, "ALL DONE TODAY", 52, 8, LABEL, 0.17)
        sub = ("NEXT REVIEW IN %d DAY%s" % (s["next"], "" if s["next"] == 1 else "S")) if s["next"] else "NOTHING TO REVIEW"
        csmooth(cv, sub, 64, 7, LABEL2, 0.15)
        bottom(cv, s, "%d ANSWERS TODAY" % s["done"] if s["done"] else "")
        return
    header(cv, s["title"], ACCENT, "%d LEFT" % s["left"])
    render_stack(cv, s["items"], s["align"])
    bottom(cv, s, s["caption"], GRAY2)

def render_stats(cv, s):
    header(cv, "STATS", ACCENT, "%s/%d" % (s["deck"], s["total"]))
    cols = ((s["learned"], "LEARNED", LABEL), (s["due"], "DUE", SYS_ORANGE if s["due"] else SYS_GREEN),
            (s["streak"], "STREAK", SYS_YELLOW if s["streak"] else LABEL2))
    for i, (n, label, col) in enumerate(cols):
        cx = L + 19 + i * 39
        csmooth(cv, str(n), 14, fit_size(str(n), 37, (16, 14, 12), 0.17), col, 0.17, cx)
        csmooth(cv, label, 34, 7, LABEL2, 0.15, cx)
    top, base = 47, 66
    most = float(max(1, max(s["boxes"])))
    for i, n in enumerate(s["boxes"]):                          # box 0 (learning) to box 5 (16 days)
        x, bw = L + 2 + i * 19, 13
        h = int((base - top) * n / most + 0.5)
        col = SYS_GREEN if i == TOP_BOX else ACCENT if i else SYS_ORANGE
        if n:
            cv.rrect(x, base - max(h, 3), bw, max(h, 3), 2.5, col)
        else:
            cv.rrect(x, base - 2, bw, 2, 1.0, GRAY5)
        csmooth(cv, "NEW" if i == 0 else "%dD" % INTERVALS[i - 1], 69, 7, GRAY2, 0.15, x + bw / 2.0)
    bottom(cv, s)

def render_table(cv, s):
    page, cur, cells = s["page"], s["cur"], s["cells"]
    header(cv, "KATAKANA" if s["script"] == "k" else "HIRAGANA", ACCENT, PAGES[page])
    if page < 2:                                                # grids: kana only, romaji from the heads and the footer
        x0, cw, y0, rh = (29, 11, 22, 10) if page == 0 else (27, 22, 22, 10)
        for c, head in enumerate(BASIC_HEAD if page == 0 else VOICED_HEAD):
            csmooth(cv, head, 13, 7, GRAY2, 0.15, x0 + c * cw + cw / 2.0)
        for r, ch in enumerate(ROW_HEAD):
            csmooth(cv, ch, y0 + r * rh + 1, 7, GRAY2, 0.15, 24)
    else:                                                       # combined sounds: kana with its romaji below
        x0, cw, y0, rh = 23, 38, 14, 20
    for i, (c, r, rom, ras) in enumerate(cells):
        x, y = x0 + c * cw, y0 + r * rh
        if i == cur:
            cv.rrect(x, y - 1 if page > 1 else y, cw - 1, rh - 1, 3, GRAY3)
        ink = ACCENT if i == cur else LABEL
        if page < 2:
            if ras is not None:
                blit(cv, ras, x + (cw - ras[0]) // 2, y + (rh - len(ras[1])) // 2, ink)
        else:
            if ras is not None:
                blit(cv, ras, x + (cw - ras[0]) // 2, y, ink)
            csmooth(cv, rom, y + 12, 7, ACCENT if i == cur else LABEL2, 0.15, x + cw / 2.0)
    if page < 2 and all(cell[3] is None for cell in cells):     # no Japanese font: the grid cannot be drawn
        csmooth(cv, "NO JAPANESE FONT", 44, 7, GRAY1, 0.15)
    sel = cells[cur] if 0 <= cur < len(cells) else None
    bottom(cv, s, sel[2] if sel else "", ACCENT)

def render(s):
    cv = Canvas()
    {"card": render_card, "stats": render_stats, "table": render_table}[s["view"]](cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks
# glyphs of the Japanese in the previews (WenQuanYi Zen Hei, anti-aliased), so that they can show it without
# Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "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"
    "d9iMet1J4uXL/wIcBUX0"
)

def preview_text():
    try:
        return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    except (ValueError, zlib.error):
        return GlyphText({})

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

SAMPLE_DAY = datetime.date(2026, 12, 2)

def _app(opts=None, text="glyphs", saved=None, day=SAMPLE_DAY):
    """An app on a fake clock and a settable day; text: "glyphs" (the preview table), a text object or None (no Japanese)."""
    c, d, o = FakeClock(), [day], dict(OPT_DEFAULTS, **(opts or {}))
    fonts = Fonts(preview_text()) if text == "glyphs" else Fonts(text) if text is not None else Fonts(ready=True)
    a = App(today=lambda: d[0], mono=c, fonts=fonts, options=lambda: dict(o), persist=False,
            saved=saved if saved is not None else {})
    return a, c, d, o

def _history(t, deck="n5", n=40):
    """A learner of two weeks: cards of the deck in every box, some due today."""
    cards = {}
    for i, k in enumerate(pool(deck)[:n]):
        cards[k] = [i % (TOP_BOX + 1), t + (i % 4) - 1]
    return {"cards": cards, "day": iso(t - 1), "new": [], "active": [iso(t - k) for k in range(1, 13)], "done": 0}

def previews(text=None):
    text = text or preview_text()
    t = SAMPLE_DAY.toordinal()
    saved = _history(t)
    saved["cards"]["5:図書館"] = [2, t]
    a, c, _, _ = _app({"deck": "n5", "per_day": 5}, text, saved)
    a.queue = ["5:図書館"] + [k for k in a.queue if k != "5:図書館"]
    one = a.snapshot()                                          # the front, with the key hint
    a.on_key("F9")
    a.hint_until = 0
    two = a.snapshot()                                          # the answer
    a.on_key("F8"); a.on_key("F8")
    a.t_cur, a.hint_until = 11, 0                               # し
    three = a.snapshot()                                        # the kana table
    return [("1_front.png", one), ("2_answer.png", two), ("3_kana.png", three)]

class BoxText:
    """For the checks: every Japanese character a full box px wide and px high, anything else 7 px."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 7 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    t0 = SAMPLE_DAY.toordinal()
    # ---- the converter
    for k, v in (("がっこう", "gakkou"), ("しんぶん", "shinbun"), ("ほんや", "hon'ya"), ("きょう", "kyou"),
                 ("いっしょ", "issho"), ("ざっし", "zasshi"), ("まっちゃ", "matcha"), ("こーひー", "koohii"),
                 ("おおきい", "ookii"), ("じゃあ", "jaa"), ("コーヒー", "koohii"), ("こんにちは", "konnichiwa"),
                 ("きんようび", "kin'youbi"), ("みっつ", "mittsu"), ("ぢゃ", "ja"), ("おんな", "onna"), ("ん", "n")):
        check("romaji of " + k, romaji(k), v)
    for bad in ("っ", "あっ", "ー", "x", "んっ"):
        try:
            romaji(bad)
            check("romaji rejects " + bad, "accepted", "ValueError")
        except ValueError:
            pass
    check("katakana shift", (to_kata("あんがぢょ"), to_hira("アンガヂョ")), ("アンガヂョ", "あんがぢょ"))
    # ---- the kana
    units = kana_units()
    check("kana units: 46 + 25 + 33", (len(units), len(set(units))), (104, 104))
    check("every unit has a romaji", sorted(units), sorted(KANA_ROM))
    check("the table agrees with the converter", [u for u in units if romaji(u) != KANA_ROM[u]], [])
    check("only wo, di, du have an alias", sorted(KANA_ALIAS), sorted(["を", "ぢ", "づ"]))
    for dk in ("hiragana", "katakana"):
        ids = pool(dk)
        check(dk + " has 104 cards", len(ids), 104)
        check(dk + " romaji is unique", len({BY_ID[k]["rom"] for k in ids}), 104)
    check("katakana cards are the hiragana ones shifted", [to_hira(BY_ID[k]["word"]) for k in pool("katakana")],
          [BY_ID[k]["word"] for k in pool("hiragana")])
    check("katakana romaji equals hiragana romaji", [BY_ID[k]["rom"] for k in pool("katakana")],
          [BY_ID[k]["rom"] for k in pool("hiragana")])
    check("katakana cards are katakana", all("ァ" <= ch <= "ヶ" for k in pool("katakana") for ch in BY_ID[k]["word"]),
          True)
    check("the partner is the other script", [BY_ID[k]["partner"] for k in pool("hiragana")[:3]], ["ア", "イ", "ウ"])
    for sc in ("h", "k"):
        pages = [table_cells(sc, p) for p in range(len(PAGES))]
        shown = [cell[2] for page in pages for cell in page]
        check("table %s shows every kana once" % sc, sorted(shown), sorted(BY_ID[k]["word"] for k in pool(
            "hiragana" if sc == "h" else "katakana")))
        check("table %s sizes" % sc, [len(p) for p in pages], [46, 25, 9, 9, 9, 6])
        check("page 0 is a 5x10 grid", (max(c[0] for c in pages[0]), max(c[1] for c in pages[0])), (9, 4))
        check("cells do not overlap", [len({(c[0], c[1]) for c in p}) for p in pages], [len(p) for p in pages])
    # ---- the vocabulary
    check("the list parses", VOCAB_PROBLEMS, [])
    n5, n4 = pool("n5"), pool("n4")
    check("at least 300 N5 words and 100 N4 words", (len(n5) >= 300, len(n4) >= 100), (True, True))
    words = [c["word"] for c in VOCAB]
    check("words are unique", len(set(words)), len(words))
    check("ids are unique", len({c["id"] for c in CARDS}), len(CARDS))
    check("readings are kana", [c["word"] for c in VOCAB
                               if not all("ぁ" <= ch <= "ゖ" or ch == "ー" for ch in c["reading"])], [])
    check("romaji is the converted reading", [c["word"] for c in VOCAB if romaji(c["reading"]) != c["rom"]], [])
    drawable = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?")
    check("romaji uses what the typeface draws", [c["word"] for c in CARDS if set(c["rom"].upper()) - drawable], [])
    check("meanings are Chinese and short", [c["word"] for c in VOCAB if len(c["mean"]) > 6 or len(c["mean"]) < 1
                                            or any(ord(ch) < 0x2E80 for ch in c["mean"])], [])
    check("meanings are unique", len({c["mean"] for c in VOCAB}), len(VOCAB))
    check("examples are short Japanese", [c["word"] for c in VOCAB if not 3 <= len(c["ex"]) <= 10
                                          or any(ord(ch) < 0x2E80 for ch in c["ex"])], [])
    check("translations are short", [c["word"] for c in VOCAB if not 2 <= len(c["exz"]) <= 10
                                     or any(ord(ch) < 0x2E80 for ch in c["exz"])], [])
    check("examples are unique", len({c["ex"] for c in VOCAB}), len(VOCAB))
    check("every part of speech is named", [c["pos"] for c in CARDS if c["pos"] not in POS], [])
    check("verbs end in kana u", [c["word"] for c in VOCAB
                                 if c["pos"] in ("v1", "v5") and c["reading"][-1] not in "うくぐすつぬぶむる"], [])
    check("ichidan verbs end in eru or iru",
          [c["word"] for c in VOCAB if c["pos"] == "v1" and c["rom"][-3:] not in ("eru", "iru")], [])
    check("adjectives end in i", [c["word"] for c in VOCAB if c["pos"] == "i" and c["reading"][-1] != "い"], [])
    check("decks", {k: len(v) for k, v in POOLS.items()},
          {"hiragana": 104, "katakana": 104, "kana": 208, "n5": len(n5), "n4": len(n4),
           "all": 208 + len(n5) + len(n4)})
    check("the order covers every card", sorted(pool("all")), sorted(BY_ID))
    # ---- every card, every way of asking it, fits the card area
    check("wrap_px keeps punctuation off a line start", wrap_px(lambda s: len(s) * 10, "あいう、えお", 30, 5),
          ["あい", "う、え", "お"])
    boxes = Fonts(BoxText())
    big = []
    for c in CARDS:
        for direction in DIRECTIONS:
            for shown in (False, True):
                mode = card_mode(c, direction, True)
                face = card_face(boxes, c, mode, shown)
                if face is None:
                    big.append((c["id"], mode, shown, "no face")); continue
                align, items = face
                h = stack_height(items)
                wide = [it for it in items if (it[0] == "r" and any(r[0] > WIDE for r in it[1]))
                        or (it[0] == "t" and smooth_width(it[1], it[4]) > WIDE)]
                if h > AREA_H or wide:
                    big.append((c["id"], mode, shown, h))
    check("every face fits", big[:5], [])
    check("the five modes", {card_mode(BY_ID["5:食べる"], "jp2zh", True), card_mode(BY_ID["5:食べる"], "zh2jp", True),
                             card_mode(BY_ID["5:食べる"], "read", True), card_mode(BY_ID["5:これ"], "read", True),
                             card_mode(BY_ID["h:あ"], "read", True), card_mode(BY_ID["h:あ"], "zh2jp", True),
                             card_mode(BY_ID["h:あ"], "jp2zh", False)}, {"jp", "zh", "rd", "kf", "kr", "lt"})
    # ---- Leitner boxes
    check("knew: box up, 1/2/4/8/16 days", [grade([b, t0], True, t0) for b in range(6)],
          [[1, t0 + 1], [2, t0 + 2], [3, t0 + 4], [4, t0 + 8], [5, t0 + 16], [5, t0 + 16]])
    check("not yet: box 0, due today", grade([4, t0], False, t0), [0, t0])
    # ---- a first day with the hiragana deck
    a, c, d, o = _app({"per_day": 5}, BoxText())
    s = a.snapshot()
    first = pool("hiragana")[:5]
    check("day one: five new cards, in teaching order", (a.d["new"], a.queue, s["view"], s["left"], s["title"]),
          (first, first, "card", 5, "NEW"))
    check("new cards are due today in box 0", [a.d["cards"][k] for k in first], [[0, t0]] * 5)
    check("the front is the kana, drawn large", (s["shown"], s["align"], s["items"][0][1][0][1][0] == "f" * 48),
          (False, "mid", True))
    a.on_key("F10")
    check("no grading before the answer is shown", (a.queue[0], a.d["done"], bool(a.snapshot()["note"])), (first[0], 0, True))
    a.on_key("F9")
    s = a.snapshot()
    check("INS shows the answer: romaji and the other script", (s["shown"], s["items"][0][1], s["items"][1][0]),
          (True, "A", "r"))
    a.on_key("F9")
    s = a.snapshot()
    check("a second INS only reminds", (s["shown"], s["left"], bool(s["note"])), (True, 5, True))
    a.on_key("F10")
    check("knew: box 1, due tomorrow, next card", (a.d["cards"][first[0]], a.snapshot()["left"], a.snapshot()["shown"]),
          ([1, t0 + 1], 4, False))
    a.on_key("F9"); a.on_key("F11")
    check("not yet: box 0, asked again at the end", (a.d["cards"][first[1]], a.queue), ([0, t0], first[2:] + [first[1]]))
    for _ in range(4):
        a.on_key("F9"); a.on_key("F10")
    s = a.snapshot()
    check("all done", (s["view"], s["left"], s["next"], a.d["done"], a.d["active"]), ("card", 0, 1, 6, [iso(t0)]))
    check("the done screen is drawn", render(s) is not None, True)
    a.on_key("F9")
    s = a.snapshot()
    check("INS when done: stats", (s["view"], s["learned"], s["total"], s["due"], s["streak"], s["boxes"]),
          ("stats", 5, 104, 0, 1, [0, 5, 0, 0, 0, 0]))
    a.on_key("F9")
    check("INS on stats: back to the cards", a.snapshot()["view"], "card")
    # ---- views and the kana table
    a.on_key("F8")
    check("INS+UP: next view", a.snapshot()["view"], "stats")
    a.on_key("F8")
    s = a.snapshot()
    check("then the kana table, hiragana (deck), page 0", (s["view"], s["script"], s["page"], s["cur"], len(s["cells"])),
          ("table", "h", 0, 0, 46))
    a.on_key("F10"); a.on_key("F10"); a.on_key("F11")
    check("the selection moves", a.snapshot()["cur"], 1)
    a.on_key("F11"); a.on_key("F11")
    check("and wraps", a.snapshot()["cur"], 45)
    a.on_key("F9")
    s = a.snapshot()
    check("INS: next page", (s["page"], s["cur"], len(s["cells"])), (1, 0, 25))
    for _ in range(5):
        a.on_key("F9")
    s = a.snapshot()
    check("after the last page the other script", (s["script"], s["page"]), ("k", 0))
    a.on_key("F7")
    check("INS+DOWN: previous view", a.snapshot()["view"], "stats")
    a.on_key("F7"); a.on_key("F7")
    check("and round to the table", a.snapshot()["view"], "table")
    a.on_key("F8")
    check("next view wraps to the card", a.snapshot()["view"], "card")
    # ---- day rollover, streaks, saving
    saved = json.loads(json.dumps(a.d))
    d[0] = SAMPLE_DAY + datetime.timedelta(days=1)
    s = a.snapshot()
    check("next day: five more cards, yesterday's due", (a.d["new"], a.d["day"], a.d["done"], s["left"]),
          (pool("hiragana")[5:10], iso(t0 + 1), 0, 10))
    check("streak still counts yesterday", a.streak(t0 + 1), 1)
    a.on_key("F9"); a.on_key("F10")
    check("practising today extends it", a.streak(t0 + 1), 2)
    d[0] = SAMPLE_DAY + datetime.timedelta(days=4)
    a.snapshot()
    check("a missed day breaks it", a.streak(t0 + 4), 0)
    check("a missed day adds one day's cards, not more", len(a.d["cards"]), 15)
    b, cb, db, ob = _app({"per_day": 5}, BoxText(), saved)
    check("a saved state comes back as it was", (b.d["cards"], b.d["active"], b.d["new"]),
          (saved["cards"], saved["active"], saved["new"]))
    k1, k2, k3 = first[:3]
    broken = {"zzz": [1, t0], k1: [9, t0], k2: [2, "x"], k3: [2, t0]}
    check("broken saves are cleaned", clean({"cards": broken, "day": "2026-13-40", "active": ["no", iso(t0), 5], "done": -3,
                                             "deck": "x", "pd": 7, "new": [[1], k3]}),
          {"cards": {k3: [2, t0]}, "day": "", "new": [], "active": [iso(t0)], "done": 0, "deck": "", "pd": 0})
    check("a good day with junk in the list", clean({"cards": {k3: [2, t0]}, "day": iso(t0), "new": [[1], k3, 5]})["new"], [k3])
    check("nonsense is survived", (clean([1, 2])["cards"], clean({"cards": [1]})["cards"]), ({}, {}))
    # ---- options: decks, directions, new cards a day
    e, ce, de, oe = _app({"deck": "n5", "per_day": 10}, BoxText())
    check("n5 deck: ten words in the deck's order", (e.d["new"], {BY_ID[k]["deck"] for k in e.queue}),
          (pool("n5")[:10], {"n5"}))
    s = e.snapshot()
    check("jp to zh: the word is the front", s["align"], "mid")
    e.on_key("F9")
    s = e.snapshot()
    check("and the answer has reading, romaji, meaning and example", (len(s["items"]), s["align"]), (5, "top"))
    oe.update(direction="zh2jp")
    ce.t += OPT_S
    s = e.snapshot()
    check("zh to jp takes effect at once, the answer stays shown", (e.direction, s["shown"]), ("zh2jp", True))
    check("zh to jp answer shows the word first", s["items"][0][0], "r")
    oe.update(direction="read")
    ce.t += OPT_S
    e.snapshot()
    check("read mode", e.direction, "read")
    oe.update(deck="n4")
    ce.t += OPT_S
    s = e.snapshot()
    check("a new deck mid-day: its own new cards, its own queue",
          (e.deck, e.d["new"], {BY_ID[k]["deck"] for k in e.queue}), ("n4", pool("n4")[:10], {"n4"}))
    check("the n5 cards stay learnt", len([k for k in e.d["cards"] if k.startswith("5:")]), 10)
    oe.update(deck="n5", per_day=5)
    ce.t += OPT_S
    e.snapshot()
    check("back to n5: the next five cards, the old ten come back as reviews",
          (e.d["new"], e.per_day, len(e.queue)), (pool("n5")[10:15], 5, 15))
    oe.update(per_day=20)
    ce.t += OPT_S
    e.snapshot()
    check("more per day tops up and keeps the picked ones", (e.d["new"][:5], len(e.d["new"])), (pool("n5")[10:15], 20))
    oe.update(deck="nonsense", per_day=7, direction=3)
    ce.t += OPT_S
    e.snapshot()
    check("bad options fall back", (e.deck, e.per_day, e.direction), ("hiragana", 5, "jp2zh"))
    oe.update(per_day=10.0, deck="katakana")
    ce.t += OPT_S
    s = e.snapshot()
    check("a number from the form; katakana deck", (e.per_day, e.deck, e.t_script, {BY_ID[k]["deck"] for k in e.queue}),
          (10, "katakana", "k", {"katakana"}))
    oe.update(deck="kana", per_day=5)
    ce.t += OPT_S
    e.snapshot()
    check("kana deck is hiragana then katakana", pool("kana")[103:105], [pool("hiragana")[-1], pool("katakana")[0]])
    picked = list(e.d["new"])
    oe.update(deck="all")
    ce.t += OPT_S
    e.snapshot()
    check("a bigger deck keeps today's picks", e.d["new"], picked)
    check("all starts with the hiragana", pool("all")[:2], pool("hiragana")[:2])
    f, cf, df, of = _app({"deck": "hiragana", "per_day": 5}, BoxText(),
                         {"cards": {k: [3, t0 + 5] for k in pool("hiragana")}, "day": iso(t0 - 1)})
    check("a deck learnt through: the weakest come back", (len(f.d["new"]), len(f.d["cards"]), f.d["cards"][f.d["new"][0]]),
          (5, 104, [3, t0]))
    check("and they are the ones asked", sorted(f.queue), sorted(f.d["new"]))
    # ---- no Japanese font, a failing one
    g, cg, dg, og = _app({"deck": "n5"}, None)
    s = g.snapshot()
    check("without Japanese: romaji cards", (g.fonts.ok(), s["items"][0][0], s["items"][0][1]),
          (False, "t", BY_ID[pool("n5")[0]]["rom"].upper()))
    g.on_key("F9")
    render(g.snapshot())
    for v in ("F8", "F8"):
        g.on_key(v)
        render(g.snapshot())
    check("the table without a font shows romaji", all(cell[3] is None for cell in g.snapshot()["cells"]), True)
    g.on_key("F8")
    cg.t += IDLE_S + 1
    g.on_key("F8")
    cg.t += IDLE_S + 1
    check("idle: back to the card", g.snapshot()["view"], "card")
    class Broken:
        def width(self, s, px): raise OSError("gdi")
        def raster(self, s, px): raise OSError("gdi")
    h, ch, _, _ = _app({"deck": "n5"}, Broken())
    s = h.snapshot()
    check("a failing GDI is survived", (h.fonts.ok(), s["items"][0][0]), (False, "t"))
    check("windows_engines() off Windows", windows_engines()["jp"] is None or os.name == "nt", True)
    check("fit_text without a font", fit_text(Fonts(ready=True), "jp", "あ", 100, 50, BIG1), None)
    check("INS chords", ins_table(KEYS, INS_KEYS),
          {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F11", "INS+ENTER": "F10", "INS+BACKSPACE": "F11", "INS+UP": "F8",
           "INS+DOWN": "F7", "INS+1": "F9", "INS+2": "F10", "INS+3": "F11", "INS+ESC": "QUIT"})
    check("hints name INS", [ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11", "F8", "F7")],
          ["INS", "INS+>", "INS+<", "INS+UP", "INS+DN"])
    gl = preview_text()
    shots = previews(gl)
    check("three previews", [n for n, _ in shots], ["1_front.png", "2_answer.png", "3_kana.png"])
    check("the glyph table covers the previews", sorted(gl.missing), [])
    # ---- every kind of screen inside the safe area, nothing in the footer where there is no caption
    snaps = [p for _, p in shots]
    for opts, text in (({"deck": "n5", "per_day": 5}, BoxText()), ({"deck": "all", "direction": "zh2jp"}, BoxText()),
                       ({"deck": "katakana", "direction": "read", "per_day": 10}, BoxText()), ({"deck": "n4"}, None)):
        k, ck, dk, ok_ = _app(opts, text, _history(t0, opts["deck"]) if opts["deck"] in ("n5", "n4") else None)
        for key in ("F9", "F9", "F10", "F9", "F11", "F9", "F8", "F8", "F9", "F10", "F10", "F9", "F8", "F8"):
            snaps.append(k.snapshot()); k.on_key(key)
            snaps.append(dict(k.snapshot(), hint=True, note=""))
        while k.queue:
            k.on_key("F9"); k.on_key("F10")
        snaps.append(k.snapshot())
    for sn in snaps:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area: %s" % sn["view"], False, True)
                break
    free = 0
    for i, c in enumerate(CARDS):
        if i % 9:
            continue
        for direction in DIRECTIONS:
            for shown in (False, True):
                a2, _, _, _ = _app({"deck": "all", "direction": direction}, BoxText())
                a2.queue, a2.shown = [c["id"]], shown
                a2.d["cards"].setdefault(c["id"], [0, t0])
                sn = dict(a2.snapshot(), hint=False, note="", caption="")
                cv = render(sn)
                if any(cv.px[(AREA_TOP + AREA_H + 1) * W * 3:H * W * 3]):
                    free += 1
    check("cards never reach the footer", free, 0)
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
    print("japanese sim:", "ok" if ok else "FAILED")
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
