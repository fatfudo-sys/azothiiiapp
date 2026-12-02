"""ROG AZOTH II Talking Mouth -- a face that mouths what you type.

Each letter you type becomes a mouth shape: A, E, I open, O and U round, M B P pressed lips, F V teeth on the lip,
L T D N the tongue, S Z the teeth, W a small round pucker, space a rest and . ? Enter a short pause. The shapes are
played back at a speaking pace (about three a second, faster when it falls behind; at most 16 wait, the oldest
are dropped), so a word is mouthed shortly after you type it. Three faces: smiley, robot and cat. After 30 s
without typing the mouth closes and the face breathes gently.
PRIVACY: typing is never taken: the hook only hands each key code to the app. Letters live in memory only, for the
mouth queue and the current word, and are never saved or written anywhere. The SUBTITLE (off by default) shows the
last few finished words, never a half-typed one; a password-like word (10+ characters without a space mixing
letters, digits, symbols or Shift) is not mouthed and shows as three dots, and so does any finished word of 6+
characters that mixes letters with digits or symbols. The subtitle is cleared after 30 s without typing.
The only thing saved is the chosen face and whether the subtitle is on.
Keys: hold INS (only INS chords and F9-F10 are swallowed, normal typing is untouched):
  INS next face   INS+ENTER subtitle on / off   INS+ESC quit
  Spare keys: F9 next face   F10 subtitle   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, collections, json, math, os, queue, random, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "talkmouth"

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
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10"}
EVENTS = queue.SimpleQueue()                   # key codes from the hook, read by the main loop
OWN = set(KEYS)

def watch_key(vk):
    """Called by the keyboard hook for every key press: only hands the code on. Never blocks, never swallows."""
    if vk not in OWN:
        EVENTS.put(vk)

FACES = ("SMILEY", "ROBOT", "CAT")
LETTER_S, FAST_S, REST_S, PAUSE_S = 0.32, 0.2, 0.3, 0.7   # seconds per shape; FAST_S when the queue is long
BACKLOG = 8                    # more waiting than this: speak faster
QUEUE_CAP = 16                 # at most this many shapes wait; the oldest are dropped
IDLE_S = 30.0
SECRET_LEN = 10                # a word this long with mixed classes is treated as a password
MIXED_LEN = 6                  # a finished word this long that mixes letters with digits / symbols is not shown
SUB_CHARS = 16                 # subtitle length
DOTS_S = 3.0                   # the dots stay this long after a password-like word ends
HINT_S = 4.0

# ---------------------------------------------------------------- keys -> characters -> mouth shapes
VK_CHAR = {0x20: " ", 0x09: " ", 0x0D: "\n", 0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/",
           0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'", 0x6A: "*", 0x6B: "+", 0x6D: "-", 0x6E: ".",
           0x6F: "/"}
VK_CHAR.update({0x41 + i: chr(65 + i) for i in range(26)})
VK_CHAR.update({0x30 + i: str(i) for i in range(10)})
VK_CHAR.update({0x60 + i: str(i) for i in range(10)})
SHIFTS = (0x10, 0xA0, 0xA1)
BKSP = 0x08
SEPARATORS = (" ", "\n")

VISEME = {}
for _chars, _v in (("AH", "a"), ("EKGXJ", "e"), ("IY", "i"), ("O", "o"), ("UQ", "u"), ("W", "w"), ("R", "w"),
                   ("MBP", "mbp"), ("FV", "fv"), ("LTDN", "tongue"), ("SZC", "teeth"),
                   ("0", "teeth"), ("1", "w"), ("2", "tongue"), ("3", "tongue"), ("4", "fv"), ("5", "fv"),
                   ("6", "teeth"), ("7", "teeth"), ("8", "e"), ("9", "tongue"),
                   (" ;,-'=`[]\\*+", "rest"), (".!?/\n", "pause")):
    for _c in _chars:
        VISEME[_c] = _v

def classes_of(ch):
    """Letter, digit or symbol; ' and - count as letters (DON'T, WELL-KNOWN are ordinary words)."""
    return "letter" if ch.isalpha() or ch in "'-" else "digit" if ch.isdigit() else "symbol"

class App:
    def __init__(self, events=None, mono=time.monotonic, rng=None, persist=True):
        self.events = EVENTS if events is None else events
        self.mono, self.rng, self.persist = mono, rng or random.Random(), persist
        d = {"face": 0, "subtitle": False}                # the only things ever saved
        self.s = load_settings(d) if persist else dict(d)
        self.s["face"] %= len(FACES)
        now = mono()
        self.q = collections.deque()                       # (shape, seconds, word number)
        self.shape, self.until = "rest", now
        self.word, self.wid, self.classes, self.shift = "", 0, set(), False
        self.secret, self.dots_until = False, -1e9
        self.words = collections.deque(maxlen=8)          # finished words for the subtitle (None = hidden)
        self.last_key = now - IDLE_S
        self.next_blink, self.blink_until = now + self.rng.uniform(3, 6), -1e9
        self.hint_until, self.note = now + 8, ""
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        if key == "F9":
            self.s["face"] = (self.s["face"] + 1) % len(FACES)
            self.note = FACES[self.s["face"]]
        elif key == "F10":
            self.s["subtitle"] = not self.s["subtitle"]
            self.note = "SUBTITLE " + ("ON" if self.s["subtitle"] else "OFF")
        if self.persist:
            save_settings(self.s)
        self.hint_until = self.mono() + HINT_S
    # ---- typing
    def _queue(self, shape, secs):
        if len(self.q) >= QUEUE_CAP:
            self.q.popleft()
        self.q.append((shape, secs, self.wid))
    def _end_word(self, now):
        w = self.word
        if w:
            cls = set(classes_of(c) for c in w)
            mixed = "letter" in cls and len(cls) > 1
            hidden = self.secret or (len(w) >= MIXED_LEN and mixed)
            self.words.append(None if hidden else w)
            if self.secret:
                self.dots_until = now + DOTS_S
        self.word, self.classes, self.secret, self.shift = "", set(), False, False
        self.wid += 1
    def press(self, vk, now):
        """One key press seen by the hook. Letters are kept only in memory, for the queue and the current word."""
        self.last_key = now
        if vk in SHIFTS:
            self.shift = True
            return
        if vk == BKSP:
            if self.word:
                self.word = self.word[:-1]
                if self.q and self.q[-1][2] == self.wid and not self.secret:
                    self.q.pop()
            return
        ch = VK_CHAR.get(vk)
        if ch is None:
            return
        if ch in SEPARATORS:
            self._end_word(now)
            self._queue(VISEME[ch], PAUSE_S if VISEME[ch] == "pause" else REST_S)
            return
        if self.shift and self.word:
            self.classes.add("upper")
        self.shift = False
        self.classes.add(classes_of(ch))
        self.word = (self.word + ch)[-40:]
        if not self.secret and len(self.word) >= SECRET_LEN and len(self.classes) >= 2:
            self.secret = True                              # looks like a password: stop mouthing it at once
            self.q = collections.deque(i for i in self.q if i[2] != self.wid)
            if self.shape != "rest":
                self.shape = "mbp"
        if self.secret:
            return
        v = VISEME[ch]
        self._queue(v, PAUSE_S if v == "pause" else REST_S if v == "rest" else LETTER_S)
    def update(self, now):
        while True:
            try:
                self.press(self.events.get_nowait(), now)
            except queue.Empty:
                break
        if now >= self.until:
            if self.q:
                shape, secs, _ = self.q.popleft()
                if len(self.q) > BACKLOG and secs == LETTER_S:
                    secs = FAST_S
                self.shape, self.until = shape, now + secs
            else:
                self.shape = "mbp" if self.secret else "rest"
        if now - self.last_key >= IDLE_S and not self.q:
            self.words.clear()                              # nothing typed lingers on screen
            if self.word:
                self._end_word(now)
                self.words.clear()
        if now >= self.next_blink:
            self.blink_until, self.next_blink = now + 0.6, now + self.rng.uniform(3.0, 6.0)
    def subtitle(self):
        """The finished words, newest last, as tokens: a string, or None for a hidden word (drawn as dots)."""
        out, n = [], 0
        for w in reversed(self.words):
            if n >= SUB_CHARS:
                break
            if w is not None and n + len(w) > SUB_CHARS:
                w = w[len(w) - (SUB_CHARS - n):]
            out.append(w)
            n += 4 if w is None else len(w) + 1
        return list(reversed(out))
    def snapshot(self):
        now = self.mono()
        self.update(now)
        idle = now - self.last_key >= IDLE_S and not self.q
        eyes = "sleepy" if idle else "blink" if now < self.blink_until else "open"
        hint = now < self.hint_until
        dots = self.secret or now < self.dots_until
        return dict(face=self.s["face"], shape="rest" if idle else self.shape, eyes=eyes,
                    dy=int(now / 2) % 2 if idle else 0, idle=idle, dots=dots,
                    sub=self.subtitle() if self.s["subtitle"] and not dots else [], subtitle=self.s["subtitle"],
                    hint=(1 + int(now / 2.5) % 2) if hint else 0, note=self.note if hint else "")

# ---------------------------------------------------------------- drawing
def _sd_ellipse(px, py, cx, cy, rx, ry):
    dx, dy = (px - cx) / rx, (py - cy) / ry
    g = 2.0 * ((dx / rx) ** 2 + (dy / ry) ** 2) ** 0.5
    return (dx * dx + dy * dy - 1.0) / max(g, 1e-6)

def blob(cv, cx, cy, rx, ry, col, clip=None):
    """A smooth filled ellipse, optionally clipped to another ellipse (cx, cy, rx, ry)."""
    for y in range(int(cy - ry - 1), int(cy + ry + 2)):
        for x in range(max(X0, int(cx - rx - 1)), min(X1 + 1, int(cx + rx + 2))):
            px, py = x + 0.5, y + 0.5
            a = _cov(-_sd_ellipse(px, py, cx, cy, rx, ry))
            if a > 0 and clip:
                a = min(a, _cov(-_sd_ellipse(px, py, *clip)))
            if a > 0:
                cv.blend(x, y, col, a)

# the mouth shapes: half width, half height of the opening, teeth (top, bottom), tongue, lip thickness
SHAPES = {
    "a": (13, 9, (3, 0), "low", 2.0), "e": (15, 6, (3, 2), "", 2.0), "i": (15, 4, (2, 2), "", 2.0),
    "o": (8, 8, (0, 0), "", 3.0), "u": (6, 5.5, (0, 0), "", 3.4), "w": (4.5, 4, (0, 0), "", 3.6),
    "tongue": (11, 6, (2, 0), "up", 2.0), "teeth": (14, 3.5, (2, 2), "", 2.0), "fv": (13, 4.5, (3, 0), "", 2.0),
}
PALETTES = (
    dict(ring=SYS_YELLOW, lip=(255, 120, 90), inside=(70, 16, 28), teeth=(240, 240, 240), tongue=(255, 105, 130),
         eye=LABEL),
    dict(ring=GRAY1, lip=SYS_CYAN, inside=(6, 20, 28), teeth=(150, 220, 240), tongue=(40, 120, 150), eye=SYS_CYAN),
    dict(ring=SYS_ORANGE, lip=(255, 140, 160), inside=(70, 16, 28), teeth=(240, 240, 240), tongue=(255, 105, 130),
         eye=SYS_GREEN),
)

def draw_mouth(cv, shape, cx, cy, pal):
    lip = pal["lip"]
    if shape in ("rest", "pause"):
        cv.polyline(_arc(cx, cy - 3, 13, 4, 20, 160, 10), 2.4, lip)
        return
    if shape == "mbp":                                       # lips pressed together, a little rolled in
        cv.polyline([(cx - 13, cy), (cx + 13, cy)], 3.2, lip)
        cv.polyline([(cx - 9, cy - 2.5), (cx + 9, cy - 2.5)], 1.2, lip, 0.5)
        cv.polyline([(cx - 9, cy + 2.5), (cx + 9, cy + 2.5)], 1.2, lip, 0.5)
        return
    rx, ry, (tt, tb), tongue, lt = SHAPES[shape]
    rx, ry = rx * 1.15, ry * 1.15
    blob(cv, cx, cy, rx + lt, ry + lt, lip)
    blob(cv, cx, cy, rx, ry, pal["inside"])
    inner = (cx, cy, rx, ry)
    if tongue == "low":
        blob(cv, cx, cy + ry * 0.75, rx * 0.6, ry * 0.5, pal["tongue"], inner)
    elif tongue == "up":
        blob(cv, cx, cy + ry * 0.5, rx * 0.65, ry * 0.75, pal["tongue"], inner)
        blob(cv, cx, cy - ry * 0.25, 3.0, 3.2, pal["tongue"], inner)       # the tip, up behind the teeth
    if tt:
        blob(cv, cx, cy - ry - 2 + tt, rx * 0.85, tt + 1.5, pal["teeth"], inner)
    if tb:
        blob(cv, cx, cy + ry + 2 - tb, rx * 0.8, tb + 1.5, pal["teeth"], inner)
    if shape == "fv":                                         # the lower lip tucked up under the top teeth
        cv.polyline([(cx - rx + 2, cy + 1.5), (cx, cy + 2.5), (cx + rx - 2, cy + 1.5)], 3.0, lip)

def draw_eyes(cv, s, cx, cy, pal, face):
    for side in (-1, 1):
        ex = cx + side * 13
        if s["eyes"] == "open":
            if face == 1:
                cv.rrect(ex - 4, cy - 4, 8, 8, 2, pal["eye"])
            elif face == 2:
                blob(cv, ex, cy, 4.5, 5.5, pal["eye"])
                blob(cv, ex, cy, 1.3, 4.5, BLACK)
            else:
                cv.dot(ex, cy, 4.2, pal["eye"])
                cv.dot(ex - 1.3, cy - 1.5, 1.3, BLACK)
        elif s["eyes"] == "blink":
            cv.polyline([(ex - 5, cy + 1), (ex + 5, cy + 1)], 2.0, pal["eye"])
        else:                                                 # sleepy: soft closed curves
            cv.polyline(_arc(ex, cy, 5, 2.5, 15, 165, 8), 2.0, pal["eye"])

def draw_face(cv, s):
    face, pal = s["face"], PALETTES[s["face"]]
    cx, cy = CX, 39 + s["dy"]
    if face == 1:                                            # robot: a rounded box with an antenna
        cv.rframe(48, cy - 31, 64, 62, 10, pal["ring"], 2.0)
        cv.polyline([(cx, cy - 31), (cx, cy - 34)], 2.0, pal["ring"])
        cv.dot(cx, cy - 35, 2.2, pal["lip"])
        cv.rrect(57, cy + 3, 46, 26, 7, GRAY6)
        cv.dot(51, cy + 1, 1.5, GRAY2); cv.dot(108, cy + 1, 1.5, GRAY2)
    else:
        cv.ring(cx, cy, 32, 2.5, pal["ring"])
        if face == 2:                                        # cat: ears, nose and whiskers
            for side in (-1, 1):
                cv.polyline([(cx + side * 17, cy - 27), (cx + side * 25, cy - 38), (cx + side * 29, cy - 19)],
                            2.5, pal["ring"])
                for dy, tilt in ((6, -3), (10, 1)):
                    cv.polyline([(cx + side * 24, cy + dy), (cx + side * 42, cy + dy + tilt)], 1.2, GRAY1)
            cv.polyline([(cx - 3, cy - 1), (cx + 3, cy - 1), (cx, cy + 2), (cx - 3, cy - 1)], 1.6, pal["lip"])
    draw_eyes(cv, s, cx, cy - 9, pal, face)
    draw_mouth(cv, s["shape"], cx, cy + 15, pal)

def draw_dots(cv, y):
    for i in (-1, 0, 1):
        cv.dot(CX + i * 7, y, 1.8, LABEL2)

def draw_subtitle(cv, tokens, y):
    """The finished words, centred; a hidden word as three dots."""
    widths = [smooth_width(t, 7, 0.15) if t is not None else 14 for t in tokens]
    gap = 4
    total = sum(widths) + gap * max(0, len(tokens) - 1)
    x = CX - total / 2.0
    for t, w in zip(tokens, widths):
        if t is None:
            for i in range(3):
                cv.dot(x + 2 + i * 5, y + 5, 1.3, LABEL2)
        else:
            draw_smooth(cv, t, x, y, 7, LABEL, 0.15)
        x += w + gap

def render(s):
    cv = Canvas()
    draw_face(cv, s)
    if s["hint"]:
        text = s["note"] if s["note"] else ("INS NEXT FACE", "INS+ENTER SUBTITLE")[s["hint"] - 1]
        footer(cv, text, LABEL if s["note"] else GRAY1)
    elif s["dots"]:
        draw_dots(cv, 80)
    elif s["sub"]:
        draw_subtitle(cv, s["sub"], 77)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

class Feed:
    """A stand-in for the hook's queue."""
    def __init__(self): self.q = []
    def put(self, vk): self.q.append(vk)
    def get_nowait(self):
        if not self.q:
            raise queue.Empty
        return self.q.pop(0)

