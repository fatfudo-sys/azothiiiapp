"""ROG AZOTH II Meeting Light.

A small "am I on air?" light: a red ON AIR with the app's name while the microphone or the camera is in use, otherwise a
board with Caps Lock, Num Lock and the input method (Chinese / English). A change of Caps Lock or of the input method
flashes a large sign for 1.5 seconds. It only reads: it mutes nothing, switches nothing and sends no key.
Keys: hold INS (only INS chords are taken, normal typing is untouched; F12 is not taken):
  INS automatic view / board only   INS+ESC quit      Ctrl+Alt+Q or the store's stop button quit too.
  The action is the chord-only key name F13.
Where the data comes from, all on this PC, nothing over a network:
  microphone / camera: the Windows privacy record in the registry (CapabilityAccessManager, ConsentStore), where an app
  with no stop time (LastUsedTimeStop = 0) is using the device now;
  Caps Lock / Num Lock: GetKeyState;
  input method: the default IME window of the window with the keyboard focus (inside the foreground window) is asked for
  its conversion mode (read only). This is a best effort that not every input method answers; "?" is shown when unknown.
Needs Windows 10 or later + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, unicodedata, zlib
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
APP = "meetlight"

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
# "F13" is only the name INS hands to on_key(). Its code is one Windows assigns to no key, so a real F13 (a macro pad or
# QMK board's mute key) is never taken from the meeting program.
KEYS = {0xE8: "F13"}
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
DEFAULTS = {"mic": True, "cam": True, "caps": True, "num": True, "ime": True, "flash": True, "ignore": []}
ACCENT, LIVE_C, CAPS_C, IME_C, FREE_C = SYS_TEAL, SYS_RED, SYS_ORANGE, SYS_CYAN, SYS_GREEN
FLASH_S, HINT_S = 1.5, 8
KEY_EVERY, USE_EVERY, OPT_EVERY = 0.2, 1.0, 3.0       # seconds between reads: keys and IME, devices, options
MAX_IGNORE, MAX_APPS = 10, 20
CONSENT = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\CapabilityAccessManager\\ConsentStore"
DEVICES = (("mic", "microphone"), ("cam", "webcam"))
FILETIME_1970 = 11644473600                            # seconds from 1601 (FILETIME) to 1970
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")
# program file name (without .exe) or package name (before the "_") in lower case -> the name shown
APP_NAMES = {"ms-teams": "TEAMS", "teams": "TEAMS", "msteams": "TEAMS", "zoom": "ZOOM", "discord": "DISCORD",
             "slack": "SLACK", "webex": "WEBEX", "ciscocollabhost": "WEBEX", "atmgr": "WEBEX", "skype": "SKYPE",
             "microsoft.skypeapp": "SKYPE", "chrome": "CHROME", "msedge": "EDGE", "firefox": "FIREFOX", "brave": "BRAVE",
             "opera": "OPERA", "obs64": "OBS", "obs32": "OBS", "wechat": "WECHAT", "weixin": "WECHAT",
             "wemeetapp": "TENCENT MTG", "voovmeetingapp": "VOOV", "feishu": "FEISHU", "lark": "LARK",
             "dingtalk": "DINGTALK", "line": "LINE", "telegram": "TELEGRAM", "whatsapp": "WHATSAPP",
             "5319275a.whatsappdesktop": "WHATSAPP", "microsoft.windowscamera": "CAMERA",
             "microsoft.windowssoundrecorder": "RECORDER", "microsoft.xboxgamingoverlay": "GAME BAR",
             "microsoft.yourphone": "PHONE LINK", "nvidia broadcast": "BROADCAST", "steam": "STEAM",
             "steamwebhelper": "STEAM", "voicemeeter8x64": "VOICEMEETER"}

# ---------------------------------------------------------------- microphone / camera (the Windows privacy record)
class WinReg:
    """Read-only access to the two hives, 64-bit view. Built only when used (winreg is Windows only)."""
    def __init__(self):
        import winreg
        self.w = winreg
        self.hives = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}
    def _open(self, hive, path):
        return self.w.OpenKey(self.hives[hive], path, 0, self.w.KEY_READ | self.w.KEY_WOW64_64KEY)
    def subkeys(self, hive, path):
        with self._open(hive, path) as k:
            return [self.w.EnumKey(k, i) for i in range(self.w.QueryInfoKey(k)[0])]
    def times(self, hive, path):
        """(LastUsedTimeStart, LastUsedTimeStop) as FILETIME numbers, None for a missing one."""
        out = []
        with self._open(hive, path) as k:
            for name in ("LastUsedTimeStart", "LastUsedTimeStop"):
                try:
                    out.append(self.w.QueryValueEx(k, name)[0])
                except OSError:
                    out.append(None)
        return tuple(out)

def scan(reg, capability):
    """Every app Windows has a record of for one capability: [(key name, is a package, start, stop)], or None when the
    registry cannot be read at all. Packaged apps sit directly under the capability, other programs under NonPackaged."""
    out, readable = [], False
    for hive in ("HKCU", "HKLM"):
        root = CONSENT + "\\" + capability
        try:
            names = reg.subkeys(hive, root)
            readable = True
        except FileNotFoundError:
            readable = True
            continue
        except OSError:
            continue
        for name in names:
            packaged = name != "NonPackaged"
            try:
                subs = [name] if packaged else reg.subkeys(hive, root + "\\NonPackaged")
            except OSError:
                continue
            for sub in subs:
                try:
                    start, stop = reg.times(hive, root + ("\\" if packaged else "\\NonPackaged\\") + sub)
                except (OSError, ValueError):
                    continue
                out.append((sub, packaged, start, stop))
    return out if readable else None

def unix_of(filetime):
    return filetime / 1e7 - FILETIME_1970

def in_use(entries, boot=None):
    """[(key name, is a package, unix start)] of the apps using the device now, the latest first. A record older than
    this Windows start is a leftover (an app that was cut off) and does not count."""
    found = {}
    for name, packaged, start, stop in entries or []:
        if stop != 0 or not isinstance(start, int) or start <= 0:
            continue
        since = unix_of(start)
        if boot is not None and since < boot - 120:
            continue
        if name not in found or since > found[name][2]:
            found[name] = (name, packaged, since)
    return sorted(found.values(), key=lambda e: -e[2])[:MAX_APPS]

def app_label(key, packaged):
    """A registry key name -> a short name: "C:#Program Files#Zoom#bin#Zoom.exe" -> ZOOM,
    "MSTeams_8wekyb3d8bbwe" -> TEAMS. Names without Latin letters become "AN APP"."""
    if packaged:
        base = key.split("_")[0]
    else:
        base = key.split("#")[-1].split("\\")[-1]
        base = base[:-4] if base.lower().endswith(".exe") else base
    known = APP_NAMES.get(base.lower())
    if known:
        return known
    if packaged:
        base = base.split(".")[-1]
    s = unicodedata.normalize("NFKD", base).upper()
    s = " ".join("".join(c if c in DRAWABLE else " " for c in s).split())
    return s[:14].strip() if any(c.isalpha() for c in s) else "AN APP"

def ignored(entry, words):
    """True when the user's ignore list names this app (part of its key or of the shown name, any case)."""
    hay = (entry[0] + "\n" + app_label(entry[0], entry[1])).lower()
    return any(w in hay for w in words)

