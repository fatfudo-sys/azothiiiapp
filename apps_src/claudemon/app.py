"""ROG AZOTH II Claude Code Monitor -- how much Claude Code you used, and what each session is doing right now.

Not affiliated with Anthropic. Views: USAGE (tokens in the current 5-hour block, today), WEEK (7-day bars), MODELS
(share per model), SESSIONS (one row per Claude Code session: working / waiting for you / done / idle), a DETAIL
page for one session, and SETUP (how to add the hooks). Usage is read from Claude Code's own local session logs
(usage numbers, model, time and session only -- never any text); session states come from hooks that you add to
your own Claude settings, or are guessed from the log files' modification times when there are none.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next view   INS+RIGHT / INS+LEFT next / previous session, day or setup page   INS+ENTER detail / back
  INS+ESC quit   Spare keys: F9 next view   F10 next   F11 previous   F8 detail   F12 quit
Data: ~/.claude/projects/*/*.jsonl (or CLAUDE_CONFIG_DIR / the config_dir option) and, from the hook helper
claude_hook.py that this app writes into its data folder, status.jsonl. Nothing is sent anywhere.
The real plan limits (the percentages of Claude's /usage) are not in these files: the bar compares the 5-hour block
with the optional block_budget, and says TOKENS when there is none. EST. costs use API list prices, not your bill.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
import argparse, datetime, json, math, os, queue, re, struct, subprocess, sys, tempfile, threading, time, zlib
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
APP = "claudemon"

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
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F11", "INS+ENTER": "F8", "INS+BACKSPACE": None}
ACC = SYS_ORANGE

VIEWS = ("USAGE", "WEEK", "MODELS", "SESSIONS", "SETUP")
V_USAGE, V_WEEK, V_MODELS, V_SESSIONS, V_SETUP = range(5)
DEFAULT_OPT = {"block_budget": 0, "show_cost": False, "beep": True, "config_dir": "", "every": 10}
STATUS_FILE, HELPER_FILE = "status.jsonl", "claude_hook.py"
SNIPPET_FILE, CACHE_FILE = "hooks_snippet.json", "claudemon_cache.json"
BLOCK_S = 5 * 3600                  # ccusage: a block lasts five hours from the hour of its first message
KEEP_S = 9 * 86400                  # usage older than this is forgotten (a week plus the margin of local midnight)
WORK_TTL, WAIT_TTL, DONE_TTL, DROP_TTL = 300, 3600, 900, 6 * 3600     # seconds: see Sessions.rows
FILE_WORK_S = 6                     # without hooks: a log written in the last 6 seconds means "working"
HOOK_ALIVE = 24 * 3600              # hooks count as working while an event arrived in the last day
POLL_S = 2.0                        # the background thread looks at hooks and file times this often
CHUNK = 8 << 20
HOOK_EVENTS = ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Notification", "Stop", "SubagentStop",
               "SessionStart", "SessionEnd")
MAX_ROWS = 12
FAMILY_COL = {"opus": SYS_PURPLE, "sonnet": SYS_BLUE, "haiku": SYS_GREEN, "other": GRAY1}
STATE_COL = {"working": SYS_GREEN, "waiting": SYS_ORANGE, "done": SYS_BLUE, "idle": GRAY1, "idle?": GRAY2}
STATE_WORD = {"working": "WORKING", "waiting": "WAITING", "done": "DONE", "idle": "IDLE", "idle?": "IDLE?"}
STATE_SHORT = {"working": "WORK", "waiting": "WAIT", "done": "DONE", "idle": "IDLE", "idle?": "IDLE?"}
URGENCY = {"waiting": 0, "working": 1, "done": 2, "idle?": 3, "idle": 4}
TONE_WAIT, TONE_DONE = ((1000, 90), (1400, 130)), ((700, 160),)

# The helper that Claude Code runs for every hook. It is written into the app's data folder on start. Stdlib only, always
# exits 0 and prints nothing; it stores no prompt, tool input, tool output or message text, only these five fields.
HOOK_SCRIPT = r'''# Claude Code hook helper written by the ROG AZOTH II "Claude Code Monitor" app (not from Anthropic).
# It reads the hook JSON on stdin and appends ONE line to status.jsonl in the folder of this file:
#   {"t": epoch seconds, "event": ..., "session": ..., "cwd": ..., "kind": ...}
# It never stores prompts, tool inputs, tool results or message text. The file is trimmed to its last 500 lines.
import json, os, sys, time

KEEP = 500
SAFE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-."

def safe(v, n):
    return "".join(c for c in str(v or "") if c in SAFE)[:n]

def main():
    try:
        d = json.loads(sys.stdin.buffer.read(1 << 20).decode("utf-8", "replace"))
    except Exception:
        return
    if not isinstance(d, dict):
        return
    event, sid = safe(d.get("hook_event_name"), 24), safe(d.get("session_id"), 64)
    if not event or not sid:
        return
    kind = safe(d.get("notification_type") or d.get("tool_name") or d.get("source") or d.get("reason"), 32)
    if not kind and event == "Notification":                  # older versions send only a message: keep its class, not it
        m = str(d.get("message") or "").lower()
        kind = "permission_prompt" if "permission" in m else "idle_prompt" if "waiting" in m else "other"
    cwd = "".join(c for c in str(d.get("cwd") or "") if c >= " " and c != chr(127))[:260]
    line = json.dumps({"t": round(time.time(), 2), "event": event, "session": sid, "cwd": cwd, "kind": kind})
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "status.jsonl")
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, (line + "\n").encode("ascii"))
    finally:
        os.close(fd)
    if os.path.getsize(path) > 20000:
        with open(path, "rb") as f:
            lines = f.read().splitlines(True)
        if len(lines) > KEEP:
            with open(path + ".tmp", "wb") as f:
                f.writelines(lines[-KEEP:])
            os.replace(path + ".tmp", path)

try:
    main()
except Exception:
    pass
'''

# ---------------------------------------------------------------- small helpers
ALLOWED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:-+./%,'!?$=<>()#&_ ")
SAFE_ID = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-.")

def clean(s, n=40):
    """Text in the characters the screen can draw: upper case, others become spaces, at most n characters."""
    s = "".join(c if c in ALLOWED else " " for c in str(s).upper())
    return " ".join(s.split())[:n].strip()

def safe_id(s, n=40):
    return "".join(c for c in str(s) if c in SAFE_ID)[:n]

def compact(n):
    """1234 -> 1.2K, 56789000 -> 56.8M; whole numbers below 1000."""
    n = max(0.0, float(n))
    for div, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= div:
            v = n / div
            return ("%.1f" % v if v < 100 else "%d" % v) + suffix
    return "%d" % n

def money(x):
    return "$%.2f" % x if x < 10 else "$%.1f" % x if x < 100 else "$%d" % x

def span(sec):
    """Elapsed time for a row: 5-second steps below a minute so the picture changes rarely."""
    s = max(0, int(sec))
    if s < 60:
        return "%dS" % (s // 5 * 5)
    if s < 3600:
        return "%dM" % (s // 60)
    h, m = divmod(s // 60, 60)
    return "%dH%02d" % (h, m) if h < 48 else "%dD" % (h // 24)

def left_text(minutes):
    h, m = divmod(max(0, int(minutes)), 60)
    return "%dH%02dM" % (h, m) if h else "%dM" % m

def short_path(p, keep=2):
    """The end of a path in the screen's letters, forward slashes: C:\\Users\\me\\.claude -> ../ME/.CLAUDE"""
    parts = [x for x in re.split(r"[\\/]+", str(p)) if x]
    return clean(("../" if len(parts) > keep else "") + "/".join(parts[-keep:]), 60)

def proj_of_cwd(cwd):
    """Project name: the last folder of a working directory, in the screen's letters."""
    parts = [x for x in re.split(r"[\\/]+", str(cwd or "")) if x]
    return (clean(parts[-1], 24) if parts else "") or "?"

def proj_of_dir(name):
    """Claude names a project folder after the path with separators turned into dashes: take the last piece."""
    return (clean(str(name).strip("-").split("-")[-1], 24)) or "?"

def day_index(ts, tz=None):
    """The local calendar day of a time as a day number (date.toordinal); tz is a fixed offset in seconds for tests."""
    if tz is None:
        return datetime.date.fromtimestamp(ts).toordinal()
    return int((ts + tz) // 86400) + 719163

def hhmm(ts, tz=None):
    return time.strftime("%H:%M", time.localtime(ts) if tz is None else time.gmtime(ts + tz))

def parse_ts(s):
    """'2026-03-18T14:20:05.123Z' (also with +hh:mm) -> seconds since 1970, None for anything else."""
    if not isinstance(s, str):
        return None
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)(?:\.(\d+))?(Z|[+-]\d\d:?\d\d)?$", s.strip())
    if not m:
        return None
    try:
        dt = datetime.datetime(*(int(m.group(i)) for i in range(1, 7)))
    except ValueError:
        return None
    off = 0
    if m.group(8) and m.group(8) != "Z":
        z = m.group(8).replace(":", "")
        off = (1 if z[0] == "+" else -1) * (int(z[1:3]) * 3600 + int(z[3:5]) * 60)
    frac = float("0." + m.group(7)) if m.group(7) else 0.0
    return (dt - datetime.datetime(1970, 1, 1)).total_seconds() - off + frac

# ---------------------------------------------------------------- models and prices
def model_label(model):
    """('OPUS 4.5', 'opus'): family and version of a model id such as claude-opus-4-5-20251101 or claude-3-5-sonnet-2024."""
    m = str(model).lower()
    fam = next((f for f in ("opus", "sonnet", "haiku") if f in m), "other")
    nums = [t for t in re.split(r"[^0-9]+", m) if t and len(t) <= 2][:2]
    if fam == "other":
        return (clean(m.replace("claude-", ""), 14) or "?"), fam
    return (fam.upper() + (" " + ".".join(str(int(x)) for x in nums) if nums else "")), fam

# US dollars per million tokens: input, output, cache write (5 minute), cache read. Public API list prices, as I know them;
# new models may differ. An estimate of what the same tokens would cost through the API, not a subscription bill.
PRICES = {"opus": (15.0, 75.0, 18.75, 1.5), "sonnet": (3.0, 15.0, 3.75, 0.3), "haiku": (1.0, 5.0, 1.25, 0.1)}

