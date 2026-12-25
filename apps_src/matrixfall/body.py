"""ROG AZOTH II code rain: columns of glyphs falling down the screen.

Trails of pixel glyphs with bright heads, in five palettes and three glyph styles. Every half minute a short word of
your own surfaces out of the rain, letter by letter.
Keys (chords only, normal typing is untouched):
  INS+Right next colour   INS+Left next glyph style   INS+Esc quit
Everything is drawn on the PC; no network.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}          # chord-only codes: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS+RIGHT": "F13", "INS+LEFT": "F14", "INS": None, "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None, "INS+UP": None, "INS+DOWN": None}
# name, background, head, bright, mid, dim
PALETTES = (("GREEN", (0, 6, 2), (222, 255, 228), (64, 255, 112), (0, 170, 60), (0, 62, 26)),
            ("AMBER", (8, 4, 0), (255, 244, 214), (255, 184, 36), (188, 110, 0), (70, 38, 0)),
            ("ICE", (0, 5, 14), (236, 250, 255), (90, 214, 255), (20, 120, 210), (8, 46, 96)),
            ("SAKURA", (12, 2, 10), (255, 240, 248), (255, 112, 176), (196, 48, 128), (84, 18, 60)),
            ("SPECTRUM", (3, 3, 8), (255, 255, 255), None, None, None))
HUES = ((255, 70, 90), (255, 150, 40), (255, 220, 50), (70, 230, 110), (50, 220, 230), (70, 130, 255), (180, 100, 255))
STYLES = ("KANA", "BIG", "BINARY")
SPEEDS = {"slow": 0.6, "normal": 1.0, "fast": 1.5}
CYCLE, SHOW_FROM, SHOW_TO = 30, 14, 27      # seconds: how often the word surfaces, and when
SHAPES = (                                  # 5x7 marks in the spirit of half-width kana (made up for this app)
    "#####|....#|...#.|..#..|..#..|.#...|#....", "....#|...#.|..##.|.#.#.|#..#.|...#.|...#.",
    "..#..|#####|#...#|....#|....#|...#.|..#..", "#####|..#..|..#..|..#..|..#..|..#..|#####",
    "...#.|#####|...#.|..##.|.#.#.|#..#.|..##.", ".#...|.####|#...#|...#.|..#..|.#...|#....",
    ".#...|.####|#..#.|...#.|...#.|..#..|.#...", "#####|....#|....#|....#|....#|....#|#####",
    ".#.#.|#####|.#.#.|...#.|...#.|..#..|.#...", "##...|....#|##..#|....#|...#.|..#..|##...",
    "#####|....#|...#.|..#..|.#.#.|#...#|.....", ".#...|#####|.#..#|.#.#.|.#...|.#...|..###",
    "#...#|#...#|.#..#|....#|...#.|..#..|.#...", ".###.|.....|#####|..#..|..#..|.#...|#....",
    "#....|#....|#....|##...|#.#..|#..#.|#....", "..#..|..#..|#####|..#..|..#..|.#...|#....",
    ".....|.###.|.....|.....|.....|#####|.....", "#####|....#|.#.#.|..#..|.#.#.|#...#|.....",
    "..#..|#####|...#.|..#..|.###.|#.#.#|..#..", "...#.|...#.|..#..|..#..|.#...|#....|.....",
    "#....|#...#|#..#.|###..|#....|#....|.####", "#.#.#|#.#.#|....#|....#|...#.|..#..|.#...",
    "..#..|.#.#.|#...#|..#..|#####|..#..|..#..", "#####|...#.|..#..|.#...|###..|..#..|..###")


def _dots(rows):
    return tuple((x, y) for y, row in enumerate(rows) for x, c in enumerate(row) if c in "#1")


def _font_rows(ch):
    bits = FONT[ch]
    return [bits[i:i + 5] for i in range(0, 35, 5)]


GLYPH_SETS = {"KANA": tuple(_dots(s.split("|")) for s in SHAPES) + tuple(_dots(_font_rows(d)) for d in "0257"),
              "BINARY": (_dots(_font_rows("0")), _dots(_font_rows("1")))}
GLYPH_SETS["BIG"] = GLYPH_SETS["KANA"]


def clean_message(text):
    """The word to surface: upper-case letters, digits and simple punctuation, at most 19 characters."""
    out = "".join(c for c in str(text).upper() if c in FONT or c == " ")
    return " ".join(out.split())[:19]


def _put(cv, dots, x, y, color, sc):
    """One glyph, written straight into the picture (the canvas's own calls are too slow for hundreds of them)."""
    px = cv.px
    run = bytes((color[2], color[1], color[0])) * sc
    for dx, dy in dots:
        gx, gy = x + dx * sc, y + dy * sc
        if X0 <= gx <= X1 + 1 - sc:
            for yy in range(max(0, gy), min(H, gy + sc)):
                i = (yy * W + gx) * 3
                px[i:i + 3 * sc] = run


def _shades(pal, column):
    """(head, bright, mid, dim) of a column in a palette."""
    head, bright, mid, dim = pal[2:]
    if bright is None:
        bright = HUES[column % len(HUES)]
        mid, dim = viz_mix(BLACK, bright, 0.66), viz_mix(BLACK, bright, 0.28)
    return head, bright, mid, dim


def _rain(cv, t, pal, style):
    sc = 2 if style == "BIG" else 1
    cw, ch = 6 * sc, 8 * sc + (1 if sc == 2 else 0)
    cols, rows = VIZ_W // cw, H // ch + 2
    left = X0 + (VIZ_W - cols * cw + sc) // 2
    glyphs = GLYPH_SETS[style]
    n = len(glyphs)
    for c in range(cols):
        head, bright, mid, dim = _shades(pal, c)
        cells = {}
        for drop in range(2):
            key = c * 7 + drop * 101 + sc
            length = 3 + int(viz_rand(key, 2) * (7 if sc == 1 else 3))
            period = rows + length + int(viz_rand(key, 3) * rows)
            speed = (1.1 + 1.9 * viz_rand(key, 4)) / (1.0 if sc == 1 else 1.6)
            front = int(t * speed + viz_rand(key, 5) * period) % period
            for k in range(length):
                row = front - k
                if 0 <= row < rows:
                    f = k / float(length)
                    col = head if k == 0 else bright if k == 1 else viz_mix(mid, dim, f * 1.5 - 0.25)
                    if k < cells.get(row, (99,))[0]:
                        cells[row] = (k, col)
        for row in range(rows):
            entry = cells.get(row)
            seed = c * 41 + row * 13
            if entry is None:
                if viz_rand(seed, 9) > 0.16:
                    continue
                entry = (9, viz_mix(pal[1], dim, 0.6))            # a faint glyph left behind
            turn = int(t) if entry[0] == 0 else int((t + viz_rand(seed, 6) * 9) / 4)
            g = glyphs[int(viz_rand(seed + turn * 577, 7) * n)]
            x, y = left + c * cw, row * ch - 2
            if entry[0] == 0:                                     # the head glows
                cv.rrect(x - 1, y - 1, 5 * sc + 2, 7 * sc + 2, 2, bright, 0.22)
            _put(cv, g, x, y, entry[1], sc)


def _word(cv, t, pal, message):
    """The word surfacing: a dark band opens, every place flickers through glyphs and then locks to its letter."""
    at = t % CYCLE
    if not message or not SHOW_FROM <= at < SHOW_TO:
        return
    sc = 2 if len(message) * 12 - 2 <= VIZ_W - 6 else 1
    width = len(message) * 6 * sc - sc
    x0, y = CX - width // 2, 43 - 7 * sc // 2
    half = 7 * sc // 2 + 5
    rows = range(43 - half, 43 + half)
    viz_shade(cv, 0.16, rows)
    head, bright, mid, dim = _shades(pal, 0)
    cv.rect(X0, rows[0] - 1, VIZ_W, 1, mid)
    cv.rect(X0, rows[-1] + 1, VIZ_W, 1, mid)
    step = 6.0 / max(1, len(message))                             # all letters are there after about 6 seconds
    for i, letter in enumerate(message):
        if letter == " ":
            continue
        if pal[3] is None:
            head, bright, mid, dim = _shades(pal, i)
        x = x0 + i * 6 * sc
        if at >= SHOW_FROM + 1 + i * step:
            dots = _dots(_font_rows(letter))
            _put(cv, dots, x + 1, y + 1, mid, sc)
            _put(cv, dots, x, y, head if pal[3] is not None else viz_mix(bright, head, 0.35), sc)
        else:
            g = GLYPH_SETS["KANA"]
            _put(cv, g[int(viz_rand(i * 19 + int(t * 2), 12) * len(g))], x, y, mid, sc)


def render(s):
    cv = Canvas()
    pal = PALETTES[s["palette"]]
    t = s["t"]
    cv.rect(X0, 0, VIZ_W, H, pal[1])
    _rain(cv, t * SPEEDS[s["speed"]], pal, STYLES[s["style"]])
    _word(cv, t, pal, s["message"])
    if s["cap"]:
        name = pal[0] + " - " + STYLES[s["style"]]
        w = text_width(name) + 12
        cv.rrect(CX - w // 2, 72, w, 11, 4, BLACK, 0.92)
        ctext(cv, name, 74, 1, _shades(pal, 3)[1])
    viz_clip(cv)
    return cv


class App:
    def __init__(self, now=time.time, persist=True):
        self.now, self.persist = now, persist
        d = {"palette": 0, "style": 0}
        st = load_settings(d) if persist else d
        self.palette, self.style = st["palette"] % len(PALETTES), st["style"] % len(STYLES)
        self.cap_until = now() + 5
        self.message, self.speed, self.opt_at = "AZOTH", "normal", 0.0
        self._options()

    def _options(self):
        if self.persist:
            o = load_options({"message": "AZOTH", "speed": "normal"})
            self.message = clean_message(o["message"])
            self.speed = o["speed"] if o["speed"] in SPEEDS else "normal"

    def start(self):
        pass

    def stop(self):
        pass

    def on_key(self, key):
        if key == "F13":
            self.palette = (self.palette + 1) % len(PALETTES)
        elif key == "F14":
            self.style = (self.style + 1) % len(STYLES)
        else:
            return
        self.cap_until = self.now() + 4
        if self.persist:
            save_settings({"palette": self.palette, "style": self.style})

    def snapshot(self):
        now = self.now()
        if now >= self.opt_at:
            self.opt_at = now + 3
            self._options()
        return {"t": int(now) % 86400, "palette": self.palette, "style": self.style, "speed": self.speed,
                "message": self.message, "cap": now < self.cap_until}


def _snap(palette, style, t, cap=False, message="AZOTH", speed="normal"):
    return {"t": t, "palette": palette, "style": style, "speed": speed, "message": message, "cap": cap}


def previews():
    return [("1_green.png", _snap(0, 0, 8)), ("2_amber_big.png", _snap(1, 1, 5)), ("3_word.png", _snap(4, 0, 23))]


def demo():
    frames = [_snap(0, 0, 3 + i, cap=i < 2) for i in range(7)]
    frames += [_snap(0, 0, SHOW_FROM + i) for i in (0, 2, 4, 5, 6, 8, 10)]
    frames += [_snap(1, 1, 4 + i, cap=i < 2) for i in range(6)]
    frames += [_snap(2, 2, 5 + i, cap=i < 2) for i in range(4)]
    frames += [_snap(3, 0, 7 + i, cap=i < 2) for i in range(4)]
    frames += [_snap(4, 0, 9 + i, cap=i < 2) for i in range(4)]
    return frames


def sim():
    ok = True

    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, got, want)

    check("keys", sorted(KEYS), [0x7C, 0x7D])
    check("quit key", QUIT_KEY, False)
    check("glyphs", all(len(s.split("|")) == 7 and all(len(r) == 5 for r in s.split("|")) for s in SHAPES), True)
    check("message", clean_message("  hello,   world! \u00e9 <3 this is far too long"), "HELLO, WORLD! <3 TH")
    check("no message", clean_message("\u96e8"), "")
    clock = [100.0]
    a = App(now=lambda: clock[0], persist=False)
    check("start", (a.palette, a.style, a.message, a.snapshot()["cap"]), (0, 0, "AZOTH", True))
    for _ in range(len(PALETTES)):
        a.on_key("F13")
    check("palettes wrap", a.palette, 0)
    a.on_key("F14")
    a.on_key("F13")
    check("style and colour", (a.palette, a.style), (1, 1))
    a.on_key("F9")
    check("other key ignored", (a.palette, a.style), (1, 1))
    clock[0] += 8
    check("caption hides", a.snapshot()["cap"], False)
    slow = 0.0
    for palette in range(len(PALETTES)):
        for style in range(len(STYLES)):
            for t, msg in ((0, "AZOTH"), (19, "AZOTH"), (26, "A LONGER MESSAGE 12"), (86399, "")):
                t0 = time.perf_counter()
                cv = render(_snap(palette, style, t, t == 0, msg))
                slow = max(slow, time.perf_counter() - t0)
                black = all(not any(cv.px[y * W * 3:(y * W + X0) * 3]) and
                            not any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3]) for y in range(H))
                check("safe area %d %d %d" % (palette, style, t), black, True)
    check("render time", slow < 0.5, True)
    print("matrixfall sim: %s (slowest frame %d ms)" % ("ok" if ok else "FAIL", slow * 1000))
    return ok