def boot_time():
    """When Windows last started (unix seconds), or None."""
    try:
        k = ctypes.WinDLL("kernel32")
        k.GetTickCount64.restype = ctypes.c_ulonglong
        return time.time() - k.GetTickCount64() / 1000.0
    except (AttributeError, OSError):
        return None

# ---------------------------------------------------------------- Caps Lock, Num Lock, input method (read only)
class WinKeys:
    """The toggle state of Caps Lock and Num Lock."""
    def __init__(self):
        self.u = ctypes.WinDLL("user32")
        self.u.GetKeyState.argtypes = [ctypes.c_int]
        self.u.GetKeyState.restype = ctypes.c_short
    def read(self):
        self.u.GetKeyState(0)                                  # lets this thread's copy of the key state catch up
        return bool(self.u.GetKeyState(0x14) & 1), bool(self.u.GetKeyState(0x90) & 1)

def ime_mode(langid, opened, conv):
    """What typing gives: "zh", "ja", "ko" (the input method's own script), "en" (letters) or None (unknown).
    langid: the keyboard language of the window (0 unknown); opened / conv: the IME's answers, None when it gave none."""
    lang = langid & 0x3FF
    if langid and lang not in (0x04, 0x11, 0x12):              # not Chinese, Japanese, Korean: a plain keyboard layout
        return "en"
    if opened == 0:
        return "en"
    if conv is None:
        return None
    if not conv & 0x1:                                         # IME_CMODE_NATIVE clear: letters
        return "en"
    return {0x04: "zh", 0x11: "ja", 0x12: "ko"}.get(lang)

class GuiThreadInfo(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD)] + [(n, wt.HWND) for n in (
        "hwndActive", "hwndFocus", "hwndCapture", "hwndMenuOwner", "hwndMoveSize", "hwndCaret")] + [("rcCaret", wt.RECT)]

