"""ROG AZOTH II Local AI Monitor.

What the local AI tools on this PC are doing: the models Ollama and LM Studio have loaded, the ComfyUI queue, and the
NVIDIA graphics card's load, memory, temperature and power. Only what answers is shown; INS goes to the next view.
Keys: hold INS (only INS chords are taken, normal typing is untouched; F12 is not taken):
  INS or INS+RIGHT next view   INS+LEFT previous view   INS+ESC quit      Ctrl+Alt+Q or the store's stop button quit too.
  The actions are the chord-only key names F13 and F14.
Where the data comes from, all asked on this PC (loopback addresses only, unless LAN addresses are switched on):
  Ollama     GET /api/ps and /api/tags            (port 11434)
  LM Studio  GET /api/v0/models, else /v1/models  (port 1234)
  ComfyUI    GET /queue and /system_stats         (port 8188; GET /prompt, only a count, when the queue is large)
  GPU        nvidia-smi --query-gpu=... (a hidden process with a time limit)
No internet request is ever made: no proxy, no redirects, public addresses are refused.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, calendar, ipaddress, json, math, os, queue, re, socket, struct, subprocess, sys, tempfile, threading, time
import urllib.error, urllib.request, zlib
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
APP = "localai"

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
KEYS = {0x7C: "F13", 0x7D: "F14"}                     # chord-only names: the keyboard has no F13/F14, no real key is taken
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None, "INS+UP": None, "INS+DOWN": None}

OPTIONS = {"ollama": "127.0.0.1:11434", "lmstudio": "127.0.0.1:1234", "comfyui": "127.0.0.1:8188", "lan": False,
           "lmstudio_token": "", "gpu": True}
SERVICES = ("ollama", "lm", "comfy")
SOURCES = SERVICES + ("gpu",)
ADDRESS = {"ollama": ("ollama", 11434), "lm": ("lmstudio", 1234), "comfy": ("comfyui", 8188)}   # option, default port
TITLE = {"ollama": "OLLAMA", "lm": "LM STUDIO", "comfy": "COMFYUI", "gpu": "GPU"}
COLOUR = {"ollama": SYS_TEAL, "lm": SYS_PURPLE, "comfy": SYS_YELLOW, "gpu": SYS_GREEN}
ACCENT = SYS_MINT
WHY = {"auth": "NEEDS KEY", "bad": "BAD ADDR", "lan": "LAN IS OFF", "public": "PUBLIC IP", "name": "USE AN IP"}
# seconds between two questions while a tool answers / while it does not; Ollama and LM Studio log every request
EVERY = {"ollama": (4, 5), "lm": (6, 6), "comfy": (2, 5), "gpu": (2, 15)}
TIMEOUT, SMI_TIMEOUT = 3, 5
GRACE_S = 30                                          # a tool that is only slow (timed out) keeps its last answer this long
TAGS_S, STATS_S = 30, 4                               # the installed list and ComfyUI's memory are asked less often
# The JSON parser holds Python's lock, which the keyboard hook also needs: no answer may be big enough to delay typing.
# ComfyUI's /queue carries every queued workflow in full; past the limit only the count is asked (/prompt).
LIMIT, BIG_S = 2_000_000, 60                          # BIG_S: how long until a too large /queue is tried again
DEADLINE_S = 6                                        # TIMEOUT is per read: a trickling answer needs a limit of its own
MAX_NUM = 1e15                                        # nothing here is a petabyte; larger numbers overflow sums and texts
PAGE_S, HINT_S, OPT_EVERY = 5, 8, 3
MAX_ITEMS = 100
FOREVER_S = 365 * 86400                               # keep_alive -1 gives an expiry centuries away
LAN_NETS = tuple(ipaddress.ip_network(n) for n in
                 ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "fc00::/7", "fe80::/10"))
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")
SMI_QUERY = "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit"

# ---------------------------------------------------------------- addresses: this PC only, the LAN only when asked
def address(text, port, lan):
    """An address from the store page -> (state, base URL, short label). Accepts "", a port, host, host:port,
    [v6]:port, with or without http://. state: "ok", "off", "bad", "name" (a host name other than localhost: it
    could resolve to anywhere), "lan" (a LAN address while the option is off) or "public" (never allowed)."""
    s = text.strip().lower() if isinstance(text, str) else ""
    if s in ("off", "0", "-", "no"):
        return ("off", "", "")
    if s.startswith("http://"):
        s = s[7:]
    s = s.rstrip("/")
    bad = ("bad", "", "")
    if not s:
        host, num = "127.0.0.1", str(port)
    elif re.fullmatch(r"[0-9]{1,5}", s):
        host, num = "127.0.0.1", s
    elif any(c in s for c in "/?#@% \\") or "://" in s:
        return bad
    elif s.startswith("["):
        m = re.fullmatch(r"\[([0-9a-f:.]+)\](?::([0-9]{1,5}))?", s)
        if not m:
            return bad
        host, num = m.group(1), m.group(2) or str(port)
    elif s.count(":") > 1:                               # a bare IPv6 address, no port
        host, num = s, str(port)
    else:
        host, sep, num = s.partition(":")
        if not sep:
            num = str(port)
        elif not re.fullmatch(r"[0-9]{1,5}", num):
            return bad
    if not host or not 1 <= int(num) <= 65535:
        return bad
    if host == "localhost":
        host = "127.0.0.1"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return ("name", "", "") if re.search(r"[a-z]", host) and ":" not in host else bad
    ip = getattr(ip, "ipv4_mapped", None) or ip          # ::ffff:a.b.c.d is judged as the IPv4 address inside
    if ip.is_unspecified:                                # "listen everywhere" (OLLAMA_HOST=0.0.0.0): ask this PC
        ip = ipaddress.ip_address("127.0.0.1" if ip.version == 4 else "::1")
    local = ip.is_loopback
    if not local:
        if not any(ip.version == n.version and ip in n for n in LAN_NETS):
            return ("public", "", "")
        if not lan:
            return ("lan", "", "")
    h = "[%s]" % ip if ip.version == 6 else str(ip)
    return ("ok", "http://%s:%d" % (h, int(num)), "PORT %d" % int(num) if local else str(ip).upper())

class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could lead anywhere, also off this PC: it is treated as an error."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

# an empty ProxyHandler: the system's proxy settings must never see (or forward) a request meant for this PC
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

class TooLarge(ValueError):
    pass

def local_json(url, token="", limit=LIMIT):
    head = {"Accept": "application/json", "User-Agent": "azoth-localai"}
    if token:
        head["Authorization"] = "Bearer " + token
    with OPENER.open(urllib.request.Request(url, headers=head), timeout=TIMEOUT) as r:
        data, end = bytearray(), time.monotonic() + DEADLINE_S
        while len(data) <= limit:
            chunk = r.read1(min(65536, limit + 1 - len(data)))
            if not chunk:
                break
            data += chunk
            if time.monotonic() > end:
                raise socket.timeout("answer too slow")
    if len(data) > limit:
        raise TooLarge("response too large")
    return json.loads(data.decode("utf-8", "replace"))

def clean_token(t):
    t = t.strip() if isinstance(t, str) else ""
    return t if re.fullmatch(r"[\x21-\x7e]{1,500}", t) else ""

def timed_out(e):
    kinds = (socket.timeout, TimeoutError, subprocess.TimeoutExpired)
    return isinstance(e, kinds) or isinstance(getattr(e, "reason", None), kinds)

# ---------------------------------------------------------------- nvidia-smi
def find_smi():
    """The full path of nvidia-smi or None. Never the current folder: only the driver's places and absolute PATH entries."""
    exe, out = "nvidia-smi", []
    if os.name == "nt":
        exe = "nvidia-smi.exe"
        out.append(os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", exe))
        pf = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files"
        out.append(os.path.join(pf, "NVIDIA Corporation", "NVSMI", exe))
    out += [os.path.join(d, exe) for d in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(d)]
    return next((p for p in out if os.path.isfile(p)), None)

def run_smi():
    path = find_smi()
    if not path:
        raise FileNotFoundError("nvidia-smi")
    r = subprocess.run([path, SMI_QUERY, "--format=csv,noheader,nounits"], stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=SMI_TIMEOUT,
                       creationflags=0x08000000 if os.name == "nt" else 0)          # CREATE_NO_WINDOW
    if r.returncode != 0:
        raise OSError("nvidia-smi failed")
    return r.stdout.decode("utf-8", "replace")

# ---------------------------------------------------------------- parsing
def num_of(v):
    """A number from 0 to MAX_NUM, else None ("[N/A]", "[Not Supported]", missing fields, odd types)."""
    if isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if 0 <= x <= MAX_NUM else None              # NaN fails too

def text_of(v, n=200):
    if not isinstance(v, str):
        return ""
    return " ".join("".join(c if c >= " " else " " for c in v).split())[:n]

def list_of(j, key):
    """j[key] as a list of dicts; ValueError when the answer is not of that shape (some other program on the port)."""
    v = j.get(key) if isinstance(j, dict) else None
    if not isinstance(v, list):
        raise ValueError("unexpected answer")
    return [x for x in v if isinstance(x, dict)]

def parse_time(v):
    """Ollama's RFC 3339 time (up to nanoseconds, "Z" or an offset) -> Unix seconds, or None."""
    rx = r"^(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)(?:\.\d+)?(Z|[+-]\d\d:?\d\d)?$"
    m = re.match(rx, v if isinstance(v, str) else "")
    if not m:
        return None
    y, mo, d, h, mi, s = (int(x) for x in m.groups()[:6])
    if y < 2000 or not 1 <= mo <= 12 or not 1 <= d <= 31:             # Go's zero time (year 1) means "none"
        return None
    off, z = 0, m.group(7)
    if z and z != "Z":
        off = (int(z[1:3]) * 3600 + int(z[-2:]) * 60) * (1 if z[0] == "+" else -1)
    return calendar.timegm((y, mo, d, h, mi, s, 0, 0, 0)) - off

def parse_ps(j):
    out = []
    for m in list_of(j, "models")[:MAX_ITEMS]:
        out.append(dict(name=text_of(m.get("name")) or text_of(m.get("model")), size=num_of(m.get("size")),
                        vram=num_of(m.get("size_vram")), expires=parse_time(m.get("expires_at"))))
    return out

def parse_tags(j):
    """(how many models are installed, their bytes on disk)."""
    models = list_of(j, "models")
    return len(models), sum(num_of(m.get("size")) or 0 for m in models)

def parse_lm_v0(j):
    """LM Studio's own REST list: it says which models are loaded."""
    items = list_of(j, "data")
    if items and not any("state" in m for m in items):
        raise ValueError("no state")
    loaded = [dict(name=text_of(m.get("id")), quant=text_of(m.get("quantization"), 16),
                   ctx=num_of(m.get("loaded_context_length")), kind=text_of(m.get("type"), 16))
              for m in items if m.get("state") == "loaded"]
    return dict(v0=True, models=loaded[:MAX_ITEMS], total=len(items))

def parse_lm_v1(j):
    """The OpenAI-compatible list: names only. With just-in-time loading it holds every downloaded model."""
    names = [text_of(m.get("id")) for m in list_of(j, "data")]
    names = [n for n in names if n]
    return dict(v0=False, models=[dict(name=n) for n in names[:MAX_ITEMS]], total=len(names))

def parse_queue(j):
    """ComfyUI's queue -> (ids of the running jobs, number waiting). A job is [number, prompt_id, workflow, ...]."""
    run, wait = (j.get("queue_running"), j.get("queue_pending")) if isinstance(j, dict) else (None, None)
    if not isinstance(run, list) or not isinstance(wait, list):
        raise ValueError("unexpected answer")
    ids = [str(x[1])[:80] if isinstance(x, list) and len(x) > 1 else "#%d" % i for i, x in enumerate(run)]
    return ids, len(wait)

def parse_remaining(j):
    """ComfyUI's GET /prompt -> how many jobs are running or waiting."""
    info = j.get("exec_info") if isinstance(j, dict) else None
    n = num_of(info.get("queue_remaining")) if isinstance(info, dict) else None
    if n is None:
        raise ValueError("unexpected answer")
    return int(n)

def parse_stats(j):
    devs = list_of(j, "devices")
    system = j.get("system") if isinstance(j.get("system"), dict) else {}
    out = dict(version=text_of(system.get("comfyui_version"), 16), kind="", used=None, total=None)
    if devs:
        total, free = num_of(devs[0].get("vram_total")), num_of(devs[0].get("vram_free"))
        out["kind"] = text_of(devs[0].get("type"), 12).lower()
        if total and free is not None:
            out.update(total=total, used=max(0.0, total - free))
    return out

def parse_smi(text):
    """One line per GPU: name, load %, memory used MiB, memory total MiB, temperature C, power W, power limit W."""
    out = []
    for line in str(text).splitlines():
        f = [x.strip() for x in line.split(",")]
        if len(f) < 7:
            continue
        util, used, total, temp, power, limit = (num_of(x) for x in f[-6:])
        if (util, used, total, temp, power) == (None,) * 5:
            continue
        out.append(dict(name=", ".join(f[:-6]), util=util, used=used, total=total, temp=temp, power=power, limit=limit))
    return out[:8]

# ---------------------------------------------------------------- reading one tool (mem is what is kept between reads)
def read_ollama(get, base, token, mem, now):
    models = parse_ps(get(base + "/api/ps"))
    if now - mem.get("tags_at", -1e9) >= TAGS_S:
        mem["tags_at"] = now
        try:
            mem["tags"] = parse_tags(get(base + "/api/tags"))
        except Exception:
            mem["tags"] = None
    return dict(models=models, installed=mem.get("tags"))

def read_lm(get, base, token, mem, now):
    try:
        return parse_lm_v0(get(base + "/api/v0/models", token=token))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise
    except ValueError:                                  # answered, but not that list (older versions)
        pass
    return parse_lm_v1(get(base + "/v1/models", token=token))

def read_comfy(get, base, token, mem, now):
    ids = None
    if now - mem.get("big_at", -1e9) >= BIG_S:
        try:
            ids, waiting = parse_queue(get(base + "/queue"))
            running = len(ids)
        except TooLarge:
            mem["big_at"] = now
    if ids is None:                                      # a huge queue: only its length, so no job can be timed
        n = parse_remaining(get(base + "/prompt"))
        ids, running, waiting = [], min(n, 1), max(n - 1, 0)
    if now - mem.get("stats_at", -1e9) >= STATS_S:
        mem["stats_at"] = now
        try:
            mem["stats"] = parse_stats(get(base + "/system_stats"))
        except Exception:
            mem["stats"] = None
    # no progress without a websocket: only for how long this app has seen each running job
    old = mem.get("seen", {})
    mem["seen"] = {i: old.get(i, now) for i in ids}
    return dict(running=running, waiting=waiting, since=min(mem["seen"].values()) if ids else None, stats=mem.get("stats"))

READERS = {"ollama": read_ollama, "lm": read_lm, "comfy": read_comfy}

# ---------------------------------------------------------------- the app
def ascii_only(s):
    return " ".join("".join(c for c in (s or "").upper() if c in DRAWABLE).split())

def short_model(name):
    """"hf.co/someone/Llama-3.2-GGUF:Q4_K_M" -> "LLAMA-3.2:Q4_K_M": the folder, "gguf" and ":latest" say little."""
    s = (name or "").replace("\\", "/").rstrip("/").split("/")[-1].replace("@", ":")   # LM Studio: model@quant
    s = re.sub(r"(?i)[-_.]gguf(?=$|:|\.)", "", s)
    s = re.sub(r"(?i):latest$", "", s)
    return ascii_only(s) or "MODEL"

def short_gpu(name):
    s = ascii_only(name)
    for word in ("NVIDIA", "GEFORCE", "LAPTOP GPU", "GENERATION"):
        s = s.replace(word, "")
    return " ".join(s.split()) or "NVIDIA"

def fmt_gb(b):
    """Bytes in GB (1024 based, as Task Manager counts them); small ones in MB."""
    if b is None:
        return "--"
    g = b / 1024.0 ** 3
    return "%d MB" % round(b / 1024.0 ** 2) if g < 0.95 else "%.1f GB" % g if g < 99.95 else "%d GB" % round(g)

def pair_gb(used, total):
    if used is None or total is None:
        return "--"
    g = 1024.0 ** 3
    return "%.1f / %.0f GB" % (used / g, total / g)

def fmt_left(expires, now):
    """Time until Ollama unloads a model."""
    if expires is None:
        return ""
    s = int(expires - now)
    if s > FOREVER_S:
        return "STAYS"
    if s <= 0:
        return "UNLOADING"
    if s < 600:
        return "%d:%02d" % (s // 60, s % 60)
    return "%d MIN" % (s // 60) if s < 36000 else "%d H" % (s // 3600)

def fmt_elapsed(s):
    s = int(max(0, s))
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)

def memory_text(size, vram):
    """Where an Ollama model sits: all in video memory, partly, or in ordinary memory only."""
    if size is None:
        return fmt_gb(vram) + " VRAM" if vram is not None else "--"
    if vram is None:
        return fmt_gb(size)
    if vram <= 0:
        return fmt_gb(size) + " CPU"
    if vram >= size * 0.995:
        return fmt_gb(vram) + " VRAM"
    share = min(99, max(1, round(100 * vram / size)))             # partly in video memory, the rest in ordinary memory
    return "%d%% GPU %s" % (share, fmt_gb(size).replace(" GB", "G").replace(" MB", "M"))

def whole(v):
    return None if v is None else int(round(v))

def gpu_view(g):
    """One GPU as the numbers and texts the screen shows (rounded, so that a frame is only sent for a visible change)."""
    mib = 1024.0 ** 2
    used, total = (None if v is None else v * mib for v in (g["used"], g["total"]))
    return dict(name=short_gpu(g["name"]), util=whole(g["util"]), temp=whole(g["temp"]), power=whole(g["power"]),
                limit=whole(g["limit"]), vram=pair_gb(used, total),
                frac=round(used / total, 2) if used is not None and total else None)

def lm_detail(m):
    """(what kind of file it is, how long a context it was loaded with)."""
    quant, c = ascii_only(m["quant"]), m["ctx"]
    if m["kind"] == "embeddings":
        return quant, "EMBED"
    return quant, "" if not c else "%dK CTX" % round(c / 1024) if c >= 1024 else "%d CTX" % c

def summary(key, d):
    """The one value a tool gets on the overview."""
    if key == "ollama":
        n = len(d["models"])
        return "%d LOADED" % n if n else "IDLE"
    if key == "lm":
        if not d["v0"]:
            return "%d LISTED" % d["total"]
        n = len(d["models"])
        return "%d LOADED" % n if n else "IDLE"
    if d["running"]:
        return "RUN +%d" % d["waiting"] if d["waiting"] else "RUNNING"
    return "%d WAITING" % d["waiting"] if d["waiting"] else "IDLE"

class App:
    def __init__(self, persist=True, now=time.time, get=None, smi=None, options=None):
        self.persist, self.now = persist, now
        self.get, self.smi = get or local_json, smi or run_smi
        self.fixed = options                              # sim and previews: no config file
        self.opt = self.read_options()
        self.opt_at = now()
        d = {"view": "overview"}
        self.s = load_settings(d) if persist else d
        self.lock, self.quit = threading.Lock(), threading.Event()
        self.wake = {k: threading.Event() for k in SOURCES}
        self.res, self.mem = {}, {k: {} for k in SOURCES}
        self.hint_until = now() + HINT_S
    def read_options(self):
        if self.fixed is not None:
            return dict(OPTIONS, **self.fixed)
        return load_options(OPTIONS) if self.persist else dict(OPTIONS)
    def start(self):
        for k in SOURCES:
            threading.Thread(target=self._run, args=(k,), daemon=True).start()
    def stop(self):
        self.quit.set()
        for e in self.wake.values():
            e.set()
    def _run(self, key):
        while not self.quit.is_set():
            self.wake[key].clear()
            try:
                self.poll(key)
            except Exception:
                pass
            up = self.res.get(key, {}).get("state") == "up"
            self.wake[key].wait(EVERY[key][0 if up else 1])
    def _put(self, key, state, data=None, label="", base="", slow=False, at=None):
        with self.lock:
            self.res[key] = dict(state=state, data=data, label=label, base=base, slow=slow,
                                 at=self.now() if at is None else at)
    def poll(self, key):
        """Ask one source once. Every outcome, good or bad, becomes a state of the screen."""
        opt, now = self.opt, self.now()
        base, label, token = "", "", ""
        if key == "gpu":
            if not opt["gpu"]:
                return self._put(key, "off")
        else:
            option, port = ADDRESS[key]
            state, base, label = address(opt[option], port, opt["lan"])
            if state != "ok":                             # refused or switched off: nothing is sent anywhere
                self.mem[key] = {}
                return self._put(key, state)
            if self.mem[key].get("base") != base:
                self.mem[key] = {"base": base}
            if key == "lm":
                token = clean_token(opt["lmstudio_token"])
        try:
            if key == "gpu":
                gpus = parse_smi(self.smi())
                return self._put(key, "up" if gpus else "down", gpus or None)
            data = READERS[key](self.get, base, token, self.mem[key], now)
            self._put(key, "up", data, label, base)
        except urllib.error.HTTPError as e:
            self._put(key, "auth" if e.code in (401, 403) else "down", label=label, base=base)
        except Exception as e:
            old = self.res.get(key)
            if timed_out(e) and old and old["state"] == "up" and old["base"] == base and now - old["at"] <= GRACE_S:
                self._put(key, "up", old["data"], label, base, slow=True, at=old["at"])
            else:
                self.mem[key] = {"base": base}
                self._put(key, "down", label=label, base=base)
    def refresh_options(self, now):
        if now - self.opt_at >= OPT_EVERY:
            self.opt_at = now
            new = self.read_options()
            if new != self.opt:
                self.opt = new
                for e in self.wake.values():
                    e.set()
    def views(self, res):
        return ["overview"] + [k for k in SOURCES if res.get(k, {}).get("state") == "up"]
    def on_key(self, key):
        with self.lock:
            views = self.views(self.res)
        if key in ("F13", "F14"):
            at = views.index(self.s["view"]) if self.s["view"] in views else 0
            self.s["view"] = views[(at + (1 if key == "F13" else -1)) % len(views)]
            if self.persist:
                save_settings(self.s)
        self.hint_until = self.now() + HINT_S
    def snapshot(self):
        now = self.now()
        self.refresh_options(now)
        with self.lock:
            res = dict(self.res)
        views = self.views(res)
        view = self.s["view"] if self.s["view"] in views else "overview"
        hint = now < self.hint_until and len(views) > 1
        page = int(now // PAGE_S)
        s = dict(view=view, hint=hint)
        if view == "overview":
            s["looking"] = len(views) == 1 and len(res) < len(SOURCES)
            s["rows"] = tuple((k, "SLOW" if res[k]["slow"] else summary(k, res[k]["data"]))
                              for k in SERVICES if k in views)
            s["problems"] = tuple((k, WHY[res[k]["state"]]) for k in SERVICES
                                  if res.get(k, {}).get("state") in WHY)
            s["gpu"] = gpu_view(res["gpu"]["data"][0]) if "gpu" in views else None
            s["gpu_slow"] = "gpu" in views and res["gpu"]["slow"]
            checked = []
            for k in SERVICES:
                option, port = ADDRESS[k]
                state, _, label = address(self.opt[option], port, self.opt["lan"])
                if state == "ok" and res.get(k, {}).get("state") == "auth":     # answered, but wants a token
                    state = "auth"
                if state != "off":
                    checked.append((k, WHY.get(state) or label, state != "ok"))
            s["checked"] = tuple(checked)
        elif view == "gpu":
            gpus = res["gpu"]["data"]
            i = page % len(gpus)
            s.update(gpu=gpu_view(gpus[i]), slow=res["gpu"]["slow"],
                     at="%d/%d" % (i + 1, len(gpus)) if len(gpus) > 1 else "")
        elif view == "comfy":
            d, st = res["comfy"]["data"], res["comfy"]["data"]["stats"] or {}
            s.update(slow=res["comfy"]["slow"], running=d["running"], waiting=d["waiting"],
                     seen=fmt_elapsed(now - d["since"]) if d["since"] is not None else "",
                     version=ascii_only(st.get("version", "")), cpu=st.get("kind") == "cpu",
                     vram=pair_gb(st.get("used"), st.get("total")),
                     frac=round(st["used"] / st["total"], 2) if st.get("total") else None)
        else:
            d = res[view]["data"]
            per = 4 if view == "lm" and not d["v0"] else 2
            pages = max(1, (len(d["models"]) + per - 1) // per)
            shown = d["models"][(page % pages) * per:][:per]
            if view == "ollama":
                cards = tuple((short_model(m["name"]), memory_text(m["size"], m["vram"]), fmt_left(m["expires"], now))
                              for m in shown)
                inst = d["installed"]
                note = "%d INSTALLED  %s" % (inst[0], fmt_gb(inst[1])) if inst else ""
            elif d["v0"]:
                cards = tuple((short_model(m["name"]),) + lm_detail(m) for m in shown)
                note = "%d DOWNLOADED" % d["total"]
            else:
                cards = tuple((short_model(m["name"]), "", "") for m in shown)
                note = "LOADED STATE UNKNOWN"
            s.update(slow=res[view]["slow"], v0=d.get("v0", True), count=d.get("total") if view == "lm" and not d["v0"]
                     else len(d["models"]), cards=cards, note=note, at="%d/%d" % (page % pages + 1, pages) if pages > 1 else "")
        return s
# ---------------------------------------------------------------- drawing
def squeeze(s, width, size, weight=0.15):
    """The text shortened in the middle to fit: a model's name starts with what it is and ends with which one."""
    if smooth_width(s, size, weight) <= width:
        return s
    for keep in range(len(s) - 1, 3, -1):
        head = (keep * 3 + 4) // 5
        t = s[:head].rstrip(" -_.:") + ".." + s[len(s) - (keep - head):].lstrip(" -_.:")
        if smooth_width(t, size, weight) <= width:
            return t
    return s[:3] + ".."

def fit_words(s, width, size, weight=0.15):
    """A detail line that is too wide loses its last words instead of being cut in the middle."""
    words = s.split(" ")
    while len(words) > 1 and smooth_width(" ".join(words), size, weight) > width:
        words.pop()
    return squeeze(" ".join(words).rstrip(), width, size, weight)

def heat(t):
    return SYS_RED if t >= 85 else SYS_ORANGE if t >= 75 else LABEL

def hint_line(cv, s, caption="", color=GRAY1):
    if s["hint"]:
        footer(cv, "%s NEXT  %s BACK" % (ins_label("F13", INS_KEYS), ins_label("F14", INS_KEYS)))
    elif caption:
        footer(cv, caption, color)

def draw_nothing(cv, s):
    header(cv, "LOCAL AI", ACCENT)
    wrong = any(problem for _, _, problem in s["checked"])          # an address refused, or a token wanted
    t = "CHECK SETTINGS" if wrong else "NOTHING RUNNING"
    csmooth(cv, t, 16, fit_size(t, R - L, (10, 9, 8), 0.17), LABEL, 0.17)
    for i, (k, label, problem) in enumerate(s["checked"]):
        y = 33 + i * 12
        cv.dot(L + 3, y + 3.5, 2, GRAY3)
        draw_smooth(cv, TITLE[k], L + 9, y, 7, LABEL2, 0.15)
        if smooth_width(label, 7) > R - L - 13 - smooth_width(TITLE[k], 7):
            label = "LAN"                                # a long address would run into the name
        rsmooth(cv, label, R, y, 7, SYS_ORANGE if problem else GRAY2, 0.15)
    footer(cv, "SET ON THE STORE PAGE" if wrong else "START ONE, IT SHOWS UP" if s["checked"] else "TOOLS ARE SWITCHED OFF")

def draw_overview(cv, s):
    if s["looking"]:
        header(cv, "LOCAL AI", ACCENT)
        csmooth(cv, "LOOKING...", 39, 9, LABEL2, 0.15)
        return
    g = s["gpu"]
    if not s["rows"] and g is None:
        return draw_nothing(cv, s)
    header(cv, "LOCAL AI", ACCENT, "INS NEXT" if s["hint"] else "")
    rows = [(k, v, SYS_ORANGE if v == "SLOW" else COLOUR[k] if v not in ("IDLE",) else GRAY1) for k, v in s["rows"]]
    rows += [(k, why, SYS_ORANGE) for k, why in s["problems"]]
    for i, (k, value, colour) in enumerate(rows[:3]):
        y = 13 + i * 15
        cv.rrect(X0 + 1, y, X1 - X0 - 1, 13, 5, GRAY6)
        cv.dot(L + 4, y + 6.5, 2.5, COLOUR[k])
        draw_smooth(cv, TITLE[k], L + 10, y + 3, 7, LABEL, 0.16)
        rsmooth(cv, value, R - 2, y + 3, 7, colour, 0.16)
    if not s["rows"] and len(rows) < 3:                  # three problem rows leave no room (and say it already)
        y = 13 + len(rows[:3]) * 15
        csmooth(cv, "NO AI TOOL RUNNING", y + 6 if rows else 28, 7, LABEL2, 0.15)
    if g is None:
        hint_line(cv, s)
        return
    y = 58 if s["rows"] or s["problems"] else 45
    for name, frac, value in (("GPU", None if g["util"] is None else g["util"] / 100.0,
                               "--" if g["util"] is None else "%d%%" % g["util"]),
                              ("VRAM", g["frac"], "--" if g["frac"] is None else "%d%%" % round(g["frac"] * 100))):
        draw_smooth(cv, name, L, y, 7, COLOUR["gpu"], 0.16)
        bar(cv, L + 29, y + 1, R - L - 56, 5, frac or 0, SYS_GREEN if name == "GPU" else SYS_CYAN)
        rsmooth(cv, value, R, y, 7, LABEL, 0.15)
        y += 9
    if s["hint"]:
        hint_line(cv, s)
    elif s["gpu_slow"]:
        footer(cv, "GPU READING IS SLOW", SYS_ORANGE)
    else:
        if g["temp"] is not None:
            draw_smooth(cv, "%d\u00b0C" % g["temp"], L, y, 7, heat(g["temp"]) if g["temp"] >= 75 else LABEL2, 0.15)
        if g["power"] is not None:
            rsmooth(cv, "%d W" % g["power"], R, y, 7, LABEL2, 0.15)

def draw_models(cv, s):
    key, colour = s["view"], COLOUR[s["view"]]
    listed = key == "lm" and not s["v0"]
    right = "SLOW" if s["slow"] else "%d %s" % (s["count"], "LISTED" if listed else "LOADED") if s["count"] else ""
    header(cv, TITLE[key], colour, right, SYS_ORANGE if s["slow"] else LABEL2)
    caption = ("%s  " % s["at"] if s["at"] else "") + s["note"]
    if caption and smooth_width(caption, 7) > R - L:
        caption = s["note"]
    if not s["cards"]:
        csmooth(cv, "IDLE", 29, 16, GRAY1, 0.17)
        csmooth(cv, "NO MODEL LOADED", 53, 7, LABEL2, 0.15)
    elif listed:
        for i, (name, _, _) in enumerate(s["cards"]):
            y = 15 + i * 15
            cv.dot(L + 2, y + 3.5, 2, colour)
            draw_smooth(cv, squeeze(name, R - L - 8, 7), L + 8, y, 7, LABEL, 0.15)
    else:
        for i, (name, detail, right) in enumerate(s["cards"]):
            y = 13 + i * 31
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 29, 5, GRAY6)
            draw_smooth(cv, squeeze(name, R - L - 6, 8, 0.16), L + 3, y + 5, 8, LABEL, 0.16)
            rw = smooth_width(right, 7, 0.16) if right else 0
            draw_smooth(cv, fit_words(detail, R - L - rw - 9, 7), L + 3, y + 18, 7, LABEL2, 0.15)
            if right:
                rsmooth(cv, right, R - 3, y + 18, 7, SYS_ORANGE if right == "UNLOADING" else colour, 0.16)
    hint_line(cv, s, caption)

def draw_comfy(cv, s):
    colour = COLOUR["comfy"]
    ver = s["version"] if s["version"].startswith("V") or not s["version"] else "V" + s["version"]
    right = "SLOW" if s["slow"] else ver if smooth_width(ver, 7) <= 50 else ""
    header(cv, "COMFYUI", colour, right, SYS_ORANGE if s["slow"] else GRAY2)
    big = "RUNNING" if s["running"] else "WAITING" if s["waiting"] else "IDLE"
    csmooth(cv, big, 17, fit_size(big, R - L, (16, 14, 12), 0.17), colour if s["running"] else GRAY1, 0.17)
    if s["running"] and s["seen"]:
        csmooth(cv, "SEEN FOR " + s["seen"], 38, 7, LABEL2, 0.15)
    q = "%d IN QUEUE" % s["waiting"] if s["waiting"] else "QUEUE EMPTY"
    csmooth(cv, q, 50, 8, LABEL if s["waiting"] else GRAY2, 0.16)
    if s["cpu"]:
        csmooth(cv, "CPU MODE", 66, 7, LABEL2, 0.15)
    elif s["frac"] is not None:
        draw_smooth(cv, "VRAM", L, 63, 7, LABEL2, 0.15)
        rsmooth(cv, s["vram"], R, 63, 7, LABEL, 0.15)
        bar(cv, L, 72, R - L + 1, 4, s["frac"], SYS_CYAN)
    hint_line(cv, s)

def draw_gpu(cv, s):
    g = s["gpu"]
    name = (s["at"] + " " if s["at"] else "") + g["name"]
    header(cv, "GPU", COLOUR["gpu"], "SLOW" if s["slow"] else squeeze(name, 88, 8, 0.14),
           SYS_ORANGE if s["slow"] else LABEL2)
    cx, cy = L + 25, 36
    cv.ring(cx, cy, 21, 5.5, GRAY5)
    if g["util"]:
        cv.ring(cx, cy, 21, 5.5, SYS_GREEN, g["util"] / 100.0)
    t = "--" if g["util"] is None else "%d" % g["util"]
    size = 14 if len(t) < 3 else 11
    csmooth(cv, t, cy - size // 2 - 3, size, LABEL, 0.16, cx=cx)
    csmooth(cv, "%", cy + 7, 7, LABEL2, 0.16, cx=cx)
    x = L + 58
    draw_smooth(cv, "TEMP", x, 14, 7, LABEL2, 0.15)
    draw_smooth(cv, "--" if g["temp"] is None else "%d\u00b0C" % g["temp"], x, 23, 11,
                GRAY2 if g["temp"] is None else heat(g["temp"]), 0.16)
    draw_smooth(cv, "POWER", x, 39, 7, LABEL2, 0.15)
    draw_smooth(cv, "--" if g["power"] is None else "%d W" % g["power"], x, 48, 11,
                GRAY2 if g["power"] is None else LABEL, 0.16)
    draw_smooth(cv, "VRAM", L, 63, 7, LABEL2, 0.15)
    rsmooth(cv, g["vram"], R, 63, 7, LABEL, 0.15)
    bar(cv, L, 72, R - L + 1, 4, g["frac"] or 0, SYS_CYAN)
    hint_line(cv, s)

def render(s):
    cv = Canvas()
    {"overview": draw_overview, "ollama": draw_models, "lm": draw_models, "comfy": draw_comfy,
     "gpu": draw_gpu}[s["view"]](cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks: made-up answers, a fixed clock
T0 = 1_800_000_000.0
GB = 1024 ** 3

def stamp(t, frac=".123456789", zone="+08:00"):
    off = 0 if zone == "Z" else (1 if zone[0] == "+" else -1) * (int(zone[1:3]) * 3600 + int(zone[-2:]) * 60)
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t + off)) + frac + zone

SAMPLE = {
    "/api/ps": {"models": [
        {"name": "llama3.2:3b", "model": "llama3.2:3b", "size": int(3.4 * GB), "size_vram": int(3.4 * GB),
         "expires_at": stamp(T0 + 272)},
        {"name": "hf.co/someone/Qwen2.5-Coder-14B-Instruct-GGUF:Q4_K_M", "size": int(10.2 * GB),
         "size_vram": int(7.1 * GB), "expires_at": stamp(T0 + 1500)}]},
    "/api/tags": {"models": [{"name": "m%d" % i, "size": int(4.5 * GB)} for i in range(9)]},
    "/api/v0/models": {"object": "list", "data": [
        {"id": "gemma-3-12b-it", "type": "vlm", "quantization": "Q4_K_M", "state": "loaded", "loaded_context_length": 8192},
        {"id": "text-embedding-nomic-embed-text-v1.5", "type": "embeddings", "state": "not-loaded"},
        {"id": "mistral-7b-instruct-v0.3", "type": "llm", "state": "not-loaded"}]},
    "/v1/models": {"object": "list", "data": [{"id": "gemma-3-12b-it"}, {"id": "mistral-7b-instruct-v0.3"}]},
    "/queue": {"queue_running": [[7, "job-a", {}, {}, []]],
               "queue_pending": [[8, "job-b", {}, {}, []], [9, "job-c", {}, {}, []]]},
    "/system_stats": {"system": {"comfyui_version": "0.3.40"}, "devices": [
        {"name": "cuda:0 NVIDIA GeForce RTX 4090", "type": "cuda", "vram_total": 24 * GB, "vram_free": int(8.5 * GB)}]},
}
SMI_SAMPLE = "NVIDIA GeForce RTX 4090, 76, 15872, 24564, 68, 312.45, 450.00\n"

class Clock:
    def __init__(self, t=T0): self.t = t
    def __call__(self): return self.t

class FakeLocal:
    """Answers by path; an exception as the answer is raised. Remembers what was asked, with which token."""
    def __init__(self, answers):
        self.answers, self.asked, self.tokens = dict(answers), [], []
    def __call__(self, url, token="", limit=LIMIT):
        self.asked.append(url)
        self.tokens.append(token)
        a = self.answers.get(url[url.index("/", 8):], ConnectionRefusedError())
        if isinstance(a, BaseException):
            raise a
        return json.loads(json.dumps(a))

def fake_smi(text=SMI_SAMPLE):
    def run():
        if isinstance(text, BaseException):
            raise text
        return text
    return run

def _demo(answers=SAMPLE, smi=SMI_SAMPLE, view="overview", options=None, later=0, clock=None):
    clock = clock or Clock()
    a = App(persist=False, now=clock, get=FakeLocal(answers), smi=fake_smi(smi), options=options or {})
    for k in SOURCES:
        a.poll(k)
    a.s["view"] = view
    a.hint_until = 0
    clock.t += later
    return a

def previews():
    return [("1_overview.png", _demo().snapshot()), ("2_models.png", _demo(view="ollama").snapshot()),
            ("3_comfyui.png", _demo(view="comfy", later=83).snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def drawn_inside(name, snap):
        px = render(snap).px
        out = any(px[(y * W + x) * 3 + c] for y in range(H) for x in range(W) if not X0 <= x <= X1 for c in range(3))
        check(name + ": inside the safe area", out, False)
        check(name + ": something drawn", any(px), True)

    check("only chord-only keys, F12 left alone", (sorted(KEYS), QUIT_KEY), ([0x7C, 0x7D], False))
    with open(__file__, encoding="utf-8") as f:          # the store build refuses anything that looks like an address
        check("no e-mail-like text in the source", re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", f.read()), [])
    check("INS table", ins_table(KEYS, INS_KEYS),
          {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ESC": "QUIT"})

    # addresses: loopback by itself, the LAN only when asked, the internet never
    lo = ("ok", "http://127.0.0.1:11434", "PORT 11434")
    for text in ("", "  ", "11434", "127.0.0.1", "127.0.0.1:11434", "localhost:11434", "http://LocalHost:11434/", "0.0.0.0"):
        check("loopback %r" % text, address(text, 11434, False), lo)
    check("other port", address("8000", 8188, False), ("ok", "http://127.0.0.1:8000", "PORT 8000"))
    check("IPv6 loopback", (address("[::1]:5", 1, False)[1], address("::1", 1234, False)[1]),
          ("http://[::1]:5", "http://[::1]:1234"))
    check("LAN refused by default", address("192.168.1.20:11434", 1, False)[0], "lan")
    check("LAN when asked", address("192.168.1.20:11434", 1, True),
          ("ok", "http://192.168.1.20:11434", "192.168.1.20"))
    for text in ("8.8.8.8", "8.8.8.8:80", "172.32.0.1", "100.64.0.1", "[2001:4860::1]:80", "::ffff:8.8.8.8"):
        check("public refused %r" % text, (address(text, 1, True)[0], address(text, 1, False)[0]), ("public",) * 2)
    for text in ("example.com", "my-pc:11434", "localhost.example.com", "127.0.0.1.nip.io"):
        check("host name refused %r" % text, address(text, 1, True)[0], "name")
    for text in ("https://127.0.0.1", "127.0.0.1:0", "70000", "127.0.0.1:x", "127.0.0.1/api", "a\x40127.0.0.1", "127.1",
                 "2130706433:80", "[::1", ":80", "127.0.0.1#x", "127.0.0.1:80?x"):
        check("not an address %r" % text, address(text, 1, True)[0] in ("bad", "public"), True)
    check("off", [address(t, 1, True)[0] for t in ("off", "OFF", "0")], ["off"] * 3)
    check("no redirect is followed", NoRedirect().redirect_request(None, None, 302, "", {}, "http://8.8.8.8/"), None)
    check("no proxy", [h for h in OPENER.handlers if isinstance(h, urllib.request.ProxyHandler) and h.proxies], [])

    # parsing
    check("time with nanoseconds and offset", parse_time("2026-01-02T03:04:05.999999999-07:00"),
          calendar.timegm((2026, 1, 2, 10, 4, 5, 0, 0, 0)))
    check("time Z", parse_time("2026-01-02T03:04:05Z"), calendar.timegm((2026, 1, 2, 3, 4, 5, 0, 0, 0)))
    check("sample round trip", parse_time(stamp(T0, zone="-05:30")), T0)
    check("no time", [parse_time(v) for v in (None, "", "0001-01-01T00:00:00Z", "soon", 5)], [None] * 5)
    check("countdown", [fmt_left(T0 + d, T0) for d in (272, 5, 0, -9, 600, 36000, 10 ** 10)] + [fmt_left(None, T0)],
          ["4:32", "0:05", "UNLOADING", "UNLOADING", "10 MIN", "10 H", "STAYS", ""])
    check("where the model sits", [memory_text(4 * GB, v) for v in (4 * GB, 0, 3 * GB, None)] + [memory_text(None, None)],
          ["4.0 GB VRAM", "4.0 GB CPU", "75% GPU 4.0G", "4.0 GB", "--"])
    check("sizes", [fmt_gb(v) for v in (None, 300 * 1024 ** 2, 1.5 * GB, 120 * GB)], ["--", "300 MB", "1.5 GB", "120 GB"])
    check("names", [short_model(n) for n in ("llama3:latest", "hf.co/a/Qwen-GGUF:Q4", "a\\b\\x-gguf.Q4.gguf", "模型")],
          ["LLAMA3", "QWEN:Q4", "X.Q4", "MODEL"])
    g = parse_smi(SMI_SAMPLE + "Tesla X, [N/A], 10, 100, [Not Supported], N/A, [N/A]\nNo devices were found\n")
    check("two GPUs", (len(g), g[0]["util"], g[0]["used"], g[0]["power"], g[1]["util"], g[1]["temp"], g[1]["total"]),
          (2, 76.0, 15872.0, 312.45, None, None, 100.0))
    check("GPU texts", (gpu_view(g[0])["name"], gpu_view(g[0])["vram"], gpu_view(g[0])["power"], gpu_view(g[1])["vram"][:3]),
          ("RTX 4090", "15.5 / 24 GB", 312, "0.0"))
    check("broken nvidia-smi output", parse_smi("NVIDIA-SMI has failed because it couldn't communicate, x"), [])
    check("lm v0", (parse_lm_v0(SAMPLE["/api/v0/models"])["total"], [m["name"] for m in
                    parse_lm_v0(SAMPLE["/api/v0/models"])["models"]]), (3, ["gemma-3-12b-it"]))
    check("queue", parse_queue(SAMPLE["/queue"]), (["job-a"], 2))
    for bad in (None, [], {"models": 3}, {"error": "Unexpected endpoint"}):
        for fn in (parse_ps, parse_tags, parse_lm_v0, parse_lm_v1, parse_queue, parse_stats):
            try:
                fn(bad); check("shape refused by " + fn.__name__, bad, "ValueError")
            except ValueError:
                pass

    # hostile numbers, long labels, big or trickling answers
    huge = {"/api/ps": {"models": []}, "/api/tags": {"models": [{"size": 1e308}, {"size": 1e308}]}}
    a = _demo(huge, smi="X, 1, 1e308, 1e308, 1, 1, 1\n", view="ollama")
    drawn_inside("huge sizes", a.snapshot())
    a.s["view"] = "overview"
    drawn_inside("huge GPU numbers", a.snapshot())
    check("huge, negative and NaN are no numbers", [num_of(v) for v in (1e308, -1, "nan", "inf")], [None] * 4)
    check("LM Studio's model@quant", short_model("qwen2.5-7b\x40q4_k_m"), "QWEN2.5-7B:Q4_K_M")

    def spot(snap, x0, y0, x1, y1):
        px = render(snap).px
        return b"".join(bytes(px[(y * W + x0) * 3:(y * W + x1) * 3]) for y in range(y0, y1))
    off = {"ollama": "192.168.1.9", "lmstudio": "192.168.1.9", "comfyui": "192.168.1.9"}
    s = _demo(options=off).snapshot()
    check("three problems and a GPU: the bars are not written over",
          spot(s, X0, 57, X1 + 1, 76), spot(dict(s, rows=(("ollama", "IDLE"),), problems=()), X0, 57, X1 + 1, 76))
    drawn_inside("three problems", s)
    far = {"ollama": "[fd12:3456:789a:bcde:1234:5678:9abc:def0]", "lmstudio": "192.168.100.200", "lan": True, "comfyui": "off"}
    s = _demo({}, smi=FileNotFoundError(), options=far).snapshot()
    drawn_inside("long LAN addresses", s)
    check("a long address is shortened", spot(s, X0, 33, X1 + 1, 52),
          spot(dict(s, checked=tuple((k, "LAN", bad) for k, _, bad in s["checked"])), X0, 33, X1 + 1, 52))

    real_opener, real_time = OPENER.open, time.monotonic
    class Trickle:
        def __init__(self, step): self.step, self.n = step, 0
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read1(self, size):
            self.n += 1
            return b" " * min(size, self.step) if self.n < 1000 else b""
    ticks = iter(range(0, 100000, 2))
    try:
        for step, want, clock in ((1, "timeout", lambda: next(ticks)), (65536, "TooLarge", lambda: 0)):
            OPENER.open = lambda req, timeout=None, step=step: Trickle(step)
            time.monotonic = clock
            try:
                local_json("http://127.0.0.1:1/x"); got = "answered"
            except Exception as e:
                got = "timeout" if timed_out(e) else type(e).__name__
            check("endless answer %d" % step, got, want)
    finally:
        OPENER.open, time.monotonic = real_opener, real_time

    big = dict(SAMPLE, **{"/queue": TooLarge(), "/prompt": {"exec_info": {"queue_remaining": 700}}})
    c = Clock()
    a = _demo(big, view="comfy", clock=c)
    s = a.snapshot()
    check("huge queue: only counted", (s["running"], s["waiting"], s["seen"]), (1, 699, ""))
    drawn_inside("huge queue", s)
    del a.get.asked[:]
    a.poll("comfy")
    check("a huge queue is not fetched again at once", any(u.endswith("/queue") for u in a.get.asked), False)
    a.get.answers["/queue"] = SAMPLE["/queue"]
    c.t += BIG_S; a.poll("comfy")
    check("small again: counted in full", (a.snapshot()["waiting"], a.snapshot()["seen"]), (2, "0:00"))
    for bad in (None, {}, {"exec_info": []}, {"exec_info": {"queue_remaining": "x"}}):
        try:
            parse_remaining(bad); check("shape refused by parse_remaining", bad, "ValueError")
        except ValueError:
            pass

    # polling, states
    a = _demo()
    s = a.snapshot()
    check("all answer", s["rows"], (("ollama", "2 LOADED"), ("lm", "1 LOADED"), ("comfy", "RUN +2")))
    check("only the local ports were asked", sorted(set(u.rsplit(":", 1)[0] for u in a.get.asked)), ["http://127.0.0.1"])
    check("views", a.views(a.res), ["overview", "ollama", "lm", "comfy", "gpu"])
    seen = []
    for _ in range(5):
        a.on_key("F13"); seen.append(a.snapshot()["view"])
    check("INS goes round", seen, ["ollama", "lm", "comfy", "gpu", "overview"])
    a.on_key("F14")
    check("back", a.snapshot()["view"], "gpu")
    check("hint after a key", a.snapshot()["hint"], True)
    for view in a.views(a.res):
        for hint in (0, 1e12):
            a.s["view"], a.hint_until = view, hint
            drawn_inside(view, a.snapshot())
    s = _demo(view="ollama").snapshot()
    check("ollama cards", (s["cards"][0], s["cards"][1][2], s["note"], s["count"]),
          (("LLAMA3.2:3B", "3.4 GB VRAM", "4:32"), "25 MIN", "9 INSTALLED  40.5 GB", 2))
    check("lm cards", _demo(view="lm").snapshot()["cards"], (("GEMMA-3-12B-IT", "Q4_K_M", "8K CTX"),))
    s = _demo(view="comfy", later=83).snapshot()
    check("comfy", (s["running"], s["waiting"], s["seen"], s["vram"], s["frac"]), (1, 2, "1:23", "15.5 / 24 GB", 0.65))
    old = _demo(dict(SAMPLE, **{"/api/v0/models": urllib.error.HTTPError("u", 404, "no", {}, None)}), view="lm")
    s = old.snapshot()
    check("older LM Studio: the plain list", (s["v0"], s["count"], s["note"]), (False, 2, "LOADED STATE UNKNOWN"))
    drawn_inside("lm list", s)
    s = _demo(dict(SAMPLE, **{"/api/v0/models": {"error": "Unexpected endpoint"}}), view="lm").snapshot()
    check("an error object also falls back", s["v0"], False)

    idle = {"/api/ps": {"models": []}, "/api/tags": {"models": []}, "/queue": {"queue_running": [], "queue_pending": []},
            "/api/v0/models": {"data": []}}
    a = _demo(idle)
    check("idle", a.snapshot()["rows"], (("ollama", "IDLE"), ("lm", "IDLE"), ("comfy", "IDLE")))
    for view in ("overview", "ollama", "lm", "comfy"):
        a.s["view"] = view
        drawn_inside("idle " + view, a.snapshot())

    none = _demo({}, smi=FileNotFoundError())
    s = none.snapshot()
    check("nothing running", (s["rows"], s["gpu"], s["looking"], s["hint"], [c[0] for c in s["checked"]]),
          ((), None, False, False, list(SERVICES)))
    none.on_key("F13")
    check("INS with nothing running", none.snapshot()["view"], "overview")
    drawn_inside("nothing", s)
    fresh = App(persist=False, now=Clock(), get=FakeLocal({}), smi=fake_smi(""), options={})
    check("before the first answers", fresh.snapshot()["looking"], True)
    drawn_inside("looking", fresh.snapshot())
    s = _demo({}).snapshot()
    check("only the GPU", (s["rows"], s["gpu"]["util"]), ((), 76))
    drawn_inside("only the GPU", s)
    s = _demo(smi=OSError()).snapshot()
    check("no NVIDIA card", s["gpu"], None)
    drawn_inside("no GPU", s)
    check("GPU switched off", _demo(options={"gpu": False}).snapshot()["gpu"], None)

    # refused addresses are never asked; the token goes only to LM Studio
    a = _demo(options={"ollama": "192.168.1.9", "comfyui": "example.com", "lmstudio_token": " secret-1 "})
    s = a.snapshot()
    check("refused", s["problems"], (("ollama", "LAN IS OFF"), ("comfy", "USE AN IP")))
    check("nothing sent to them", all(u.startswith("http://127.0.0.1:1234/") for u in a.get.asked), True)
    check("token sent to LM Studio", set(a.get.tokens), {"secret-1"})
    drawn_inside("problems", s)
    a = _demo(options={"lmstudio_token": "secret-1", "lmstudio": "off"})
    check("LM Studio off: no token anywhere, no row", (set(a.get.tokens), [r[0] for r in a.snapshot()["rows"]]),
          ({""}, ["ollama", "comfy"]))
    check("odd token dropped", [clean_token(t) for t in ("a b", "a\r\nX: y", "\u4e00", None)], [""] * 4)
    a = _demo(options={"ollama": "10.0.0.5", "lan": True})
    check("LAN switched on", "http://10.0.0.5:11434/api/ps" in a.get.asked, True)
    denied = {p: urllib.error.HTTPError("u", 401, "no", {}, None) for p in ("/api/v0/models", "/v1/models")}
    s = _demo(denied, smi=OSError()).snapshot()
    check("token needed", (s["problems"], s["rows"]), ((("lm", "NEEDS KEY"),), ()))
    check("token needed is shown", s["checked"][1], ("lm", "NEEDS KEY", True))
    drawn_inside("token needed", s)
    check("a problem never runs into the longest name",
          [w for w in WHY.values() if smooth_width("LM STUDIO", 7, 0.16) + smooth_width(w, 7, 0.16) > R - L - 14], [])

    # a slow tool keeps its answer for a while, a closed one disappears at once
    c = Clock()
    a = _demo(clock=c, view="comfy")
    a.get.answers["/queue"] = urllib.error.URLError(socket.timeout())
    c.t += 10; a.poll("comfy")
    s = a.snapshot()
    check("slow: kept", (s["view"], s["slow"], s["running"]), ("comfy", True, 1))
    drawn_inside("slow", s)
    c.t += GRACE_S; a.poll("comfy")
    check("slow too long: gone", a.snapshot()["view"], "overview")
    check("the chosen view is remembered", a.s["view"], "comfy")
    a.get.answers["/queue"] = SAMPLE["/queue"]
    a.poll("comfy")
    check("back again, timed anew", (a.snapshot()["view"], a.snapshot()["seen"]), ("comfy", "0:00"))
    a.get.answers["/queue"] = urllib.error.URLError(ConnectionRefusedError())
    a.poll("comfy")
    check("closed: gone at once", a.views(a.res), ["overview", "ollama", "lm", "gpu"])
    a.poll("gpu")
    a.smi = fake_smi(subprocess.TimeoutExpired("nvidia-smi", 5))
    a.poll("gpu")
    check("slow nvidia-smi keeps the reading", (a.res["gpu"]["slow"], a.snapshot()["gpu_slow"]), (True, True))
    for view in ("overview", "gpu"):
        a.s["view"] = view
        drawn_inside("slow GPU " + view, a.snapshot())

    # many models and GPUs are shown in turns
    many = {"/api/ps": {"models": [{"name": "model-%d" % i} for i in range(5)]}}
    two = SMI_SAMPLE + "NVIDIA GeForce RTX 4080 SUPER, 100, 1, 16376, 91, 300, 320\n"
    c = Clock()
    a = _demo(many, smi=two, view="ollama", clock=c)
    first = a.snapshot()
    c.t += PAGE_S
    check("pages of models", (first["at"][-2:], a.snapshot()["cards"] != first["cards"]), ("/3", True))
    drawn_inside("many models", first)
    a.s["view"] = "gpu"
    one = a.snapshot()
    c.t += PAGE_S
    other = a.snapshot()
    check("GPUs in turns", {one["gpu"]["name"], other["gpu"]["name"]}, {"RTX 4090", "RTX 4080 SUPER"})
    drawn_inside("second GPU", one); drawn_inside("second GPU", other)
    long = "W" * 80
    s = _demo({"/api/ps": {"models": [{"name": long, "size": 999 * GB, "size_vram": 500 * GB,
                                       "expires_at": stamp(T0 - 5)}]}}, view="ollama").snapshot()
    drawn_inside("very long name", s)
    check("squeezed to fit", smooth_width(squeeze(long, 100, 8), 8) <= 100, True)
    for _, sn in previews():
        drawn_inside("preview", sn)
    print("localai sim:", "ok" if ok else "FAILED")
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
