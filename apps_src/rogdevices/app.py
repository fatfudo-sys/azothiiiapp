"""ROG AZOTH II ROG devices.

Lists the ASUS / ROG products plugged into this PC by USB (USB vendor ID 0B05), one card per device with an icon
for its kind (keyboard, mouse, audio, other), its name and its VID:PID, or all of them as a list. A device that
appears is marked NEW for a few seconds, one that is unplugged REMOVED. A keyboard with several USB interfaces
counts once. The list is read again every 3 seconds.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next device   INS+ENTER card / list view   INS+LEFT previous device   INS+ESC quit
  Spare keys: F9 next   F10 card / list   F11 previous   F12 quit
The device list comes from Windows (setupapi SetupDiGetClassDevsW / SetupDiEnumDeviceInfo /
SetupDiGetDeviceRegistryPropertyW / SetupDiGetDevicePropertyW, cfgmgr32 CM_Get_Parent / CM_Get_Device_IDW).
Nothing is sent anywhere. Names come from a short table of IDs in the public usb.ids list, else from what the
device or Windows calls it; an unknown model is shown as ASUS DEVICE <PID>.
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
APP = "rogdevices"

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
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+LEFT": "F11", "INS+RIGHT": "F9", "INS+BACKSPACE": None}
ASUS_VID = 0x0B05
EVERY_S = 3.0                       # how often the device list is read again
FLASH_S = 8.0                       # how long NEW / REMOVED stay on a card
ACCENT = SYS_RED

# ASUS products whose USB product ID is listed in the public usb.ids database (linux-usb.org, vendor 0b05).
# Only entries named there are used; everything else is named by the device itself or by Windows.
KNOWN = {0x17C2: "ROG SPITFIRE", 0x1743: "XONAR U1", 0x17A0: "XONAR U3", 0x17F5: "XONAR U5",
         0x17C9: "USB-AC53 WI-FI", 0x17D2: "USB-AC56 WI-FI", 0x17EB: "USB-AC55 WI-FI", 0x1817: "USB-AC68 WI-FI",
         0x1784: "USB-N13 WI-FI", 0x179D: "USB-N53 WI-FI", 0x17E8: "USB-N14 WI-FI", 0x18F0: "USB-N10 NANO WI-FI"}
# words that make a name a guess at the device's kind
KIND_WORDS = (("keyboard", ("KEYBOARD", "AZOTH", "FALCHION", "CLAYMORE", "SCOPE", "FLARE", "KEYPAD")),
              ("mouse", ("MOUSE", "GLADIUS", "KERIS", "HARPE", "SPATHA", "CHAKRAM", "PUGIO", "IMPACT", "SICA")),
              ("audio", ("HEADSET", "DELTA", "CETRA", "FUSION", "THETA", "XONAR", "AUDIO", "CLAVIS", "HEADPHONE")))
KIND_ORDER = ("keyboard", "mouse", "audio", "other")
# what Windows calls a device when it knows nothing better: not worth showing as a name
GENERIC = ("USB INPUT DEVICE", "USB COMPOSITE DEVICE", "HID-COMPLIANT", "USB DEVICE", "GENERIC", "UNKNOWN",
           "USB AUDIO DEVICE", "USB MASS STORAGE", "USB SERIAL", "WINUSB", "USB HUB")
ALLOWED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:-+./%,'!?$=<>()#&_ ")

def clean(name):
    """A device name in the characters the screen can draw, upper case, at most 40 characters."""
    s = "".join(c if c in ALLOWED else " " for c in str(name).upper())
    return " ".join(s.split())[:40].strip()

def is_generic(name):
    n = clean(name)
    return not n or any(g in n for g in GENERIC)

def vid_pid(text):
    """(vid, pid) from a hardware or instance ID such as USB\\VID_0B05&PID_1A2B&MI_00, or None."""
    m = re.search(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", str(text).upper())
    return (int(m.group(1), 16), int(m.group(2), 16)) if m else None

def interface_no(inst):
    m = re.search(r"&MI_([0-9A-F]{2})", str(inst).upper())
    return int(m.group(1), 16) if m else -1

def class_kind(compat):
    """The kind a USB interface class says: boot keyboard / boot mouse (HID class 03, subclass 01, protocol 1/2),
    audio (class 01); None for anything else."""
    for c in compat:
        u = c.upper()
        if "CLASS_03&SUBCLASS_01&PROT_01" in u:
            return "keyboard"
        if "CLASS_03&SUBCLASS_01&PROT_02" in u:
            return "mouse"
        if "CLASS_01" in u:
            return "audio"
    return None

def name_kind(name):
    n = clean(name)
    for kind, words in KIND_WORDS:
        if any(w in n for w in words):
            return kind
    return None

def group_devices(raw):
    """Raw device entries -> one dict per physical ASUS device: key, vid, pid, name, kind; sorted by kind and name.
    A raw entry is dict(inst, parent, hw, compat, desc, friendly, bus): the interfaces of a composite device
    (instance IDs with &MI_xx) are grouped under their parent; without a parent, under VID and PID."""
    groups = {}
    for e in raw:
        ids = vid_pid(e.get("inst", "")) or next((v for v in map(vid_pid, e.get("hw") or ()) if v), None)
        if not ids or ids[0] != ASUS_VID:
            continue
        inst = str(e.get("inst", "")).upper()
        mi = interface_no(inst)
        if mi < 0:
            key = inst
        elif e.get("parent") and vid_pid(e["parent"]) == ids:
            key = str(e["parent"]).upper()
        else:
            key = "USB\\VID_%04X&PID_%04X" % ids
        groups.setdefault(key, (ids, []))[1].append((mi, e))
    out = []
    for key, (ids, members) in groups.items():
        members.sort(key=lambda m: m[0])                       # the composite device itself (-1) first, then MI_00 ...
        name = KNOWN.get(ids[1], "")
        if not name:
            for _, e in members:
                name = next((clean(n) for n in (e.get("bus"), e.get("friendly"), e.get("desc")) if n and not is_generic(n)), "")
                if name:
                    break
        name = name or "ASUS DEVICE %04X" % ids[1]
        kind = name_kind(name) or next((k for k in (class_kind(e.get("compat") or ()) for _, e in members) if k), None)
        out.append(dict(key=key, vid=ids[0], pid=ids[1], name=name, kind=kind or "other"))
    out.sort(key=lambda d: (KIND_ORDER.index(d["kind"]), d["name"], d["key"]))
    return out

# ---------------------------------------------------------------- reading the device list
U32 = ctypes.c_uint32
class GUID(ctypes.Structure):
    _fields_ = [("Data1", U32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_uint8 * 8)]
class SP_DEVINFO_DATA(ctypes.Structure):
    _fields_ = [("cbSize", U32), ("ClassGuid", GUID), ("DevInst", U32), ("Reserved", ctypes.c_size_t)]
class DEVPROPKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", U32)]
DIGCF_PRESENT, DIGCF_ALLCLASSES = 0x2, 0x4
SPDRP_DEVICEDESC, SPDRP_HARDWAREID, SPDRP_COMPATIBLEIDS, SPDRP_FRIENDLYNAME = 0x0, 0x1, 0x2, 0xC
ERROR_NO_MORE_ITEMS, CR_SUCCESS = 259, 0
# DEVPKEY_Device_BusReportedDeviceDesc {540b947e-8b40-45bc-a8a2-6a0b894cbda2}, 4: the product string the device reports
BUS_DESC = (0x540B947E, 0x8B40, 0x45BC, (0xA8, 0xA2, 0x6A, 0x0B, 0x89, 0x4C, 0xBD, 0xA2), 4)

def win_usb_raw():
    """Present devices of the USB enumerator, as raw entries (only those with the ASUS vendor ID are looked at)."""
    sa = ctypes.WinDLL("setupapi", use_last_error=True)
    cm = ctypes.WinDLL("cfgmgr32", use_last_error=True)
    P, VP = ctypes.POINTER, ctypes.c_void_p
    sa.SetupDiGetClassDevsW.argtypes = [VP, ctypes.c_wchar_p, VP, U32]
    sa.SetupDiGetClassDevsW.restype = VP
    sa.SetupDiEnumDeviceInfo.argtypes = [VP, U32, P(SP_DEVINFO_DATA)]
    sa.SetupDiEnumDeviceInfo.restype = ctypes.c_int
    sa.SetupDiGetDeviceInstanceIdW.argtypes = [VP, P(SP_DEVINFO_DATA), ctypes.c_wchar_p, U32, P(U32)]
    sa.SetupDiGetDeviceInstanceIdW.restype = ctypes.c_int
    sa.SetupDiGetDeviceRegistryPropertyW.argtypes = [VP, P(SP_DEVINFO_DATA), U32, P(U32), VP, U32, P(U32)]
    sa.SetupDiGetDeviceRegistryPropertyW.restype = ctypes.c_int
    sa.SetupDiGetDevicePropertyW.argtypes = [VP, P(SP_DEVINFO_DATA), P(DEVPROPKEY), P(U32), VP, U32, P(U32), U32]
    sa.SetupDiGetDevicePropertyW.restype = ctypes.c_int
    sa.SetupDiDestroyDeviceInfoList.argtypes = [VP]
    sa.SetupDiDestroyDeviceInfoList.restype = ctypes.c_int
    cm.CM_Get_Parent.argtypes = [P(U32), U32, U32]
    cm.CM_Get_Parent.restype = U32
    cm.CM_Get_Device_IDW.argtypes = [U32, ctypes.c_wchar_p, U32, U32]
    cm.CM_Get_Device_IDW.restype = U32
    key = DEVPROPKEY(GUID(BUS_DESC[0], BUS_DESC[1], BUS_DESC[2], (ctypes.c_uint8 * 8)(*BUS_DESC[3])), BUS_DESC[4])
    h = sa.SetupDiGetClassDevsW(None, "USB", None, DIGCF_PRESENT | DIGCF_ALLCLASSES)
    if h is None or h == ctypes.c_void_p(-1).value:                   # INVALID_HANDLE_VALUE
        raise OSError("SetupDiGetClassDevsW failed")
    buf = ctypes.create_string_buffer(4096)
    ids = ctypes.create_unicode_buffer(512)

    def reg(d, code):
        typ, need = U32(), U32()
        if not sa.SetupDiGetDeviceRegistryPropertyW(h, ctypes.byref(d), code, ctypes.byref(typ),
                                                    ctypes.cast(buf, VP), len(buf), ctypes.byref(need)):
            return []
        text = buf.raw[:min(need.value, len(buf))].decode("utf-16-le", "ignore")   # REG_SZ or REG_MULTI_SZ
        return [p for p in text.split("\0") if p]

    out = []
    try:
        for i in range(4096):
            d = SP_DEVINFO_DATA()
            d.cbSize = ctypes.sizeof(SP_DEVINFO_DATA)       # must be set, or every call fails
            if not sa.SetupDiEnumDeviceInfo(h, i, ctypes.byref(d)):
                break                                       # ERROR_NO_MORE_ITEMS (or a failure: stop either way)
            if not sa.SetupDiGetDeviceInstanceIdW(h, ctypes.byref(d), ids, len(ids), None):
                continue
            inst = ids.value
            if "VID_0B05" not in inst.upper():
                continue
            parent = ""
            if "&MI_" in inst.upper():
                p = U32()
                if cm.CM_Get_Parent(ctypes.byref(p), d.DevInst, 0) == CR_SUCCESS and \
                        cm.CM_Get_Device_IDW(p.value, ids, len(ids), 0) == CR_SUCCESS:
                    parent = ids.value
            typ, need, bus = U32(), U32(), ""
            if sa.SetupDiGetDevicePropertyW(h, ctypes.byref(d), ctypes.byref(key), ctypes.byref(typ),
                                            ctypes.cast(buf, VP), len(buf), ctypes.byref(need), 0) and typ.value == 0x12:
                bus = buf.raw[:min(need.value, len(buf))].decode("utf-16-le", "ignore").split("\0")[0]
            out.append(dict(inst=inst, parent=parent, hw=reg(d, SPDRP_HARDWAREID), compat=reg(d, SPDRP_COMPATIBLEIDS),
                            desc=(reg(d, SPDRP_DEVICEDESC) or [""])[0], friendly=(reg(d, SPDRP_FRIENDLYNAME) or [""])[0],
                            bus=bus))
    finally:
        sa.SetupDiDestroyDeviceInfoList(h)
    return out

def sys_usb_raw(root="/sys/bus/usb/devices"):
    """The same raw entries from Linux's USB files (used for checks away from Windows)."""
    def rd(*p):
        try:
            with open(os.path.join(root, *p), encoding="utf-8", errors="ignore") as f:
                return f.read().strip()
        except OSError:
            return ""
    out = []
    names = sorted(os.listdir(root))
    for n in names:
        if ":" in n or not rd(n, "idVendor"):
            continue
        try:
            vid, pid = int(rd(n, "idVendor"), 16), int(rd(n, "idProduct"), 16)
        except ValueError:
            continue
        compat = ["USB\\Class_%s&SubClass_%s&Prot_%s" % (rd(i, "bInterfaceClass").upper(), rd(i, "bInterfaceSubClass").upper(),
                                                         rd(i, "bInterfaceProtocol").upper())
                  for i in names if i.startswith(n + ":")]
        out.append(dict(inst="USB\\VID_%04X&PID_%04X\\%s" % (vid, pid, rd(n, "serial") or n), parent="", hw=[],
                        compat=compat, desc="", friendly="", bus=rd(n, "product")))
    return out