class WinIme:
    """Asks the default IME window of the window being typed into for its mode. Nothing is changed, nothing typed."""
    WM_IME_CONTROL, GET_CONVERSION, GET_OPEN, ABORT_IF_HUNG = 0x283, 0x001, 0x005, 0x2
    def __init__(self):
        u, imm = ctypes.WinDLL("user32"), ctypes.WinDLL("imm32")
        u.GetForegroundWindow.argtypes, u.GetForegroundWindow.restype = [], wt.HWND
        u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        u.GetWindowThreadProcessId.restype = wt.DWORD
        u.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(GuiThreadInfo)]
        u.GetGUIThreadInfo.restype = wt.BOOL
        u.GetKeyboardLayout.argtypes, u.GetKeyboardLayout.restype = [wt.DWORD], ctypes.c_void_p
        u.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT,
                                          ctypes.POINTER(ctypes.c_size_t)]
        u.SendMessageTimeoutW.restype = ctypes.c_ssize_t
        imm.ImmGetDefaultIMEWnd.argtypes, imm.ImmGetDefaultIMEWnd.restype = [wt.HWND], wt.HWND
        self.u, self.imm = u, imm
    def _ask(self, hwnd, what):
        out = ctypes.c_size_t(0)
        ok = self.u.SendMessageTimeoutW(hwnd, self.WM_IME_CONTROL, what, 0, self.ABORT_IF_HUNG, 100, ctypes.byref(out))
        return out.value if ok else None
    def read(self):
        front = self.u.GetForegroundWindow()
        if not front:
            return None
        thread = self.u.GetWindowThreadProcessId(front, None)
        info = GuiThreadInfo(cbSize=ctypes.sizeof(GuiThreadInfo))
        if self.u.GetGUIThreadInfo(thread, ctypes.byref(info)) and info.hwndFocus:
            front = info.hwndFocus                             # a hosted app's frame belongs to another thread
            thread = self.u.GetWindowThreadProcessId(front, None)
        langid = (self.u.GetKeyboardLayout(thread) or 0) & 0xFFFF
        if langid and langid & 0x3FF not in (0x04, 0x11, 0x12):
            return "en"                                        # no need to ask
        target = self.imm.ImmGetDefaultIMEWnd(front)
        if not target:
            return None
        conv = self._ask(target, self.GET_CONVERSION)
        if conv is None:                                       # hung or refused (an administrator window): unknown
            return None
        return ime_mode(langid, self._ask(target, self.GET_OPEN), conv)

# ---------------------------------------------------------------- the app
def clean_options(d):
    """The store page's answers, made safe: real booleans and a short ignore list in lower case."""
    out = {k: bool(d.get(k, v)) for k, v in DEFAULTS.items() if k != "ignore"}
    raw = d.get("ignore")
    words = [w.strip().lower() for w in raw if isinstance(w, str)] if isinstance(raw, list) else []
    out["ignore"] = [w for w in words if len(w) >= 2][:MAX_IGNORE]
    return out

