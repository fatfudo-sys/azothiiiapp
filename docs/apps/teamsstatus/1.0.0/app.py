"""ROG AZOTH II Teams status.

Your Microsoft Teams presence as a big coloured dot and word (green AVAILABLE, red BUSY / DO NOT DISTURB, yellow
BE RIGHT BACK / AWAY), who is signed in and when it was last changed here. A tap of INS steps to the next status;
it is sent 2 seconds after the last tap, so you can tap through. The status is read again every 60 seconds.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next status (or sign in)   INS+ENTER refresh   INS+BACKSPACE sign out (press twice)   INS+ESC quit
  Spare keys: F9 next status   F10 refresh   F11 sign out   F12 quit
Microsoft Graph: GET /me/presence and POST /me/presence/setUserPreferredPresence (delegated Presence.ReadWrite).
Sign-in is the OAuth 2.0 device code flow of the Microsoft identity platform (login.microsoftonline.com): the screen
shows a short code to enter at microsoft.com/devicelogin on any browser; the app never sees a password. It needs the
client ID of an app registration made in the user's own Microsoft Entra tenant, entered on the store page.
The refresh token is kept in this app's save file (encrypted for the Windows user with DPAPI); tokens are never shown.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, base64, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse
import urllib.request, zlib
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
APP = "teamsstatus"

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
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "F11"}
LOGIN = "https://login.microsoftonline.com/%s/oauth2/v2.0/"
GRAPH = "https://graph.microsoft.com/v1.0"
SCOPE = "Presence.ReadWrite offline_access openid profile"   # openid profile: an ID token with the user's name
SETTLE_S, POLL_S, ARM_S, OPTS_S = 2.0, 60.0, 3.0, 5.0
ACCENT = SYS_INDIGO
OPTION_DEFAULTS = {"client_id": "", "tenant": "organizations",
                   "statuses": ["Available", "Busy", "DoNotDisturb", "BeRightBack", "Away"]}
# availability -> (word, colour); the first five are the ones that can be set (with the same activity)
SETTABLE = ("Available", "Busy", "DoNotDisturb", "BeRightBack", "Away")
SHOW = {"Available": ("AVAILABLE", SYS_GREEN), "AvailableIdle": ("AVAILABLE", SYS_GREEN), "Busy": ("BUSY", SYS_RED),
        "BusyIdle": ("BUSY", SYS_RED), "DoNotDisturb": ("DO NOT DISTURB", SYS_RED),
        "BeRightBack": ("BE RIGHT BACK", SYS_YELLOW), "Away": ("AWAY", SYS_YELLOW), "Offline": ("OFFLINE", GRAY1),
        "PresenceUnknown": ("UNKNOWN", GRAY1)}
ALLOWED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:-+./%,'!?$=<>()#&_ ")

def clean(s, n=40):
    t = "".join(c if c in ALLOWED else " " for c in str(s).upper())
    return " ".join(t.split())[:n]

def parse_statuses(lines):
    """The store page's list of statuses -> the settable ones, in order, without repeats; all five if none is valid."""
    alias = {k.lower(): k for k in SETTABLE}
    alias.update({"dnd": "DoNotDisturb", "brb": "BeRightBack"})
    out = []
    for ln in lines if isinstance(lines, list) else []:
        k = alias.get(re.sub(r"[^a-z]", "", str(ln).lower()))
        if k and k not in out:
            out.append(k)
    return out or list(SETTABLE)

def words(camel):
    """"InAMeeting" -> "IN A MEETING"."""
    return clean(re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", str(camel)))

def short_uri(uri):
    return clean(re.sub(r"^https?://(www\.)?", "", str(uri or "microsoft.com/devicelogin")).rstrip("/"))

def jwt_claims(token):
    """The claims of a JWT (here the ID token), for the user's name only; {} when it cannot be read."""
    try:
        part = str(token).split(".")[1]
        d = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)).decode("utf-8"))
        return d if isinstance(d, dict) else {}
    except (IndexError, ValueError, UnicodeDecodeError):
        return {}

def user_of(claims):
    """A short name to show: the part of the sign-in name before the @, else the display name."""
    u = claims.get("preferred_username") or claims.get("upn") or claims.get("email") or ""
    return clean(str(u).split("@")[0], 24) or clean(claims.get("name", ""), 24)

# ---------------------------------------------------------------- errors -> short screens
AADSTS = {65001: ("ASK IT:", "APPROVE THE APP"), 90094: ("ASK IT:", "APPROVE THE APP"),
          90095: ("ASK IT:", "APPROVE THE APP"), 53003: ("ASK IT:", "APP NOT ALLOWED"),
          50105: ("ASK IT:", "APP NOT ALLOWED"), 7000112: ("ASK IT:", "APP NOT ALLOWED"),
          700016: ("CHECK THE", "CLIENT ID"), 90002: ("CHECK THE", "TENANT"), 900023: ("CHECK THE", "TENANT"),
          7000218: ("TURN ON", "PUBLIC CLIENT FLOWS"), 65004: ("SIGN IN", "DECLINED"),
          70000: ("PLEASE", "SIGN IN AGAIN"), 700082: ("PLEASE", "SIGN IN AGAIN"), 50173: ("PLEASE", "SIGN IN AGAIN"),
          50076: ("PLEASE", "SIGN IN AGAIN"), 50079: ("PLEASE", "SIGN IN AGAIN"), 70043: ("PLEASE", "SIGN IN AGAIN")}