# what the screen shows where neither Windows nor Linux's USB files are there (this happens only in checks)
DEMO_RAW = [dict(inst="USB\\VID_0B05&PID_1A85\\DEMO1", parent="", hw=[], compat=[], desc="USB Composite Device",
                 friendly="", bus="ROG AZOTH II"),
            dict(inst="USB\\VID_0B05&PID_1A85&MI_00\\7&1&0&0000", parent="USB\\VID_0B05&PID_1A85\\DEMO1", hw=[],
                 compat=["USB\\Class_03&SubClass_01&Prot_01"], desc="USB Input Device", friendly="", bus="ROG AZOTH II"),
            dict(inst="USB\\VID_0B05&PID_1ACE\\DEMO2", parent="", hw=[], compat=["USB\\Class_03&SubClass_01&Prot_02"],
                 desc="USB Input Device", friendly="", bus="ROG Harpe Ace")]

def read_usb():
    """(raw entries, source): source is "win", "sys" or "demo". Raises when Windows cannot be asked."""
    if os.name == "nt":
        return win_usb_raw(), "win"
    if os.path.isdir("/sys/bus/usb/devices"):
        return sys_usb_raw(), "sys"
    return [dict(e) for e in DEMO_RAW], "demo"

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, reader=read_usb, now=time.monotonic):
        self.persist, self.reader, self.now = persist, reader, now
        d = {"view": 0}
        self.s = load_settings(d) if persist else d
        self.s["view"] = 1 if self.s["view"] else 0
        self.lock = threading.Lock()
        self.devs, self.gone, self.fresh = [], {}, {}        # gone: key -> (device, until); fresh: key -> until
        self.read, self.err, self.source = False, False, ""
        self.sel_key = None
        self.hint_until = now() + 8
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self): pass
    def _run(self):
        while True:
            self.tick()
            time.sleep(EVERY_S)
    def tick(self):
        try:
            raw, source = self.reader()
            devs = group_devices(raw)
        except Exception:
            with self.lock:
                self.err = True
            return
        t = self.now()
        with self.lock:
            old = {d["key"]: d for d in self.devs}
            new = {d["key"] for d in devs}
            if self.read:                                      # the first reading is not news
                for d in devs:
                    if d["key"] not in old:
                        self.fresh[d["key"]] = t + FLASH_S
                        self.gone.pop(d["key"], None)
                        self.sel_key = d["key"]                # show what was just plugged in
                for k, d in old.items():
                    if k not in new:
                        self.gone[k] = (d, t + FLASH_S)
            self.devs, self.read, self.err, self.source = devs, True, False, source
    def items(self, t):
        """The cards: devices present, then the ones just unplugged; each with its NEW / REMOVED tag."""
        for k in [k for k, (d, until) in self.gone.items() if until <= t]:
            del self.gone[k]
        for k in [k for k, until in self.fresh.items() if until <= t]:
            del self.fresh[k]
        out = [dict(d, tag="NEW" if d["key"] in self.fresh else "") for d in self.devs]
        out += [dict(d, tag="REMOVED") for d, _ in self.gone.values()]
        return out
    def _index(self, items):
        keys = [d["key"] for d in items]
        return keys.index(self.sel_key) if self.sel_key in keys else 0
    def on_key(self, key):
        with self.lock:
            items = self.items(self.now())
            if key in ("F9", "F11") and items:
                i = (self._index(items) + (1 if key == "F9" else -1)) % len(items)
                self.sel_key = items[i]["key"]
            elif key == "F10":
                self.s["view"] ^= 1
                if self.persist:
                    save_settings(self.s)
        self.hint_until = self.now() + 5
    def snapshot(self):
        t = self.now()
        with self.lock:
            items = self.items(t)
            sel = self._index(items)
            count = len(self.devs)
            read, err, demo = self.read, self.err, self.source == "demo"
        rows = tuple((d["name"], "%04X:%04X" % (d["vid"], d["pid"]), d["kind"], d["tag"]) for d in items)
        return dict(view=self.s["view"], sel=sel, count=count, items=rows, read=read, err=err, demo=demo,
                    hint=t < self.hint_until)