def elapsed(sec):
    s = int(max(0, sec))
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else "%02d:%02d" % (s // 60, s % 60)

class App:
    def __init__(self, now=time.time, mono=time.monotonic, persist=True, options=None, reg=None, keys=None, ime=None,
                 boot=None):
        """now: wall clock; mono: timers; options() -> the store page's answers; reg: like WinReg; keys, ime: objects
        with read(); boot() -> when Windows started. Without them the Windows ones are made when first needed."""
        self.now, self.mono, self.persist = now, mono, persist
        self.options = options or ((lambda: load_options(DEFAULTS)) if persist else (lambda: dict(DEFAULTS)))
        self.reg, self.keys, self.ime = reg, keys, ime
        self.made = set()                                      # which Windows readers were tried
        self.boot = boot or boot_time
        self.lock, self.stopping, self.thread = threading.Lock(), threading.Event(), None
        self.opt = clean_options({})
        self.use = {"mic": None, "cam": None}                  # None = unknown, else [(label, since)]
        self.state = {"caps": None, "num": None, "ime": None}
        self.known = {}                                        # the last known value of each, to notice a change
        self.flash = None                                      # (kind, value, until)
        self.board_only = load_settings({"board": False})["board"] if persist else False
        t = mono()
        self.hint_until, self.next = t + HINT_S, {"opt": t, "keys": t, "use": t}
    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
    def stop(self):
        self.stopping.set()
    def _run(self):
        while not self.stopping.is_set():
            try:
                self.tick()
            except Exception:
                pass
            self.stopping.wait(KEY_EVERY)
    def _reader(self, name, make):
        """The injected reader, or the Windows one, tried once; None where it cannot be made."""
        if getattr(self, name) is None and name not in self.made:
            self.made.add(name)
            try:
                setattr(self, name, make())
            except Exception:                                  # not Windows
                pass
        return getattr(self, name)
    def tick(self):
        """Read whatever is due (on the background thread)."""
        t = self.mono()
        if t >= self.next["opt"]:
            self.next["opt"] = t + OPT_EVERY
            opt = clean_options(self.options())
            with self.lock:
                if opt != self.opt:
                    self.opt, self.next["use"] = opt, t
                    for k in ("caps", "ime"):                  # switched off and on again: no stale comparison
                        if not opt[k]:
                            self.known.pop(k, None)
        if t >= self.next["keys"]:
            self.next["keys"] = t + KEY_EVERY - 0.01
            self.read_keys()
        if t >= self.next["use"]:
            self.next["use"] = t + USE_EVERY - 0.01
            self.read_use()
    def read_keys(self):
        opt, caps, num, mode = self.opt, None, None, None
        if opt["caps"] or opt["num"]:
            try:
                caps, num = self._reader("keys", WinKeys).read()
            except Exception:
                caps, num = None, None
        if opt["ime"]:
            try:
                mode = self._reader("ime", WinIme).read()
            except Exception:
                mode = None
        with self.lock:
            before = self.state["ime"]
            self.state = {"caps": caps, "num": num, "ime": mode}
            for kind, value in (("ime", mode), ("caps", caps)):  # Caps last: it wins when both change at once
                if value is None:
                    continue
                if kind == "ime" and self.known.get(kind, value) != value and value != before:
                    continue                                   # a new mode counts when it is read twice in a row
                if opt["flash"] and opt[kind] and kind in self.known and self.known[kind] != value:
                    self.flash = (kind, value, self.mono() + FLASH_S)
                self.known[kind] = value
    def read_use(self):
        opt = self.opt
        reg = self._reader("reg", WinReg) if opt["mic"] or opt["cam"] else None
        try:
            boot = self.boot()
        except Exception:
            boot = None
        found = {}
        for key, capability in DEVICES:
            found[key] = None
            if not opt[key] or reg is None:
                continue
            try:
                entries = scan(reg, capability)
                if entries is not None:
                    found[key] = [(app_label(e[0], e[1]), e[2]) for e in in_use(entries, boot) if not ignored(e, opt["ignore"])]
            except Exception:
                found[key] = None
        with self.lock:
            self.use = found
    def on_key(self, key):
        if key != "F13":
            return
        self.board_only = not self.board_only
        if self.persist:
            save_settings({"board": self.board_only})
        self.hint_until = self.mono() + 3
    def snapshot(self):
        t = self.mono()
        with self.lock:
            opt, use, state, flash = self.opt, dict(self.use), dict(self.state), self.flash
        if flash and t < flash[2] and opt["flash"] and opt[flash[0]]:
            return dict(screen="flash", kind=flash[0], value=flash[1])
        live = {k: use[k] for k in ("mic", "cam") if use[k]}
        apps, since = [], None
        for label, start in sorted((a for v in live.values() for a in v), key=lambda a: -a[1]):
            if label not in apps:
                apps.append(label)
            since = start if since is None else min(since, start)
        base = dict(live=bool(live), mic="mic" in live, cam="cam" in live, apps=apps[:1], more=max(0, len(apps) - 1),
                    since=elapsed(self.now() - since) if since is not None else "")
        hint = t < self.hint_until
        if live and not self.board_only:
            return dict(base, screen="onair", hint=hint)
        tiles = [(k, state[k]) for k in ("caps", "num", "ime") if opt[k]]
        devices = [(k, None if use[k] is None else bool(use[k])) for k in ("mic", "cam") if opt[k]]
        return dict(base, screen="board", tiles=tiles, devices=devices, hint=hint, only=self.board_only,
                    since=base["since"] if live else "")

# ---------------------------------------------------------------- drawing
# 中 and 英 as strokes on a unit square (the kit typeface has no Chinese, and no Windows font is needed this way)
HANZI = {
    "zh": [[(0.10, 0.22), (0.90, 0.22), (0.90, 0.68), (0.10, 0.68), (0.10, 0.22)], [(0.50, 0.00), (0.50, 1.00)]],
    "en": [[(0.06, 0.13), (0.94, 0.13)], [(0.31, 0.00), (0.31, 0.26)], [(0.69, 0.00), (0.69, 0.26)],
           [(0.21, 0.66), (0.21, 0.42), (0.79, 0.42), (0.79, 0.66)], [(0.50, 0.29), (0.50, 0.66)],
           [(0.03, 0.66), (0.97, 0.66)], [(0.48, 0.67), (0.36, 0.86), (0.07, 1.00)],
           [(0.52, 0.67), (0.66, 0.86), (0.94, 1.00)]],
}
WORDS = {"ja": "KANA", "ko": "HAN", None: "?"}

def draw_mode(cv, mode, cx, y, size, color):
    """The input method mode in a box `size` pixels high, centred on cx."""
    if mode in HANZI:
        t = max(1.1, size * 0.085)
        for stroke in HANZI[mode]:
            cv.polyline([(cx - size / 2.0 + px * size, y + py * size) for px, py in stroke], t, color)
    else:
        word = WORDS.get(mode, "?")
        h = fit_size(word, int(size * 1.6), (size, int(size * 0.7), int(size * 0.5), int(size * 0.4), 7), 0.17)
        csmooth(cv, word, y + (size - h) // 2, h, color, 0.17, cx)

def mic_icon(cv, cx, cy, c):
    cv.rrect(cx - 2, cy - 5, 5, 8, 2.5, c)
    cv.polyline([(cx - 3.5, cy), (cx - 3, cy + 3), (cx + 0.5, cy + 5), (cx + 4, cy + 3), (cx + 4.5, cy)], 1.2, c)
    cv.polyline([(cx + 0.5, cy + 5), (cx + 0.5, cy + 7)], 1.2, c)

def cam_icon(cv, cx, cy, c):
    cv.rrect(cx - 7, cy - 4, 10, 9, 2, c)
    cv.polyline([(cx + 4, cy), (cx + 7, cy - 3), (cx + 7, cy + 3), (cx + 4, cy)], 1.6, c)

def app_line(s, prefix, size, weight):
    """The app's name (and "+2" for the others) in at most the width of the page: a long name is cut, the count stays."""
    name = s["apps"][0] if s["apps"] else "AN APP"
    tail = " +%d" % s["more"] if s["more"] else ""
    while len(name) > 1 and smooth_width(prefix + name + tail, size, weight) > R - L - 2:
        name = name[:-1].rstrip()
    return prefix + name + tail

def render_onair(cv, s):
    cv.rframe(X0, 0, X1 - X0 + 1, 75, 8, LIVE_C, 2.0)
    csmooth(cv, "ON AIR", 9, 21, LIVE_C, 0.19)
    what = "MIC + CAMERA" if s["mic"] and s["cam"] else "MICROPHONE" if s["mic"] else "CAMERA"
    w = smooth_width(what, 7, 0.17) + (32 if s["mic"] and s["cam"] else 20)
    x = int(CX - w / 2.0)
    if s["mic"]:
        mic_icon(cv, x + 4, 40, LIVE_C)
        x += 12
    if s["cam"]:
        cam_icon(cv, x + 7, 40, LIVE_C)
        x += 18
    draw_smooth(cv, what, x + 2, 37, 7, LABEL2, 0.17)
    size = fit_size(app_line(s, "", 8, 0.16), R - L - 2, (11, 10, 9, 8), 0.16)
    csmooth(cv, app_line(s, "", size, 0.16), 50, size, LABEL, 0.16)
    csmooth(cv, s["since"], 64, 7, GRAY1, 0.15)
    if s["hint"]:
        footer(cv, "%s  BOARD VIEW" % ins_label("F13", INS_KEYS))

def render_flash(cv, s):
    on = s["value"]
    if s["kind"] == "caps":
        if on:
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, CAPS_C)
        ink = BLACK if on else LABEL
        csmooth(cv, "CAPS LOCK", 12, 10, ink, 0.17)
        csmooth(cv, "ON" if on else "OFF", 34, 34, ink if on else LABEL2, 0.19)
    else:
        cv.rframe(X0, 0, X1 - X0 + 1, H, 8, IME_C, 2.0)
        csmooth(cv, "INPUT", 8, 8, IME_C, 0.17)
        draw_mode(cv, on, CX, 24, 50, LABEL)

def render_tile(cv, kind, value, x, w):
    y, h, cx = 15, 40, x + w / 2.0
    name = {"caps": "CAPS", "num": "NUM", "ime": "INPUT"}[kind]
    lit = kind == "caps" and value is True
    cv.rrect(x, y, w, h, 6, CAPS_C if lit else GRAY6)
    csmooth(cv, name, y + 4, 7, BLACK if lit else LABEL2, 0.17, cx)
    if kind == "ime":
        draw_mode(cv, value, cx, y + 15, 20, IME_C if value else GRAY2)
        return
    word = "--" if value is None else "ON" if value else "OFF"
    color = BLACK if lit else GRAY2 if not value else ACCENT
    csmooth(cv, word, y + 19, fit_size(word, w - 4, (13, 11, 9), 0.18), color, 0.18, cx)

def render_board(cv, s):
    if s["live"]:
        cv.rrect(X0, 0, X1 - X0 + 1, 12, 5, LIVE_C)
        csmooth(cv, app_line(s, "LIVE: ", 8, 0.18), 2, 8, BLACK, 0.18)
    else:
        header(cv, "MEET LIGHT", ACCENT, "BOARD" if s["only"] else "")
    n = len(s["tiles"])
    if n:
        w = min(56, (X1 - X0 + 1 - 3 * (n - 1)) // n)
        x = CX - (w * n + 3 * (n - 1)) // 2
        for i, (kind, value) in enumerate(s["tiles"]):
            render_tile(cv, kind, value, x + i * (w + 3), w)
    else:
        cv.ring(CX, 35, 15, 2.0, LIVE_C if s["live"] else FREE_C)
        csmooth(cv, "LIVE" if s["live"] else "FREE", 31, 8, LABEL, 0.17)
    m = len(s["devices"])
    for i, (kind, busy) in enumerate(s["devices"]):
        cx = CX if m == 1 else (X0 + 30, X1 - 30)[i]
        word = "%s %s" % ("MIC" if kind == "mic" else "CAM", "--" if busy is None else "LIVE" if busy else "FREE")
        color = GRAY2 if busy is None else LIVE_C if busy else FREE_C
        w = smooth_width(word, 7, 0.16) + 8
        x = cx - w / 2.0
        cv.dot(x + 2.5, 65.5, 2.5, color)
        draw_smooth(cv, word, x + 8, 62, 7, LABEL if busy else LABEL2, 0.16)
    if s["hint"]:
        footer(cv, "%s  %s" % (ins_label("F13", INS_KEYS), "AUTO VIEW" if s["only"] else "BOARD ONLY"))
    elif s["live"]:
        footer(cv, s["since"], GRAY1)

def render(s):
    cv = Canvas()
    {"onair": render_onair, "flash": render_flash, "board": render_board}[s["screen"]](cv, s)
    return cv

# ---------------------------------------------------------------- sample screens and checks
class Fake:
    def __init__(self, value): self.value = value
    def __call__(self): return self.value
    def read(self): return self.value

class FakeReg:
    """{(hive, path under ConsentStore): (start, stop)}; keys on the way exist by implication."""
    def __init__(self, apps=None):
        self.apps = apps or {}
    def subkeys(self, hive, path):
        head = path[len(CONSENT) + 1:] + "\\"
        out = sorted({p[len(head):].split("\\")[0] for h, p in self.apps if h == hive and p.startswith(head)})
        if not out:
            raise FileNotFoundError(path)
        return out
    def times(self, hive, path):
        return self.apps[(hive, path[len(CONSENT) + 1:])]

def filetime(unix):
    return int((unix + FILETIME_1970) * 1e7)

T0 = 1_800_000_000                                     # the sample moment (unix seconds)
ZOOM = "C:#Users#sample#AppData#Roaming#Zoom#bin#Zoom.exe"

def demo(apps=None, keys=(False, True), ime="zh", **opts):
    """An app with fake readers that has read everything once."""
    mono, clock = Fake(500.0), Fake(T0)
    options = Fake(dict(DEFAULTS, **opts))
    a = App(now=clock, mono=mono, persist=False, options=options, reg=FakeReg(apps), keys=Fake(keys), ime=Fake(ime),
            boot=Fake(T0 - 86400))
    a.hint_until = 0.0
    a.tick()
    return a, mono, clock

def step(a, mono, seconds=1.0):
    mono.value += seconds
    a.tick()

def sample_apps():
    return {("HKCU", "microphone\\NonPackaged\\" + ZOOM): (filetime(T0 - 754), 0),
            ("HKCU", "webcam\\NonPackaged\\" + ZOOM): (filetime(T0 - 700), 0)}

def previews():
    one = demo(sample_apps())[0].snapshot()
    two = demo(keys=(False, True), ime="zh")[0].snapshot()
    a, mono, _ = demo(keys=(False, True))
    a.keys.value = (True, True)
    step(a, mono, 0.3)
    three = a.snapshot()
    return [("1_onair.png", one), ("2_board.png", two), ("3_caps.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # names
    check("program names", [app_label(k, False) for k in (ZOOM, "C:#Program Files#Google#Chrome#Application#chrome.exe",
          "D:#Tools#my_recorder-2.EXE", "C:#apps#錄音機.exe", "", "C:#x#AVeryLongProgramNameIndeed.exe")],
          ["ZOOM", "CHROME", "MY_RECORDER-2", "AN APP", "AN APP", "AVERYLONGPROGR"])
    check("package names", [app_label(k, True) for k in ("MSTeams_8wekyb3d8bbwe", "Microsoft.WindowsCamera_8wekyb3d8bbwe",
          "5319275A.WhatsAppDesktop_cv1g1gvanyjgm", "Contoso.VoiceNotes_abc123")],
          ["TEAMS", "CAMERA", "WHATSAPP", "VOICENOTES"])
    # the privacy record
    reg = FakeReg({("HKCU", "microphone\\MSTeams_8wekyb3d8bbwe"): (filetime(T0 - 100), 0),
                   ("HKCU", "microphone\\Done_app"): (filetime(T0 - 500), filetime(T0 - 400)),
                   ("HKCU", "microphone\\Never_used"): (None, None),
                   ("HKCU", "microphone\\NonPackaged\\" + ZOOM): (filetime(T0 - 50), 0),
                   ("HKCU", "microphone\\NonPackaged\\C:#old.exe"): (filetime(T0 - 200000), 0),
                   ("HKLM", "microphone\\NonPackaged\\C:#svc#rec.exe"): (filetime(T0 - 300), 0),
                   ("HKLM", "microphone\\NonPackaged\\C:#zero.exe"): (0, 0)})
    got = in_use(scan(reg, "microphone"), T0 - 86400)
    check("in use: stop time 0, latest first; packaged, NonPackaged, both hives; leftovers out",
          [(app_label(n, p), int(T0 - s)) for n, p, s in got], [("ZOOM", 50), ("TEAMS", 100), ("REC", 300)])
    check("without a boot time the old record counts", len(in_use(scan(reg, "microphone"), None)), 4)
    check("no record of the camera", scan(reg, "webcam"), [])
    class Denied:
        def subkeys(self, hive, path): raise PermissionError(path)
    check("registry not readable: unknown", scan(Denied(), "webcam"), None)
    class Flaky(FakeReg):
        def times(self, hive, path):
            if "MSTeams" in path:
                raise OSError("gone")
            return FakeReg.times(self, hive, path)
    check("a key that vanishes is skipped", len(in_use(scan(Flaky(reg.apps), "microphone"), T0 - 86400)), 2)
    # input method decisions
    check("ime", [ime_mode(*x) for x in ((0x0404, 1, 1), (0x0404, 1, 0), (0x0804, 0, 1), (0x0404, None, 0x401),
                                          (0x0404, 1, None), (0x0409, None, None), (0x0411, 1, 9), (0x0412, 1, 1),
                                          (0, 1, 1), (0, 1, 0), (0, None, None))],
          ["zh", "en", "en", "zh", None, "en", "ja", "ko", None, "en", None])
    check("options made safe", clean_options({"mic": 0, "ignore": [" Obs ", "x", "", 5] + ["ab"] * 20, "extra": 1}),
          dict(DEFAULTS, mic=False, ignore=["obs"] + ["ab"] * 9))
    check("a broken ignore list", clean_options({"ignore": "obs"})["ignore"], [])
    # on air
    a, mono, clock = demo(sample_apps())
    s = a.snapshot()
    check("on air", (s["screen"], s["mic"], s["cam"], s["apps"], s["more"], s["since"]),
          ("onair", True, True, ["ZOOM"], 0, "12:34"))
    clock.value += 1
    check("the time counts", a.snapshot()["since"], "12:35")
    a.on_key("F13")
    s = a.snapshot()
    check("board only, still says ON AIR", (s["screen"], s["live"], s["only"], s["devices"]),
          ("board", True, True, [("mic", True), ("cam", True)]))
    a.on_key("F9")
    check("another key does nothing", a.board_only, True)
    a.on_key("F13")
    check("and back", a.snapshot()["screen"], "onair")
    a.reg.apps = {k: (v[0], filetime(T0)) for k, v in a.reg.apps.items()}
    step(a, mono)
    s = a.snapshot()
    check("released: the board", (s["screen"], s["live"], s["devices"]), ("board", False, [("mic", False), ("cam", False)]))
    a, _, _ = demo(sample_apps(), ignore=["zoom"])
    check("ignored apps do not count", a.snapshot()["screen"], "board")
    two = dict(sample_apps())
    two[("HKCU", "microphone\\MSTeams_8wekyb3d8bbwe")] = (filetime(T0 - 5), 0)
    s = demo(two)[0].snapshot()
    check("two apps: the latest named, one more", (s["apps"], s["more"], s["since"]), (["TEAMS"], 1, "12:34"))
    s = demo(sample_apps(), mic=False)[0].snapshot()
    check("microphone indicator off", (s["mic"], s["cam"]), (False, True))
    check("both off: never on air", demo(sample_apps(), mic=False, cam=False)[0].snapshot()["screen"], "board")
    # flashes
    a, mono, _ = demo()
    check("the first reading does not flash", a.snapshot()["screen"], "board")
    a.keys.value = (True, True)
    step(a, mono, 0.3)
    check("Caps Lock on flashes", a.snapshot(), dict(screen="flash", kind="caps", value=True))
    step(a, mono, 1.1)
    check("still there after 1.1 s", a.snapshot()["screen"], "flash")
    step(a, mono, 0.5)
    check("gone after 1.5 s", (a.snapshot()["screen"], a.snapshot()["tiles"][0]), ("board", ("caps", True)))
    a.ime.value = "en"
    step(a, mono, 0.3)
    check("one reading of a new mode does not flash", (a.snapshot()["screen"], a.snapshot()["tiles"][2]),
          ("board", ("ime", "en")))
    step(a, mono, 0.3)
    check("input method flashes", a.snapshot(), dict(screen="flash", kind="ime", value="en"))
    step(a, mono, 2)
    a.ime.value = None
    step(a, mono, 0.3)
    check("unknown does not flash", (a.snapshot()["screen"], a.snapshot()["tiles"][2]), ("board", ("ime", None)))
    a.ime.value = "en"
    step(a, mono, 0.3)
    check("back from unknown, same mode: no flash", a.snapshot()["screen"], "board")
    a.keys.value = (True, False)
    step(a, mono, 0.3)
    check("Num Lock does not flash", (a.snapshot()["screen"], a.snapshot()["tiles"][1]), ("board", ("num", False)))
    a, mono, _ = demo()
    for mode in ("en", "zh", "en", "zh"):                      # a window passed through on the way to another
        a.ime.value = mode
        step(a, mono, 0.3)
    check("a mode seen only once never flashes", a.snapshot()["screen"], "board")
    # the focused window, not the frame around it, is asked (a hosted app: another thread, another layout)
    class FakeUser:
        focus = 22
        def GetForegroundWindow(self): return 11
        def GetWindowThreadProcessId(self, hwnd, pid): return hwnd * 10
        def GetGUIThreadInfo(self, thread, info):
            info._obj.hwndFocus = self.focus if thread == 110 else None
            return 1
        def GetKeyboardLayout(self, thread): return {110: 0x0409, 220: 0x0404}[thread]
        def SendMessageTimeoutW(self, hwnd, msg, what, lp, flags, ms, out):
            out._obj.value = 1 if hwnd == 1022 else 0
            return 1
    class FakeImm:
        def ImmGetDefaultIMEWnd(self, hwnd): return 1000 + hwnd
    w = WinIme.__new__(WinIme)
    w.u, w.imm = FakeUser(), FakeImm()
    check("the focused window is asked", w.read(), "zh")
    w.u.focus = None
    check("without one, the foreground window", w.read(), "en")
    a, mono, _ = demo(flash=False)
    a.keys.value, a.ime.value = (True, True), "en"
    step(a, mono, 0.3)
    check("flash switched off", a.snapshot()["screen"], "board")
    a, mono, _ = demo(caps=False)
    a.keys.value = (True, True)
    step(a, mono, 0.3)
    check("Caps indicator off: no flash, no tile", (a.snapshot()["screen"], [k for k, _ in a.snapshot()["tiles"]]),
          ("board", ["num", "ime"]))
    a, mono, _ = demo(sample_apps())
    a.keys.value = (True, True)
    step(a, mono, 0.3)
    check("a flash shows over ON AIR too", a.snapshot()["screen"], "flash")
    # options change while running
    a, mono, _ = demo(sample_apps())
    a.options.value = dict(DEFAULTS, mic=False, cam=False)
    step(a, mono, OPT_EVERY)
    check("new options apply", a.snapshot()["screen"], "board")
    # nothing readable (not Windows)
    class Broken:
        def read(self): raise OSError("no")
    a = App(persist=False, mono=Fake(1.0), now=Fake(T0), reg=Denied(), keys=Broken(), ime=Broken(), boot=Fake(None))
    a.tick()
    s = a.snapshot()
    check("unreadable: dashes, no crash", (s["screen"], s["tiles"], s["devices"]),
          ("board", [("caps", None), ("num", None), ("ime", None)], [("mic", None), ("cam", None)]))
    a = App(persist=False, boot=lambda: 1 / 0)
    a.made = {"reg", "keys", "ime"}
    a.tick()
    check("no readers at all", a.snapshot()["screen"], "board")
    # keys
    check("only a chord-only name, F12 left alone", (KEYS, QUIT_KEY), ({0xE8: "F13"}, False))
    check("no F-key of any keyboard is swallowed", [vk for vk in KEYS if 0x70 <= vk <= 0x87], [])
    check("INS table", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+ESC": "QUIT"})
    check("elapsed", [elapsed(x) for x in (-5, 0, 61, 3599, 3600, 90061)],
          ["00:00", "00:00", "01:01", "59:59", "1:00:00", "25:01:01"])
    # drawing: every kind of screen stays inside the safe area
    shots = [sn for _, sn in previews()]
    check("sample screens", [sn["screen"] for sn in shots], ["onair", "board", "flash"])
    long = dict(shots[0], apps=["WWWWWWWWWWWWWW"], more=12, since="25:01:01", hint=True)
    extra = [long, dict(shots[0], mic=False), dict(shots[0], cam=False, apps=[]), dict(shots[1], hint=True),
             dict(shots[1], only=True, live=True, apps=["WWWWWWWWWWWWWW"], more=3, since="1:00:00"),
             dict(shots[1], tiles=[], devices=[]), dict(shots[1], tiles=[("ime", None)], devices=[("mic", None)]),
             dict(shots[1], tiles=[("caps", True), ("ime", "ja")], devices=[("cam", True)]),
             dict(screen="flash", kind="caps", value=False)]
    extra += [dict(screen="flash", kind="ime", value=v) for v in ("zh", "en", "ja", "ko")]
    for sn in shots + extra:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", (sn["screen"], sn.get("kind"), y), True)
                break
    print("meetlight sim:", "ok" if ok else "FAILED")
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