def typed(f, text):
    for ch in text:
        if ch == "\b":
            f.put(BKSP)
        elif ch == "^":
            f.put(0x10)
        else:
            f.put(next(vk for vk, c in VK_CHAR.items() if c == ch))

def previews():
    c, f = FakeClock(), Feed()
    a = App(f, c, random.Random(2), persist=False)
    a.next_blink = 1e9
    typed(f, "HELLO "); c.t += 0.1; a.snapshot()
    one = a.snapshot()                                      # the H: wide open
    b = App(f, c, random.Random(2), persist=False)
    b.next_blink, b.s["face"], b.s["subtitle"] = 1e9, 2, True
    typed(f, "NICE TO SEE YOU "); c.t += 0.1; b.snapshot()
    while b.q:
        c.t += 0.35; b.snapshot()
    typed(f, "WOW"); c.t += 0.1; b.snapshot(); c.t += 0.35; b.snapshot(); c.t += 0.35
    b.hint_until = 0
    two = b.snapshot()                                      # O, with the subtitle
    d = App(f, c, random.Random(2), persist=False)
    d.s["face"], d.next_blink = 1, 1e9
    typed(f, "MAP"); c.t += 0.1; d.snapshot(); c.t += 0.4
    d.hint_until = 0
    three = d.snapshot()                                    # the A of MAP on the robot
    return [("1_smiley.png", one), ("2_cat.png", two), ("3_robot.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # the table: every letter, digit, space and punctuation key has a shape
    every = [chr(65 + i) for i in range(26)] + [str(i) for i in range(10)] + list(" ;,-'=`[]\\*+.!?/\n")
    check("table complete", [ch for ch in every if VISEME.get(ch) not in
                             ("a", "e", "i", "o", "u", "w", "mbp", "fv", "tongue", "teeth", "rest", "pause")], [])
    check("every key has a shape", [hex(v) for v, ch in VK_CHAR.items() if ch not in VISEME], [])
    check("groups", [VISEME[c] for c in "AEIOUMBPFVLTDNSZW "],
          ["a", "e", "i", "o", "u", "mbp", "mbp", "mbp", "fv", "fv", "tongue", "tongue", "tongue", "tongue",
           "teeth", "teeth", "w", "rest"])
    check("open shapes drawable", sorted(set(VISEME.values()) - {"rest", "pause", "mbp"} - set(SHAPES)), [])
    # pacing: letters play in order, one after another
    c, f = FakeClock(), Feed()
    a = App(f, c, random.Random(1), persist=False)
    a.next_blink = 1e9
    def run(secs):
        end = c.t + secs
        while c.t < end - 1e-9:
            c.t = min(end, c.t + 0.05); a.snapshot()
        return a.snapshot()
    typed(f, "MOO "); c.t += 0.01
    s = a.snapshot()
    check("first letter at once", s["shape"], "mbp")
    check("holds for a beat", run(0.25)["shape"], "mbp")
    check("next letter", run(0.1)["shape"], "o")
    check("back to rest", (run(1.5)["shape"], len(a.q)), ("rest", 0))
    typed(f, "A. "); run(0.01)
    check("pause after a full stop", run(LETTER_S + 0.05)["shape"], "pause")
    check("a pause lasts longer", run(REST_S)["shape"], "pause")
    run(2)
    # queue cap and catching up
    typed(f, "ABCDEFGHIJKLMNOPQRSTUVWXY"); c.t += 0.01
    a.snapshot()
    check("queue cap", len(a.q), QUEUE_CAP - 1)
    check("oldest dropped", a.shape, VISEME["J"])
    check("speaks faster when behind", round(a.until - c.t, 2), FAST_S)
    run(8)
    check("caught up", (len(a.q), a.shape), (0, "rest"))
    # backspace takes back a letter not yet spoken
    typed(f, " "); run(1)
    typed(f, "BAD\b"); c.t += 0.01; a.snapshot()
    check("backspace", ([i[0] for i in a.q], a.word), (["a"], "BA"))
    # subtitle: off by default, finished words only
    check("subtitle off", a.snapshot()["sub"], [])
    a.on_key("F10")
    check("subtitle on", a.s["subtitle"], True)
    a.words.clear()
    typed(f, "D DAY "); c.t += 0.01
    check("finished words", a.snapshot()["sub"], ["BAD", "DAY"])
    typed(f, "HALF"); c.t += 0.01
    check("a half-typed word is not shown", a.snapshot()["sub"], ["BAD", "DAY"])
    typed(f, " "); run(5)
    typed(f, "SUPERCALIFRAG "); c.t += 0.01
    check("subtitle keeps the last letters", a.snapshot()["sub"], ["LF", "SUPERCALIFRAG"])
    # password-like bursts
    run(10)
    typed(f, "ABCDE12345"); c.t += 0.01; s = a.snapshot()
    check("password: dots", (s["dots"], s["sub"]), (True, []))
    check("password: nothing mouthed", ([i for i in a.q if i[2] == a.wid], s["shape"]), ([], "mbp"))
    typed(f, "XYZ"); c.t += 0.01; a.snapshot()
    check("password: no more queued", len(a.q), 0)
    typed(f, "\n"); c.t += 0.5; s = a.snapshot()
    check("dots stay a moment", (s["dots"], list(a.words)[-1]), (True, None))
    c.t += DOTS_S; s = a.snapshot()
    check("then the subtitle hides the word", (s["dots"], s["sub"][-1]), (False, None))
    typed(f, "^PASSWORDXYZ "); c.t += 0.01
    check("capital first letter alone is not mixed", a.snapshot()["sub"][-1], "PASSWORDXYZ")
    typed(f, "PASS^WORDXYZ"); c.t += 0.01; a.snapshot()
    check("shift inside a long word", a.secret, True)
    typed(f, " AB12CD "); c.t += 0.01; s = a.snapshot()
    check("short mixed word mouthed", a.secret, False)
    c.t += DOTS_S + 0.1
    check("but a 6+ mixed finished word is hidden", a.snapshot()["sub"][-1], None)
    typed(f, "R2D2 "); c.t += 0.01
    check("short code names are fine", a.snapshot()["sub"][-1], "R2D2")
    typed(f, "NINE12345 "); c.t += 0.01
    check("9 mixed: mouthed but not shown", (a.secret, a.snapshot()["sub"][-1]), (False, None))
    # idle: closed mouth, breathing, subtitle cleared
    s = run(IDLE_S + 10)
    check("idle", (s["idle"], s["shape"], s["eyes"], s["sub"]), (True, "rest", "sleepy", []))
    c.t += 2
    check("breathing", a.snapshot()["dy"] != s["dy"], True)
    typed(f, "HI"); c.t += 0.01; s = a.snapshot()
    check("wakes", (s["idle"], s["shape"]), (False, "a"))
    # faces
    a.on_key("F9"); a.on_key("F9"); a.on_key("F9")
    check("faces wrap", a.s["face"], 0)
    a.on_key("F10")
    check("subtitle toggles", (a.s["subtitle"], a.snapshot()["note"]), (False, "SUBTITLE OFF"))
    check("own keys are not watched", (watch_key(0x78), EVENTS.qsize()), (None, 0))
    for face in range(len(FACES)):
        for shape in set(VISEME.values()):
            for eyes in ("open", "blink", "sleepy"):
                render(dict(face=face, shape=shape, eyes=eyes, dy=1, idle=False, dots=False,
                            sub=["HELLO", None, "WORLD"], subtitle=True, hint=False, note=""))
    for _, sn in previews():
        render(sn)
    print("talkmouth sim:", "ok" if ok else "FAILED")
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
