"""ROG AZOTH II Claude Code Remote.

Use the keyboard screen as a remote control for Claude Code running in a terminal on this PC: switch its permission
mode (Shift+Tab) and fire its keyboard shortcuts and slash commands with one INS chord. Keys are sent ONLY to the
terminal window whose title contains the "window" option text (default "claude") and ONLY while that window is the
foreground window (or, with the "focus" option on, after it has been brought to the front). Nothing else is ever
typed anywhere. The permission mode cannot be read, so the mode on screen is an ASSUMPTION (marked "?").
Not affiliated with Anthropic.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS send the selected action (MODE at start)   INS+< / INS+> previous / next action   INS+UP / INS+DOWN next group
  INS+1..4 quick slots   INS+BACKSPACE assumed mode = DEFAULT   INS+SPACE the assumed mode is right   INS+ENTER setup
  Spare keys: F9 send   F10 next action   F11 previous action   F12 quit
Windows only: windows are found with EnumWindows, keys are sent with SendInput. Nothing leaves this PC.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, json, math, os, queue, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "claudekeys"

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
# Names for the INS chords live on key codes no keyboard has (0x88-0x8F, 0x97), so they are never typed by accident.
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x88: "GUP", 0x89: "GDN", 0x8A: "S1", 0x8B: "S2", 0x8C: "S3", 0x8D: "S4",
        0x8E: "RESET", 0x8F: "SETUP", 0x97: "OK"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F11", "INS+UP": "GUP", "INS+DOWN": "GDN",
            "INS+1": "S1", "INS+2": "S2", "INS+3": "S3", "INS+4": "S4", "INS+BACKSPACE": "RESET",
            "INS+SPACE": "OK", "INS+ENTER": "SETUP"}

VK_SHIFT, VK_CONTROL, VK_MENU, VK_TAB, VK_RETURN = 0x10, 0x11, 0x12, 0x09, 0x0D
MODS = {"shift": VK_SHIFT, "ctrl": VK_CONTROL, "alt": VK_MENU}
NAMED = {"esc": 0x1B, "enter": 0x0D, "tab": 0x09, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "home": 0x24,
         "end": 0x23, "pgup": 0x21, "pgdn": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28}
NAMED.update({"f%d" % i: 0x6F + i for i in range(1, 13)})
NAMED.update({chr(0x30 + i): 0x30 + i for i in range(10)})
NAMED.update({chr(0x61 + i): 0x41 + i for i in range(26)})
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E}     # arrows, Home/End, PgUp/PgDn, Ins/Del
VK_NAMES = {0x10: "SHIFT", 0x11: "CTRL", 0x12: "ALT", 0x1B: "ESC", 0x0D: "ENTER", 0x09: "TAB", 0x20: "SPACE",
            0x08: "BKSP", 0x2E: "DEL", 0x24: "HOME", 0x23: "END", 0x21: "PGUP", 0x22: "PGDN", 0x25: "LEFT",
            0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN"}
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")
MAX_TEXT, MAX_STEPS, MAX_LABEL, MAX_EXTRA = 100, 8, 12, 12
GAP_S, FOCUS_WAIT_S = 0.015, 0.15          # between keys; after bringing the window to the front
CONFIRM_S, MSG_S, HINT_S, OPT_S, SCAN_S = 4.0, 4.0, 5.0, 3.0, 1.5
# never send to a browser tab that merely has "Claude" in its title (claude.ai), nor to the file manager
NOT_TERMINALS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "iexplore.exe",
                 "explorer.exe", "claude.exe"}
GROUPS = ("MODES", "KEYS", "SLASH", "CUSTOM")
MODE_NAMES = ("DEFAULT", "ACCEPT EDITS", "PLAN", "AUTO")
MODE_COLORS = (LABEL2, SYS_GREEN, SYS_BLUE, SYS_ORANGE)
DEFAULTS = {"window": "claude", "focus": False, "modes": 3, "slot1": "mode", "slot2": "esc", "slot3": "enter",
            "slot4": "one", "extra": [], "beep": False}

# ---------------------------------------------------------------- the action table: (id, group, label, what is sent, confirm)
# "what is sent": key:<chord>[,<chord>...]  chords like shift+tab, ctrl+o, esc;  /command = typed + Enter;
# text:<chars> = typed without Enter (built-in only);  @mode / @set:N = the mode actions (Shift+Tab, counted).
# Shortcuts differ between Claude Code versions and platforms: check /help in your version.
BUILTIN = [
    ("mode", "MODES", "MODE", "@mode", False),
    ("set_default", "MODES", "SET DEFAULT", "@set:0", False),
    ("set_accept", "MODES", "SET ACCEPT", "@set:1", False),
    ("set_plan", "MODES", "SET PLAN", "@set:2", False),
    ("set_auto", "MODES", "SET AUTO", "@set:3", False),
    ("esc", "KEYS", "ESC", "key:esc", False),
    ("rewind", "KEYS", "REWIND", "key:esc,esc", False),
    ("enter", "KEYS", "ENTER", "key:enter", False),
    ("one", "KEYS", "ONE", "key:1", False),
    ("two", "KEYS", "TWO", "key:2", True),           # usually "yes, and do not ask again": asks twice
    ("three", "KEYS", "THREE", "key:3", False),
    ("cancel", "KEYS", "CANCEL", "key:ctrl+c", False),
    ("transcript", "KEYS", "TRANSCRIPT", "key:ctrl+o", False),
    ("clear_screen", "KEYS", "CLR SCREEN", "key:ctrl+l", False),
    ("history", "KEYS", "HIST SEARCH", "key:ctrl+r", False),
    ("background", "KEYS", "BACKGROUND", "key:ctrl+b", False),
    ("model_key", "KEYS", "MODEL KEY", "key:alt+p", False),
    ("thinking", "KEYS", "THINKING", "key:alt+t", False),
    ("bash", "KEYS", "BASH MODE", "text:!", False),
    ("exit", "KEYS", "EXIT", "key:ctrl+d", True),
    ("s_compact", "SLASH", "/COMPACT", "/compact", False),
    ("s_clear", "SLASH", "/CLEAR", "/clear", True),
    ("s_cost", "SLASH", "/COST", "/cost", False),
    ("s_usage", "SLASH", "/USAGE", "/usage", False),
    ("s_model", "SLASH", "/MODEL", "/model", False),
    ("s_resume", "SLASH", "/RESUME", "/resume", False),
    ("s_status", "SLASH", "/STATUS", "/status", False),
    ("s_help", "SLASH", "/HELP", "/help", False),
    ("s_rewind", "SLASH", "/REWIND", "/rewind", False),
]
DANGEROUS_TEXT = {"/clear", "/exit", "/quit"}

def clean(s, n=200):
    """Text the screen can draw: upper case, only drawable characters, single spaces."""
    return " ".join("".join(c for c in str(s).upper() if c in DRAWABLE).split())[:n]

def parse_keys(spec, allow_text=False):
    """"/cmd", "key:shift+tab", "key:esc,esc" (and "text:!" when allowed) -> (list of steps, "") or (None, why).
    A step is ("chord", (vk, ...)) with modifiers first, or ("text", string)."""
    spec = (spec or "").strip()
    if spec.startswith("/"):
        if not 2 <= len(spec) <= MAX_TEXT or any(ord(c) < 0x20 or ord(c) == 0x7F for c in spec):
            return None, "BAD COMMAND"
        return [("text", spec), ("chord", (VK_RETURN,))], ""
    if allow_text and spec.startswith("text:"):
        t = spec[5:]
        if not 1 <= len(t) <= MAX_TEXT or any(ord(c) < 0x20 or ord(c) == 0x7F for c in t):
            return None, "BAD TEXT"
        return [("text", t)], ""
    if not spec.lower().startswith("key:"):
        return None, "USE /CMD OR KEY:"
    steps = []
    for part in spec[4:].split(","):
        names = [x.strip().lower() for x in part.split("+")]
        mods, main = [], None
        for n in names:
            if n in MODS:
                if MODS[n] in mods:
                    return None, "DOUBLE " + n.upper()
                mods.append(MODS[n])
            elif n in NAMED and main is None:
                main = NAMED[n]
            else:
                return None, "UNKNOWN KEY " + clean(n, 10)
        if main is None:
            return None, "NO KEY"
        steps.append(("chord", tuple(sorted(mods, key=(VK_CONTROL, VK_MENU, VK_SHIFT).index)) + (main,)))
    if not 1 <= len(steps) <= MAX_STEPS:
        return None, "TOO MANY KEYS"
    return steps, ""

def is_danger(steps):
    """Ctrl+D (exit) and the commands that end or wipe a session always ask twice."""
    for kind, v in steps:
        if kind == "chord" and v == (VK_CONTROL, 0x44):
            return True
        if kind == "text" and v.strip().lower() in DANGEROUS_TEXT:
            return True
    return False

def describe(steps):
    """What a list of steps sends, as short drawable text: SHIFT+TAB, ESC ESC, /COMPACT + ENTER."""
    out, i = [], 0
    while i < len(steps):
        kind, v = steps[i]
        if kind == "text":
            t = clean(v)
            if i + 1 < len(steps) and steps[i + 1] == ("chord", (VK_RETURN,)):
                t += " + ENTER"; i += 1
            out.append(t)
        else:
            out.append("+".join(VK_NAMES.get(k) or (chr(k) if 0x30 <= k <= 0x5A else "F%d" % (k - 0x6F)) for k in v))
        i += 1
    return " ".join(out)

def parse_extra(line):
    """One "LABEL|keys" line -> (label, steps, "") or (None, None, why)."""
    label, sep, spec = str(line).partition("|")
    label = label.strip().upper()
    if not sep:
        return None, None, "NEEDS LABEL|KEYS"
    if not 1 <= len(label) <= MAX_LABEL or any(c not in DRAWABLE for c in label):
        return None, None, "BAD LABEL"
    steps, why = parse_keys(spec)
    return (label, steps, "") if steps else (None, None, why)

def build_actions(opts):
    """(actions, invalid) for the options: built-in table (SET AUTO only with 4 modes) + valid extra lines.
    An action is a dict(id, group, label, kind "keys"/"mode"/"set", arg, steps, danger, text). `invalid` = [(line, why)]."""
    acts, bad = [], []
    for aid, group, label, spec, danger in BUILTIN:
        if spec == "@mode":
            a = dict(kind="mode", arg=0, steps=[("chord", (VK_SHIFT, VK_TAB))], text="SHIFT+TAB")
        elif spec.startswith("@set:"):
            n = int(spec[5:])
            if n >= opts["modes"]:
                continue
            a = dict(kind="set", arg=n, steps=[("chord", (VK_SHIFT, VK_TAB))], text="SHIFT+TAB")
        else:
            steps, _ = parse_keys(spec, True)
            a = dict(kind="keys", arg=0, steps=steps, text=describe(steps))
        a.update(id=aid, group=group, label=label, danger=danger or (a["kind"] == "keys" and is_danger(a["steps"])))
        acts.append(a)
    n = 0
    for line in opts["extra"]:
        if not str(line).strip():
            continue
        label, steps, why = parse_extra(line)
        if label and n >= MAX_EXTRA:
            label, why = None, "MAX %d EXTRA" % MAX_EXTRA
        if not label:
            bad.append((clean(str(line).replace("|", ":"), 40) or "?", why))
            continue
        n += 1
        acts.append(dict(kind="keys", arg=0, steps=steps, id="x%d" % n, group="CUSTOM", label=label, danger=is_danger(steps),
                         text=describe(steps)))
    return acts, bad

def events_for(steps):
    """Steps -> key events: ("vk", vk, True/False) for keys (modifiers down first, up last) and ("u", utf-16 unit, down)
    for typed characters."""
    ev = []
    for kind, v in steps:
        if kind == "chord":
            ev += [("vk", k, True) for k in v] + [("vk", k, False) for k in reversed(v)]
        else:
            data = v.encode("utf-16-le")
            for i in range(0, len(data), 2):
                unit = data[i] | data[i + 1] << 8
                ev += [("u", unit, True), ("u", unit, False)]
    return ev

def match_window(wins, needle, fg):
    """The window to send to: among (hwnd, title, exe) the visible ones whose title contains `needle` (any case) and
    that are not a browser; the foreground one if it matches, else the first (top of the z-order). None if there is none."""
    needle = needle.strip().lower()
    if not needle:
        return None
    hits = [w for w in wins if w[1].strip() and needle in w[1].lower() and w[2].lower() not in NOT_TERMINALS]
    for w in hits:
        if w[0] == fg:
            return w
    return hits[0] if hits else None

def sane_options(o):
    """Options with every value forced into a usable form."""
    out = dict(DEFAULTS)
    if isinstance(o, dict):
        out.update({k: v for k, v in o.items() if k in DEFAULTS and type(v) is type(DEFAULTS[k])})
    out["window"] = out["window"].strip()[:40] or DEFAULTS["window"]
    out["modes"] = 4 if out["modes"] == 4 else 3
    out["extra"] = [x for x in out["extra"] if isinstance(x, str)][:40]
    return out

# ---------------------------------------------------------------- the Windows layer (small, guarded, replaceable)
# user32: EnumWindows IsWindowVisible GetWindowTextLengthW GetWindowTextW GetWindowThreadProcessId GetForegroundWindow
#         IsIconic ShowWindow AttachThreadInput BringWindowToTop SetForegroundWindow SendInput MapVirtualKeyW
# kernel32: OpenProcess QueryFullProcessImageNameW CloseHandle GetCurrentThreadId
class WinApi:
    available = os.name == "nt"
    def __init__(self, sleep=time.sleep):
        self.sleep, self.d = sleep, None
    def _load(self):
        """The two DLLs with every argument and result type set, and the INPUT structures. Raises away from Windows."""
        if self.d is None:
            u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
            class MOUSEINPUT(ctypes.Structure):
                _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                            ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]
            class KEYBDINPUT(ctypes.Structure):
                _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                            ("dwExtraInfo", ctypes.c_size_t)]
            class HARDWAREINPUT(ctypes.Structure):
                _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]
            class UNION(ctypes.Union):
                _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]
            class INPUT(ctypes.Structure):
                _fields_ = [("type", wt.DWORD), ("u", UNION)]
            proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
            for lib, name, res, args in (
                    (u, "EnumWindows", wt.BOOL, [proc, wt.LPARAM]), (u, "IsWindowVisible", wt.BOOL, [wt.HWND]),
                    (u, "GetWindowTextLengthW", ctypes.c_int, [wt.HWND]),
                    (u, "GetWindowTextW", ctypes.c_int, [wt.HWND, wt.LPWSTR, ctypes.c_int]),
                    (u, "GetWindowThreadProcessId", wt.DWORD, [wt.HWND, ctypes.POINTER(wt.DWORD)]),
                    (u, "GetForegroundWindow", wt.HWND, []), (u, "IsIconic", wt.BOOL, [wt.HWND]),
                    (u, "ShowWindow", wt.BOOL, [wt.HWND, ctypes.c_int]),
                    (u, "AttachThreadInput", wt.BOOL, [wt.DWORD, wt.DWORD, wt.BOOL]),
                    (u, "BringWindowToTop", wt.BOOL, [wt.HWND]), (u, "SetForegroundWindow", wt.BOOL, [wt.HWND]),
                    (u, "SendInput", wt.UINT, [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]),
                    (u, "MapVirtualKeyW", wt.UINT, [wt.UINT, wt.UINT]),
                    (k, "OpenProcess", wt.HANDLE, [wt.DWORD, wt.BOOL, wt.DWORD]),
                    (k, "QueryFullProcessImageNameW", wt.BOOL, [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]),
                    (k, "CloseHandle", wt.BOOL, [wt.HANDLE]), (k, "GetCurrentThreadId", wt.DWORD, [])):
                f = getattr(lib, name)
                f.restype, f.argtypes = res, args
            self.d = (u, k, INPUT, proc)
        return self.d
    def windows(self):
        """[(hwnd, title, exe name in lower case)] of the visible top-level windows that have a title; [] on any failure."""
        if not self.available:
            return []
        try:
            u, k, _, proc = self._load()
            names, out = {}, []
            def exe_of(pid):
                if pid not in names:
                    names[pid] = ""
                    h = k.OpenProcess(0x1000, False, pid)              # PROCESS_QUERY_LIMITED_INFORMATION
                    if h:
                        try:
                            buf, size = ctypes.create_unicode_buffer(520), wt.DWORD(520)
                            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                                names[pid] = os.path.basename(buf.value).lower()
                        finally:
                            k.CloseHandle(h)
                return names[pid]
            def each(hwnd, _):
                try:
                    n = u.GetWindowTextLengthW(hwnd)
                    if n and u.IsWindowVisible(hwnd):
                        buf = ctypes.create_unicode_buffer(n + 1)
                        u.GetWindowTextW(hwnd, buf, n + 1)
                        pid = wt.DWORD()
                        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                        out.append((int(hwnd or 0), buf.value, exe_of(pid.value)))
                except Exception:
                    pass
                return True
            u.EnumWindows(proc(each), 0)
            return out
        except Exception:
            return []
    def foreground(self):
        """The foreground window handle, 0 when unknown."""
        if not self.available:
            return 0
        try:
            return int(self._load()[0].GetForegroundWindow() or 0)
        except Exception:
            return 0
    def focus(self, hwnd):
        """Bring a window to the front (restoring it when minimized) with the AttachThreadInput trick. True when Windows
        accepted it."""
        if not self.available:
            return False
        try:
            u, k, _, _ = self._load()
            if u.IsIconic(hwnd):
                u.ShowWindow(hwnd, 9)                                  # SW_RESTORE
            fgw = u.GetForegroundWindow()
            cur = k.GetCurrentThreadId()
            threads = {u.GetWindowThreadProcessId(fgw, None) if fgw else 0, u.GetWindowThreadProcessId(hwnd, None)}
            attached = [t for t in threads if t and t != cur and u.AttachThreadInput(cur, t, True)]
            try:
                u.BringWindowToTop(hwnd)
                return bool(u.SetForegroundWindow(hwnd))
            finally:
                for t in attached:
                    u.AttachThreadInput(cur, t, False)
        except Exception:
            return False
    def send(self, events):
        """SendInput for a list of events (see events_for). Typed characters go in one batch, every key on its own with a
        short gap. On any failure the keys this call still holds down are released. True when everything was accepted."""
        if not self.available or not events:
            return False
        try:
            u, _, INPUT, _ = self._load()
        except Exception:
            return False
        held = []
        def put(batch):
            arr = (INPUT * len(batch))()
            for i, (kind, code, down) in enumerate(batch):
                arr[i].type = 1                                        # INPUT_KEYBOARD
                ki = arr[i].u.ki
                if kind == "u":                                        # KEYEVENTF_UNICODE (4)
                    ki.wVk, ki.wScan, ki.dwFlags = 0, code, 4 | (0 if down else 2)
                else:
                    ki.wVk, ki.wScan = code, u.MapVirtualKeyW(code, 0)
                    ki.dwFlags = (1 if code in EXTENDED else 0) | (0 if down else 2)   # EXTENDEDKEY, KEYUP
            return u.SendInput(len(batch), arr, ctypes.sizeof(INPUT)) == len(batch)
        try:
            i = 0
            while i < len(events):
                j = i + 1
                if events[i][0] == "u":
                    while j < len(events) and events[j][0] == "u":
                        j += 1
                if not put(events[i:j]):
                    raise OSError("SendInput refused")
                if events[i][0] == "vk":
                    held.append(events[i][1]) if events[i][2] else held.remove(events[i][1])
                if events[i][0] == "u" or not events[i][2]:
                    self.sleep(GAP_S)
                i = j
            return True
        except Exception:
            try:
                put([("vk", k, False) for k in reversed(held)]) if held else None
            except Exception:
                pass
            return False

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, clock=time.monotonic, sleep=time.sleep, win=None, opts=None, beeper=None):
        """clock/sleep: injected time; win: WinApi-like object (windows, foreground, focus, send); opts: fixed options
        (previews and checks; the real app re-reads the store page's settings every few seconds); beeper(): click."""
        self.persist, self.clock, self.sleep = persist, clock, sleep
        self.win = win or WinApi(sleep)
        self.beeper = beeper or (lambda: beep((1500, 12)))
        self.fixed = opts is not None or not persist
        self.opts, self.acts, self.bad, self.opts_at, self.mode = None, [], [], -1e9, 0
        self.set_opts(opts if opts is not None else (load_options(DEFAULTS) if persist else {}))
        self.sel_id = load_settings({"sel": "mode"})["sel"] if persist else "mode"
        self.confirmed = False                                    # assumed permission mode: has a key confirmed it?
        self.pending = None                                       # (action id, confirm deadline)
        self.msg, self.msg_until, self.last = None, 0.0, "NONE YET"
        self.view, self.hint_until = "main", clock() + HINT_S
        self.info = dict(found=False, title="", exe="", fg=False, hwnd=0)
        self.lock, self.stopping, self.thread = threading.Lock(), threading.Event(), None
    # ---- options
    def set_opts(self, o):
        o = sane_options(o)
        if o != self.opts:
            self.opts = o
            self.acts, self.bad = build_actions(o)
            if self.mode >= o["modes"]:
                self.mode = 0                                     # fewer modes now: the assumption starts again
    def sync(self, now):
        if not self.fixed and now - self.opts_at >= OPT_S:
            self.opts_at = now
            self.set_opts(load_options(DEFAULTS))
    # ---- the target window
    def start(self):
        if self.thread is None and getattr(self.win, "available", False):
            self.thread = threading.Thread(target=self._scan_loop, daemon=True)
            self.thread.start()
    def stop(self):
        self.stopping.set()
    def _scan_loop(self):
        while not self.stopping.is_set():
            self.find()
            self.stopping.wait(SCAN_S)
    def find(self):
        """Look at the windows right now: (target (hwnd, title, exe) or None, foreground handle). Updates the display info."""
        try:
            wins, fg = self.win.windows(), self.win.foreground()
        except Exception:
            wins, fg = [], 0
        t = match_window(wins, self.opts["window"], fg)
        with self.lock:
            self.info = dict(found=bool(t), title=t[1][:60] if t else "", exe=t[2] if t else "",
                             fg=bool(t and t[0] == fg), hwnd=t[0] if t else 0)
        return t, fg
    # ---- keys
    def actions(self):
        return self.acts
    def index(self):
        for i, a in enumerate(self.acts):
            if a["id"] == self.sel_id:
                return i
        return 0
    def select(self, i):
        self.sel_id = self.acts[i % len(self.acts)]["id"]
        self.pending = None
        if self.persist:
            save_settings({"sel": self.sel_id})
    def say(self, now, l1, l2="", bad=False, good=False, until=MSG_S):
        self.msg, self.msg_until = (l1, l2, bad, good), now + until
        self.last = (l1 + " " + l2).strip()
    def on_key(self, key):
        now = self.clock()
        self.sync(now)
        self.hint_until = now + HINT_S
        if self.view == "setup":
            if key == "SETUP":
                self.view = "main"
            return
        i = self.index()
        if key == "F9":
            self.act(self.acts[i], now)
        elif key == "F10":
            self.select(i + 1)
        elif key == "F11":
            self.select(i - 1)
        elif key in ("GUP", "GDN"):
            order = [g for g in GROUPS if any(a["group"] == g for a in self.acts)]
            at = order.index(self.acts[i]["group"])
            g = order[(at + (1 if key == "GDN" else -1)) % len(order)]
            self.select(next(n for n, a in enumerate(self.acts) if a["group"] == g))
        elif key in ("S1", "S2", "S3", "S4"):
            want = self.opts["slot" + key[1]]
            a = next((x for x in self.acts if x["id"] == want), None)
            if a is None:
                self.say(now, "SLOT %s EMPTY" % key[1], "CHECK THE OPTIONS", bad=True)
            else:
                self.act(a, now)
        elif key == "RESET":
            self.mode, self.confirmed = 0, True
            self.say(now, "MODE = DEFAULT", "", good=True)
        elif key == "OK":
            self.confirmed = True
            self.say(now, "MODE CONFIRMED", MODE_NAMES[self.mode], good=True)
        elif key == "SETUP":
            self.find()
            self.view = "setup"
    def presses(self, a):
        """How many times Shift+Tab an action sends from the assumed mode."""
        if a["kind"] == "mode":
            return 1
        if a["kind"] == "set":
            return (a["arg"] - self.mode) % self.opts["modes"]
        return 0
    def act(self, a, now):
        """Send one action to the verified Claude window, or say why not. Nothing is sent unless the target is verified."""
        n = self.presses(a)
        if a["kind"] == "set" and n == 0:
            self.pending = None
            self.say(now, "ALREADY %s ?" % MODE_NAMES[self.mode], "NOTHING SENT")
            return
        if not getattr(self.win, "available", True):
            self.say(now, "NEEDS WINDOWS", "NOTHING SENT", bad=True)
            return
        t, fg = self.find()
        if t is None:
            self.pending = None
            self.say(now, "NO CLAUDE WINDOW", "SEE SETUP: INS+ENTER", bad=True)
            return
        if a["danger"]:
            if self.pending and self.pending[0] == a["id"] and now <= self.pending[1]:
                self.pending = None
            else:
                self.pending = (a["id"], now + CONFIRM_S)
                self.say(now, "AGAIN TO CONFIRM", a["label"], until=CONFIRM_S)
                return
        else:
            self.pending = None
        if t[0] != fg:
            if not self.opts["focus"]:
                self.say(now, "NOT IN CLAUDE WINDOW", "CLICK IT FIRST")
                return
            ok = False
            try:
                ok = bool(self.win.focus(t[0]))
                self.sleep(FOCUS_WAIT_S)
                ok = ok and self.win.foreground() == t[0]
            except Exception:
                ok = False
            if not ok:
                self.say(now, "COULD NOT FOCUS", "CLICK THE WINDOW")
                return
        steps = a["steps"] * n if a["kind"] != "keys" else a["steps"]
        try:
            ok = bool(self.win.send(events_for(steps)))
        except Exception:
            ok = False
        if not ok:
            self.say(now, "SEND FAILED", "ADMIN TERMINAL?", bad=True)
            return
        if a["kind"] != "keys":
            self.mode, self.confirmed = (self.mode + n) % self.opts["modes"], False
        self.say(now, "SENT: " + a["label"], "", good=True, until=2.5)
        if self.opts["beep"]:
            try:
                self.beeper()
            except Exception:
                pass
    def snapshot(self):
        now = self.clock()
        self.sync(now)
        with self.lock:
            info = dict(self.info)
        msg = self.msg if now < self.msg_until else None
        if self.view == "setup":
            rows = [("WINDOW TEXT: " + clean(self.opts["window"], 24), LABEL)]
            if info["found"]:
                rows += [("FOUND: " + (clean(info["title"], 40) or "(NON-LATIN TITLE)"), SYS_GREEN),
                         ("EXE: " + (clean(info["exe"], 30) or "?"), LABEL2),
                         ("IN FRONT: " + ("YES" if info["fg"] else "NO"), SYS_GREEN if info["fg"] else SYS_ORANGE)]
            else:
                rows += [("NO WINDOW FOUND", SYS_ORANGE), ("SET WINDOW TEXT TO", LABEL2), ("PART OF ITS TITLE", LABEL2)]
            if self.bad:
                rows += [("BAD LINE: " + self.bad[0][0], SYS_RED), ("-> " + self.bad[0][1], SYS_RED)]
            else:
                rows.append(("LAST: " + clean(self.last, 30), LABEL2))
            return dict(view="setup", rows=rows[:6])
        a = self.acts[self.index()]
        group = [x for x in self.acts if x["group"] == a["group"]]
        n = self.presses(a)
        text = a["text"] if a["kind"] != "set" else ("SHIFT+TAB X%d" % n if n else "NO PRESS NEEDED")
        t = 3 if not getattr(self.win, "available", True) else 0 if not info["found"] else 2 if info["fg"] else 1
        return dict(view="main", mode=self.mode, confirmed=self.confirmed, label=a["label"], text=text, group=a["group"],
                    pos=group.index(a), count=len(group), danger=a["danger"], tstate=t, focus=self.opts["focus"],
                    confirm=bool(self.pending and self.pending[0] == a["id"] and now <= self.pending[1]),
                    msg=msg, hint=now < self.hint_until)

# ---------------------------------------------------------------- drawing
def trim(s, width, size, weight=0.15):
    if smooth_width(s, size, weight) <= width:
        return s
    while s and smooth_width(s + "..", size, weight) > width:
        s = s[:-1]
    return s.rstrip() + ".."

def foot(cv, s, color, y=77):
    csmooth(cv, trim(s, R - L + 1, 7), y, 7, color, 0.15)

def render(s):
    cv = Canvas()
    if s["view"] == "setup":
        header(cv, "SETUP", SYS_TEAL, "CLAUDE KEYS", GRAY2)
        for i, (text, color) in enumerate(s["rows"]):
            draw_smooth(cv, trim(text, R - L + 1, 7), L, 14 + i * 10, 7, color, 0.15)
        footer(cv, "%s BACK" % ins_label("SETUP", INS_KEYS), GRAY1)
        return cv
    col = MODE_COLORS[s["mode"]]
    header(cv, "CLAUDE", col, "%s %d/%d" % (s["group"], s["pos"] + 1, s["count"]), LABEL2)
    csmooth(cv, "ASSUMED MODE", 12, 7, GRAY2, 0.15)
    word = MODE_NAMES[s["mode"]] + ("" if s["confirmed"] else " ?")
    size = fit_size(word, R - L, (14, 12, 10), 0.17)
    csmooth(cv, word, 22 + (14 - size) // 2, size, col, 0.17)
    conf = s["confirm"]
    cv.rrect(X0 + 1, 38, X1 - X0 - 1, 22, 5, SYS_ORANGE if conf else GRAY6)
    if s["danger"] and not conf:
        cv.rframe(X0 + 1, 38, X1 - X0 - 1, 22, 5, SYS_RED, 1.0)
    ink, ink2 = (BLACK, BLACK) if conf else (LABEL, GRAY1)
    csmooth(cv, s["label"], 41, fit_size(s["label"], 105, (9, 8, 7), 0.17), ink, 0.17)
    csmooth(cv, trim(s["text"], 108, 7), 51, 7, ink2, 0.15)
    n = s["count"]
    step = min(8, 112 // max(n, 1))
    x0 = CX - (n - 1) * step / 2.0
    for i in range(n):
        cv.dot(x0 + i * step, 64, 2.4 if i == s["pos"] else 1.2, col if i == s["pos"] else GRAY3)
    m = s["msg"]
    if m:
        c = SYS_RED if m[2] else SYS_GREEN if m[3] else SYS_ORANGE
        if m[1]:
            foot(cv, m[0], c, 69); foot(cv, m[1], LABEL2, 77)
        else:
            foot(cv, m[0], c)
    elif s["hint"]:
        foot(cv, "%s SEND  %s %s PICK" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS),
                                          ins_label("F10", INS_KEYS)[4:] or ">"), GRAY1)
    else:
        t = s["tstate"]
        foot(cv, "NEEDS WINDOWS" if t == 3 else "NO CLAUDE WINDOW" if t == 0 else "CLAUDE WINDOW READY" if t == 2 else
             "WILL FOCUS CLAUDE" if s["focus"] else "CLICK CLAUDE WINDOW", SYS_GREEN if t == 2 else
             LABEL2 if t == 1 else GRAY2)
    return cv

# ---------------------------------------------------------------- sample screens and checks
class FakeWin:
    """Stand-in for WinApi: a list of windows, a foreground handle, a log of focus calls and of every key event sent."""
    available = True
    def __init__(self, wins, fg=0, can_focus=True, send_ok=True):
        self.wins, self.fg, self.can_focus, self.send_ok, self.sent, self.focused = wins, fg, can_focus, send_ok, [], []
    def windows(self):
        return list(self.wins)
    def foreground(self):
        return self.fg
    def focus(self, h):
        self.focused.append(h)
        if self.can_focus:
            self.fg = h
        return self.can_focus
    def send(self, events):
        self.sent.append(list(events))
        return self.send_ok

TERM = [(11, "Notes - Notepad", "notepad.exe"), (22, "Claude Code - myproject", "windowsterminal.exe"),
        (33, "claude.ai - Claude - Google Chrome", "chrome.exe")]

class Clock:
    def __init__(self, t=100.0): self.t = t
    def __call__(self): return self.t

def _app(fg=22, **kw):
    c = Clock()
    sl = []
    w = FakeWin(kw.pop("wins", TERM), fg, kw.pop("can_focus", True), kw.pop("send_ok", True))
    a = App(persist=False, clock=c, sleep=sl.append, win=w, opts=kw.pop("opts", {}), beeper=kw.pop("beeper", None))
    a.hint_until = 0.0
    return a, c, w, sl

def previews():
    a, c, w, _ = _app()
    a.mode, a.confirmed, a.hint_until = 1, True, c.t + 5
    one = a.snapshot()
    b, c2, w2, _ = _app()
    b.mode, b.confirmed = 2, True
    b.select(next(i for i, x in enumerate(b.acts) if x["id"] == "s_clear"))
    b.on_key("F9")
    two = b.snapshot()
    d, c3, w3, _ = _app(fg=11)
    d.select(next(i for i, x in enumerate(d.acts) if x["id"] == "set_plan"))
    d.on_key("F9")
    return [("1_mode.png", one), ("2_confirm.png", two), ("3_not_in_window.png", d.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    SH, TAB, CT = VK_SHIFT, VK_TAB, VK_CONTROL
    # window matching
    check("title match, any case", match_window(TERM, "CLAUDE", 0), TERM[1])
    check("no match", match_window(TERM, "powershell", 0), None)
    check("empty text matches nothing", match_window(TERM, "  ", 0), None)
    check("a browser tab is never a target", match_window([TERM[2]], "claude", 33), None)
    two = TERM[:2] + [(44, "claude - second", "wezterm.exe")]
    check("foreground match wins", match_window(two, "claude", 44), two[2])
    check("else the topmost", match_window(two, "claude", 11), two[1])
    check("untitled windows skipped", match_window([(5, "  ", "a.exe")], "a", 0), None)
    check("options forced sane", (sane_options({"window": "  ", "modes": 7, "extra": [1, "A|/x"], "focus": 1}),),
          (dict(DEFAULTS, extra=["A|/x"]),))
    # parsing
    p = lambda s, t=False: parse_keys(s, t)
    check("shift+tab", p("key:shift+tab"), ([("chord", (SH, TAB))], ""))
    check("modifier order is fixed", p("key:Shift+Ctrl+o")[0], [("chord", (CT, SH, 0x4F))])
    check("sequence", p("key:esc,esc")[0], [("chord", (0x1B,)), ("chord", (0x1B,))])
    check("slash command", p("/compact")[0], [("text", "/compact"), ("chord", (VK_RETURN,))])
    check("rejected", [p(x)[0] for x in ("key:foo", "key:ctrl+", "key:ctrl+ctrl+c", "key:a+b", "key:", "/", "hello",
                                          "key:" + ",".join(["a"] * 9), "key:win+r", "/a\nb", "text:x")], [None] * 11)
    check("text only when allowed", p("text:!", True)[0], [("text", "!")])
    check("describe", [describe(p(x, True)[0]) for x in ("key:shift+tab", "key:esc,esc", "/compact", "text:!", "key:f5",
                                                         "key:ctrl+d", "key:3")],
          ["SHIFT+TAB", "ESC ESC", "/COMPACT + ENTER", "!", "F5", "CTRL+D", "3"])
    check("danger", [is_danger(p(x)[0]) for x in ("key:ctrl+d", "/clear", "/CLEAR ", "/exit", "/cost", "key:ctrl+c")],
          [True, True, True, True, False, False])
    check("extra lines", [parse_extra(x)[0] for x in ("go|/cost", "x|key:esc", "TOOLONGLABEL123|/a", "|/a",
        "nolabel", "a|key:zz",
                                                      "ünï|/a", "ok|key:ctrl+o")], ["GO", "X", None, None, None,
                                                          None, None, "OK"])
    ex = ["a%d|/cmd%d" % (i, i) for i in range(14)] + ["bad", "  ", "q|key:nope"]
    acts, bad = build_actions(dict(DEFAULTS, extra=ex))
    custom = [a for a in acts if a["group"] == "CUSTOM"]
    check("12 extras at most, bad lines listed", (len(custom), [b[1] for b in bad]),
          (12, ["MAX 12 EXTRA", "MAX 12 EXTRA", "NEEDS LABEL|KEYS", "UNKNOWN KEY NOPE"]))
    check("custom danger", [a["danger"] for a in build_actions(dict(DEFAULTS, extra=["bye|key:ctrl+d", "w|/clear",
        "o|/cost"]))[0]
                            if a["group"] == "CUSTOM"], [True, True, False])
    a3 = [a["id"] for a in build_actions(DEFAULTS)[0]]
    a4 = [a["id"] for a in build_actions(dict(DEFAULTS, modes=4))[0]]
    check("SET AUTO only with 4 modes", ("set_auto" in a3, "set_auto" in a4), (False, True))
    check("every built-in action parses",
        [a["id"] for a in build_actions(DEFAULTS)[0] if a["kind"] == "keys" and not a["steps"]], [])
    check("unique ids", len(set(a4)), len(a4))
    # key events
    ev = lambda s: events_for(parse_keys(s, True)[0])
    check("shift+tab events", ev("key:shift+tab"), [("vk", SH, True), ("vk", TAB, True), ("vk", TAB, False), ("vk", SH, False)])
    check("ctrl+c events", ev("key:ctrl+c"), [("vk", CT, True), ("vk", 0x43, True), ("vk", 0x43, False), ("vk", CT, False)])
    check("alt+p", ev("key:alt+p")[0::3], [("vk", VK_MENU, True), ("vk", VK_MENU, False)])
    check("esc esc", ev("key:esc,esc"), [("vk", 0x1B, True), ("vk", 0x1B, False)] * 2)
    check("digit is a virtual key", ev("key:1"), [("vk", 0x31, True), ("vk", 0x31, False)])
    check("bash mode types !", ev("text:!"), [("u", 0x21, True), ("u", 0x21, False)])
    cmp_ = ev("/cmp")
    check("slash command: characters, then Enter", (cmp_[:2], len(cmp_), cmp_[-4:]),
          ([("u", 0x2F, True), ("u", 0x2F, False)], 10, [("u", 0x70, True), ("u", 0x70, False), ("vk", 0x0D, True),
                                                         ("vk", 0x0D, False)]))
    check("non-BMP text becomes surrogates", [e[1] for e in events_for([("text", "\U0001F600")])][::2], [0xD83D, 0xDE00])
    # the real Windows layer does nothing away from Windows
    if os.name != "nt":
        wa = WinApi()
        check("no Win32 away from Windows", (wa.windows(), wa.foreground(), wa.focus(1), wa.send([("vk", 9, True)])),
              ([], 0, False, False))
    # sending: foreground rule
    a, c, w, sl = _app()
    a.on_key("F9")
    check("MODE in the foreground window sends Shift+Tab", (w.sent, a.mode, a.confirmed),
          ([ev("key:shift+tab")], 1, False))
    check("status says sent", a.snapshot()["msg"], ("SENT: MODE", "", False, True))
    a, c, w, sl = _app(fg=11)
    a.on_key("F9")
    check("not in front: nothing sent, mode unchanged", (w.sent, w.focused, a.mode, a.snapshot()["msg"][:2]),
          ([], [], 0, ("NOT IN CLAUDE WINDOW", "CLICK IT FIRST")))
    a, c, w, sl = _app(fg=11, opts={"focus": True})
    a.on_key("F9")
    check("focus option: brought forward, waited, then sent", (w.focused, sl, len(w.sent), a.mode), ([22],
        [FOCUS_WAIT_S], 1, 1))
    a, c, w, sl = _app(fg=11, opts={"focus": True}, can_focus=False)
    a.on_key("F9")
    check("focus refused: nothing sent", (w.sent, a.snapshot()["msg"][0]), ([], "COULD NOT FOCUS"))
    a, c, w, sl = _app(wins=TERM[:1], fg=11)
    a.on_key("F9")
    check("no Claude window: nothing sent", (w.sent, a.snapshot()["msg"][0], a.snapshot()["tstate"]), ([],
        "NO CLAUDE WINDOW", 0))
    a, c, w, sl = _app(wins=[TERM[2]], fg=33)
    a.on_key("F9")
    check("only a browser tab: nothing sent", w.sent, [])
    a, c, w, sl = _app(opts={"window": "myproject"})
    a.on_key("F9")
    check("window option is used", len(w.sent), 1)
    a, c, w, sl = _app(send_ok=False)
    a.on_key("F9")
    check("failed send: mode unchanged", (a.mode, a.snapshot()["msg"][0]), (0, "SEND FAILED"))
    class Boom(FakeWin):
        def windows(self): raise OSError("x")
    a, c, w, sl = _app()
    a.win = Boom(TERM, 22)
    a.on_key("F9")
    check("a failing window list does not crash", (a.win.sent, a.snapshot()["msg"][0]), ([], "NO CLAUDE WINDOW"))
    # confirm twice, with timeout
    a, c, w, sl = _app()
    a.select(next(i for i, x in enumerate(a.acts) if x["id"] == "exit"))
    a.on_key("F9")
    check("first press only asks", (w.sent, a.snapshot()["confirm"], a.snapshot()["msg"][:2]), ([], True,
        ("AGAIN TO CONFIRM", "EXIT")))
    c.t += 3.9
    a.on_key("F9")
    check("second press within 4 s sends Ctrl+D", (len(w.sent), w.sent[0][1], a.snapshot()["confirm"]), (1, ("vk",
        0x44, True), False))
    a.on_key("F9"); c.t += 4.5; a.on_key("F9")
    check("too late: asks again", len(w.sent), 1)
    a.select(next(i for i, x in enumerate(a.acts) if x["id"] == "s_clear"))
    a.on_key("F9"); a.on_key("F10"); a.on_key("F11"); a.on_key("F9")
    check("moving the selection cancels the question", len(w.sent), 1)
    a.on_key("F9")
    check("/clear confirmed, typed with Enter", (len(w.sent), w.sent[1][-2:]), (2, [("vk", 0x0D, True), ("vk", 0x0D, False)]))
    a, c, w, sl = _app(fg=11)
    a.select(next(i for i, x in enumerate(a.acts) if x["id"] == "s_clear"))
    a.on_key("F9"); a.on_key("F9")
    check("confirmed but not in front: still nothing", w.sent, [])
    a, c, w, sl = _app()
    a.on_key("S4"); a.on_key("S3")
    check("ENTER and ONE are not dangerous", [e[1] for e in (w.sent[0][::2] + w.sent[1][::2])], [0x31, 0x0D])
    # mode tracking
    a, c, w, sl = _app()
    names = []
    for _ in range(4):
        a.on_key("F9"); names.append(MODE_NAMES[a.mode])
    check("3 modes cycle", names, ["ACCEPT EDITS", "PLAN", "DEFAULT", "ACCEPT EDITS"])
    a, c, w, sl = _app(opts={"modes": 4})
    for _ in range(4):
        a.on_key("F9"); names.append(a.mode)
    check("4 modes cycle", names[4:], [1, 2, 3, 0])
    def set_count(modes, start, target):
        b, cc, ww, _ = _app(opts={"modes": modes})
        b.mode = start
        b.select(next(i for i, x in enumerate(b.acts) if x["id"] == target))
        text = b.snapshot()["text"]
        b.on_key("F9")
        return len(ww.sent[0]) // 4 if ww.sent else 0, b.mode, text
    check("SET PLAN from default (3 modes)", set_count(3, 0, "set_plan"), (2, 2, "SHIFT+TAB X2"))
    check("SET DEFAULT from plan (3 modes)", set_count(3, 2, "set_default"), (1, 0, "SHIFT+TAB X1"))
    check("SET ACCEPT from plan (3 modes)", set_count(3, 2, "set_accept"), (2, 1, "SHIFT+TAB X2"))
    check("SET DEFAULT from plan (4 modes)", set_count(4, 2, "set_default"), (2, 0, "SHIFT+TAB X2"))
    check("SET AUTO from default (4 modes)", set_count(4, 0, "set_auto"), (3, 3, "SHIFT+TAB X3"))
    check("SET PLAN when already there sends nothing", set_count(3, 2, "set_plan"), (0, 2, "NO PRESS NEEDED"))
    a, c, w, sl = _app()
    a.on_key("F9"); a.on_key("OK")
    check("OK confirms", (a.confirmed, a.snapshot()["msg"][:2]), (True, ("MODE CONFIRMED", "ACCEPT EDITS")))
    a.on_key("F9")
    check("a send makes it an assumption again", a.confirmed, False)
    a.on_key("RESET")
    check("RESET: default and confirmed", (a.mode, a.confirmed, len(w.sent)), (0, True, 2))
    a, c, w, sl = _app(opts={"modes": 4})
    a.mode = 3
    a.set_opts({"modes": 3})
    check("fewer modes: assumption fits again", a.mode, 0)
    # selection, groups, slots
    a, c, w, sl = _app()
    check("starts on MODE", (a.acts[a.index()]["id"], a.snapshot()["group"], a.snapshot()["count"]), ("mode", "MODES", 4))
    a.on_key("F11")
    check("previous wraps to the last action", a.acts[a.index()]["id"], "s_rewind")
    a.on_key("F10")
    check("next wraps to the first", a.acts[a.index()]["id"], "mode")
    g = []
    for _ in range(4):
        a.on_key("GDN"); g.append(a.snapshot()["group"])
    check("groups, CUSTOM skipped while empty", g, ["KEYS", "SLASH", "MODES", "KEYS"])
    a.on_key("GUP"); a.on_key("GUP")
    check("group up wraps", a.snapshot()["group"], "SLASH")
    b, c, w, sl = _app(opts={"extra": ["HI|/hi"]})
    b.on_key("GUP")
    check("CUSTOM group exists with extras", (b.snapshot()["group"], b.acts[b.index()]["label"]), ("CUSTOM", "HI"))
    b.on_key("F9")
    check("a custom action sends", len(w.sent), 1)
    a, c, w, sl = _app(opts={"slot1": "rewind", "slot2": "set_auto", "slot3": "nothing"})
    a.on_key("S1")
    check("quick slot 1 sends its action, keeps the selection", (len(w.sent[0]), a.acts[a.index()]["id"]), (4, "mode"))
    a.on_key("S2")
    check("slot with an unavailable action says so", (len(w.sent), a.snapshot()["msg"][0]), (1, "SLOT 2 EMPTY"))
    a.on_key("S3"); a.on_key("S4")
    check("default slot 4 is ONE", (len(w.sent), w.sent[1][0]), (2, ("vk", 0x31, True)))
    t = ins_table(KEYS, INS_KEYS)
    check("INS chords", [t[k] for k in ("INS", "INS+LEFT", "INS+RIGHT", "INS+UP", "INS+DOWN", "INS+1", "INS+4", "INS+BACKSPACE",
                                        "INS+SPACE", "INS+ENTER", "INS+ESC")],
          ["F9", "F11", "F10", "GUP", "GDN", "S1", "S4", "RESET", "OK", "SETUP", "QUIT"])
    check("every chord name is a key", all(v in KEYS.values() for v in INS_KEYS.values()), True)
    # beep option
    clicks = []
    a, c, w, sl = _app(opts={"beep": True}, beeper=lambda: clicks.append(1))
    a.on_key("F9")
    b, c, w, sl = _app(beeper=lambda: clicks.append(2))
    b.on_key("F9")
    check("click only when the option is on", clicks, [1])
    # setup screen
    a, c, w, sl = _app(fg=11)
    a.on_key("SETUP")
    s = a.snapshot()
    check("setup shows what was found", (s["view"], [r[0] for r in s["rows"]][:4]),
          ("setup", ["WINDOW TEXT: CLAUDE", "FOUND: CLAUDE CODE - MYPROJECT", "EXE: WINDOWSTERMINAL.EXE", "IN FRONT: NO"]))
    a.on_key("F9")
    check("nothing is sent from the setup screen", w.sent, [])
    a.on_key("SETUP")
    check("and back", a.snapshot()["view"], "main")
    b, c, w, sl = _app(wins=[], opts={"extra": ["zz|key:nope"]})
    b.on_key("SETUP")
    rows = [r[0] for r in b.snapshot()["rows"]]
    check("setup without a window explains, and lists bad lines", (rows[1], rows[-2:]),
          ("NO WINDOW FOUND", ["BAD LINE: ZZ:KEY:NOPE", "-> UNKNOWN KEY NOPE"]))
    # drawing: every state stays inside the safe area, text fits
    shots = previews()
    check("sample screens", [(sn["view"], sn["mode"]) for _, sn in shots], [("main", 1), ("main", 2), ("main", 0)])
    base = shots[0][1]
    states = [dict(base, mode=m, confirmed=cf) for m in range(4) for cf in (True, False)]
    for grp, lab, txt, dg in (("MODES", "SET ACCEPT", "SHIFT+TAB X2", False), ("KEYS", "HIST SEARCH", "CTRL+R", False),
                              ("KEYS", "EXIT", "CTRL+D", True), ("SLASH", "/COMPACT", "/COMPACT + ENTER", False),
                              ("CUSTOM", "ABCDEFGHIJKL", "SHIFT+CTRL+ALT+PGDN ESC ESC", False)):
        states.append(dict(base, group=grp, label=lab, text=txt, danger=dg, pos=3, count=15 if grp == "KEYS" else 12))
    for m in (("SENT: BACKGROUND", "", False, True), ("NOT IN CLAUDE WINDOW", "CLICK IT FIRST", False, False),
              ("AGAIN TO CONFIRM", "HIST SEARCH", False, False), ("NO CLAUDE WINDOW", "SEE SETUP: INS+ENTER", True, False),
              ("COULD NOT FOCUS", "CLICK THE WINDOW", False, False), ("ALREADY ACCEPT EDITS ?", "NOTHING SENT", False, False)):
        states.append(dict(base, msg=m, confirm=m[0].startswith("AGAIN"), hint=False))
    for t in range(4):
        for f in (False, True):
            states.append(dict(base, hint=False, msg=None, tstate=t, focus=f))
    states.append(dict(base, hint=True, msg=None, confirm=False))
    states.append(dict(view="setup", rows=[("WINDOW TEXT: " + "W" * 30, LABEL)] * 6))
    states += [shots[1][1], shots[2][1]]
    for sn in states:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", (sn["view"], sn.get("label"), sn.get("msg"), y), True)
                break
    check("words fit", [smooth_width(MODE_NAMES[m] + " ?", fit_size(MODE_NAMES[m] + " ?", R - L, (14, 12, 10), 0.17), 0.17)
                        <= R - L for m in range(4)], [True] * 4)
    d = App(persist=False)
    render(d.snapshot())
    print("claudekeys sim:", "ok" if ok else "FAILED")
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
