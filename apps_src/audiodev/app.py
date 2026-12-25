"""ROG AZOTH II Audio Devices.

The Windows default audio OUTPUT (speakers, headphones) and INPUT (microphone) on two cards: device name, the format the
device is set to ("48 kHz . 24 bit": sample rate and bit depth, NOT a live kbps, Windows has no such number), the volume as a
capsule and a percent, and MUTED in red. INS+F11 switches the default output to the next device, INS+F12 the input; the card
shows "-> new device" and "n / m" for a moment.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS+F11 next output device   INS+F12 next input device   INS+ESC quit   F12 alone still quits
  Spare keys (some keyboards send F11 / F12 as media functions): INS next output   INS+ENTER next input
  The two actions are the chord-only key names F13 (output) and F14 (input), so no other key is swallowed.
Where the data comes from: one hidden PowerShell helper (Windows PowerShell 5.1, no network) compiles a little C# against
the Windows Core Audio COM API (IMMDeviceEnumerator, IPropertyStore, IAudioEndpointVolume) and prints one JSON line every
2 seconds. Switching runs a second one-shot PowerShell that calls IPolicyConfig::SetDefaultEndpoint, an UNDOCUMENTED Windows
interface (the one tools such as nircmd use), for the console, multimedia and communications roles. Nothing is sent anywhere.
Device names in Chinese, Japanese or Korean are drawn with a Windows font (GDI), as in Now Playing.
Needs Windows 10 or later + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, unicodedata, zlib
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
APP = "audiodev"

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
KEYS = {0x7C: "F13", 0x7D: "F14"}                  # chord-only names (the keyboard has no F13/F14): F13 = output, F14 = input
REPEAT = ()
# INS+F11 / INS+F12 are chords only because they are named here (parts/tail.py); F12 alone is never taken and still quits
INS_KEYS = {"INS+F11": "F13", "INS+F12": "F14", "INS": "F13", "INS+ENTER": "F14"}
ACCENT = SYS_CYAN
FLOWS = ("out", "in")
LABELS = {"out": "OUT", "in": "IN"}              # short, so that the format fits beside it
LIVE_S = 8                             # helper data older than this: the helper is not answering
HINT_S, NOTE_S = 6, 3.0
MAX_TEXT, MAX_DEVICES = 120, 32
CARD_H, CARD_Y = 30, (12, 45)
TX0, TX1 = X0 + 5, X1 - 5              # text margins inside a card
ID_OK = re.compile(r"^[0-9A-Za-z{}.\-]{1,120}$")

# ---------------------------------------------------------------- the PowerShell helper (Windows PowerShell 5.1)
# C# is compiled by Add-Type. The script travels as -EncodedCommand (base64 of UTF-16), because C# needs double quotes.
# It is pure ASCII. Core Audio interfaces are declared by hand with the vtable in header order; every call that may fail
# returns its HRESULT ([PreserveSig]) so one broken device cannot stop the list. Non-ASCII is escaped as \uXXXX.
CS_CODE = r"""
using System;
using System.Text;
using System.Runtime.InteropServices;

[StructLayout(LayoutKind.Sequential)]
public struct AzKey { public Guid fmtid; public uint pid; }