# ---------------------------------------------------------------- drawing
KIND_COL = {"keyboard": SYS_RED, "mouse": SYS_ORANGE, "audio": SYS_PURPLE, "other": SYS_TEAL}
KIND_TEXT = {"keyboard": "KEYBOARD", "mouse": "MOUSE", "audio": "AUDIO", "other": "USB DEVICE"}

def dim(c):
    return tuple(v // 5 for v in c)

def icon(cv, kind, cx, cy, c):
    """A small generic picture of the kind of device, about 22 px wide, centred on (cx, cy)."""
    if kind == "keyboard":
        cv.rrect(cx - 11, cy - 7, 22, 14, 3, c)
        for row, (n, x0) in enumerate(((5, cx - 9), (5, cx - 8), (4, cx - 7))):
            for k in range(n):
                cv.rect(x0 + k * 4, cy - 5 + row * 3, 2, 2, BLACK)
        cv.rect(cx - 5, cy + 4, 10, 1, BLACK)
    elif kind == "mouse":
        cv.rrect(cx - 7, cy - 10, 14, 20, 7, c)
        cv.rect(cx, cy - 10, 1, 7, BLACK)
        cv.rrect(cx - 1, cy - 7, 3, 4, 1.5, BLACK)
    elif kind == "audio":
        cv.ring(cx, cy + 1, 8, 2.2, c, 0.5, 180)
        cv.rrect(cx - 10, cy, 5, 9, 2, c)
        cv.rrect(cx + 5, cy, 5, 9, 2, c)
    else:                                                       # a USB plug
        cv.rrect(cx - 6, cy - 2, 12, 12, 2, c)
        cv.rrect(cx - 4, cy - 9, 8, 7, 1, c)
        cv.rect(cx - 2, cy - 7, 1, 2, BLACK)
        cv.rect(cx + 1, cy - 7, 1, 2, BLACK)

def name_lines(name, width):
    """(size, lines) to draw a device name in `width` px: one line at 10 or 8, else two lines at 8."""
    for size in (10, 8):
        if smooth_width(name, size) <= width:
            return size, [name]
    lines, cur = [], ""
    for word in name.split():
        trial = (cur + " " + word).strip()
        if smooth_width(trial, 8) <= width or not cur:
            cur = trial
        else:
            lines.append(cur); cur = word
    lines.append(cur)
    if len(lines) > 2:
        lines = [lines[0], " ".join(lines[1:])]
    if smooth_width(lines[-1], 8) > width:
        t = lines[-1]
        while t and smooth_width(t + "..", 8) > width:
            t = t[:-1]
        lines[-1] = t.rstrip() + ".."
    if smooth_width(lines[0], 8) > width:
        t = lines[0]
        while t and smooth_width(t, 8) > width:
            t = t[:-1]
        lines[0] = t
    return 8, lines

def fit_text(s, width, size):
    while s and smooth_width(s, size) > width:
        s = s[:-1]
    return s

def pill(cv, text, xr, y, colour):
    w = int(smooth_width(text, 7)) + 7
    cv.rrect(xr - w, y, w, 11, 5.5, colour)
    draw_smooth(cv, text, xr - w + 4, y + 2, 7, BLACK, 0.17)

def render(s):
    cv = Canvas()
    n, items = s["count"], s["items"]
    title = "%d ROG DEVICE%s" % (n, "" if n == 1 else "S") if s["read"] else "ROG DEVICES"
    right = ("DEMO" if s["demo"] else "") if not items else "%d/%d" % (s["sel"] + 1, len(items))
    header(cv, title, ACCENT, right)
    if not s["read"]:
        csmooth(cv, "--" if s["err"] else "LOOKING", 36, 9, LABEL2 if s["err"] else LABEL, 0.16)
        if s["err"]:
            csmooth(cv, "CANNOT READ DEVICES", 52, 7, GRAY1)
        return cv
    if not items:
        icon(cv, "other", CX, 30, GRAY3)
        csmooth(cv, "NO ROG DEVICES", 46, 9, LABEL, 0.16)
        csmooth(cv, "PLUG ONE IN BY USB", 60, 7, LABEL2)
        if s["hint"]:
            footer(cv, "INS+ESC QUIT")
        return cv
    if s["view"] == 0:
        name, ids, kind, tag = items[s["sel"]]
        gone = tag == "REMOVED"
        col = GRAY2 if gone else KIND_COL[kind]
        cv.rrect(L, 14, R - L + 1, 59, 6, GRAY6)
        cv.dot(L + 17, 43, 14, dim(col))
        icon(cv, kind, L + 17, 43, col)
        tx = L + 37
        size, lines = name_lines(name, R - 3 - tx)
        y = 38 - (len(lines) * (size + 4)) // 2
        for ln in lines:
            draw_smooth(cv, ln, tx, y, size, GRAY1 if gone else LABEL, 0.16)
            y += size + 4
        draw_smooth(cv, ids, tx, 52, 7, LABEL2)
        if tag:                                                 # the news replaces the kind for a few seconds
            pill(cv, tag, tx - 3 + int(smooth_width(tag, 7)) + 7, 60, SYS_GREEN if tag == "NEW" else SYS_RED)
        else:
            draw_smooth(cv, KIND_TEXT[kind], tx, 62, 7, GRAY2)
        if s["hint"]:
            footer(cv, "%s NEXT  %s LIST" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
        elif len(items) > 1:                                    # where this card is among the others
            k = min(len(items), 12)
            first = max(0, min(s["sel"] - k // 2, len(items) - k))
            x0 = CX - (k - 1) * 4
            for i in range(k):
                on = first + i == s["sel"]
                cv.dot(x0 + i * 8, 80, 2.2 if on else 1.6, LABEL if on else GRAY3)
        return cv
    rows = 5 if not s["hint"] else 4
    first = max(0, min(s["sel"] - rows // 2, len(items) - rows))
    for i, (name, ids, kind, tag) in enumerate(items[first:first + rows]):
        y = 14 + i * 12
        idx = first + i
        if idx == s["sel"]:
            cv.rrect(L - 1, y - 1, R - L + 3, 12, 4, GRAY5)
        gone = tag == "REMOVED"
        cv.dot(L + 4, y + 5, 2.5, GRAY2 if gone else KIND_COL[kind])
        rw = smooth_width(ids[5:], 7)
        draw_smooth(cv, fit_text(name, R - L - 18 - rw, 8), L + 10, y + 1, 8,
                    GRAY2 if gone else SYS_GREEN if tag == "NEW" else LABEL, 0.15)
        rsmooth(cv, "GONE" if gone else ids[5:], R - 1, y + 2, 7, SYS_RED if gone else LABEL2)
    if s["hint"]:
        footer(cv, "%s NEXT  %s CARDS" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
    return cv

# ---------------------------------------------------------------- previews and checks
class Clock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

SAMPLE = DEMO_RAW + [
    dict(inst="USB\\VID_0B05&PID_1A52&MI_00\\8&2&0&0000", parent="USB\\VID_0B05&PID_1A52\\ABC", hw=[],
         compat=["USB\\Class_01&SubClass_01&Prot_00"], desc="USB Audio Device", friendly="", bus="ROG Delta S"),
    dict(inst="USB\\VID_0B05&PID_1A52\\ABC", parent="", hw=[], compat=[], desc="USB Composite Device", friendly="",
         bus=""),
    dict(inst="USB\\VID_0B05&PID_19AF\\5&3", parent="", hw=[], compat=["USB\\Class_FF&SubClass_00&Prot_00"],
         desc="USB Input Device", friendly="", bus="")]

def _demo(raw, view=0, sel=0, later=None, hint=False):
    c = Clock()
    feed = [raw] + ([later] if later is not None else [])
    a = App(persist=False, reader=lambda: (feed.pop(0) if len(feed) > 1 else feed[0], "win"), now=c)
    a.tick()
    if later is not None:
        c.t += 3; a.tick()
    a.s["view"] = view
    items = a.items(c.t)
    if items and not later:
        a.sel_key = items[sel % len(items)]["key"]
    if not hint:
        a.hint_until = 0
    return a

def previews():
    one = _demo(SAMPLE).snapshot()
    two = _demo(SAMPLE, view=1, sel=1).snapshot()
    plugged = SAMPLE + [dict(inst="USB\\VID_0B05&PID_1B2C\\X9", parent="", hw=[], compat=["USB\\Class_03&SubClass_01&Prot_02"],
                             desc="USB Input Device", friendly="", bus="ROG Keris II Ace")]
    three = _demo(SAMPLE, later=plugged).snapshot()
    return [("1_card.png", one), ("2_list.png", two), ("3_new.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("SP_DEVINFO_DATA size", ctypes.sizeof(SP_DEVINFO_DATA), 32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
    check("DEVPROPKEY size", ctypes.sizeof(DEVPROPKEY), 20)
    check("vid/pid", vid_pid("USB\\VID_0b05&PID_1a2b&REV_0100"), (0x0B05, 0x1A2B))
    check("no ids", vid_pid("HID\\Something"), None)
    check("interface", (interface_no("USB\\VID_0B05&PID_1A2B&MI_02\\7&X"), interface_no("USB\\VID_0B05&PID_1A2B\\S")), (2, -1))
    check("clean", clean("ROG® Azoth II (Wireless) – 2.4GHz"), "ROG AZOTH II (WIRELESS) 2.4GHZ")
    check("generic", (is_generic("USB Input Device"), is_generic("HID-compliant mouse"), is_generic("ROG Harpe")),
          (True, True, False))
    d = group_devices(SAMPLE)
    check("grouped: interfaces count once", [(x["name"], x["kind"], "%04X" % x["pid"]) for x in d],
          [("ROG AZOTH II", "keyboard", "1A85"), ("ROG HARPE ACE", "mouse", "1ACE"), ("ROG DELTA S", "audio", "1A52"),
           ("ASUS DEVICE 19AF", "other", "19AF")])
    other = group_devices([dict(inst="USB\\VID_046D&PID_C52B\\1", hw=[], compat=[], bus="Unifying")])
    check("other vendors are left out", other, [])
    known = group_devices([dict(inst="USB\\VID_0B05&PID_17F5\\1", hw=[], compat=[], bus="", desc="USB Audio Device")])
    check("known pid table", (known[0]["name"], known[0]["kind"]), ("XONAR U5", "audio"))
    noparent = group_devices([dict(inst="USB\\VID_0B05&PID_1111&MI_00\\7&A&0&0000", parent="", hw=[],
                                   compat=["USB\\Class_03&SubClass_01&Prot_02"], bus=""),
                              dict(inst="USB\\VID_0B05&PID_1111&MI_01\\7&A&0&0001", parent="", hw=[], compat=[], bus="")])
    check("interfaces without a parent group by vid/pid", [(x["name"], x["kind"]) for x in noparent],
          [("ASUS DEVICE 1111", "mouse")])
    by_hw = group_devices([dict(inst="USB\\ODD\\1", hw=["USB\\VID_0B05&PID_2222&REV_0001"], compat=[], bus="ROG Strix Scope")])
    check("vid/pid from the hardware id", (by_hw[0]["pid"], by_hw[0]["kind"]), (0x2222, "keyboard"))
    # NEW and REMOVED, and the selection following a new device
    c = Clock()
    feed = [SAMPLE]
    a = App(persist=False, reader=lambda: (feed[0], "win"), now=c)
    check("before the first reading", (a.snapshot()["read"], a.snapshot()["items"]), (False, ()))
    a.tick()
    s = a.snapshot()
    check("first reading has no NEW", (s["count"], [r[3] for r in s["items"]]), (4, ["", "", "", ""]))
    a.on_key("F9"); a.on_key("F9")
    check("next", a.snapshot()["sel"], 2)
    a.on_key("F11")
    check("previous", a.snapshot()["sel"], 1)
    a.on_key("F9"); a.on_key("F9"); a.on_key("F9")
    check("wraps around", a.snapshot()["sel"], 0)
    feed[0] = SAMPLE[2:]                                     # the keyboard is unplugged
    c.t += 3; a.tick()
    s = a.snapshot()
    check("removed shows at the end", (s["count"], s["items"][-1][0], s["items"][-1][3]), (3, "ROG AZOTH II", "REMOVED"))
    render(s)
    c.t += FLASH_S
    check("removed goes away", len(a.snapshot()["items"]), 3)
    feed[0] = SAMPLE                                         # plugged in again
    c.t += 3; a.tick()
    s = a.snapshot()
    check("new is marked and selected", (s["items"][s["sel"]][0], s["items"][s["sel"]][3]), ("ROG AZOTH II", "NEW"))
    c.t += FLASH_S
    check("new mark ends", a.snapshot()["items"][0][3], "")
    a.on_key("F10")
    check("list view", a.snapshot()["view"], 1)
    render(a.snapshot())
    def broken():
        raise OSError("no")
    b = App(persist=False, reader=broken, now=c)
    b.tick()
    check("a failed reading keeps going", (b.snapshot()["err"], b.snapshot()["read"]), (True, False))
    render(b.snapshot())
    feed[0] = []
    a.tick()
    a.on_key("F9")
    render(a.snapshot()); render(dict(a.snapshot(), view=0))
    many = [dict(inst="USB\\VID_0B05&PID_%04X\\%d" % (0x1A00 + i, i), hw=[], compat=[], bus="ROG Thing %d" % i)
            for i in range(15)]
    m = _demo(many, sel=14)
    render(m.snapshot()); render(dict(m.snapshot(), view=1)); render(dict(m.snapshot(), hint=True))
    check("long name fits", all(smooth_width(ln, sz) <= 76 for sz, lns in
                                [name_lines("ROG STRIX SCOPE II 96 WIRELESS GAMING KEYBOARD EDITION", 76)] for ln in lns), True)
    if os.name == "nt":                                      # on Windows: one real reading must work
        raw, src = read_usb()
        check("windows reading", (src, isinstance(raw, list)), ("win", True))
    else:
        raw, src = read_usb()
        check("reading away from Windows", src in ("sys", "demo") and isinstance(raw, list), True)
    for _, sn in previews():
        render(sn)
    print("rogdevices sim:", "ok" if ok else "FAILED")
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