OAUTH = {"authorization_declined": ("SIGN IN", "DECLINED"), "expired_token": ("CODE", "EXPIRED"),
         "bad_verification_code": ("CODE NOT", "RECOGNISED"), "invalid_client": ("CHECK THE", "CLIENT ID"),
         "unauthorized_client": ("ASK IT:", "APP NOT ALLOWED"), "invalid_scope": ("CHECK THE", "API PERMISSION"),
         "invalid_grant": ("PLEASE", "SIGN IN AGAIN"), "consent_required": ("ASK IT:", "APPROVE THE APP"),
         "interaction_required": ("PLEASE", "SIGN IN AGAIN"), "access_denied": ("SIGN IN", "DECLINED")}

def auth_error(d, status=0):
    """An error answer of the sign-in service -> two short lines. AADSTS numbers win over the OAuth error name."""
    codes = [c for c in (d.get("error_codes") or []) if isinstance(c, int)]
    codes += [int(c) for c in re.findall(r"AADSTS(\d+)", str(d.get("error_description", "")))]
    for c in codes:
        if c in AADSTS:
            return AADSTS[c]
    if d.get("error") in OAUTH:
        return OAUTH[d["error"]]
    return ("SIGN-IN ERROR", ("AADSTS%d" % codes[0]) if codes else clean(d.get("error") or status or "?", 18))

def graph_error(status, d):
    if status == 403:
        return ("NO ACCESS TO", "TEAMS PRESENCE")
    if status == 404:
        return ("NO TEAMS FOR", "THIS ACCOUNT")
    code = (d.get("error") or {}).get("code", "") if isinstance(d.get("error"), dict) else ""
    return ("TEAMS ERROR", clean("%s %s" % (status, words(code)), 18))

class NetError(Exception):
    pass

class AuthError(Exception):
    def __init__(self, lines, signout=False):
        Exception.__init__(self, " ".join(lines))
        self.lines, self.signout = lines, signout

def http(method, url, form=None, body=None, token=None, timeout=15):
    """One request -> (status, answer as a dict). Raises NetError when there is no answer at all. Error answers
    (4xx/5xx) are returned like any other, with their JSON body; a Retry-After header is put in as "_retry"."""
    headers = {"Accept": "application/json", "User-Agent": "azoth-teamsstatus"}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode("ascii")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    retry = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, raw = r.status, r.read(300000)
    except urllib.error.HTTPError as e:
        status, retry = e.code, e.headers.get("Retry-After") if e.headers else None
        try:
            raw = e.read(300000)
        except OSError:
            raw = b""
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise NetError(type(e).__name__)
    try:
        d = json.loads(raw.decode("utf-8")) if raw.strip() else {}
    except (ValueError, UnicodeDecodeError):
        d = {}
    d = d if isinstance(d, dict) else {}
    if retry and str(retry).isdigit():
        d["_retry"] = int(retry)
    return status, d

# ---------------------------------------------------------------- the refresh token at rest (Windows DPAPI)
class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]