[ComImport, Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAzProps {
  [PreserveSig] int GetCount(out uint count);
  [PreserveSig] int GetAt(uint i, out AzKey key);
  [PreserveSig] int GetValue(ref AzKey key, IntPtr pv);
}
[ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAzDevice {
  [PreserveSig] int Activate(ref Guid iid, uint ctx, IntPtr prm, [MarshalAs(UnmanagedType.IUnknown)] out object obj);
  [PreserveSig] int OpenPropertyStore(uint access, out IAzProps props);
  [PreserveSig] int GetId([MarshalAs(UnmanagedType.LPWStr)] out string id);
  [PreserveSig] int GetState(out uint state);
}
[ComImport, Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAzColl {
  [PreserveSig] int GetCount(out uint n);
  [PreserveSig] int Item(uint i, out IAzDevice dev);
}
[ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAzEnum {
  [PreserveSig] int EnumAudioEndpoints(int flow, uint mask, out IAzColl coll);
  [PreserveSig] int GetDefaultAudioEndpoint(int flow, int role, out IAzDevice dev);
  [PreserveSig] int GetDevice([MarshalAs(UnmanagedType.LPWStr)] string id, out IAzDevice dev);
}
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
public class AzEnumClass { }
[ComImport, Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAzVol {
  [PreserveSig] int RegisterControlChangeNotify(IntPtr p);
  [PreserveSig] int UnregisterControlChangeNotify(IntPtr p);
  [PreserveSig] int GetChannelCount(out uint n);
  [PreserveSig] int SetMasterVolumeLevel(float db, IntPtr ctx);
  [PreserveSig] int SetMasterVolumeLevelScalar(float v, IntPtr ctx);
  [PreserveSig] int GetMasterVolumeLevel(out float db);
  [PreserveSig] int GetMasterVolumeLevelScalar(out float v);
  [PreserveSig] int SetChannelVolumeLevel(uint ch, float db, IntPtr ctx);
  [PreserveSig] int SetChannelVolumeLevelScalar(uint ch, float v, IntPtr ctx);
  [PreserveSig] int GetChannelVolumeLevel(uint ch, out float db);
  [PreserveSig] int GetChannelVolumeLevelScalar(uint ch, out float v);
  [PreserveSig] int SetMute([MarshalAs(UnmanagedType.Bool)] bool m, IntPtr ctx);
  [PreserveSig] int GetMute([MarshalAs(UnmanagedType.Bool)] out bool m);
}
// IPolicyConfig is undocumented. Only SetDefaultEndpoint (slot 11 after IUnknown) is called; the others are padding
// that keeps the vtable order of the Vista / Windows 7-11 interface.
[ComImport, Guid("f8679f50-850a-41cf-9c72-430f290290c8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAzPolicy {
  [PreserveSig] int GetMixFormat(IntPtr name, IntPtr fmt);
  [PreserveSig] int GetDeviceFormat(IntPtr name, int def, IntPtr fmt);
  [PreserveSig] int ResetDeviceFormat(IntPtr name);
  [PreserveSig] int SetDeviceFormat(IntPtr name, IntPtr endpointFmt, IntPtr mixFmt);
  [PreserveSig] int GetProcessingPeriod(IntPtr name, int def, IntPtr defPeriod, IntPtr minPeriod);
  [PreserveSig] int SetProcessingPeriod(IntPtr name, IntPtr period);
  [PreserveSig] int GetShareMode(IntPtr name, IntPtr mode);
  [PreserveSig] int SetShareMode(IntPtr name, IntPtr mode);
  [PreserveSig] int GetPropertyValue(IntPtr name, int fx, IntPtr key, IntPtr pv);
  [PreserveSig] int SetPropertyValue(IntPtr name, int fx, IntPtr key, IntPtr pv);
  [PreserveSig] int SetDefaultEndpoint([MarshalAs(UnmanagedType.LPWStr)] string name, int role);
  [PreserveSig] int SetEndpointVisibility(IntPtr name, int visible);
}
[ComImport, Guid("870af99c-171d-4f9e-af0d-e63df40c2bc9")]
public class AzPolicyClass { }

public static class AzAudio {
  const char Q = (char)34;
  [DllImport("ole32.dll")] static extern int PropVariantClear(IntPtr pv);
  static string Esc(string s) {
    StringBuilder b = new StringBuilder();
    if (s == null) s = "";
    foreach (char c in s) {
      if (c == Q || c == (char)92) { b.Append((char)92); b.Append(c); }
      else if (c < 32 || c > 126) b.Append("\\u" + ((int)c).ToString("x4"));
      else b.Append(c);
    }
    return b.ToString();
  }
  static string Str(string s) { return Q + Esc(s) + Q; }
  static string Key(string k) { return Q + k + Q + ":"; }
  // read one property into a zeroed PROPVARIANT: a string (VT_LPWSTR 31) or the device format (VT_BLOB 65)
  static IntPtr Prop(IAzProps ps, string guid, uint pid) {
    IntPtr pv = Marshal.AllocCoTaskMem(24);
    for (int i = 0; i < 24; i++) Marshal.WriteByte(pv, i, 0);
    AzKey k = new AzKey(); k.fmtid = new Guid(guid); k.pid = pid;
    if (ps.GetValue(ref k, pv) != 0) { Marshal.FreeCoTaskMem(pv); return IntPtr.Zero; }
    return pv;
  }
  static void Done(IntPtr pv) { if (pv != IntPtr.Zero) { PropVariantClear(pv); Marshal.FreeCoTaskMem(pv); } }
  static string Name(IAzProps ps) {
    IntPtr pv = Prop(ps, "a45c254e-df1c-4efd-8020-67d146a850e0", 14);
    string r = "";
    if (pv != IntPtr.Zero) {
      if (Marshal.ReadInt16(pv) == 31) {
        IntPtr p = Marshal.ReadIntPtr(pv, 8);
        if (p != IntPtr.Zero) r = Marshal.PtrToStringUni(p);
      }
      Done(pv);
    }
    return r;
  }
  // PKEY_AudioEngine_DeviceFormat: a WAVEFORMATEX (or EXTENSIBLE) blob. rate at 4, bits at 14, valid bits at 18
  static void Fmt(IAzProps ps, out int rate, out int bits) {
    rate = 0; bits = 0;
    IntPtr pv = Prop(ps, "f19f064d-082c-4e27-bc73-6882a1bb8e4c", 0);
    if (pv == IntPtr.Zero) return;
    if (Marshal.ReadInt16(pv) == 65) {
      int cb = Marshal.ReadInt32(pv, 8);
      IntPtr p = Marshal.ReadIntPtr(pv, 8 + IntPtr.Size);
      if (p != IntPtr.Zero && cb >= 16) {
        rate = Marshal.ReadInt32(p, 4);
        bits = Marshal.ReadInt16(p, 14);
        if (cb >= 26 && (ushort)Marshal.ReadInt16(p, 0) == 0xFFFE) {
          int v = Marshal.ReadInt16(p, 18);
          if (v > 0) bits = v;
        }
      }
    }
    Done(pv);
  }
  static string Dev(IAzDevice d, string defId) {
    string id = ""; d.GetId(out id);
    string name = ""; int rate = 0, bits = 0;
    try {
      IAzProps ps;
      if (d.OpenPropertyStore(0, out ps) == 0 && ps != null) { name = Name(ps); Fmt(ps, out rate, out bits); }
    } catch (Exception) { }
    int vol = -1; bool mute = false;
    try {
      Guid iid = new Guid("5CDF2C82-841E-4546-9722-0CF74078229A"); object o;
      if (d.Activate(ref iid, 23, IntPtr.Zero, out o) == 0 && o != null) {
        IAzVol v = (IAzVol)o; float f; bool m;
        if (v.GetMasterVolumeLevelScalar(out f) == 0) vol = (int)Math.Round(f * 100.0);
        if (v.GetMute(out m) == 0) mute = m;
      }
    } catch (Exception) { }
    return "{" + Key("id") + Str(id) + "," + Key("name") + Str(name) + "," + Key("rate") + rate + "," + Key("bits") + bits +
      "," + Key("vol") + vol + "," + Key("mute") + (mute ? "true" : "false") + "," + Key("default") +
      (id == defId && id != "" ? "true" : "false") + "}";
  }
  static string Flow(int flow, IAzEnum e) {
    string defId = "";
    try { IAzDevice dd; if (e.GetDefaultAudioEndpoint(flow, 0, out dd) == 0 && dd != null) dd.GetId(out defId); }
    catch (Exception) { }
    StringBuilder b = new StringBuilder("{" + Key("devices") + "[");
    IAzColl c;
    if (e.EnumAudioEndpoints(flow, 1, out c) == 0 && c != null) {
      uint n; c.GetCount(out n); bool first = true;
      for (uint i = 0; i < n; i++) {
        IAzDevice d;
        if (c.Item(i, out d) != 0 || d == null) continue;
        try { string s = Dev(d, defId); if (!first) b.Append(','); b.Append(s); first = false; } catch (Exception) { }
      }
    }
    b.Append("]}");
    return b.ToString();
  }
  public static string State(string err) {
    IAzEnum e = (IAzEnum)new AzEnumClass();
    string x = (err == null || err == "") ? "" : "," + Key("swerr") + Str(err);
    return "{" + Key("out") + Flow(0, e) + "," + Key("in") + Flow(1, e) + x + "}";
  }
  // make a device the default for the console (0), multimedia (1) and communications (2) roles, then report the new state
  public static string Switch(string id) {
    string err = "";
    try {
      IAzPolicy p = (IAzPolicy)new AzPolicyClass();
      for (int role = 0; role < 3; role++) {
        int hr = p.SetDefaultEndpoint(id, role);
        if (hr != 0) { err = "SetDefaultEndpoint 0x" + hr.ToString("x8"); break; }
      }
    } catch (Exception ex) { err = ex.Message; }
    if (err == "") err = "";
    return State(err);
  }
}
"""

PS_HEAD = r"""
$ErrorActionPreference = 'Stop'
$src = @'
""" + CS_CODE + r"""
'@
try { Add-Type -TypeDefinition $src -Language CSharp }
catch {
  $m = ($_.Exception.Message -replace '[^\x20-\x7e]', '?') -replace '["\\]', ' '
  [Console]::Out.WriteLine('{"err":"' + $m.Substring(0, [Math]::Min(80, $m.Length)) + '"}')
  exit 1
}
"""

PS_HELPER = PS_HEAD + r"""
while ($true) {
  try { $j = [AzAudio]::State('') }
  catch {
    $m = ($_.Exception.Message -replace '[^\x20-\x7e]', '?') -replace '["\\]', ' '
    $j = '{"err":"' + $m.Substring(0, [Math]::Min(80, $m.Length)) + '"}'
  }
  try { [Console]::Out.WriteLine($j); [Console]::Out.Flush() } catch { exit 0 }
  Start-Sleep -Seconds 2
}
"""

PS_SWITCH = PS_HEAD + r"""
try { $j = [AzAudio]::Switch($target) }
catch {
  $m = ($_.Exception.Message -replace '[^\x20-\x7e]', '?') -replace '["\\]', ' '
  $j = '{"err":"' + $m.Substring(0, [Math]::Min(80, $m.Length)) + '"}'
}
[Console]::Out.WriteLine($j)
"""

def powershell_exe():
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    exe = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return exe if os.path.exists(exe) else "powershell.exe"

def ps_command(script):
    """The argument list that runs a script hidden: -EncodedCommand is base64 of the UTF-16 text, so quotes are safe."""
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return [powershell_exe(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc]

def spawn_helper():
    """Start the hidden PowerShell helper; its stdout gives one JSON line every 2 seconds. Raises away from Windows."""
    if os.name != "nt":
        raise OSError("needs Windows")
    return subprocess.Popen(ps_command(PS_HELPER), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=0x08000000)       # CREATE_NO_WINDOW

def switch_script(dev_id):
    """The one-shot script for a device id; the id is checked first (only id characters), so nothing else gets in."""
    if not isinstance(dev_id, str) or not ID_OK.match(dev_id):
        raise ValueError("bad device id")
    return "$target = '%s'\n" % dev_id + PS_SWITCH

def run_switch(dev_id):
    """Make a device the default (all three roles) in a one-shot PowerShell; returns its output (one JSON line)."""
    if os.name != "nt":
        raise OSError("needs Windows")
    r = subprocess.run(ps_command(switch_script(dev_id)), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, timeout=30, creationflags=0x08000000)
    return r.stdout.decode("utf-8", "replace")

# ---------------------------------------------------------------- parsing and device logic
def text_of(v, limit=MAX_TEXT):
    """A string field from the helper: None, numbers and odd values become text or ""; control characters go."""
    if v is None or isinstance(v, (dict, list)):
        return ""
    s = "".join(c if c >= " " and c != "\x7f" else " " for c in str(v))
    return " ".join(s.split())[:limit]

def int_of(v, lo, hi, default):
    """An integer field clamped to lo..hi; `default` when missing or not a finite number."""
    if isinstance(v, bool):
        return default
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return int(max(lo, min(hi, x))) if math.isfinite(x) else default

def parse_device(d):
    if not isinstance(d, dict):
        return None
    dev_id = text_of(d.get("id"), 200)
    if not dev_id:
        return None
    mute = d.get("mute")
    return dict(id=dev_id, name=text_of(d.get("name")) or "UNKNOWN DEVICE", rate=int_of(d.get("rate"), 0, 10 ** 7, 0),
                bits=int_of(d.get("bits"), 0, 64, 0), vol=int_of(d.get("vol"), -1, 100, -1),
                mute=mute is True or mute == 1 or mute == "true", default=d.get("default") is True)

def sort_key(d):
    return (d["name"].lower(), d["id"])

def parse_flow(f):
    """The "devices" of one direction -> a list sorted by name (the cycle order), duplicates and junk dropped."""
    out, seen = [], set()
    for d in (f.get("devices") if isinstance(f, dict) and isinstance(f.get("devices"), list) else [])[:MAX_DEVICES]:
        p = parse_device(d)
        if p and p["id"] not in seen:
            seen.add(p["id"])
            out.append(p)
    return sorted(out, key=sort_key)

def parse_line(line):
    """One line from the helper -> {"out": [...], "in": [...], optional "swerr"}, {"err": text}, or None if unusable."""
    if isinstance(line, bytes):
        line = line.decode("utf-8", "replace")
    try:
        d = json.loads(line.strip().lstrip("\ufeff"))
    except (ValueError, AttributeError):
        return None
    if not isinstance(d, dict):
        return None
    if "out" in d or "in" in d:
        r = {"out": parse_flow(d.get("out")), "in": parse_flow(d.get("in"))}
        if d.get("swerr"):
            r["swerr"] = text_of(d.get("swerr"), 60)
        return r
    if "err" in d:
        return {"err": text_of(d.get("err"), 60) or "error"}
    return None

def next_device(devs):
    """(the device after the default one in name order, its 1-based place); the first when there is no default.
    None when the list is empty."""
    if not devs:
        return None
    idx = next((i for i, d in enumerate(devs) if d["default"]), -1)
    i = (idx + 1) % len(devs)
    return devs[i], i + 1

def fmt_rate(hz):
    if hz <= 0:
        return ""
    return ("%.3f" % (hz / 1000.0)).rstrip("0").rstrip(".") + " kHz"

def fmt_format(rate, bits):
    """"48 kHz . 24 bit" (a middle dot): the device's configured format; "--" when Windows gave neither number."""
    parts = [p for p in (fmt_rate(rate), "%d bit" % bits if bits > 0 else "") if p]
    return " \u00b7 ".join(parts) if parts else "--"

def show_format(s):
    """The format as the screen can draw it: capitals and a slash for the dot."""
    return s.upper().replace(" \u00b7 ", " / ")

class Backoff:
    """When to (re)start the helper: soon after a long healthy run, later and later after quick failures."""
    def __init__(self):
        self.fails, self.next_at, self.started, self.got = 0, 0.0, 0.0, False
    def due(self, now):
        return now >= self.next_at
    def start(self, now):
        self.started, self.got = now, False
    def data(self):
        self.got = True
    def exited(self, now):
        if self.got and now - self.started >= 30:
            self.fails = 0
            self.next_at = now + 2
        else:
            self.fails += 1
            self.next_at = now + min(300, 5 * 2 ** (self.fails - 1))
    def broken(self):
        """True after three failures in a row: the error screen shows."""
        return self.fails >= 3

# ---------------------------------------------------------------- text (Latin with the kit typeface, others with GDI)
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")
ELLIPSIS = chr(0x2026)
GDI_PX = 12                            # a GDI line as tall as the kit's size 9
GDI_MAX = 250                          # the GDI raster is 256 px wide at most
PAGE_S, NOTE_PAGE_S = 2.5, 1.5         # a long name shows its next part this often (a note, its first seconds, faster)

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def needs_font(s):
    """True when the text has letters the kit typeface cannot show even without accents (Chinese, kana, Hangul ...)."""
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

def face_for(s):
    """A Windows font with glyphs for the text: Malgun Gothic for Hangul, Microsoft JhengHei (it has kana too) else."""
    if any(0xAC00 <= ord(c) <= 0xD7A3 or 0x1100 <= ord(c) <= 0x11FF or 0x3130 <= ord(c) <= 0x318F for c in s):
        return "Malgun Gothic"
    return "Microsoft JhengHei"

def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with the kit typeface (as in Now Playing)."""
    WB, HB = 256, 28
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
                                                                 ctypes.POINTER(wt.SIZE)])):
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
    def _use(self, s, px):
        key = (face_for(s), px)
        if key not in self.fonts:                              # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[key] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, key[0])
        self.g.SelectObject(self.dc, self.fonts[key])
    def width(self, s, px):
        self._use(s, px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(s, px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: the kit typeface
        return None

def page_offset(total, width, t, period):
    """Pixels to shift a line that is `total` wide in a window of `width`, `t` seconds in: it shows one window-sized
    page (overlapping the last by 20 px) per `period` seconds and starts over. 0 when it fits."""
    if total <= width:
        return 0
    step = max(1, width - 20)
    pages = 1 + -(-(total - width) // step)
    return min(total - width, int(t // period) % pages * step)

def cut_chars(measure, text, width):
    """Text cut to at most `width` pixels, character by character, ending with an ellipsis when it was cut."""
    if measure(text) <= width:
        return text
    while text and measure(text + ELLIPSIS) > width:
        text = text[:-1]
    return text.rstrip() + ELLIPSIS

def trim(s, width, size, weight=0.16):
    """The text cut short (with ..) so that it is at most `width` pixels wide in the kit typeface."""
    if smooth_width(s, size, weight) <= width:
        return s
    while s and smooth_width(s + "..", size, weight) > width:
        s = s[:-1]
    return s.rstrip() + ".."

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, mono=time.monotonic, spawn=None, switch=None, text=None, thread=None):
        """mono: clock; spawn() -> a process whose stdout yields the helper's lines; switch(dev_id) -> the one-shot's
        output; thread(fn) runs fn in the background (a test runs it at once); text: a GdiText-like object for
        non-Latin names (None: made on Windows when first needed). Nothing is saved, so `persist` changes nothing."""
        self.mono, self.spawn, self.switch = mono, spawn or spawn_helper, switch or run_switch
        self.thread = thread or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self.text, self.text_ready, self.cache = text, text is not None, {}
        self.lock, self.stopping, self.threads, self.proc = threading.Lock(), threading.Event(), [], None
        self.backoff = Backoff()
        self.g, self.g_at, self.g_err = None, -1e9, ""           # the helper's last good state and when it came
        self.busy, self.notes = False, {}
        now = mono()
        self.hint_until = now + HINT_S
    def start(self):
        if not self.threads:
            th = threading.Thread(target=self._helper_loop, daemon=True)
            th.start()
            self.threads.append(th)
    def stop(self):
        self.stopping.set()
        p = self.proc
        if p is not None:
            try:
                p.kill()
            except Exception:
                pass
    # ---- the helper
    def _helper_loop(self):
        while not self.stopping.is_set():
            now = self.mono()
            if not self.backoff.due(now):
                self.stopping.wait(min(1.0, max(0.05, self.backoff.next_at - now)))
                continue
            self.run_helper_once()
    def run_helper_once(self):
        """Start the helper, read its lines until it ends (or the app stops), then plan the next start."""
        self.backoff.start(self.mono())
        try:
            p = self.spawn()
        except Exception:
            self.backoff.exited(self.mono())
            return
        self.proc = p
        try:
            for raw in p.stdout:
                if self.stopping.is_set():
                    break
                self.feed(raw)
        except Exception:
            pass
        try:
            if p.poll() is None:
                p.kill()
            p.wait(timeout=3)
        except Exception:
            pass
        self.proc = None
        self.backoff.exited(self.mono())
    def feed(self, raw):
        """One line from the helper (or from the switch one-shot): keep the state."""
        d = parse_line(raw)
        if d is None:
            return None
        self.backoff.data()
        with self.lock:
            if "err" in d:
                self.g_err = d["err"]
            else:
                self.g, self.g_at, self.g_err = d, self.mono(), ""
        return d
    def live(self, now):
        return self.g is not None and now - self.g_at < LIVE_S
    # ---- keys
    def note(self, flow, kind, text, pos=""):
        self.notes[flow] = (kind, text, pos, self.mono() + NOTE_S)
    def on_key(self, key):
        flow = {"F13": "out", "F14": "in"}.get(key)
        if flow is None:
            return
        now = self.mono()
        self.hint_until = 0.0
        with self.lock:
            devs = list(self.g[flow]) if self.live(now) else None
            busy = self.busy
        if devs is None:
            self.note(flow, "msg", "NO AUDIO INFO")
        elif not devs:
            self.note(flow, "msg", "NO DEVICE")
        elif len(devs) == 1:
            self.note(flow, "msg", "ONLY ONE DEVICE")
        elif busy:
            return                                              # the last switch is still running
        else:
            dev, place = next_device(devs)
            self.note(flow, "sw", dev["name"], "%d / %d" % (place, len(devs)))
            with self.lock:
                self.busy = True
            self.thread(lambda: self._do_switch(flow, dev["id"]))
    def _do_switch(self, flow, dev_id):
        """In the background: run the one-shot, show the state it reports at once (no waiting for the next 2 s turn)."""
        ok = False
        try:
            out = self.switch(dev_id)
            for ln in reversed(str(out).splitlines()):
                d = self.feed(ln)
                if d is not None:
                    ok = "err" not in d and "swerr" not in d
                    break
        except Exception:
            ok = False
        with self.lock:
            self.busy = False
        if not ok:
            self.note(flow, "msg", "SWITCH FAILED")
    # ---- what to show
    def _raster(self, s, px):
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 100:
                self.cache.clear()
            self.cache[key] = self.text.raster(s, px)
        return self.cache[key]
    def line(self, s, width, sizes=(9, 8)):
        """A name as one drawable line (kind, data, size, pixel width): ("R", rows, px, w) through the Windows font when
        the kit typeface lacks its letters, else ("S", text, size, w): shrunk to size 8 until it fits. A line wider than
        `width` is not cut: render() shows it a page at a time (see page_offset)."""
        if needs_font(s):
            if not self.text_ready:
                self.text, self.text_ready = windows_text(), True
            if self.text is not None:
                try:
                    t = cut_chars(lambda x: self.text.width(x, GDI_PX), s, GDI_MAX)
                    w, rows = self._raster(t, GDI_PX)
                    return ("R", rows, GDI_PX, w)
                except Exception:
                    self.text = None                           # GDI failed: the kit typeface from now on
        a = ascii_only(s) or "?"
        size = fit_size(a, width, sizes, 0.16)
        return ("S", a, size, int(smooth_width(a, size, 0.16)))
    def card(self, flow, now):
        w = TX1 - TX0 + 1
        note = self.notes.get(flow)
        note = note if note and now < note[3] else None
        base = dict(label=LABELS[flow], has=False, name=self.line("NO DEVICE", w), off=0, fmt="", vol=-1, mute=False, note=None)
        devs = self.g[flow]
        if note:
            if note[0] == "sw":
                it = self.line("-> " + note[1], w)
                base["note"] = ("sw", it, note[2], page_offset(it[3], w, now - (note[3] - NOTE_S), NOTE_PAGE_S))
            else:
                base["note"] = ("msg", self.line(note[1], w), "", 0)
        if not devs:
            return base
        dev = next((d for d in devs if d["default"]), None)
        if dev is None:
            return dict(base, has=True, name=self.line("NO DEFAULT DEVICE", w), fmt="--")
        it = self.line(dev["name"], w)
        return dict(base, has=True, name=it, off=page_offset(it[3], w, now, PAGE_S),
                    fmt=show_format(fmt_format(dev["rate"], dev["bits"])), vol=dev["vol"], mute=dev["mute"])
    def snapshot(self):
        now = self.mono()
        hint = now < self.hint_until
        with self.lock:
            if not self.live(now):
                return dict(state="failed" if self.backoff.broken() else "wait", hint=False, cards=())
            if not self.g["out"] and not self.g["in"]:
                return dict(state="none", hint=hint, cards=())
            return dict(state="ok", hint=hint, cards=(self.card("out", now), self.card("in", now)))

# ---------------------------------------------------------------- drawing
def speaker(cv, cx, cy, c):
    """A small loudspeaker, about 14 x 14 pixels, centred on (cx, cy)."""
    cv.rrect(cx - 7, cy - 3, 5, 7, 1, c)
    for i in range(6):
        h = 3 + i * 0.9
        cv.rect(cx - 3 + i, int(cy + 0.5 - h), 1, int(2 * h), c)

def draw_item(cv, item, x, y, color, weight=0.16):
    """One line from App.line() with its left edge at x: kit text, or a raster (its glyphs sit a little low in their box)."""
    if item[0] == "R":
        for dy, row in enumerate(item[1]):
            for dx, ch in enumerate(row):
                if ch != "0":
                    cv.blend(x + dx, y - 3 + dy, color, int(ch, 16) / 15.0)
    else:
        draw_smooth(cv, item[1], x, y + (9 - item[2]) // 2, item[2], color, weight)

def draw_line(cv, item, x, y, color, off=0):
    """A line in the text window x..TX1 of a card. One that is wider is drawn shifted by `off` on a scratch canvas
    (card colour) and only the window's columns are copied back: that clips it without touching the card's edges."""
    w = TX1 - x + 1
    if item[3] <= w:
        draw_item(cv, item, x, y, color)
        return
    tmp = Canvas()
    tmp.rect(0, y, W, 12, GRAY6)
    draw_item(tmp, item, x - off, y, color)
    for yy in range(y, y + 12):
        i = (yy * W + x) * 3
        cv.px[i:i + w * 3] = tmp.px[i:i + w * 3]

def fit_format(s, width):
    """The format text at size 7 in `width` pixels: with the dot as a slash, else tighter, else with one-letter units."""
    for t in (s, s.replace(" / ", " "), s.replace(" KHZ", "K").replace(" BIT", "B")):
        if smooth_width(t, 7, 0.15) <= width:
            return t
    return t

def draw_card(cv, c, y):
    cv.rrect(X0, y, X1 - X0 + 1, CARD_H, 5, GRAY6)
    draw_smooth(cv, c["label"], TX0, y + 3, 7, ACCENT, 0.17)
    note = c["note"]
    if note and note[0] == "sw":
        rsmooth(cv, note[2], TX1, y + 3, 7, ACCENT, 0.15)
        draw_line(cv, note[1], TX0, y + 12, ACCENT, note[3])
    elif note:
        draw_line(cv, note[1], TX0, y + 12, SYS_ORANGE)
    else:
        if c["has"]:
            lw = smooth_width(c["label"], 7, 0.17)
            rsmooth(cv, fit_format(c["fmt"], TX1 - TX0 - lw - 5), TX1, y + 3, 7, LABEL2, 0.15)
        draw_line(cv, c["name"], TX0, y + 12, LABEL if c["has"] else GRAY2, c["off"])
    if not c["has"]:
        return
    muted = c["mute"]
    bw = TX1 - TX0 - 36
    bar(cv, TX0, y + 24, bw, 4, 0.0 if c["vol"] < 0 else c["vol"] / 100.0, GRAY2 if muted else ACCENT, GRAY4)
    if muted:
        rsmooth(cv, "MUTED", TX1, y + 22, 7, SYS_RED, 0.17)
    else:
        rsmooth(cv, "--" if c["vol"] < 0 else "%d%%" % c["vol"], TX1, y + 22, 7, LABEL2 if c["vol"] >= 0 else GRAY2, 0.15)

def hint_text():
    a, b = ins_label("F13", {"INS+F11": "F13"}), ins_label("F14", {"INS+F12": "F14"})
    return "%s OUT %s IN" % (a, b)

def render(s):
    cv = Canvas()
    st = s["state"]
    if st != "ok":
        wait, failed = st == "wait", st == "failed"
        col = SYS_ORANGE if failed else GRAY2
        cv.ring(CX, 30, 17, 1.6, GRAY5)
        speaker(cv, CX - 1, 30, col)
        if st == "none":
            csmooth(cv, "NO AUDIO DEVICES", 54, 8, LABEL2, 0.16)
            csmooth(cv, "PLUG IN OR ENABLE ONE", 66, 7, GRAY2)
        else:
            csmooth(cv, "LOOKING" if wait else "NO AUDIO INFO", 54, 8, LABEL if wait else LABEL2, 0.16)
            csmooth(cv, "ONE MOMENT" if wait else "POWERSHELL NEEDED", 66, 7, GRAY2)
        if s["hint"]:
            footer(cv, "INS+ESC QUIT", GRAY1)
        return cv
    for c, y in zip(s["cards"], CARD_Y):
        draw_card(cv, c, y)
    if s["hint"]:
        footer(cv, hint_text(), GRAY1)
    return cv

# ---------------------------------------------------------------- sample screens and checks
class Clock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

def dev(n, name, rate=48000, bits=24, vol=50, mute=False, default=False):
    return dict(id="{0.0.0.00000000}.{%08d-aaaa-bbbb-cccc-000000000000}" % n, name=name, rate=rate, bits=bits, vol=vol,
                mute=mute, default=default)

def state_line(outs, ins, **extra):
    """A line as the helper prints it (json.dumps escapes non-ASCII as \\uXXXX, like the helper does)."""
    return json.dumps(dict({"out": {"devices": outs}, "in": {"devices": ins}}, **extra))

class BoxText:
    """For the checks: every character a full box, 12 px wide (CJK) or 6 px (anything else)."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 6 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

class FakeProc:
    """A stand-in for the helper process: its stdout yields the given lines, then it ends."""
    def __init__(self, lines, on_line=None):
        self.lines, self.on_line, self.killed, self.done = list(lines), on_line, False, False
        self.stdout = self._out()
    def _out(self):
        for ln in self.lines:
            if self.on_line:
                self.on_line()
            yield ln.encode("utf-8") + b"\r\n"
        self.done = True
    def poll(self):
        return 0 if self.done or self.killed else None
    def kill(self):
        self.killed = True
    def wait(self, timeout=None):
        return 0

SET_A = ([dev(1, "Speakers (Realtek(R) Audio)", 48000, 24, 62, default=True),
          dev(2, "Headphones (USB Audio Device)", 96000, 24, 80),
          dev(3, "LG ULTRAGEAR (NVIDIA High Definition Audio)", 48000, 16, 40)],
         [dev(4, "Microphone (USB Audio Device)", 48000, 16, 71, default=True),
          dev(5, "Line In (Realtek(R) Audio)", 44100, 24, 55)])
SET_B = ([dev(6, "Headphones (ROG Delta S Wireless Gaming Headset Chat)", 192000, 32, 100, default=True),
          dev(7, "Speakers (Realtek(R) Audio)", 48000, 24, 20)],
         [dev(8, "Microphone Array (Intel(R) Smart Sound Technology for Digital Microphones)", 44100, 16, 100, default=True),
          dev(9, "Stereo Mix", 48000, 24, 0)])

def _app(lines, **kw):
    c = Clock()
    a = App(persist=False, mono=c, thread=lambda fn: fn(), **kw)
    for ln in lines:
        a.feed(ln)
    return a, c

def previews():
    a, c = _app([state_line(*SET_A)])
    one = a.snapshot()
    outs = [dict(d, mute=True, vol=35) if d["name"].startswith("Head") else d for d in SET_A[0]]
    ins = [dict(d, mute=True) if d["default"] else d for d in SET_A[1]]
    b, c2 = _app([state_line(outs, ins)], switch=lambda i: state_line(
        [dict(d, default=d["id"] == i) for d in outs], ins))
    b.on_key("F13")
    b.hint_until = 0.0
    two = b.snapshot()
    d, c3 = _app([state_line(*SET_B)])
    d.hint_until = 0.0
    three = d.snapshot()
    return [("1_normal.png", one), ("2_muted_switch.png", two), ("3_long_names.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # the helper's lines
    t = parse_line(state_line(*SET_A))
    check("a full line", ([d["name"] for d in t["out"]], [d["default"] for d in t["out"]], t["in"][0]["vol"]),
          (["Headphones (USB Audio Device)", "LG ULTRAGEAR (NVIDIA High Definition Audio)", "Speakers (Realtek(R) Audio)"],
           [False, False, True], 55))
    t = parse_line(b'{"out":{"devices":[{"id":"x","name":"\\u626d\\u8072\\u5668","rate":"96000","bits":24.0,"vol":55.6,'
                   b'"mute":true,"default":true}]},"in":{"devices":[]}}')
    o = t["out"][0]
    check("escaped CJK, numbers as text, mute", (o["name"], o["rate"], o["bits"], o["vol"], o["mute"], t["in"]),
          ("\u626d\u8072\u5668", 96000, 24, 55, True, []))
    t = parse_line('\ufeff{"out":{"devices":[{"id":"a","name":null,"rate":-5,"bits":"x","vol":999,"mute":"no","default":1},'
                   '{"name":"no id"},"junk",{"id":"a","name":"dup"},{"id":"b","name":"  A\\n\\tB  ","vol":null}]}}')
    check("odd fields: defaults, clamps, junk and duplicates dropped, missing flow empty",
          ([(d["id"], d["name"], d["rate"], d["bits"], d["vol"], d["mute"], d["default"]) for d in t["out"]], t["in"]),
          ([("b", "A B", 0, 0, -1, False, False), ("a", "UNKNOWN DEVICE", 0, 0, 100, False, False)], []))
    check("unusable lines", [parse_line(x) for x in ("", "not json", "[1,2]", "42", '"x"', b"\xff\xfe", "{}", '{"foo":1}',
                                                       "null")], [None] * 9)
    check("junk flows", parse_line('{"out":5,"in":"x"}'), {"out": [], "in": []})
    check("an error line", parse_line('{"err":"Add-Type failed"}'), {"err": "Add-Type failed"})
    check("a switch error", parse_line(state_line([], [], swerr="SetDefaultEndpoint 0x80070005"))["swerr"],
          "SetDefaultEndpoint 0x80070005")
    check("many devices are capped", len(parse_flow({"devices": [dict(id=str(i)) for i in range(99)]})), MAX_DEVICES)
    # formats
    check("sample rates", [fmt_rate(x) for x in (44100, 48000, 96000, 192000, 22050, 8000, 0, -1)],
          ["44.1 kHz", "48 kHz", "96 kHz", "192 kHz", "22.05 kHz", "8 kHz", "", ""])
    check("formats", [fmt_format(*x) for x in ((48000, 24), (44100, 16), (96000, 32), (192000, 24), (0, 0), (48000, 0),
                                               (0, 16))],
          ["48 kHz \u00b7 24 bit", "44.1 kHz \u00b7 16 bit", "96 kHz \u00b7 32 bit", "192 kHz \u00b7 24 bit", "--", "48 kHz",
           "16 bit"])
    check("on screen", show_format(fmt_format(44100, 16)), "44.1 KHZ / 16 BIT")
    check("all of them are drawable", all(set(show_format(fmt_format(r, b))) <= DRAWABLE for r in (44100, 192000, 0)
                                          for b in (0, 16, 32)), True)
    # cycling
    d = [dict(x) for x in parse_flow({"devices": SET_A[0]})]
    check("order is by name", [x["name"][:4] for x in d], ["Head", "LG U", "Spea"])
    check("next after the default wraps to the first", (next_device(d)[0]["name"][:4], next_device(d)[1]), ("Head", 1))
    d[0]["default"], d[2]["default"] = True, False
    check("next in the middle", (next_device(d)[0]["name"][:4], next_device(d)[1]), ("LG U", 2))
    d[0]["default"], d[1]["default"] = False, True
    check("next to the last", (next_device(d)[0]["name"][:4], next_device(d)[1]), ("Spea", 3))
    for x in d:
        x["default"] = False
    check("no default: the first", (next_device(d)[0]["name"][:4], next_device(d)[1]), ("Head", 1))
    check("one device cycles to itself, none gives None", (next_device(d[:1])[1], next_device([])), (1, None))
    tie = parse_flow({"devices": [dict(id="b", name="X"), dict(id="a", name="x")]})
    check("ties by id", [x["id"] for x in tie], ["a", "b"])
    # keys: the whole path with a fake helper and a fake one-shot
    sent = []
    def fake_switch(dev_id):
        sent.append(dev_id)
        def pick(devs):
            return [dict(x, default=x["id"] == dev_id) for x in devs] if dev_id in {y["id"] for y in devs} else devs
        fake_switch.state = (pick(fake_switch.state[0]), pick(fake_switch.state[1]))
        return state_line(*fake_switch.state)
    fake_switch.state = SET_A
    a, c = _app([state_line(*SET_A)], switch=fake_switch)
    s = a.snapshot()
    check("start", (s["state"], s["hint"], [x["name"][0] for x in s["cards"]], [x["label"] for x in s["cards"]]),
          ("ok", True, ["S", "S"], ["OUT", "IN"]))
    a.on_key("F13")
    s = a.snapshot()
    out = s["cards"][0]
    check("output switched: Windows asked for the id, the card follows", (sent, out["note"][2], out["name"][1], s["hint"]),
          (["{0.0.0.00000000}.{00000002-aaaa-bbbb-cccc-000000000000}"], "1 / 3", "HEADPHONES (USB AUDIO DEVICE)", False))
    check("the note names it", out["note"][1][1].startswith("-> HEADPHONES"), True)
    check("input is untouched", (s["cards"][1]["name"][1], s["cards"][1]["note"]), ("MICROPHONE (USB AUDIO DEVICE)", None))
    check("a long name is paged, not cut", (s["cards"][0]["name"][3] > TX1 - TX0 + 1, s["cards"][1]["name"][3] > TX1 - TX0 + 1,
                                            s["cards"][1]["name"][2]), (True, True, 8))
    a.on_key("F13")
    check("second press goes on from the new default", (a.snapshot()["cards"][0]["note"][2], len(sent)), ("2 / 3", 2))
    c.t += NOTE_S + 0.1
    check("the note goes away", a.snapshot()["cards"][0]["note"], None)
    a.on_key("F14")
    check("input cycles", (a.snapshot()["cards"][1]["note"][2], a.snapshot()["cards"][1]["name"][1]),
          ("1 / 2", "LINE IN (REALTEK(R) AUDIO)"))
    check("page offsets", [page_offset(*x) for x in ((100, 107, 0, 2.5), (150, 107, 0, 2.5), (150, 107, 2.5, 2.5),
                                                      (150, 107, 5, 2.5), (300, 107, 2.5, 2.5), (300, 107, 7.5, 2.5),
                                                      (300, 107, 10, 2.5))], [0, 0, 43, 0, 87, 193, 0])
    a.on_key("F9"); a.on_key("F12"); a.on_key("")
    check("other keys do nothing", len(sent), 3)
    # failures
    a, c = _app([state_line(*SET_A)], switch=lambda i: state_line(*SET_A, swerr="SetDefaultEndpoint 0x80070005"))
    a.on_key("F14")
    check("a failed switch says so", a.snapshot()["cards"][1]["note"][1][1], "SWITCH FAILED")
    check("... and the state it reported is kept", [d["default"] for d in a.g["in"]], [False, True])
    a, c = _app([state_line(*SET_A)], switch=lambda i: 1 / 0)
    a.on_key("F13")
    check("a one-shot that crashes", (a.snapshot()["cards"][0]["note"][1][1], a.busy), ("SWITCH FAILED", False))
    a, c = _app([state_line(*SET_A)], switch=lambda i: "garbage\r\n")
    a.on_key("F13")
    check("a one-shot that prints nothing usable", a.snapshot()["cards"][0]["note"][1][1], "SWITCH FAILED")
    later = []
    a, c = _app([state_line(*SET_A)], switch=lambda i: state_line(*SET_A))
    a.thread = later.append                                     # the one-shot is still running
    a.on_key("F13"); a.on_key("F13")
    check("a press while switching is ignored", (len(later), a.busy), (1, True))
    later[0]()
    check("done: free again", a.busy, False)
    # one device, no device, default removed
    single = ([dev(1, "Speakers", default=True)], [])
    a, c = _app([state_line(*single)])
    a.on_key("F13"); a.on_key("F14")
    s = a.snapshot()
    check("one device: no switch", (s["cards"][0]["note"][1][1], s["cards"][1]["note"][1][1], s["cards"][1]["has"],
                                    s["cards"][1]["name"][1]), ("ONLY ONE DEVICE", "NO DEVICE", False, "NO DEVICE"))
    nodef = ([dev(1, "B Speakers"), dev(2, "A Speakers")], [])
    a, c = _app([state_line(*nodef)], switch=lambda i: state_line(*nodef))
    check("no default device", a.snapshot()["cards"][0]["name"][1], "NO DEFAULT DEVICE")
    a.on_key("F13")
    check("... starts at the first", a.snapshot()["cards"][0]["note"][2], "1 / 2")
    a, c = _app([state_line(*SET_A)])
    a.feed(state_line(SET_A[0][1:], SET_A[1]))                  # the default output is unplugged
    check("default removed", (a.snapshot()["cards"][0]["name"][1], len(a.g["out"])), ("NO DEFAULT DEVICE", 2))
    a.feed(state_line([], []))
    check("no devices at all", a.snapshot()["state"], "none")
    # states: waiting, failed, stale
    a, c = _app([])
    check("loading", a.snapshot()["state"], "wait")
    a.on_key("F13")
    check("a key while loading is harmless", (a.busy, a.snapshot()["state"]), (False, "wait"))
    a.feed(state_line(*SET_A))
    check("data", a.snapshot()["state"], "ok")
    c.t += LIVE_S + 1
    check("silent helper: loading again", a.snapshot()["state"], "wait")
    a.backoff.fails = 3
    check("silent and broken: failed", a.snapshot()["state"], "failed")
    a.feed('{"err":"Add-Type failed"}')
    check("an error line alone shows no data", (a.snapshot()["state"], a.g_err), ("failed", "Add-Type failed"))
    # helper process, restart and back-off
    b = Backoff()
    delays = []
    for i in range(8):
        b.start(100.0 * i); b.exited(100.0 * i + 1); delays.append(b.next_at - (100.0 * i + 1))
    check("quick deaths wait longer and longer", delays, [5, 10, 20, 40, 80, 160, 300, 300])
    b.start(0.0); b.data(); b.exited(45.0)
    check("a long healthy run resets", (b.fails, b.next_at, b.broken()), (0, 47.0, False))
    a, c = _app([])
    procs = []
    def spawn():
        p = FakeProc([state_line(*SET_A), "garbage", state_line(*SET_B)], on_line=lambda: setattr(c, "t", c.t + 20))
        procs.append(p); return p
    a.spawn = spawn
    a.run_helper_once()
    check("helper run: lines read, process reaped, restart soon", (a.g["out"][0]["name"][:4], procs[0].done, a.backoff.fails,
                                                                    a.backoff.next_at - c.t), ("Head", True, 0, 2))
    def refuse():
        raise OSError("blocked by policy")
    a.spawn = refuse
    for _ in range(3):
        c.t = a.backoff.next_at
        a.run_helper_once()
    check("a blocked PowerShell: three failures, longer waits", (a.backoff.fails, a.backoff.next_at - c.t, a.backoff.broken()),
          (3, 20, True))
    stuck = FakeProc([state_line(*SET_A)] * 5)
    a.spawn = lambda: stuck
    a.stopping.set()
    a.run_helper_once()
    check("stopping: the helper is killed", stuck.killed, True)
    a2, _ = _app([])
    a2.proc = FakeProc([])
    a2.stop()
    check("stop() kills a running helper", a2.proc.killed, True)
    # the scripts
    cmd = ps_command(PS_HELPER)
    back = base64.b64decode(cmd[-1]).decode("utf-16-le")
    check("the helper script survives -EncodedCommand and is ASCII and short",
          (back == PS_HELPER, all(ord(ch) < 128 for ch in PS_HELPER + PS_SWITCH), len(cmd[-1]) < 30000, cmd[-2]),
          (True, True, True, "-EncodedCommand"))
    check("the script parts", [x in PS_HELPER for x in ("SetDefaultEndpoint", "EnumAudioEndpoints", "GetMute", "f19f064d",
                                                       "a45c254e", "f8679f50-850a-41cf-9c72-430f290290c8",
                                                       "870af99c-171d-4f9e-af0d-e63df40c2bc9", "Start-Sleep -Seconds 2")],
          [True] * 8)
    pad = CS_CODE.split("interface IAzPolicy")[1].split("SetDefaultEndpoint")[0]
    check("ten padding methods, then SetDefaultEndpoint (its own line counted too)", pad.count("[PreserveSig]"), 11)
    sw = switch_script("{0.0.0.00000000}.{abcdef01-aaaa-bbbb-cccc-000000000000}")
    check("the switch script starts with the id", sw.startswith("$target = '{0.0.0.00000000}."), True)
    bad = []
    for x in ("", "a'b", "x; calc", "a b", "{0.0.0}\n$x", "é", None, "a" * 200, "$(calc)"):
        try:
            switch_script(x); bad.append(x)
        except ValueError:
            pass
    check("ids with anything but id characters are refused", bad, [])
    if os.name != "nt":
        try:
            spawn_helper(); started = True
        except OSError:
            started = False
        check("away from Windows the helper cannot start (cleanly)", started, False)
    # text: kit typeface for Latin, Windows font for the rest
    check("which text needs a font", [needs_font(x) for x in ("Realtek(R) Audio", "Caf\u00e9", "\u626d\u8072\u5668",
                                                              "\u3055\u304f\u3089", "\uc0ac\ub791", "\u041c\u0438\u043a", "")],
          [False, False, True, True, True, True, False])
    check("fonts", [face_for(x) for x in ("\u626d", "\u3055", "\uc0ac")],
          ["Microsoft JhengHei", "Microsoft JhengHei", "Malgun Gothic"])
    a, c = _app([], text=BoxText())
    w = TX1 - TX0 + 1
    ln = a.line("\u626d\u8072\u5668 (USB \u9ea5\u514b\u98a8)", w)
    cjk = "\u626d\u8072\u5668 (USB \u9ea5\u514b\u98a8)"
    check("CJK uses the Windows font", (ln[0], ln[3]), ("R", BoxText().width(cjk, GDI_PX)))
    long = a.line("LG ULTRAGEAR (NVIDIA High Definition Audio) And More Words Here", w)
    check("long Latin: size 8, whole text kept",
          (long[0], long[2], long[3] > w, long[1].endswith("HERE")), ("S", 8, True, True))
    check("short stays big", a.line("Speakers", w)[:3], ("S", "SPEAKERS", 9))
    check("nothing drawable", a.line("\u2605\u2605", w)[:3], ("S", "?", 9))
    class Broken:
        def width(self, s, px): raise OSError("gdi")
        def raster(self, s, px): raise OSError("gdi")
    a, c = _app([], text=Broken())
    check("a failing GDI falls back", (a.line("\u626d\u8072", w)[:3], a.text), (("S", "?", 9), None))
    # key table and hints
    check("the keys", (KEYS, INS_KEYS["INS+F11"], INS_KEYS["INS+F12"], INS_KEYS["INS"], INS_KEYS["INS+ENTER"], 0x7B in KEYS),
          ({0x7C: "F13", 0x7D: "F14"}, "F13", "F14", "F13", "F14", False))
    t = ins_table(KEYS, INS_KEYS)
    check("the table", t, {"INS": "F13", "INS+ENTER": "F14", "INS+F11": "F13", "INS+F12": "F14", "INS+ESC": "QUIT"})
    L = InsLayer(t)
    L.key_down(INS_VK)
    check("INS+F11 / INS+F12 give their names, F12 is swallowed with INS held",
          (L.key_down(0x7A)[:2], L.key_down(0x7B)[:2]), ((True, "F13"), (True, "F14")))
    L.key_up(0x7B); L.key_up(0x7A)
    check("a tap of INS is the spare", L.key_up(INS_VK)[:2], (True, None))
    L.key_down(INS_VK); L.key_down(INS_VK, False)
    check("INS alone: spare output; INS+ENTER: spare input", (InsLayer(t).table["INS"], L.key_down(0x0D)[1]), ("F13", "F14"))
    L2 = InsLayer(t)
    check("without INS, F12 is not taken (it quits)", L2.key_down(0x7B), (False, None, False))
    check("hint", (hint_text(), smooth_width(hint_text(), 7) <= X1 - X0 - 4), ("INS+F11 OUT INS+F12 IN", True))
    # drawing: every kind of screen stays inside the safe area, nothing is cut at the bottom
    shots = previews()
    avail = TX1 - TX0 - 21 - 5
    check("formats fit beside the label", all(smooth_width(fit_format(show_format(fmt_format(r, b)), avail), 7, 0.15) <= avail
                                              for r in (22050, 44100, 96000, 192000) for b in (16, 24, 32)), True)
    check("sample screens", [(sn["state"], [c["mute"] for c in sn["cards"]], [bool(c["note"]) for c in sn["cards"]])
                             for _, sn in shots],
          [("ok", [False, False], [False, False]), ("ok", [True, True], [True, False]), ("ok", [False, False], [False, False])])
    one = shots[0][1]
    extra = [dict(state="wait", hint=False, cards=()), dict(state="failed", hint=True, cards=()),
             dict(state="none", hint=False, cards=()), dict(state="none", hint=True, cards=()), dict(one, hint=True),
             dict(shots[1][1], hint=True), dict(one, cards=(dict(one["cards"][0], vol=-1), dict(one["cards"][1], vol=0))),
             dict(one, cards=(dict(one["cards"][0], vol=100, mute=True), dict(one["cards"][1], fmt="192 KHZ / 32 BIT")))]
    for st in ("one device", "no default"):
        a, c = _app([state_line(*(single if st == "one device" else nodef))])
        a.on_key("F13"); a.on_key("F14")
        extra.append(a.snapshot())
    a, c = _app([state_line(*SET_A)], text=BoxText())
    a.g["out"][0]["name"] = "\u626d\u8072\u5668 (USB \u9ea5\u514b\u98a8) \u6e2c\u8a66"
    for d_ in a.g["out"]:
        d_["default"] = d_ is a.g["out"][0]
    a.on_key("F13")
    extra.append(a.snapshot())
    check("CJK card is a raster", extra[-1]["cards"][0]["name"][0], "R")
    for _, sn in shots + [("", x) for x in extra]:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", (sn["state"], y), True)
                break
    check("cards fit above the footer", CARD_Y[1] + CARD_H <= 76, True)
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
    print("audiodev sim:", "ok" if ok else "FAILED")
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