def price_of(model):
    label, fam = model_label(model)
    if fam == "other":
        return PRICES["sonnet"]
    v = tuple(int(x) for x in re.findall(r"\d+", label))
    if fam == "opus" and v >= (4, 5):
        return (5.0, 25.0, 6.25, 0.5)
    if fam == "haiku" and v == (3,):
        return (0.25, 1.25, 0.30, 0.03)
    if fam == "haiku" and v == (3, 5):
        return (0.8, 4.0, 1.0, 0.08)
    return PRICES[fam]

def cost_of(model, i, o, cc, cr):
    p = price_of(model)
    return (i * p[0] + o * p[1] + cc * p[2] + cr * p[3]) / 1e6

# ---------------------------------------------------------------- reading the session logs
def _n(v):
    return v if type(v) is int and 0 <= v < 10 ** 10 else 0

def parse_usage_line(line):
    """One line of a Claude Code transcript -> (key, [ts, model, in, out, cache_write, cache_read, session, project]) or None.
    Only the usage numbers, model, time, session id and the project folder are taken; everything else (all the text) is
    dropped on the spot. key is message.id|requestId for removing duplicates, or None when the line has none."""
    if b'"usage"' not in line:
        return None
    try:
        obj = json.loads(line)
        msg = obj["message"]
        use = msg["usage"]
        if not isinstance(use, dict) or not isinstance(msg, dict):
            return None
        ts = parse_ts(obj.get("timestamp"))
        if ts is None or (obj.get("type") != "assistant" and msg.get("role") != "assistant"):
            return None
        model = safe_id(msg.get("model") or "unknown", 48).lower() or "unknown"
        vals = [_n(use.get("input_tokens")), _n(use.get("output_tokens")), _n(use.get("cache_creation_input_tokens")),
                _n(use.get("cache_read_input_tokens"))]
        mid, rid = msg.get("id"), obj.get("requestId")
        key = safe_id(mid, 80) + "|" + safe_id(rid, 80) if isinstance(mid, str) and safe_id(mid) else None
        row = [ts, model] + vals + [safe_id(obj.get("sessionId"), 48), proj_of_cwd(obj.get("cwd")) if obj.get("cwd") else ""]
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    if "synthetic" in model or not any(vals):
        return None
    return key, row

def list_logs(root, since):
    """Transcript files under root (project/session.jsonl, also deeper ones such as project/session/subagents/x.jsonl)
    changed after `since`: [(path, mtime, size, session id, project folder)]."""
    out = []
    def walk(d, depth, parts):
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if depth < 3:
                                walk(e.path, depth + 1, parts + [e.name])
                        elif e.name.endswith(".jsonl") and parts:
                            st = e.stat()
                            if st.st_mtime >= since:
                                sid = parts[1] if len(parts) > 1 else e.name[:-6]
                                out.append((e.path, st.st_mtime, st.st_size, safe_id(sid, 48), parts[0]))
                    except OSError:
                        continue
        except OSError:
            return
    walk(root, 0, [])
    return out

def read_new(path, off, head, on_line):
    """Feed every complete new line of a file to on_line(offset, bytes), starting at byte `off`; returns (new offset,
    head fingerprint). A file that got shorter, or whose first bytes changed, is read again from the start. An unfinished
    last line waits for its newline."""
    with open(path, "rb") as f:
        h = f.read(64)
        hc = zlib.crc32(h) if len(h) == 64 else None
        size = f.seek(0, 2)
        if size < off or (head is not None and hc is not None and hc != head):
            off = 0
        pos = off
        while pos < size:
            f.seek(pos)
            data = f.read(CHUNK)
            cut = data.rfind(b"\n")
            if cut < 0:
                if len(data) < CHUNK:
                    break
                pos += len(data)                      # one enormous line: skip it
                continue
            at = pos
            for ln in data[:cut + 1].split(b"\n")[:-1]:
                on_line(at, ln)
                at += len(ln) + 1
            pos += cut + 1
    return pos, hc

def merge_row(recs, key, row):
    """Add a usage row; the same message seen again keeps the larger numbers (streaming writes it more than once)."""
    old = recs.get(key)
    if old is None or key.startswith("@"):
        recs[key] = row
    else:
        for k in range(2, 6):
            old[k] = max(old[k], row[k])
        old[0] = min(old[0], row[0])
        old[6], old[7] = old[6] or row[6], old[7] or row[7]

# ---------------------------------------------------------------- aggregates
def aggregate(rows, now, tz=None):
    """Everything the usage views need. rows: [ts, model, in, out, cache write, cache read, session, project].
    Total tokens = input + output + cache creation; cache reads are counted apart. Blocks follow ccusage: a block starts at
    the (UTC) hour of the first message after the previous block's end and lasts five hours."""
    today = day_index(now, tz)
    days = [dict(tokens=0, cache=0, cost=0.0) for _ in range(7)]
    mt, mw, sess, block = {}, {}, {}, None
    for r in sorted(rows, key=lambda x: x[0]):
        ts, model, i, o, cc, cr, sid, _ = r
        tok, cost = i + o + cc, cost_of(model, i, o, cc, cr)
        if block is None or ts >= block["end"]:
            start = ts - ts % 3600
            block = dict(start=start, end=start + BLOCK_S, tokens=0, cache=0, cost=0.0)
        block["tokens"] += tok
        block["cache"] += cr
        block["cost"] += cost
        k = 6 - (today - day_index(ts, tz))
        if not 0 <= k <= 6:
            continue
        d = days[k]
        d["tokens"] += tok
        d["cache"] += cr
        d["cost"] += cost
        label = model_label(model)
        for acc in ((mw,) if k < 6 else (mw, mt)):
            a = acc.setdefault(label, [0, 0.0])
            a[0] += tok
            a[1] += cost
        if k == 6 and sid:
            sess[sid] = sess.get(sid, 0) + tok
    def listing(m):
        return sorted(((lb, fam, a[0], a[1]) for (lb, fam), a in m.items()), key=lambda x: (-x[2], x[0]))
    return dict(today=dict(days[6]), days=days, day0=today - 6, models=listing(mt), models_week=listing(mw), sess=sess,
                block=block if block and now < block["end"] else None)

# ---------------------------------------------------------------- session states
def event_state(event, kind):
    """What a hook event says about a session: working / waiting / done / idle / gone, or None to change nothing."""
    k = str(kind).lower()
    if event in ("UserPromptSubmit", "PreToolUse", "PostToolUse"):
        return "working"
    if event == "Notification":
        return "waiting" if k in ("", "other") or any(w in k for w in ("permission", "idle", "elicit")) else None
    if event in ("Stop", "SubagentStop"):
        return "done"
    return {"SessionStart": "idle", "SessionEnd": "gone"}.get(event)

def read_status(path):
    """The events in status.jsonl, oldest first; lines that are not one of ours are skipped."""
    out = []
    try:
        with open(path, "rb") as f:
            data = f.read(1 << 20)
    except OSError:
        return out
    for ln in data.splitlines():
        try:
            d = json.loads(ln)
            t, ev, sid = d["t"], d["event"], d["session"]
            if type(t) in (int, float) and isinstance(ev, str) and isinstance(sid, str) and sid:
                out.append(dict(t=float(t), event=ev, session=sid, cwd=str(d.get("cwd") or ""),
                    kind=str(d.get("kind") or "")))
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return out

class Sessions:
    """The state of every Claude Code session, from hook events and, for sessions without any, from log file times."""
    def __init__(self):
        self.hook, self.gone, self.inf = {}, {}, {}

    def apply(self, ev):
        sid, t = ev["session"], ev["t"]
        st = event_state(ev["event"], ev.get("kind", ""))
        if t <= self.gone.get(sid, -1.0):
            return
        cur = self.hook.get(sid)
        if st == "gone":
            self.hook.pop(sid, None)
            self.gone[sid] = t
            return
        self.gone.pop(sid, None)
        proj = proj_of_cwd(ev["cwd"]) if ev.get("cwd") else ""
        if cur is None:
            cur = self.hook[sid] = dict(state=st or "idle", since=t, last=t, proj=proj)
        else:
            if st == "waiting" and "idle" in str(ev.get("kind", "")).lower() and cur["state"] == "done":
                st = None                          # "Claude is waiting for you" after DONE says nothing new
            if st and st != cur["state"]:
                cur["state"], cur["since"] = st, t
            cur["last"] = max(cur["last"], t)
        if proj:
            cur["proj"] = proj

    def infer(self, files, now):
        """files: {session: (mtime, project)} of recently written logs. Updates the guesses made from file times."""
        for sid in [s for s in self.inf if s not in files]:
            del self.inf[sid]
        for sid, (mtime, proj) in files.items():
            st = "working" if now - mtime <= FILE_WORK_S else "idle"
            cur = self.inf.get(sid)
            if cur is None or cur["state"] != st:
                since = now if st == "working" else min(now, mtime)
                cur = self.inf[sid] = dict(state=st, since=since, mtime=mtime, proj=proj)
            cur["mtime"], cur["proj"] = mtime, proj
        for sid in [s for s, t in self.gone.items() if now - t > DROP_TTL]:
            del self.gone[sid]

    def rows(self, now):
        """[dict(sid, proj, state, since, src)], most urgent first. A session says WORKING for at most 5 minutes without a
        new event (then IDLE?), WAITING for an hour, DONE for 15 minutes (then IDLE); one silent for 6 hours is dropped."""
        out = []
        for sid, h in self.hook.items():
            age = now - h["last"]
            if age > DROP_TTL:
                continue
            state, since = h["state"], h["since"]
            if (state == "working" and age > WORK_TTL) or (state == "waiting" and age > WAIT_TTL):
                state, since = "idle?", h["last"]
            elif state == "done" and now - since > DONE_TTL:
                state, since = "idle", since + DONE_TTL
            out.append(dict(sid=sid, proj=h["proj"], state=state, since=since, src="hook"))
        for sid, f in self.inf.items():
            if sid in self.hook or f["mtime"] <= self.gone.get(sid, -1.0) + 30 or now - f["mtime"] > DROP_TTL:
                continue
            out.append(dict(sid=sid, proj=f["proj"], state=f["state"], since=f["since"], src="file"))
        out.sort(key=lambda r: (URGENCY[r["state"]], -r["since"], r["sid"]))
        return out