def dpapi(data, protect):
    """CryptProtectData / CryptUnprotectData for the current Windows user (no UI). Raises OSError on failure."""
    c = ctypes.WinDLL("crypt32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = c.CryptProtectData if protect else c.CryptUnprotectData
    P, VP = ctypes.POINTER, ctypes.c_void_p
    fn.argtypes = [P(DATA_BLOB), VP, P(DATA_BLOB), VP, VP, ctypes.c_uint32, P(DATA_BLOB)]
    fn.restype = ctypes.c_int
    k.LocalFree.argtypes = [VP]
    k.LocalFree.restype = VP
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = DATA_BLOB(len(data), ctypes.cast(buf, P(ctypes.c_char))), DATA_BLOB()
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):    # CRYPTPROTECT_UI_FORBIDDEN
        raise OSError("DPAPI failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        k.LocalFree(ctypes.cast(out.pbData, VP))

def seal(token):
    if not token:
        return ""
    if os.name == "nt":
        try:
            return "dpapi:" + base64.b64encode(dpapi(token.encode("utf-8"), True)).decode("ascii")
        except Exception:
            pass
    return "plain:" + token

def unseal(stored):
    kind, _, v = str(stored).partition(":")
    if kind == "plain":
        return v
    if kind == "dpapi" and os.name == "nt":
        try:
            return dpapi(base64.b64decode(v), False).decode("utf-8")
        except Exception:
            return ""
    return ""

# ---------------------------------------------------------------- sign-in and presence, one step at a time
class Teams:
    """All of the app's logic. step() does at most a request or two and is run over and over by a worker thread
    (and directly by sim()). Keys only leave requests here; nothing in on_key waits for the network."""
    def __init__(self, persist=True, http=http, now=time.monotonic, hhmm=lambda: time.strftime("%H:%M"),
                 options=None, saved=None):
        self.persist, self.http, self.now, self.hhmm = persist, http, now, hhmm
        self.options = options or (lambda: load_options(OPTION_DEFAULTS) if persist else dict(OPTION_DEFAULTS))
        d = {"client": "", "tenant": "", "rt": "", "user": ""}
        self.saved = (load_settings(d) if persist else dict(d)) if saved is None else dict(d, **saved)
        self.lock = threading.Lock()
        self.client, self.tenant, self.cycle = "", "", list(SETTABLE)
        self.opts_at = -1e9
        self.phase = "init"              # init noid out starting code ready error
        self.refresh, self.access, self.access_until, self.user = "", "", 0.0, self.saved["user"]
        self.code = None                 # dict(user_code, uri, device_code, until, interval, next_at)
        self.avail, self.activity, self.changed = "", "", ""
        self.err, self.net = None, ""
        self.next_poll = 0.0
        self.pending, self.settle_at, self.seq = "", 0.0, 0
        self.want_signin = self.want_refresh = self.want_signout = False
        self.armed_until = 0.0
        self._options(self.now())

    # -- store page options and the save file
    def _options(self, t):
        self.opts_at = t
        o = self.options()
        cid, ten = str(o.get("client_id", "")).strip(), str(o.get("tenant", "")).strip() or "organizations"
        self.cycle = parse_statuses(o.get("statuses"))
        if not re.match(r"^[A-Za-z0-9.-]{1,100}$", ten):
            ten = "organizations"
        if (cid, ten) != (self.client, self.tenant):
            self.client, self.tenant = cid, ten
            if self.phase != "init":
                self._signout(keep_error=False)          # a token belongs to one app registration and tenant
    def _save(self):
        self.saved = {"client": self.client, "tenant": self.tenant, "rt": seal(self.refresh), "user": self.user}
        if self.persist:
            save_settings(self.saved)
    def _signout(self, keep_error=True):
        self.refresh, self.access, self.access_until, self.code = "", "", 0.0, None
        self.avail, self.activity, self.changed, self.pending, self.net = "", "", "", "", ""
        self.user = ""
        if not keep_error:
            self.err = None
        self.phase = "error" if keep_error and self.err else "out"
        self._save()

    # -- tokens
    def _tokens(self, t, d):
        self.access = d.get("access_token", "")
        self.access_until = t + max(60, int(d.get("expires_in") or 3600))
        if d.get("refresh_token"):
            self.refresh = d["refresh_token"]             # refresh tokens rotate: always keep the newest
        if d.get("id_token"):
            self.user = user_of(jwt_claims(d["id_token"])) or self.user
        self._save()
    def _access_token(self, t):
        if self.access and t < self.access_until - 60:
            return self.access
        if not self.refresh:
            raise AuthError(("PLEASE", "SIGN IN AGAIN"), True)
        st, d = self.http("POST", LOGIN % self.tenant + "token",
                          form={"client_id": self.client, "grant_type": "refresh_token",
                                "refresh_token": self.refresh, "scope": SCOPE})
        if st != 200 or not d.get("access_token"):
            lines = auth_error(d, st)
            raise AuthError(lines, d.get("error") in ("invalid_grant", "interaction_required", "invalid_client"))
        self._tokens(t, d)
        return self.access
    def _graph(self, t, method, path, body=None):
        tok = self._access_token(t)
        st, d = self.http(method, GRAPH + path, body=body, token=tok)
        if st == 401:                                     # revoked or expired early: one fresh token, one retry
            self.access = ""
            tok = self._access_token(t)
            st, d = self.http(method, GRAPH + path, body=body, token=tok)
        return st, d

    # -- keys (main thread): only requests
    def key(self, name):
        t = self.now()
        with self.lock:
            if name == "F9":
                if self.phase in ("out", "error"):
                    self.want_signin = True
                elif self.phase == "ready" and self.cycle:
                    base = self.pending or {"AvailableIdle": "Available", "BusyIdle": "Busy"}.get(self.avail, self.avail)
                    i = self.cycle.index(base) if base in self.cycle else -1
                    self.pending = self.cycle[(i + 1) % len(self.cycle)]
                    self.settle_at, self.seq = t + SETTLE_S, self.seq + 1
            elif name == "F10":
                if self.phase == "ready":
                    self.want_refresh = True
                elif self.phase == "error":
                    self.want_signin = True
            elif name == "F11":
                if self.phase == "code" or (self.phase in ("ready", "error") and t < self.armed_until):
                    self.want_signout, self.armed_until = True, 0.0
                elif self.phase in ("ready", "error") and (self.refresh or self.saved.get("rt")):
                    self.armed_until = t + ARM_S

    # -- one step of work (worker thread)
    def step(self):
        try:
            self._step()
        except NetError as e:
            self.net = "OFFLINE"
            self.next_poll = self.now() + 30
        except Exception as e:                            # never let the worker die; show the kind of failure
            self.err, self.phase = ("APP ERROR", clean(type(e).__name__, 18)), "error"
    def _step(self):
        t = self.now()
        if t - self.opts_at >= OPTS_S:
            self._options(t)
        with self.lock:
            signout, self.want_signout = self.want_signout, False
        if signout:
            self._signout(keep_error=False)
            return
        if not self.client:
            self.phase = "noid"
            return
        if self.phase in ("init", "noid"):
            same = (self.saved.get("client"), self.saved.get("tenant")) == (self.client, self.tenant)
            self.refresh = unseal(self.saved.get("rt", "")) if same else ""
            self.user = self.saved.get("user", "") if self.refresh else ""
            self.phase, self.next_poll = ("ready", t) if self.refresh else ("out", 0.0)
        with self.lock:
            signin, self.want_signin = self.want_signin, False
            refresh, self.want_refresh = self.want_refresh, False
        if self.phase in ("out", "error") and signin:
            if self.refresh:                              # an error while signed in: just try again
                self.err, self.phase, self.next_poll = None, "ready", t
            else:
                self.err, self.phase = None, "starting"
        if self.phase == "starting":
            self._start_code(t)
        elif self.phase == "code":
            self._poll_code(t)
        elif self.phase == "ready":
            with self.lock:
                due = self.pending if self.pending and t >= self.settle_at else ""
                seq = self.seq
            try:
                if due:
                    self._set(t, due, seq)
                elif refresh or t >= self.next_poll:
                    self._read(t)
            except AuthError as e:
                self.err = e.lines
                if e.signout:
                    self._signout()
                else:
                    self.phase = "error"
    def _start_code(self, t):
        self.net = ""
        st, d = self.http("POST", LOGIN % self.tenant + "devicecode", form={"client_id": self.client, "scope": SCOPE})
        if st != 200 or not d.get("device_code") or not d.get("user_code"):
            self.err, self.phase = auth_error(d, st), "error"
            return
        iv = max(1, min(60, int(d.get("interval") or 5)))
        self.code = dict(user_code=clean(d["user_code"], 16), uri=short_uri(d.get("verification_uri")),
                         device_code=d["device_code"], until=t + max(60, int(d.get("expires_in") or 900)),
                         interval=iv, next_at=t + iv)
        self.phase = "code"
    def _poll_code(self, t):
        c = self.code
        if t >= c["until"]:
            self.code, self.err, self.phase = None, OAUTH["expired_token"], "error"
            return
        if t < c["next_at"]:
            return
        c["next_at"] = t + c["interval"]
        st, d = self.http("POST", LOGIN % self.tenant + "token",
                          form={"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                                "client_id": self.client, "device_code": c["device_code"]})
        self.net = ""
        if st == 200 and d.get("access_token"):
            self.code, self.err = None, None
            self._tokens(t, d)
            self.phase, self.next_poll = "ready", t
            return
        e = d.get("error")
        if e == "authorization_pending":
            return
        if e == "slow_down":                              # RFC 8628: wait 5 s longer from now on
            c["interval"] += 5
            c["next_at"] = t + c["interval"]
            return
        self.code, self.err, self.phase = None, auth_error(d, st), "error"
    def _read(self, t):
        st, d = self._graph(t, "GET", "/me/presence")
        self.net = ""
        if st == 200:
            self.avail, self.activity = str(d.get("availability", "")), str(d.get("activity", ""))
            self.next_poll = t + POLL_S
        elif st == 429 or st >= 500:
            self.next_poll = t + max(30, int(d.get("_retry") or 30))
        else:
            self.err, self.phase = graph_error(st, d), "error"
            self.next_poll = t + POLL_S
    def _set(self, t, status, seq):
        st, d = self._graph(t, "POST", "/me/presence/setUserPreferredPresence",
                            body={"availability": status, "activity": status, "expirationDuration": "PT8H"})
        self.net = ""
        if st in (200, 204):
            with self.lock:
                if self.seq == seq:                       # no new tap while it was being sent
                    self.pending = ""
            self.avail, self.activity, self.changed = status, status, self.hhmm()
            self.next_poll = t + 10                       # read back what Teams shows, soon
        elif st == 429 or st >= 500:
            with self.lock:
                self.settle_at = t + max(10, int(d.get("_retry") or 10))
        else:
            with self.lock:
                if self.seq == seq:
                    self.pending = ""
            self.err, self.phase = graph_error(st, d), "error"

    def view(self):
        """Plain data for the screen: never a token."""
        t = self.now()
        with self.lock:
            pending, armed = self.pending, t < self.armed_until
            phase = "out" if self.want_signout else self.phase
        c = self.code
        return dict(phase=phase, avail=self.avail, activity=self.activity, pending=pending, changed=self.changed,
                    user=self.user, net=self.net, err=self.err, armed=armed,
                    code=None if not c or phase != "code" else
                    (c["user_code"], c["uri"], max(1, int((c["until"] - t + 59) // 60))))

class App:
    def __init__(self, persist=True, teams=None):
        self.t = teams or Teams(persist=persist)
        self.hint_until = time.monotonic() + 8
        self.stopped = threading.Event()
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self):
        self.stopped.set()
    def _run(self):
        while not self.stopped.is_set():
            self.t.step()
            self.stopped.wait(0.5)
    def on_key(self, key):
        self.t.key(key)
        self.hint_until = time.monotonic() + 5
    def snapshot(self):
        return dict(self.t.view(), hint=time.monotonic() < self.hint_until)

# ---------------------------------------------------------------- drawing
def dim(c):
    return tuple(v // 5 for v in c)

def split_lines(text, width, size):
    lines, cur = [], ""
    for w in text.split():
        trial = (cur + " " + w).strip()
        if smooth_width(trial, size, 0.17) <= width or not cur:
            cur = trial
        else:
            lines.append(cur); cur = w
    return lines + [cur] if cur else lines

def cut(s, width, size):
    while s and smooth_width(s, size) > width:
        s = s[:-1]
    return s

def render(s):
    cv = Canvas()
    ph = s["phase"]
    hint = s["hint"]
    if ph == "noid":
        header(cv, "TEAMS", ACCENT)
        csmooth(cv, "ADD CLIENT ID", 26, 11, LABEL, 0.17)
        csmooth(cv, "ON THE STORE PAGE", 44, 8, LABEL2)
        footer(cv, "SEE THE APP NOTES")
        return cv
    if ph in ("init", "starting"):
        header(cv, "TEAMS", ACCENT)
        csmooth(cv, "GETTING A CODE" if ph == "starting" else "STARTING", 36, 9, LABEL2, 0.16)
        return cv
    if ph == "out":
        header(cv, "TEAMS", ACCENT, "SIGNED OUT")
        cv.ring(CX, 30, 11, 2.5, ACCENT)
        cv.dot(CX, 27, 3.5, ACCENT)
        cv.ring(CX, 38, 6, 2.5, ACCENT, 0.5, 180)
        csmooth(cv, "INS TO SIGN IN", 48, 10, LABEL, 0.17)
        csmooth(cv, "SHOWS A CODE TO ENTER", 63, 7, LABEL2)
        return cv
    if ph == "code":
        code, uri, mins = s["code"]
        header(cv, "SIGN IN", ACCENT, "%d MIN" % mins)
        csmooth(cv, "OPEN", 14, 7, LABEL2)
        csmooth(cv, uri, 24, fit_size(uri, R - L, (8, 7)), LABEL, 0.16)
        csmooth(cv, "AND ENTER", 37, 7, LABEL2)
        size = fit_size(code, R - L - 8, (16, 14, 12, 10), 0.17)
        cv.rrect(L, 47, R - L + 1, 26, 6, GRAY6)
        csmooth(cv, code, 60 - size // 2, size, SYS_CYAN, 0.17)
        footer(cv, ins_label("F11", INS_KEYS) + " CANCEL" if hint else "WAITING FOR YOU")
        return cv
    if ph == "error":
        a, b = s["err"] or ("ERROR", "")
        header(cv, "TEAMS", ACCENT, s["user"])
        red = a.startswith("ASK IT")
        csmooth(cv, a, 20, 10, SYS_RED if red else SYS_ORANGE, 0.17)
        lines = split_lines(b, R - L, 10)[:2]
        for i, ln in enumerate(lines):
            csmooth(cv, cut(ln, R - L, 10), 36 + i * 14, 10, LABEL, 0.17)
        if s["armed"]:
            footer(cv, "AGAIN: SIGN OUT", SYS_RED)
        else:
            footer(cv, ins_label("F9", INS_KEYS) + " TRY AGAIN")
        return cv
    # signed in
    header(cv, "TEAMS", ACCENT, cut(s["net"] or s["user"] or "SIGNED IN", 70, 8),
           SYS_ORANGE if s["net"] else LABEL2)
    key = s["pending"] or s["avail"]
    word, col = SHOW.get(key, (words(key) or "--", GRAY1))
    cx, cy = L + 13, 35
    if s["pending"]:                                   # not sent yet: a ring, filled once Teams has it
        cv.ring(cx, cy, 10, 3, col)
    elif s["avail"]:
        cv.dot(cx, cy, 11, col)
        cv.ring(cx, cy, 13.5, 1.2, dim(col))
    else:
        cv.ring(cx, cy, 10, 3, GRAY4)
    tx = L + 31
    size = 13
    lines = split_lines(word, R - tx, size)
    while size > 9 and (len(lines) > 2 or any(smooth_width(ln, size, 0.17) > R - tx for ln in lines)):
        size -= 1
        lines = split_lines(word, R - tx, size)
    y = cy - (len(lines) * (size + 4) - 4) // 2
    for ln in lines[:2]:
        draw_smooth(cv, ln, tx, y, size, LABEL if s["avail"] or s["pending"] else GRAY2, 0.17)
        y += size + 4
    if s["pending"]:
        draw_smooth(cv, "SETTING...", L, 58, 7, col)
    elif s["activity"] and s["activity"] != s["avail"]:
        draw_smooth(cv, cut(words(s["activity"]), R - L, 7), L, 58, 7, LABEL2)
    elif not s["avail"]:
        draw_smooth(cv, "READING...", L, 58, 7, LABEL2)
    if s["changed"]:
        draw_smooth(cv, "CHANGED " + s["changed"], L, 67, 7, GRAY1)
    if s["armed"]:
        footer(cv, "%s AGAIN: SIGN OUT" % ins_label("F11", INS_KEYS), SYS_RED)
    elif hint:
        footer(cv, "%s NEXT  %s REFRESH" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
    return cv

# ---------------------------------------------------------------- previews and checks
class Clock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

class FakeHttp:
    """Canned answers by (method, part of the URL): each route pops its next answer, the last one repeats."""
    def __init__(self):
        self.routes, self.calls = [], []
    def on(self, method, part, *answers):
        self.routes.insert(0, (method, part, list(answers)))
        return self
    def __call__(self, method, url, form=None, body=None, token=None, timeout=15):
        self.calls.append((method, url, dict(form or {}), body, token))
        for m, part, answers in self.routes:
            if m == method and part in url and answers:
                a = answers.pop(0) if len(answers) > 1 else answers[0]
                if isinstance(a, Exception):
                    raise a
                return a[0], dict(a[1])
        raise NetError("no route")

def fake_jwt(claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return "%s.%s.sig" % (enc({"alg": "none"}), enc(claims))

OPTS = dict(OPTION_DEFAULTS, client_id="11111111-2222-3333-4444-555555555555")
TOKEN = {"token_type": "Bearer", "expires_in": 3599, "access_token": "AT-1", "refresh_token": "RT-1",
         "id_token": fake_jwt({"preferred_username": "jane.doe" + "@" + "contoso.com", "name": "Jane Doe"})}
CODE = {"device_code": "DC-secret", "user_code": "F7KQ2XRT", "verification_uri": "https://microsoft.com/devicelogin",
        "expires_in": 900, "interval": 5, "message": "To sign in, use a web browser..."}

def _teams(opts=OPTS, saved=None, fake=None, clock=None):
    return Teams(persist=False, http=fake or FakeHttp(), now=clock or Clock(), hhmm=lambda: "12:03",
                 options=lambda: dict(opts), saved=saved)

def previews():
    one = _teams(saved={"client": OPTS["client_id"], "tenant": "organizations", "rt": "plain:RT", "user": "JANE.DOE"})
    one.phase, one.refresh, one.user = "ready", "RT", "JANE.DOE"
    one.avail, one.activity, one.changed = "Available", "Available", "12:03"
    two = _teams()
    two.phase = "code"
    two.code = dict(user_code="F7KQ2XRT", uri="MICROSOFT.COM/DEVICELOGIN", device_code="x", until=1000 + 14 * 60,
                    interval=5, next_at=0)
    three = _teams()
    three.phase, three.refresh, three.user = "ready", "RT", "JANE.DOE"
    three.avail, three.activity, three.changed = "DoNotDisturb", "Presenting", "09:41"
    return [("1_available.png", dict(one.view(), hint=False)), ("2_signin.png", dict(two.view(), hint=False)),
            ("3_dnd.png", dict(three.view(), hint=False))]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def shown(v):
        render(dict(v, hint=False)); render(dict(v, hint=True)); render(dict(v, armed=True, hint=False))
        text = json.dumps(v)
        return not any(x in text for x in ("AT-", "RT-", "DC-secret"))     # tokens never reach the screen
    check("statuses", parse_statuses(["busy", "Do Not Disturb", "nonsense", "BUSY", "brb"]),
          ["Busy", "DoNotDisturb", "BeRightBack"])
    check("statuses fallback", parse_statuses([]), list(SETTABLE))
    check("activity words", (words("InAMeeting"), words("OutOfOffice"), words("BeRightBack")),
          ("IN A MEETING", "OUT OF OFFICE", "BE RIGHT BACK"))
    check("user name", user_of(jwt_claims(TOKEN["id_token"])), "JANE.DOE")
    check("bad jwt", jwt_claims("nope"), {})
    check("uri", short_uri("https://www.microsoft.com/devicelogin"), "MICROSOFT.COM/DEVICELOGIN")
    check("admin consent", auth_error({"error": "invalid_grant", "error_codes": [65001]}), ("ASK IT:", "APPROVE THE APP"))
    check("blocked", auth_error({"error": "invalid_request", "error_description": "AADSTS53003: Access has been blocked"}),
          ("ASK IT:", "APP NOT ALLOWED"))
    check("public client off", auth_error({"error": "invalid_client", "error_codes": [7000218]}),
          ("TURN ON", "PUBLIC CLIENT FLOWS"))
    check("unknown app", auth_error({"error": "unauthorized_client", "error_codes": [700016]}), ("CHECK THE", "CLIENT ID"))
    check("expired", auth_error({"error": "expired_token"}), ("CODE", "EXPIRED"))
    check("unknown code", auth_error({"error": "x", "error_codes": [12345]}), ("SIGN-IN ERROR", "AADSTS12345"))
    check("graph 403", graph_error(403, {}), ("NO ACCESS TO", "TEAMS PRESENCE"))
    check("seal away from Windows", (seal("abc"), unseal(seal("abc")), unseal("dpapi:zzz") if os.name != "nt" else ""),
          ("plain:abc", "abc", "") if os.name != "nt" else (seal("abc"), "abc", ""))
    check("DATA_BLOB layout", ctypes.sizeof(DATA_BLOB), 16 if ctypes.sizeof(ctypes.c_void_p) == 8 else 8)
    # no client ID
    t = _teams(opts=OPTION_DEFAULTS)
    t.step()
    v = t.view()
    check("no client id", v["phase"], "noid")
    shown(v)
    # sign in: device code, pending, slow_down, success
    c, f = Clock(), FakeHttp()
    f.on("POST", "/devicecode", (200, CODE))
    f.on("POST", "/token", (400, {"error": "authorization_pending"}), (400, {"error": "slow_down"}),
         (400, {"error": "authorization_pending"}), (200, TOKEN))
    f.on("GET", "/me/presence", (200, {"availability": "Busy", "activity": "InAMeeting"}))
    t = _teams(fake=f, clock=c)
    t.step()
    check("signed out at start", t.view()["phase"], "out")
    check("signed out screen safe", shown(t.view()), True)
    t.key("F9"); t.step()
    v = t.view()
    check("code shown", (v["phase"], v["code"]), ("code", ("F7KQ2XRT", "MICROSOFT.COM/DEVICELOGIN", 15)))
    check("code request", (f.calls[-1][2]["client_id"], f.calls[-1][2]["scope"], "/organizations/" in f.calls[-1][1]),
          (OPTS["client_id"], SCOPE, True))
    check("code screen safe", shown(v), True)
    n = len(f.calls)
    c.t += 2; t.step()
    check("waits for the interval", len(f.calls), n)
    c.t += 3; t.step()                                         # pending
    c.t += 5; t.step()                                         # slow_down -> interval 10
    check("slow down", t.code["interval"], 10)
    calls = len(f.calls)
    c.t += 5; t.step()
    check("slower polling", len(f.calls), calls)
    c.t += 5; t.step()                                         # pending
    check("device code grant", f.calls[-1][2].get("grant_type"), "urn:ietf:params:oauth:grant-type:device_code")
    c.t += 10; t.step()                                        # success
    check("signed in", (t.phase, t.user, t.saved["rt"]), ("ready", "JANE.DOE", "plain:RT-1"))
    t.step()                                                   # first presence read
    v = t.view()
    check("presence", (v["avail"], v["activity"]), ("Busy", "InAMeeting"))
    check("bearer used", f.calls[-1][4], "AT-1")
    check("ready screen safe", shown(v), True)
    # status cycle and settle timer
    t.key("F9"); t.key("F9")
    check("cycle from current", t.view()["pending"], "BeRightBack")
    f.on("POST", "setUserPreferredPresence", (200, {}))
    c.t += 1; t.step()
    check("not sent while settling", [x for x in f.calls if "setUser" in x[1]], [])
    t.key("F9")
    check("tap restarts the timer", t.view()["pending"], "Away")
    c.t += 1.5; t.step()
    check("still settling", [x for x in f.calls if "setUser" in x[1]], [])
    c.t += 1; t.step()
    sent = [x for x in f.calls if "setUser" in x[1]]
    check("sent once", [x[3] for x in sent], [{"availability": "Away", "activity": "Away", "expirationDuration": "PT8H"}])
    v = t.view()
    check("applied", (v["avail"], v["pending"], v["changed"]), ("Away", "", "12:03"))
    t.key("F9")
    check("wraps around", t.view()["pending"], "Available")
    c.t += 3; t.step()
    # 401 -> refresh -> retry
    f.on("GET", "/me/presence", (401, {}), (200, {"availability": "Available", "activity": "Available"}))
    f.on("POST", "/token", (200, dict(TOKEN, access_token="AT-2", refresh_token="RT-2")))
    t.key("F10"); t.step()
    check("refresh after 401", (t.view()["avail"], t.access, t.saved["rt"], f.calls[-1][4]),
          ("Available", "AT-2", "plain:RT-2", "AT-2"))
    check("refresh grant", [x[2].get("grant_type") for x in f.calls if "/token" in x[1]][-1], "refresh_token")
    # access token expiry -> refresh before the call
    c.t += 4000
    f.on("POST", "/token", (200, {"token_type": "Bearer", "expires_in": 3599, "access_token": "AT-3"}))
    t.step()
    check("expired access token renewed", (t.access, t.saved["rt"]), ("AT-3", "plain:RT-2"))
    # network failure keeps the state
    f.on("GET", "/me/presence", NetError("URLError"))
    t.key("F10"); t.step()
    check("offline", (t.view()["net"], t.view()["avail"], t.phase), ("OFFLINE", "Available", "ready"))
    shown(t.view())
    # refresh token rejected -> signed out with a reason
    c.t += 4000
    f.on("POST", "/token", (400, {"error": "invalid_grant", "error_codes": [70000]}))
    t.step()
    check("session ended", (t.phase, t.err, t.refresh, t.saved["rt"]), ("error", ("PLEASE", "SIGN IN AGAIN"), "", ""))
    shown(t.view())
    t.key("F9");
    f.on("POST", "/devicecode", (200, CODE))
    t.step()
    check("sign in again from the error", t.phase, "code")
    t.key("F11"); t.step()
    check("cancel sign-in", (t.phase, t.code), ("out", None))
    # expired code and declined
    f.on("POST", "/token", (400, {"error": "authorization_pending"}))
    t.key("F9"); t.step()
    c.t += 901; t.step()
    check("code expired", (t.phase, t.err), ("error", ("CODE", "EXPIRED")))
    t.key("F9"); t.step()
    f.on("POST", "/token", (400, {"error": "invalid_grant", "error_codes": [90094]}))
    c.t += 5; t.step()
    check("admin consent screen", (t.phase, t.err), ("error", ("ASK IT:", "APPROVE THE APP")))
    shown(t.view())
    f.on("POST", "/devicecode", (400, {"error": "unauthorized_client", "error_codes": [7000218]}))
    t.key("F9"); t.step()
    check("device code refused", t.err, ("TURN ON", "PUBLIC CLIENT FLOWS"))
    # signed in from the save file; Graph 403; sign out needs two presses
    f2, c2 = FakeHttp(), Clock()
    f2.on("POST", "/token", (200, dict(TOKEN, access_token="AT-9")))
    f2.on("GET", "/me/presence", (403, {"error": {"code": "Forbidden"}}))
    saved = {"client": OPTS["client_id"], "tenant": "organizations", "rt": "plain:RT-saved", "user": "JANE.DOE"}
    u = _teams(fake=f2, clock=c2, saved=saved)
    u.step()
    check("restored", (u.phase, u.err), ("error", ("NO ACCESS TO", "TEAMS PRESENCE")))
    check("refresh token from save", [x[2].get("refresh_token") for x in f2.calls if "/token" in x[1]], ["RT-saved"])
    f2.on("GET", "/me/presence", (200, {"availability": "Away", "activity": "Away"}))
    u.key("F10"); u.step()
    check("retry from error", (u.phase, u.view()["avail"]), ("ready", "Away"))
    u.key("F11")
    check("armed", (u.view()["armed"], u.want_signout), (True, False))
    shown(u.view())
    c2.t += 4; u.key("F11")
    check("arm expired: arms again", u.want_signout, False)
    c2.t += 1; u.key("F11"); u.step()
    check("signed out", (u.phase, u.refresh, u.saved["rt"], u.user), ("out", "", "", ""))
    other = _teams(fake=FakeHttp(), saved=dict(saved, client="someone-else"))
    other.step()
    check("token of another client id is not used", other.phase, "out")
    # changing the client ID on the store page signs out
    opts = dict(OPTS)
    f3 = FakeHttp().on("GET", "/me/presence", (200, {"availability": "Busy", "activity": "Busy"}))
    f3.on("POST", "/token", (200, TOKEN))
    w = Teams(persist=False, http=f3, now=c2, hhmm=lambda: "00:00", options=lambda: dict(opts), saved=saved)
    w.step()
    check("ready", w.view()["avail"], "Busy")
    opts["client_id"] = "99999999-2222-3333-4444-555555555555"
    c2.t += OPTS_S; w.step()
    check("new client id signs out", (w.phase, w.refresh), ("out", ""))
    opts["client_id"] = ""
    c2.t += OPTS_S; w.step()
    check("client id removed", w.view()["phase"], "noid")
    # the worker never dies
    bad = _teams(fake=lambda *a, **k: 1 / 0)
    bad.key("F9"); bad.step(); bad.key("F9"); bad.step()
    check("unexpected failure shown", bad.phase, "error")
    shown(bad.view())
    for ph in ("init", "starting"):
        render(dict(t.view(), phase=ph, hint=False))
    for _, sn in previews():
        render(sn)
    print("teamsstatus sim:", "ok" if ok else "FAILED")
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