def hook_python(exe=None, exists=os.path.isfile):
    """The interpreter the hooks run: the one running this app, since a bare "python" may not be on PATH (or be the Store's
    placeholder). pythonw is swapped for python when that is there, because a hook reads its input from stdin."""
    exe = (exe or sys.executable or "python").replace("\\", "/")
    folder, slash, name = exe.rpartition("/")
    if name.lower().startswith("pythonw"):
        console = folder + slash + name[:6] + name[7:]
        if exists(console):
            exe = console
    return exe

def hook_snippet(script_path, python=None):
    """The JSON to add to ~/.claude/settings.json (the app never edits that file): every hook runs the helper."""
    exe = python or hook_python()
    # a plain path stays unquoted: PowerShell, unlike bash and cmd, will not run a command that starts with a quote
    if not re.fullmatch(r"[\w.:/~+-]+", exe):
        exe = '"%s"' % exe
    cmd = '%s "%s"' % (exe, script_path.replace("\\", "/"))
    hooks = {}
    for ev in HOOK_EVENTS:
        entry = {"hooks": [{"type": "command", "command": cmd}]}
        hooks[ev] = [dict(matcher="*", **entry) if ev in ("PreToolUse", "PostToolUse") else entry]
    return json.dumps({"hooks": hooks}, indent=2)

def wrap_px(s, width, size, weight=0.15):
    """Greedy word wrap by drawn width; a word wider than the line is cut."""
    lines, cur = [], ""
    for word in s.split():
        while smooth_width(word, size, weight) > width and len(word) > 1:
            k = len(word)
            while k > 1 and smooth_width(word[:k], size, weight) > width:
                k -= 1
            if cur:
                lines.append(cur); cur = ""
            lines.append(word[:k]); word = word[k:]
        trial = (cur + " " + word).strip()
        if cur and smooth_width(trial, size, weight) > width:
            lines.append(cur); cur = word
        else:
            cur = trial
    return lines + ([cur] if cur else [])

def wrap_path(p, width, size, weight=0.15):
    """Lines of a path with breaks only after a slash (a segment wider than the line is cut)."""
    lines, cur = [], ""
    for seg in re.findall(r"[^/]+/?|/", p):
        while smooth_width(seg, size, weight) > width and len(seg) > 1:
            k = len(seg)
            while k > 1 and smooth_width(seg[:k], size, weight) > width:
                k -= 1
            if cur:
                lines.append(cur); cur = ""
            lines.append(seg[:k]); seg = seg[k:]
        if cur and smooth_width(cur + seg, size, weight) > width:
            lines.append(cur); cur = ""
        cur += seg
    return lines + ([cur] if cur else [])

def cut_px(s, width, size, weight=0.15):
    while len(s) > 1 and smooth_width(s, size, weight) > width:
        s = s[:-1]
    return s

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, now=time.time, persist=True, data_dir=None, home=None, env=None, beeper=None, tz=None, opts=None):
        self.now, self.persist, self.tz = now, persist, tz
        self.dir = data_dir or os.path.dirname(SAVE)
        self.home, self.env = home, env
        self.beeper = beeper
        d = {"view": 0}
        self.s = load_settings(d) if persist else d
        self.view = self.s["view"] if self.s["view"] in range(len(VIEWS)) else 0
        self.opt = dict(DEFAULT_OPT, **(opts or {}))
        self.lock = threading.Lock()
        self.stop_ev = threading.Event()
        self.recs, self.files, self.proj_of = {}, {}, {}
        self.cfg_seen, self.cache_saved, self.cache_dirty, self.lines_read = None, 0.0, False, 0
        self.agg, self.loaded, self.nolog, self.logpath, self.nfiles = None, False, False, "", 0
        self.ses, self.rows, self.prev_states, self.beeped = Sessions(), [], None, set()
        self.last_t, self.seen, self.n_events, self.last_event = 0.0, set(), 0, 0.0
        self.detail, self.sel_sid, self.wsel, self.page, self.mscope = False, None, 6, 0, 0
        self.hint_until = now() + 6

    # ---- options and paths
    def options(self):
        o = self.opt
        o["block_budget"] = max(0, min(5000, int(o["block_budget"]))) if type(o["block_budget"]) in (int, float) else 0
        o["every"] = o["every"] if o["every"] in (5, 10, 30) else 10
        return o

    def config_dir(self):
        o = str(self.opt.get("config_dir") or "").strip()
        env = os.environ if self.env is None else self.env
        return o or env.get("CLAUDE_CONFIG_DIR", "").strip() or os.path.join(self.home or os.path.expanduser("~"), ".claude")

    # ---- cache of what was read (usage numbers only: no text ever reaches it)
    def cache_path(self):
        return os.path.join(self.dir, CACHE_FILE)

    def load_cache(self):
        try:
            with open(self.cache_path(), encoding="utf-8") as f:
                c = json.load(f)
            if c.get("v") == 1 and c.get("cfg") == self.config_dir():
                recs = {k: r for k, r in c["recs"].items() if isinstance(r, list) and len(r) == 8}
                files = {k: v for k, v in c["files"].items() if isinstance(v, list) and len(v) == 4}
                self.recs, self.files, self.cfg_seen = recs, files, c["cfg"]
                for r in sorted(recs.values(), key=lambda x: x[0]):
                    if r[6] and r[7]:
                        self.proj_of[r[6]] = r[7]
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            self.recs, self.files = {}, {}

    def save_cache(self):
        try:
            with open(self.cache_path() + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"v": 1, "cfg": self.cfg_seen, "files": self.files, "recs": self.recs}, f)
            os.replace(self.cache_path() + ".tmp", self.cache_path())
            self.cache_dirty = False
        except OSError:
            pass

    def ensure_helper(self):
        """Write the hook helper and the ready-made snippet into the data folder (never into Claude's settings)."""
        try:
            os.makedirs(self.dir, exist_ok=True)
            hp = os.path.join(self.dir, HELPER_FILE)
            try:
                with open(hp, encoding="utf-8") as f:
                    same = f.read() == HOOK_SCRIPT
            except OSError:
                same = False
            if not same:
                with open(hp, "w", encoding="utf-8", newline="\n") as f:
                    f.write(HOOK_SCRIPT)
            with open(os.path.join(self.dir, SNIPPET_FILE), "w", encoding="utf-8", newline="\n") as f:
                f.write(hook_snippet(os.path.abspath(hp)) + "\n")
        except OSError:
            pass

    # ---- background work
    def start(self):
        if self.persist:
            self.load_cache()
        self.ensure_helper()
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self.stop_ev.set()
        if self.persist and self.cache_dirty:
            self.save_cache()

    def _run(self):
        due = 0.0
        while not self.stop_ev.is_set():
            try:
                if self.persist:
                    self.opt.update(load_options(DEFAULT_OPT))
                self.options()
                t = self.now()
                if t >= due:
                    self.scan_usage()
                    due = t + self.opt["every"]
                self.scan_status()
            except Exception:
                pass
            self.stop_ev.wait(POLL_S)

    def scan_usage(self):
        """Read what is new in the session logs and recompute the usage numbers."""
        now, cfg = self.now(), self.config_dir()
        root = os.path.join(cfg, "projects")
        if cfg != self.cfg_seen:                                    # another folder: forget the old numbers
            self.recs, self.files, self.proj_of, self.cfg_seen, self.cache_dirty = {}, {}, {}, cfg, True
        if not os.path.isdir(root):
            with self.lock:
                self.nolog, self.logpath, self.agg, self.loaded, self.nfiles = True, short_path(root, 3), None, True, 0
            return
        found = list_logs(root, now - KEEP_S)
        new, cached = {}, set()
        for path, mtime, size, sid, pdir in found:
            cached.add(path)
            ent = self.files.get(path)
            if ent and ent[1] == mtime and ent[2] == size:
                continue
            tag = zlib.crc32(path.encode("utf-8", "replace"))
            def on_line(off, line, tag=tag, pdir=pdir):
                self.lines_read += 1
                got = parse_usage_line(line)
                if got:
                    key, row = got
                    row[7] = row[7] or proj_of_dir(pdir)
                    merge_row(new, key or "@%08x:%d" % (tag, off), row)
            try:
                off, head = read_new(path, ent[0] if ent else 0, ent[3] if ent else None, on_line)
            except OSError:
                continue
            self.files[path] = [off, mtime, size, head]
            self.cache_dirty = True
        for path in [p for p in self.files if p not in cached]:
            del self.files[path]
            self.cache_dirty = True
        with self.lock:
            for key, row in new.items():
                merge_row(self.recs, key, row)
            cut = now - KEEP_S
            for key in [k for k, r in self.recs.items() if r[0] < cut]:
                del self.recs[key]
            for r in sorted(self.recs.values(), key=lambda x: x[0]):
                if r[6] and r[7]:
                    self.proj_of[r[6]] = r[7]
            self.agg = aggregate(self.recs.values(), now, self.tz)
            self.nolog, self.logpath, self.loaded, self.nfiles = False, "", True, len(found)
        if self.persist and self.cache_dirty and now - self.cache_saved > 60:
            self.cache_saved = now
            self.save_cache()

    def scan_status(self):
        """Hook events and log file times -> session rows; collects the beeps that are due."""
        now = self.now()
        evs = read_status(os.path.join(self.dir, STATUS_FILE))
        root = os.path.join(self.config_dir(), "projects")
        files = {}
        for path, mtime, size, sid, pdir in list_logs(root, now - DROP_TTL) if os.path.isdir(root) else ():
            if sid and (sid not in files or mtime > files[sid][0]):
                files[sid] = (mtime, pdir)
        with self.lock:
            self.take_events(evs)
            self.ses.infer({sid: (mt, self.proj_of.get(sid) or proj_of_dir(pd)) for sid, (mt, pd) in files.items()}, now)
            for h_sid, h in self.ses.hook.items():
                if not h["proj"]:
                    h["proj"] = self.proj_of.get(h_sid, "?")
            self.rows = self.ses.rows(now)
            tones = self.beeps(self.rows)
        if tones and self.opt["beep"]:
            (self.beeper or beep)(*tones[:4])

    def take_events(self, evs):
        fresh = [e for e in evs if e["t"] > self.last_t or (e["t"] == self.last_t and (e["t"], e["session"],
            e["event"]) not in self.seen)]
        for e in fresh:
            self.ses.apply(e)
            if e["t"] > self.last_t:
                self.last_t, self.seen = e["t"], set()
            self.seen.add((e["t"], e["session"], e["event"]))
        self.n_events = len(evs)
        self.last_event = max([e["t"] for e in evs] or [0.0])

    def beeps(self, rows):
        """Tones for sessions that just started WAITING (double beep) or became DONE (one tone); each transition once.
        A transition is a new (state, since) pair, so a quick working phase between two readings still counts. The first
        reading after start only learns the states."""
        cur = {r["sid"]: (r["state"], r["since"]) for r in rows}
        tones = []
        if self.prev_states is not None:
            for r in rows:
                key = (r["sid"], r["state"], r["since"])
                if r["state"] in ("waiting",
                    "done") and self.prev_states.get(r["sid"]) != cur[r["sid"]] and key not in self.beeped:
                    self.beeped.add(key)
                    tones += TONE_WAIT if r["state"] == "waiting" else TONE_DONE
        self.prev_states = cur
        self.beeped = {k for k in self.beeped if k[0] in cur}
        return tones

    # ---- keys
    def hooks_active(self, now):
        return self.n_events > 0 and now - self.last_event < HOOK_ALIVE

    def sel_index(self):
        ids = [r["sid"] for r in self.rows]
        return ids.index(self.sel_sid) if self.sel_sid in ids else 0

    def on_key(self, key):
        self.hint_until = self.now() + 5
        with self.lock:
            sess_view = self.view == V_SESSIONS
            if key == "F9":
                self.detail = False
                self.view = (self.view + 1) % len(VIEWS)
                if self.persist:
                    self.s["view"] = self.view
                    save_settings(self.s)
            elif key in ("F10", "F11"):
                step = 1 if key == "F10" else -1
                if sess_view and self.rows:
                    self.sel_sid = self.rows[(self.sel_index() + step) % len(self.rows)]["sid"]
                elif self.view == V_WEEK:
                    self.wsel = (self.wsel + step) % 7
                elif self.view == V_SETUP:
                    self.page = (self.page + step) % 3
                elif self.view == V_MODELS:
                    self.mscope ^= 1
            elif key == "F8":
                if sess_view:
                    self.detail = not self.detail and bool(self.rows)
                else:
                    self.view, self.detail = V_SESSIONS, False

    # ---- what the screen shows
    def snapshot(self):
        t = self.now()
        with self.lock:
            opt, agg, rows = self.options(), self.agg, list(self.rows)
            sel = self.sel_index()
            sess = []
            for r in rows[:MAX_ROWS]:
                tok = agg["sess"].get(r["sid"], 0) if agg else 0
                sess.append((r["proj"], r["state"], span(t - r["since"]), compact(tok), r["src"]))
            s = dict(view=self.view, detail=self.detail and bool(rows), loaded=self.loaded, nolog=self.nolog,
                     logpath=self.logpath, nfiles=self.nfiles, budget=opt["block_budget"], cost=bool(opt["show_cost"]),
                     sessions=tuple(sess), sel=sel, count=len(rows), wsel=self.wsel, page=self.page, mscope=self.mscope,
                     hooks=self.hooks_active(t), nevents=self.n_events,
                     last_event="" if not self.n_events else span(t - self.last_event),
                     helper=short_path(os.path.join(self.dir, HELPER_FILE), 2),
                         hint=0 if t >= self.hint_until else 1 if self.hint_until - t > 2.5 else 2)
            if agg:
                b = agg["block"]
                s["block"] = None if not b else dict(
                    tokens=b["tokens"], cache=b["cache"], cost=round(b["cost"], 2), left=-int(-(b["end"] - t) // 60),
                    frac=min(1.0, max(0.0, (t - b["start"]) / BLOCK_S)), rng="%s-%s" % (hhmm(b["start"], self.tz),
                        hhmm(b["end"], self.tz)))
                s["today"] = dict(tokens=agg["today"]["tokens"], cache=agg["today"]["cache"],
                    cost=round(agg["today"]["cost"], 2))
                s["days"] = tuple((d["tokens"], round(d["cost"], 2)) for d in agg["days"])
                s["wd0"] = datetime.date.fromordinal(agg["day0"]).weekday()
                s["models"] = tuple(agg["models_week" if self.mscope else "models"][:4])
            else:
                s.update(block=None, today=dict(tokens=0, cache=0, cost=0.0), days=((0, 0.0),) * 7, wd0=0, models=())
        return s

# ---------------------------------------------------------------- drawing
def dim(c):
    return tuple(v // 5 for v in c)

def hint_for(s):
    """Key hint for the footer; s["hint"] is 1 for the first 2.5 seconds after a key, then 2 (the second message)."""
    nxt, step, enter = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS), ins_label("F8", INS_KEYS)
    v, second = s["view"], s["hint"] == 2
    if v == V_SESSIONS:
        if s["detail"]:
            return "%s BACK" % enter if not second else "%s NEXT VIEW" % nxt
        return "%s NEXT SESSION" % step if not second else "%s FOR DETAIL" % enter
    if v == V_WEEK:
        return "%s NEXT VIEW" % nxt if not second else "%s OTHER DAY" % step
    if v == V_SETUP:
        return "%s NEXT VIEW" % nxt if not second else "%s OTHER PAGE" % step
    if v == V_MODELS:
        return "%s NEXT VIEW" % nxt if not second else "%s TODAY/WEEK" % step
    return "%s NEXT VIEW" % nxt

def foot(cv, s, caption=""):
    if s["hint"] or not caption:
        footer(cv, hint_for(s))
    else:
        footer(cv, caption, GRAY2)

def draw_message(cv, title, lines, color=LABEL2):
    """A centred title and up to three small lines (wrapped to the width) for empty states."""
    csmooth(cv, title, 22, fit_size(title, 112, (10, 9, 8, 7), 0.17), LABEL, 0.17)
    y = 38
    for ln in [w for text in lines for w in wrap_px(text, 112, 7)][:4]:
        csmooth(cv, ln, y, 7, color, 0.15)
        y += 10

def draw_usage(cv, s):
    b, t, budget = s["block"], s["today"], s["budget"] * 1000
    header(cv, "USAGE", ACC, b["rng"] if b else "NO BLOCK")
    tokens = b["tokens"] if b else 0
    num = compact(tokens)
    size = fit_size(num, 72, (20, 16, 13), 0.17)
    draw_smooth(cv, num, L, 13, size, LABEL if b else GRAY2, 0.17)
    if not b:
        cap = "NO ACTIVE BLOCK"
    elif budget:
        cap = "%d%% OF %s" % (round(tokens * 100.0 / budget), compact(budget))
    else:
        cap = "TOKENS"
    draw_smooth(cv, cap, L, 14 + size + 3, 7, LABEL2, 0.15)
    cx, cy = 118, 28
    if budget and b:
        frac = tokens / float(budget)
        col = SYS_GREEN if frac < 0.7 else SYS_YELLOW if frac < 0.9 else SYS_RED
        centre = "%d%%" % round(frac * 100)
    else:
        frac, col = (b["frac"] if b else 0.0), ACC
        centre = "--" if not b else (b["left"] // 60 and "%dH%02d" % divmod(b["left"], 60) or "%dM" % b["left"])
    cv.ring(cx, cy, 15, 4, dim(col), 1.0)
    cv.ring(cx, cy, 15, 4, col, min(1.0, frac))
    csmooth(cv, centre, cy - 3, 7 if len(centre) > 3 else 8, LABEL if b else GRAY2, 0.15, cx)
    cv.rrect(L, 45, R - L + 1, 30, 5, GRAY6)
    for k, (lab, val) in enumerate((("LEFT", left_text(b["left"]) if b else "--"), ("TODAY", compact(t["tokens"])),
                                    ("CACHE", compact(b["cache"] if b else t["cache"])))):
        draw_smooth(cv, lab, L + 5, 49 + k * 9, 7, GRAY1, 0.15)
        rsmooth(cv, val, R - 5, 49 + k * 9, 7, LABEL, 0.15)
    if s["cost"]:
        foot(cv, s, "EST. BLOCK " + money(b["cost"] if b else 0.0))
    else:
        foot(cv, s, "NOT THE PLAN LIMIT" if not budget else "OF YOUR OWN BUDGET")

DAY3 = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

def draw_week(cv, s):
    days = s["days"]
    total = sum(d[0] for d in days)
    header(cv, "WEEK", ACC, compact(total))
    k = s["wsel"]
    name = "TODAY" if k == 6 else DAY3[(s["wd0"] + k) % 7]
    info = "%s %s" % (name, compact(days[k][0]))
    draw_smooth(cv, info, L, 13, 9, LABEL, 0.17)
    if s["cost"]:
        rsmooth(cv, "EST. " + money(days[k][1]), R, 15, 7, LABEL2, 0.15)
    top = max(d[0] for d in days) or 1
    bw, gap = 12, 5
    for i, (tok, _) in enumerate(days):
        x = L + i * (bw + gap)
        h = max(2, int(round(34.0 * tok / top))) if tok else 2
        col = ACC if i == k else GRAY3 if i < 6 else GRAY1
        cv.rrect(x, 62 - h, bw, h, 3, col if tok else GRAY5)
        letter = "MTWTFSS"[(s["wd0"] + i) % 7]
        csmooth(cv, letter, 64, 7, LABEL if i == k else GRAY1, 0.15, x + bw // 2)
    foot(cv, s, "TOKENS PER DAY")

def draw_models(cv, s):
    header(cv, "MODELS", ACC, "WEEK" if s["mscope"] else "TODAY")
    ms = s["models"]
    if not ms:
        draw_message(cv, "NO USAGE YET", ["NOTHING SEEN " + ("THIS WEEK" if s["mscope"] else "TODAY")])
        foot(cv, s)
        return
    total = sum(m[2] for m in ms) or 1
    for i, (label, fam, tok, cost) in enumerate(ms):
        y = 13 + i * 15
        col = FAMILY_COL.get(fam, GRAY1)
        pct = "%d%%" % round(tok * 100.0 / total)
        mid = money(cost) if s["cost"] else compact(tok)
        room = R - L - smooth_width(pct, 8, 0.17) - smooth_width(mid, 7) - 12
        draw_smooth(cv, label, L, y + (0 if smooth_width(label, 8) <= room else 1), 8 if smooth_width(label,
            8) <= room else 7, LABEL, 0.15)
        rsmooth(cv, pct, R, y, 8, col, 0.17)
        rsmooth(cv, mid, R - smooth_width(pct, 8, 0.17) - 6, y + 1, 7, LABEL2, 0.15)
        bar(cv, L, y + 11, R - L + 1, 3, tok / float(total), col, dim(col))
    foot(cv, s, "EST. API PRICES" if s["cost"] else "SHARE OF TOKENS")

def draw_sessions(cv, s):
    rows, n = s["sessions"], s["count"]
    waiting = sum(1 for r in rows if r[1] == "waiting")
    header(cv, "SESSIONS", ACC, "NO HOOKS" if not s["hooks"] else str(n), SYS_ORANGE if not s["hooks"] else LABEL2)
    if not rows:
        draw_message(cv, "NO SESSIONS", ["START CLAUDE CODE", "AND IT SHOWS UP HERE"])
        foot(cv, s)
        return
    first = max(0, min(s["sel"] - 3, n - 4)) if s["sel"] > 3 else 0
    for i, (proj, state, el, tok, src) in enumerate(rows[first:first + 4]):
        idx, y, col = first + i, 13 + i * 15, STATE_COL[state]
        cv.rrect(L - 2, y, R - L + 5, 14, 5, dim(col) if state == "waiting" else GRAY6)
        if idx == s["sel"]:
            cv.rframe(L - 2, y, R - L + 5, 14, 5, col, 1.0)
        cv.dot(L + 5, y + 7, 3, col)
        right = STATE_WORD[state] + " " + el
        if smooth_width(proj, 8) > R - 3 - smooth_width(right, 7) - (L + 12) - 4:      # a long name: use the short word
            right = STATE_SHORT[state] + " " + el
        rsmooth(cv, right, R - 3, y + 4, 7, col if state in ("working", "waiting", "done") else GRAY1, 0.15)
        name = cut_px(proj, R - 3 - smooth_width(right, 7) - (L + 12) - 4, 8)
        draw_smooth(cv, name, L + 12, y + 3, 8, LABEL, 0.15)
    counts = ["%d %s" % (c, w) for w, c in (("WAITING", waiting), ("WORKING",
        sum(1 for r in rows if r[1] == "working"))) if c]
    foot(cv, s, "  ".join(counts) or ("%d SESSIONS" % n) if s["hooks"] else "GUESSED FROM FILES")

def draw_detail(cv, s):
    proj, state, el, tok, src = s["sessions"][min(s["sel"], len(s["sessions"]) - 1)]
    col = STATE_COL[state]
    header(cv, "SESSION", ACC, "%d/%d" % (s["sel"] + 1, s["count"]))
    word = STATE_WORD[state]
    draw_smooth(cv, word, L, 14, fit_size(word, 100, (22, 18, 14), 0.17), col, 0.17)
    cv.dot(R - 5, 25, 4, col)
    draw_smooth(cv, cut_px(proj, 112, 9), L, 41, fit_size(proj, 112, (11, 10, 9, 8), 0.15), LABEL, 0.15)
    draw_smooth(cv, "FOR %s" % el, L, 56, 8, LABEL2, 0.15)
    draw_smooth(cv, "TODAY %s TOKENS" % tok, L, 66, 8, LABEL2, 0.15)
    foot(cv, s, "FROM HOOKS" if src == "hook" else "GUESSED FROM FILES")

def draw_setup(cv, s):
    p = s["page"]
    header(cv, "SETUP", ACC, "%d/3" % (p + 1))
    if p == 0:
        ok = s["hooks"]
        draw_smooth(cv, "HOOKS OK" if ok else "NO HOOKS", L, 14, 14, SYS_GREEN if ok else SYS_ORANGE, 0.17)
        draw_smooth(cv, ("LAST EVENT %s AGO" % s["last_event"]) if s["last_event"] else "NO EVENTS YET", L, 36, 8, LABEL,
            0.15)
        draw_smooth(cv, "%d EVENTS IN FILE" % s["nevents"], L, 48, 7, LABEL2, 0.15)
        logs = "NO CLAUDE LOGS" if s["nolog"] else "%d LOG FILES THIS WEEK" % s["nfiles"] if s["loaded"] else "READING LOGS"
        draw_smooth(cv, logs, L, 59, 7, SYS_ORANGE if s["nolog"] else LABEL2, 0.15)
    elif p == 1:
        text = "ADD THE HOOKS IN HOOKS_SNIPPET.JSON TO YOUR CLAUDE SETTINGS.JSON, THEN RESTART CLAUDE CODE"
        for i, ln in enumerate(wrap_px(text, R - L, 8)[:6]):
            draw_smooth(cv, ln, L, 14 + i * 10, 8, LABEL if i < 6 else LABEL2, 0.15)
    else:
        draw_smooth(cv, "HELPER SCRIPT", L, 14, 8, ACC, 0.17)
        for i, ln in enumerate(wrap_path(s["helper"], R - L, 8)[:3]):
            draw_smooth(cv, ln, L, 26 + i * 10, 8, LABEL, 0.15)
        for i, ln in enumerate(wrap_px("HOOKS_SNIPPET.JSON IS IN THE SAME FOLDER", R - L, 7)[:2]):
            draw_smooth(cv, ln, L, 58 + i * 9, 7, LABEL2, 0.15)
    foot(cv, s, "FROM CLAUDE HOOKS")

def render(s):
    cv = Canvas()
    v = s["view"]
    if v in (V_USAGE, V_WEEK, V_MODELS) and (s["nolog"] or not s["loaded"]):
        header(cv, VIEWS[v], ACC, "")
        if s["nolog"]:
            draw_message(cv, "NO CLAUDE LOGS FOUND", ["LOOKED IN"], LABEL2)
            for i, ln in enumerate(wrap_path(s["logpath"], R - L, 7)[:2]):
                csmooth(cv, ln, 48 + i * 9, 7, LABEL, 0.15)
        else:
            draw_message(cv, "READING LOGS", ["FIRST START CAN TAKE A WHILE"])
        foot(cv, s)
    elif v == V_USAGE:
        draw_usage(cv, s)
    elif v == V_WEEK:
        draw_week(cv, s)
    elif v == V_MODELS:
        draw_models(cv, s)
    elif v == V_SESSIONS:
        (draw_detail if s["detail"] else draw_sessions)(cv, s)
    else:
        draw_setup(cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks
T0 = (datetime.datetime(2026, 3, 18, 14, 20) - datetime.datetime(1970, 1, 1)).total_seconds()      # a Wednesday, UTC

def demo_rows(now):
    """Synthetic usage: a few messages per day over the last week, the last ones inside the current block."""
    rows, n = [], 0
    spec = ((6, 3.2, "claude-sonnet-4-5-20250929"), (5, 5.1, "claude-sonnet-4-5-20250929"), (4, 0.8,
        "claude-opus-4-5-20251101"),
            (3, 6.4, "claude-sonnet-4-5-20250929"), (2, 4.2, "claude-opus-4-5-20251101"), (1, 7.7,
                "claude-sonnet-4-5-20250929"),
            (0, 2.9, "claude-opus-4-5-20251101"))
    for ago, mult, model in spec:
        base = now - ago * 86400 - 3 * 3600 if ago else now - 2 * 3600
        for k in range(6):
            n += 1
            rows.append([base + k * 1500, model, int(2000 * mult), int(40000 * mult / 6), int(30000 * mult / 6),
                int(900000 * mult / 6),
                         "demo%d" % (ago % 3), "DEMO"])
    rows.append([now - 1800, "claude-haiku-4-5-20251001", 3000, 9000, 20000, 400000, "demo1", "DEMO"])
    return rows

def demo_app(kind, budget=0, cost=False):
    t = [T0]
    a = App(now=lambda: t[0], persist=False, tz=0, opts=dict(block_budget=budget, show_cost=cost))
    a.recs = {str(i): r for i, r in enumerate(demo_rows(T0))}
    a.agg, a.loaded, a.hint_until = aggregate(a.recs.values(), T0, 0), True, 0
    ev = lambda ago, e, sid, cwd, kind="": dict(t=T0 - ago, event=e, session=sid, cwd=cwd, kind=kind)
    if kind != "nohooks":
        for e in (ev(900, "UserPromptSubmit", "a1", "C:\\work\\azothiii"), ev(30, "PreToolUse", "a1", "C:\\work\\azothiii",
            "Bash"),
                  ev(400, "Notification", "a2", "C:\\work\\website-redesign", "permission_prompt"),
                  ev(200, "Stop", "a3", "C:\\work\\docs"), ev(120, "UserPromptSubmit", "a4", "C:\\work\\api"),
                  ev(800, "Stop", "a4", "C:\\work\\api"), ev(5000, "SessionStart", "a5", "C:\\work\\notes"),
                  ev(40, "PostToolUse", "a6", "C:\\work\\game", "Edit")):
            a.ses.apply(e)
        a.n_events, a.last_event = 8, T0 - 5
    else:
        a.ses.infer({"b1": (T0 - 3, "AZOTHIII"), "b2": (T0 - 600, "WEBSITE"), "b3": (T0 - 4000, "NOTES")}, T0)
    a.agg["sess"].update(a1=1_300_000, a2=420_000, a3=88_000, a4=2_100_000, a6=640_000, b1=800_000)
    a.rows = a.ses.rows(T0)
    return a

def previews():
    a = demo_app("hooks", budget=800)
    one = a.snapshot()
    b = demo_app("hooks")
    b.view = V_SESSIONS
    two = b.snapshot()
    c = demo_app("hooks", cost=True)
    c.view = V_WEEK
    c.wsel = 4
    return [("1_usage.png", one), ("2_sessions.png", two), ("3_week.png", c.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    import shutil, subprocess as sp
    tmp = tempfile.mkdtemp(prefix="claudemon_sim_")
    SECRET = "TOPSECRETPROMPT"
    H = 3600.0
    def iso(ts):
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ts)) + ".%03dZ" % int((ts % 1) * 1000)
    def line(ts, mid="m1", rid="r1", i=10, o=20, cc=30, cr=40, model="claude-sonnet-4-5-20250929", sid="s1", text=SECRET,
             cwd="C:\\work\\proj"):
        d = {"type": "assistant", "timestamp": iso(ts), "sessionId": sid, "cwd": cwd, "requestId": rid,
             "message": {"id": mid, "role": "assistant", "model": model, "content": [{"type": "text", "text": text}],
                         "usage": {"input_tokens": i, "output_tokens": o, "cache_creation_input_tokens": cc,
                                   "cache_read_input_tokens": cr}}}
        return json.dumps(d) + "\n"
    # --- helpers
    check("compact", [compact(v) for v in (0, 999, 1000, 1250, 123456, 4.56e6, 7.8e9)], ["0", "999", "1.0K", "1.2K", "123K",
        "4.6M", "7.8B"])
    check("span", [span(v) for v in (0, 7, 59, 60, 3599, 3600, 3725, 200000)], ["0S", "5S", "55S", "1M", "59M", "1H00",
        "1H02", "2D"])
    check("left text", (left_text(133), left_text(7), left_text(0)), ("2H13M", "7M", "0M"))
    check("short path", (short_path("C:\\Users\\me\\.claude\\projects", 3), short_path("/home/x/.claude")),
        ("../ME/.CLAUDE/PROJECTS", "../X/.CLAUDE"))
    check("project name", (proj_of_cwd("C:\\work\\My App\\"), proj_of_cwd("/a/b/"), proj_of_cwd(""),
        proj_of_cwd("/x/\u4e2d\u6587")),
          ("MY APP", "B", "?", "?"))
    check("project of folder", proj_of_dir("C--Users-me-work-azoth"), "AZOTH")
    check("timestamps", (parse_ts("1970-01-02T00:00:00Z"), parse_ts("1970-01-01T01:00:00.500+01:00"), parse_ts("x"),
        parse_ts(5),
                         parse_ts("2026-13-01T00:00:00Z")), (86400.0, 0.5, None, None, None))
    check("model labels", [model_label(m) for m in ("claude-opus-4-5-20251101", "claude-3-5-sonnet-20241022",
        "claude-sonnet-4-20250514",
                                                      "claude-haiku-4-5", "weird-model")],
          [("OPUS 4.5", "opus"), ("SONNET 3.5", "sonnet"), ("SONNET 4", "sonnet"), ("HAIKU 4.5", "haiku"), ("WEIRD-MODEL",
              "other")])
    # --- cost maths
    check("cost opus 4.1", round(cost_of("claude-opus-4-1-20250805", 10 ** 6, 10 ** 6, 10 ** 6, 10 ** 6), 4), 110.25)
    check("cost opus 4.5", round(cost_of("claude-opus-4-5-20251101", 10 ** 6, 10 ** 6, 10 ** 6, 10 ** 6), 4),
        5 + 25 + 6.25 + 0.5)
    check("cost sonnet", round(cost_of("claude-sonnet-4-5", 10 ** 6, 0, 0, 0), 4), 3.0)
    check("cost haiku 3.5", round(cost_of("claude-3-5-haiku-20241022", 0, 10 ** 6, 0, 10 ** 6), 4), 4.08)
    check("cost unknown model uses sonnet prices", cost_of("zzz", 10 ** 6, 0, 0, 0), 3.0)
    check("money", (money(0.456), money(12.34), money(123.9)), ("$0.46", "$12.3", "$123"))
    # --- line parsing: odd, malformed, duplicate
    got = parse_usage_line(line(1.7e9).encode())
    check("good line", (got[0], got[1][2:6], got[1][6:], got[1][1]), ("m1|r1", [10, 20, 30, 40], ["s1", "PROJ"],
        "claude-sonnet-4-5-20250929"))
    check("secret never in a parsed row", SECRET in repr(got), False)
    bad = [b"", b"not json", b'{"usage": 1', line(1.7e9).encode()[:-30], b'{"message": {"usage": {}}}', b"[1, 2]",
           b'{"timestamp": "2026-01-01T00:00:00Z", "message": {"usage": 5}}', b'"usage"',
           line(1.7e9, model="<synthetic>").encode(), line(1.7e9, i=0, o=0, cc=0, cr=0).encode(),
           line(1.7e9).replace("assistant", "user").encode(), line(1.7e9).replace("timestamp", "tm").encode()]
    check("odd lines are skipped", [parse_usage_line(b) for b in bad], [None] * len(bad))
    weird = parse_usage_line(line(1.7e9, i="12", o=-5, cc=7, cr=True, mid="x y!").encode())
    check("strings, negatives, floats and booleans count as 0", (weird[1][2:6], weird[0]), ([0, 0, 7, 0], "xy|r1"))
    check("no message id: no key", parse_usage_line(line(1.7e9, mid="").encode())[0], None)
    check("no request id: still keyed", parse_usage_line(line(1.7e9, rid="").encode())[0], "m1|")
    recs = {}
    for ln in (line(100.0), line(100.0), line(100.5, o=50), line(100.0, o=5)):
        k, r = parse_usage_line(ln.encode())
        merge_row(recs, k, r)
    check("duplicates are removed (largest numbers kept)", (len(recs), recs["m1|r1"][3]), (1, 50))
    # --- the app over real files: incremental reading
    home, data = os.path.join(tmp, "home"), os.path.join(tmp, "data")
    proj = os.path.join(home, ".claude", "projects", "C--work-proj")
    os.makedirs(proj)
    now = [T0]
    def mk(home=home, **kw):
        return App(now=lambda: now[0], persist=False, data_dir=data, home=home, env={}, tz=0, **kw)
    app = mk()
    app.scan_usage()
    check("empty projects folder is fine", (app.loaded, app.nolog, app.snapshot()["block"]), (True, False, None))
    f1 = os.path.join(proj, "s1.jsonl")
    def put(path, text, mode="a"):
        with open(path, mode, encoding="utf-8", newline="") as f:
            f.write(text)
        os.utime(path, (now[0], now[0]))
    put(f1, line(T0 - 600, "m1", "r1") + "garbage line\n" + line(T0 - 500, "m2", "r2", cc=0, cr=100) + line(T0 - 500, "m2",
        "r2", cc=0, cr=100))
    app.scan_usage()
    a = app.agg
    check("first read", (len(app.recs), a["today"]["tokens"], a["today"]["cache"], app.lines_read), (2, 90, 140, 4))
    put(f1, line(T0 - 100, "m3", "r3"))
    before = app.lines_read
    app.scan_usage()
    check("append reads only the new line", (app.lines_read - before, len(app.recs)), (1, 3))
    app.scan_usage()
    check("unchanged file is not read", app.lines_read - before, 1)
    put(f1, line(T0 - 50, "m4", "r4")[:40])                             # an unfinished line waits for its newline
    app.scan_usage()
    check("partial line waits", len(app.recs), 3)
    put(f1, line(T0 - 50, "m4", "r4")[40:])
    app.scan_usage()
    check("completed line is read", len(app.recs), 4)
    put(f1, line(T0 - 40, "m5", "r5") + line(T0 - 30, "m6", "r6"), "w")      # truncated and rewritten
    app.scan_usage()
    check("truncated file is read again, nothing counted twice", len(app.recs), 6)
    put(f1, line(T0 - 40, "m5", "r5") + line(T0 - 30, "m6", "r6") + line(T0 - 20, "m7", "r7"))
    f2 = os.path.join(proj, "s2.jsonl")
    put(f2, line(T0 - 20, "m6", "r6", sid="s2") + line(T0 - 10, "m8", "r8", sid="s2"))
    app.scan_usage()
    check("new file; a message copied into it is not counted twice", len(app.recs), 8)
    sub = os.path.join(proj, "s1", "subagents")
    os.makedirs(sub)
    put(os.path.join(sub, "agent-1.jsonl"), line(T0 - 5, "m9", "r9", sid="s1"))
    app.scan_usage()
    check("subagent log is read", len(app.recs), 9)
    put(f1, line(T0 - 90, "n1", "q1") + line(T0 - 80, "n2", "q2") + line(T0 - 70, "n3", "q3") + line(T0 - 60, "n4", "q4"),
        "w")
    app.scan_usage()
    check("a replaced file (other content, longer) is read from the start", (len(app.recs), "n4|q4" in app.recs), (13, True))
    app.recs = {}
    put(os.path.join(proj, "old.jsonl"), line(T0 - 20 * 86400, "o1", "p1"))
    os.utime(os.path.join(proj, "old.jsonl"), (T0 - 20 * 86400, T0 - 20 * 86400))
    app.files = {}
    app.scan_usage()
    check("files older than the week are not read", "o1|p1" in app.recs, False)
    # keyless lines are idempotent
    k1 = os.path.join(proj, "k.jsonl")
    put(k1, line(T0 - 9, mid="", rid="") + line(T0 - 8, mid="", rid=""))
    app.scan_usage()
    nk = len([k for k in app.recs if k.startswith("@")])
    app.files.pop(k1)
    app.scan_usage()
    check("lines without ids are not doubled by a second read", (nk, len([k for k in app.recs if k.startswith("@")])), (2, 2))
    # --- cache: second start reads nothing; other folder resets
    app2 = mk()
    app2.dir = data
    app2.persist = True
    os.makedirs(data, exist_ok=True)
    app.persist, app.cache_dirty = True, True
    app.save_cache()
    app2.load_cache()
    n = len(app2.recs)
    app2.scan_usage()
    check("cache: later start has the numbers and reads no lines", (n == len(app.recs) > 0, app2.lines_read), (True, 0))
    app2.opt["config_dir"] = os.path.join(tmp, "elsewhere")
    app2.scan_usage()
    check("another config folder: no logs found, old numbers dropped", (app2.nolog, len(app2.recs),
        app2.logpath.endswith("/ELSEWHERE/PROJECTS")), (True, 0, True))
    check("config dir: option > env > home", (mk(opts=dict(config_dir="/o")).config_dir(),
          App(env={"CLAUDE_CONFIG_DIR": "/e"}, persist=False).config_dir(), App(home="/h", env={},
              persist=False).config_dir()),
          ("/o", "/e", os.path.join("/h", ".claude")))
    # --- privacy
    for p in (f1, f2):
        check("test logs contain the secret", SECRET in open(p).read(), True)
    snap = app.snapshot()
    dump = repr(app.__dict__) + repr(snap) + open(app.cache_path()).read() + repr(app.agg)
    check("privacy: no prompt text anywhere in the app, snapshot or cache file",
        SECRET in dump or SECRET.lower() in dump.lower(), False)
    # --- block logic
    def blocks_of(times, at):
        rows = [[t, "claude-sonnet-4-5", 1, 0, 0, 0, "s", "P"] for t in times]
        b = aggregate(rows, at, 0)["block"]
        return None if b is None else (b["start"], b["end"], b["tokens"])
    h0 = 20000 * H
    check("block: starts at the hour of the first message", blocks_of([h0 + 1500, h0 + 3000], h0 + 4000), (h0, h0 + 5 * H, 2))
    check("block: the 5-hour end is exclusive", blocks_of([h0 + 10, h0 + 5 * H], h0 + 5 * H + 60), (h0 + 5 * H, h0 + 10 * H,
        1))
    check("block: just before the end belongs to the block", blocks_of([h0 + 10, h0 + 5 * H - 1], h0 + 5 * H - 1), (h0,
        h0 + 5 * H, 2))
    check("block: expired block is not active", blocks_of([h0 + 10], h0 + 5 * H + 1), None)
    check("block: a gap starts a new block", blocks_of([h0 + 10, h0 + 7 * H + 90], h0 + 7 * H + 100), (h0 + 7 * H,
        h0 + 12 * H, 1))
    check("block: continuous hourly use chains blocks", blocks_of([h0 + k * H + 5 for k in range(12)], h0 + 11 * H + 100),
          (h0 + 10 * H, h0 + 15 * H, 2))
    check("block: input order does not matter", blocks_of([h0 + 4000, h0 + 10], h0 + 4100), (h0, h0 + 5 * H, 2))
    check("block: no records", blocks_of([], h0), None)
    # --- day and week across local midnight
    tz = 8 * 3600
    mid = (719163 + 20000) * 0 + 20000 * 86400 - tz                      # local midnight of day 20000 (UTC+8)
    rows = [[mid - 60, "claude-sonnet-4-5", 100, 0, 0, 0, "s", "P"], [mid + 60, "claude-opus-4-5", 7, 0, 0, 50, "s", "P"],
            [mid - 6 * 86400 + 5, "claude-sonnet-4-5", 1, 0, 0, 0, "s", "P"], [mid - 7 * 86400 - 5, "claude-sonnet-4-5",
                999, 0, 0, 0, "s", "P"]]
    ag = aggregate(rows, mid + 3600, tz)
    check("today starts at local midnight", (ag["today"]["tokens"], ag["today"]["cache"]), (7, 50))
    check("yesterday is the one before", ag["days"][5]["tokens"], 100)
    check("the week has 7 days, the 8th is left out", ([d["tokens"] for d in ag["days"]], ag["models_week"][0][2]), ([1, 0,
        0, 0, 0, 100, 7], 101))
    check("models today", ag["models"], [("OPUS 4.5", "opus", 7, ag["models"][0][3])])
    check("same moment before local midnight is yesterday", aggregate(rows, mid - 30, tz)["today"]["tokens"], 100)
    check("day index", (day_index(0, 0), day_index(86399, 0), day_index(86400, 0), day_index(0, 3600)), (719163, 719163,
        719164, 719163))
    check("total excludes cache reads, includes cache creation",
          aggregate([[mid, "claude-sonnet-4-5", 1, 2, 4, 8, "s", "P"]], mid + 5, 0)["today"]["tokens"], 7)
    # --- hook helper script through its real interface
    os.makedirs(data, exist_ok=True)
    app.dir = data
    app.ensure_helper()
    helper = os.path.join(data, HELPER_FILE)
    status = os.path.join(data, STATUS_FILE)
    check("helper script and snippet written", (os.path.exists(helper), os.path.exists(os.path.join(data, SNIPPET_FILE))),
        (True, True))
    snippet = json.load(open(os.path.join(data, SNIPPET_FILE)))
    check("snippet covers all events with the helper's path", (sorted(snippet["hooks"]),
        snippet["hooks"]["Stop"][0]["hooks"][0]["command"]),
          (sorted(HOOK_EVENTS), json.loads(hook_snippet(os.path.abspath(helper)))["hooks"]["Stop"][0]["hooks"][0]["command"]))
    check("hooks run this interpreter, not whatever python is on PATH",
          (hook_python() in snippet["hooks"]["Stop"][0]["hooks"][0]["command"], "\\" in hook_python()), (True, False))
    cmd_of = lambda exe: json.loads(hook_snippet("C:\\d\\h.py", exe))["hooks"]["Stop"][0]["hooks"][0]["command"]
    check("pythonw becomes python, forward slashes",
          hook_python("C:\\Py 3\\pythonw.exe", lambda p: True), "C:/Py 3/python.exe")
    check("pythonw stays when there is no python beside it", hook_python("C:\\Py\\pythonw.exe", lambda p: False),
          "C:/Py/pythonw.exe")
    check("a path with spaces is quoted", cmd_of("C:/Program Files/Python/python.exe"),
          '"C:/Program Files/Python/python.exe" "C:/d/h.py"')
    check("a plain path needs no quotes", cmd_of("C:/Python312/python.exe"), 'C:/Python312/python.exe "C:/d/h.py"')
    check("tool hooks match every tool", snippet["hooks"]["PreToolUse"][0]["matcher"], "*")
    def run_hook(payload, raw=None):
        r = sp.run([sys.executable, "-I", helper], input=raw if raw is not None else json.dumps(payload).encode(),
            capture_output=True, timeout=30)
        return r.returncode, r.stdout, r.stderr
    secret_in = {"prompt": SECRET, "tool_input": {"command": SECRET}, "message": SECRET + " needs permission",
        "tool_response": SECRET,
                 "transcript_path": "/x/" + SECRET, "session_id": "sess-1", "cwd": "C:\\work\\proj"}
    samples = [("UserPromptSubmit", {}), ("PreToolUse", {"tool_name": "Bash"}), ("PostToolUse", {"tool_name": "mcp__a__b"}),
               ("Notification", {"notification_type": "permission_prompt"}), ("Notification", {}), ("Stop", {}),
                   ("SubagentStop", {}),
               ("SessionStart", {"source": "startup"}), ("SessionEnd", {"reason": "clear"})]
    for ev, extra in samples:
        rc, out, err = run_hook(dict(secret_in, hook_event_name=ev, **extra))
        check("hook %s exits 0 silently" % ev, (rc, out, err), (0, b"", b""))
    lines = open(status).read().splitlines()
    recs_ = [json.loads(x) for x in lines]
    check("hook wrote one line per event", [r["event"] for r in recs_], [e for e, _ in samples])
    check("hook lines have exactly the allowed fields", {tuple(sorted(r)) for r in recs_}, {("cwd", "event", "kind",
        "session", "t")})
    check("hook kinds", [r["kind"] for r in recs_], ["", "Bash", "mcp__a__b", "permission_prompt", "permission_prompt", "",
        "", "startup", "clear"])
    check("privacy: the hook file holds no text", SECRET in open(status).read(), False)
    check("hook keeps session and cwd", (recs_[0]["session"], recs_[0]["cwd"]), ("sess-1", "C:\\work\\proj"))
    for raw in (b"", b"not json", b"[1]", b"{}", b'{"hook_event_name": "Stop"}', b"\xff\xfe"):
        check("hook ignores bad input %r" % raw[:8], run_hook(None, raw), (0, b"", b""))
    check("bad input writes nothing", len(open(status).read().splitlines()), len(samples))
    with open(status, "a") as f:
        f.write("".join(json.dumps({"t": 1.0 + k, "event": "Stop", "session": "x", "cwd": "",
            "kind": ""}) + "\n" for k in range(700)))
    run_hook(dict(hook_event_name="Stop", session_id="last"))
    kept = open(status).read().splitlines()
    check("status file is trimmed to 500 lines, newest kept", (len(kept), json.loads(kept[-1])["session"]), (500, "last"))
    check("read_status skips junk", len(read_status(status)), 500)
    with open(status, "a") as f:
        f.write('junk\n{"t": "x", "event": "Stop", "session": "q"}\n{"t": 5, "event": "Stop"}\n')
    check("read_status ignores damaged lines", len(read_status(status)), 500)
    os.remove(status)
    # --- state machine
    S = Sessions()
    ev = lambda t, e, sid="a", kind="", cwd="C:\\w\\proj": dict(t=float(t), event=e, session=sid, cwd=cwd, kind=kind)
    S.apply(ev(100, "SessionStart"))
    st = lambda at, sid="a": [(r["state"], r["since"]) for r in S.rows(at) if r["sid"] == sid]
    check("start is idle", st(101), [("idle", 100.0)])
    S.apply(ev(110, "UserPromptSubmit"))
    S.apply(ev(115, "PreToolUse", kind="Bash"))
    check("working since the first working event", st(120), [("working", 110.0)])
    check("working times out to idle? after 5 minutes without events", (st(115 + 300)[0][0], st(115 + 301)), ("working",
        [("idle?", 115.0)]))
    S.apply(ev(200, "Notification", kind="permission_prompt"))
    check("permission prompt is waiting", st(210), [("waiting", 200.0)])
    S.apply(ev(205, "PostToolUse"))
    check("a tool finishing means working again", st(206), [("working", 205.0)])
    S.apply(ev(300, "Stop"))
    check("stop is done", st(310), [("done", 300.0)])
    S.apply(ev(330, "Notification", kind="idle_prompt"))
    check("idle prompt after done stays done", st(340), [("done", 300.0)])
    check("done times out to idle after 15 minutes", (st(300 + DONE_TTL)[0][0], st(300 + DONE_TTL + 1)), ("done", [("idle",
        1200.0)]))
    S.apply(ev(400, "Notification", kind="elicitation_dialog"))
    check("elicitation is waiting", st(410)[0][0], "waiting")
    check("waiting lasts an hour then idle?", (st(400 + WAIT_TTL)[0][0], st(400 + WAIT_TTL + 1)[0][0]), ("waiting", "idle?"))
    S.apply(ev(500, "Notification", kind="auth_success"))
    check("unrelated notification changes nothing", st(510), [("waiting", 400.0)])
    check("same-state event keeps the since time", (S.apply(ev(520, "Notification", kind="permission_prompt")), st(530))[1],
        [("waiting", 400.0)])
    check("silent for 6 hours: dropped", (len(S.rows(520 + DROP_TTL)), len(S.rows(521 + DROP_TTL))), (1, 0))
    S.apply(ev(600, "SessionEnd"))
    check("session end removes it", S.rows(610), [])
    S.apply(ev(590, "PreToolUse"))
    check("late older event does not bring it back", S.rows(610), [])
    S.apply(ev(700, "UserPromptSubmit"))
    check("a newer event does", len(S.rows(710)), 1)
    S2 = Sessions()
    for e in (ev(10, "Stop", "d"), ev(11, "Notification", "w", kind="permission_prompt"), ev(12, "UserPromptSubmit", "k"),
              ev(13, "SessionStart", "i")):
        S2.apply(e)
    check("urgency order: waiting, working, done, idle", [r["state"] for r in S2.rows(20)], ["waiting", "working", "done",
        "idle"])
    S2.apply(dict(t=21.0, event="Notification", session="n", cwd="", kind=""))
    check("a session first seen in a notification", [r["state"] for r in S2.rows(22)][0], "waiting")
    # inference without hooks
    S3 = Sessions()
    S3.infer({"f": (1000.0, "PROJ"), "g": (900.0, "OTHER")}, 1003.0)
    check("files: recent write is working, older is idle", [(r["sid"], r["state"], r["src"]) for r in S3.rows(1003.0)],
          [("f", "working", "file"), ("g", "idle", "file")])
    S3.infer({"f": (1000.0, "PROJ"), "g": (900.0, "OTHER")}, 1010.0)
    check("files: after 6 s untouched it is idle, since the last write", [(r["state"],
        r["since"]) for r in S3.rows(1010.0) if r["sid"] == "f"], [("idle", 1000.0)])
    S3.hook["f"] = dict(state="done", since=1005.0, last=1005.0, proj="PROJ")
    check("hook state wins over the file guess", [r["state"] for r in S3.rows(1011.0) if r["sid"] == "f"], ["done"])
    S3.hook.clear()
    S3.gone["g"] = 2000.0
    check("ended sessions are not revived by their old log", [r["sid"] for r in S3.rows(2001.0)], ["f"])
    S3.infer({}, 3000.0)
    check("files gone: guesses gone", S3.rows(3000.0), [])
    # --- the app with hooks and files, and beeps
    beeps = []
    papp = mk(os.path.join(tmp, "nohome"), beeper=lambda *t: beeps.append(t))
    papp.dir = data
    write_ev = lambda *evs: open(status, "a").write("".join(json.dumps(e) + "\n" for e in evs))
    E = lambda t, e, sid, kind="": {"t": t, "event": e, "session": sid, "cwd": "C:\\w\\" + sid, "kind": kind}
    now[0] = T0
    write_ev(E(T0 - 10, "Notification", "old", "permission_prompt"), E(T0 - 9, "Stop", "oldd"))
    papp.scan_status()
    check("first reading learns states and does not beep", (beeps, [r["state"] for r in papp.rows][:2]), ([], ["waiting",
        "done"]))
    papp.scan_status()
    check("no beep when nothing changed", beeps, [])
    now[0] = T0 + 5
    write_ev(E(T0 + 4, "Notification", "n1", "permission_prompt"))
    papp.scan_status(); papp.scan_status()
    check("a session starting to wait beeps (double) exactly once", beeps, [TONE_WAIT])
    now[0] = T0 + 8
    write_ev(E(T0 + 7, "Stop", "n1"))
    papp.scan_status(); papp.scan_status()
    check("done beeps once (one tone)", beeps, [TONE_WAIT, TONE_DONE])
    write_ev(E(T0 + 9, "Stop", "n1"), E(T0 + 9.5, "SubagentStop", "n1"))
    now[0] = T0 + 10
    papp.scan_status()
    check("more done events while done: no beep", len(beeps), 2)
    write_ev(E(T0 + 11, "UserPromptSubmit", "n1"), E(T0 + 12, "Stop", "n1"))
    now[0] = T0 + 13
    papp.scan_status()
    check("working then done again: beeps again", len(beeps), 3)
    papp.opt["beep"] = False
    write_ev(E(T0 + 14, "Notification", "n2", "idle_prompt"))
    now[0] = T0 + 15
    papp.scan_status()
    check("beep option off: silent", len(beeps), 3)
    check("hooks counted", (papp.hooks_active(now[0]), papp.n_events >= 6, papp.snapshot()["hooks"]), (True, True, True))
    now[0] = T0 + 2 * 86400
    check("hooks quiet for a day: NO HOOKS", papp.snapshot()["hooks"], False)
    papp.scan_status()
    check("sessions silent for 6 hours disappear", papp.rows, [])
    # fallback mode through the real file scan
    fapp = mk()
    fapp.dir = os.path.join(tmp, "empty")
    now[0] = T0
    put(f1, line(T0 - 2, "z1", "z2"))
    os.utime(f1, (T0 - 2, T0 - 2))
    os.utime(f2, (T0 - 4000, T0 - 4000))
    fapp.scan_usage()
    fapp.scan_status()
    sn = fapp.snapshot()
    check("no hooks: sessions guessed from file times", (sn["hooks"], {x["sid"]: (x["state"], x["src"]) for x in fapp.rows}),
          (False, {"s1": ("working", "file"), "s2": ("idle", "file"), "k": ("working", "file")}))
    check("project name comes from the log", sn["sessions"][0][0], "PROJ")
    # --- keys
    check("INS chords name keys of the app", all(v is None or v in KEYS.values() for v in INS_KEYS.values()), True)
    k = demo_app("hooks")
    n0 = k.view
    for _ in range(5):
        k.on_key("F9")
    check("INS wraps around the five views", k.view, n0)
    k.view = V_SESSIONS
    first = k.sel_index()
    k.on_key("F10")
    check("next session", k.sel_index(), 1)
    sid = k.sel_sid
    k.on_key("F11"); k.on_key("F11")
    check("previous session wraps", k.sel_index(), len(k.rows) - 1)
    k.sel_sid = sid
    k.on_key("F8")
    check("enter opens the detail", k.snapshot()["detail"], True)
    k.on_key("F8")
    check("enter again goes back", k.snapshot()["detail"], False)
    k.on_key("F8"); k.on_key("F9")
    check("next view leaves the detail", (k.detail, k.view), (False, V_SETUP))
    k.on_key("F10"); k.on_key("F10"); k.on_key("F10")
    check("setup pages wrap", k.page, 0)
    k.view = V_WEEK
    k.on_key("F11")
    check("week: previous day", k.wsel, 5)
    k.view = V_USAGE
    k.on_key("F8")
    check("enter from another view opens the sessions", k.view, V_SESSIONS)
    k.rows, k.detail = [], False
    k.on_key("F8")
    check("no sessions: no detail", k.snapshot()["detail"], False)
    # --- screens: every view and state renders inside the safe area, hints fit
    def drawn(s):
        cv = render(s)
        for y in range(H_):
            for x in list(range(0, X0)) + list(range(X1 + 1, W)):
                i = (y * W + x) * 3
                if cv.px[i] or cv.px[i + 1] or cv.px[i + 2]:
                    return False
        return True
    H_ = 86
    for kind, budget, cost in (("hooks", 0, False), ("hooks", 800, True), ("hooks", 300, False), ("nohooks", 0, False)):
        for view in range(5):
            for extra in range(3):
                a = demo_app(kind, budget, cost)
                a.view, a.wsel, a.page, a.mscope = view, extra * 3, extra, extra % 2
                if view == V_SESSIONS and extra == 1 and a.rows:
                    a.sel_sid = a.rows[-1]["sid"]
                    a.detail = True
                for hint in (0, 1, 2):
                    a.hint_until = T0 + (0, 10, 1)[hint]
                    s = a.snapshot()
                    check("renders %s view %d %d hint %d" % (kind, view, extra, hint), drawn(s), True)
                    if hint:
                        check("hint %s fits the width" % hint_for(s), smooth_width(hint_for(s), 7) <= R - L + 1, True)
    for st_ in STATE_WORD:
        a = demo_app("hooks")
        a.rows = [dict(sid="x", proj="A VERY LONG PROJECT NAME HERE", state=st_, since=T0 - 7000, src="hook")]
        for det in (False, True):
            a.view, a.detail = V_SESSIONS, det
            check("state %s renders (detail %s)" % (st_, det), drawn(a.snapshot()), True)
    a = demo_app("hooks")
    a.rows = [dict(sid="s%d" % i, proj="P%d" % i, state="idle", since=T0, src="hook") for i in range(9)]
    a.view, a.sel_sid = V_SESSIONS, "s8"
    check("long list scrolls with the selection", drawn(a.snapshot()), True)
    empty = App(now=lambda: T0, persist=False, data_dir=os.path.join(tmp, "none"), home=os.path.join(tmp, "nohome"), env={})
    empty.scan_usage(); empty.scan_status()
    for view in range(5):
        empty.view = view
        s = empty.snapshot()
        check("no logs, view %d renders" % view, drawn(s), True)
    check("no logs: says so and names the folder", (s["nolog"], s["logpath"]), (True, "../NOHOME/.CLAUDE/PROJECTS"))
    fresh = App(now=lambda: T0, persist=False)
    check("before the first read", (fresh.snapshot()["loaded"], drawn(fresh.snapshot())), (False, True))
    a = demo_app("hooks")
    check("snapshot is plain and stable", a.snapshot() == a.snapshot(), True)
    a.opt.update(block_budget=99999, every=7)
    check("options are clamped", (a.options()["block_budget"], a.options()["every"]), (5000, 10))
    shutil.rmtree(tmp, ignore_errors=True)
    for _, sn in previews():
        render(sn)
    print("claudemon sim:", "ok" if ok else "FAILED")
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
