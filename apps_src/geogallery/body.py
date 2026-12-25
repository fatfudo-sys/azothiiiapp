"""ROG AZOTH II Geometry Gallery.

Generative geometric compositions in the spirit of modern grid painting, made on this PC from a number: three kinds
(split grid, shape tiles, nested squares) in five palettes. A new one is hung every few minutes; its blocks grow in one
after another over a few seconds and then the picture holds still. Nothing is downloaded and no real painting is copied.
Keys (only these are taken, normal typing is untouched):
  INS+> next composition   INS+< the one before   INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}                  # chord-only names: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                   # F12 stays with the other programs
INS_KEYS = {"INS": None, "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+UP": None, "INS+DOWN": None, "INS+RIGHT": "F13", "INS+LEFT": "F14"}

REVEAL_S = 7                                       # seconds a new composition takes to grow in
OPT_EVERY = 3.0
DEFAULTS = {"every": 5, "display": "frame", "palette": "auto"}
STYLES = ("grid", "tiles", "nest")
# name -> (paper, ink, four colours). The paper is kept a little dim: a picture stays up for minutes on an OLED panel.
PALETTES = {
    "primary": ((222, 216, 200), (18, 18, 22), ((208, 48, 38), (30, 78, 164), (236, 184, 36), (58, 58, 62))),
    "dusk": ((52, 40, 76), (16, 10, 28), ((236, 104, 84), (246, 178, 68), (140, 72, 160), (58, 150, 152))),
    "sage": ((206, 200, 178), (44, 52, 40), ((100, 126, 80), (184, 100, 62), (210, 158, 66), (72, 102, 118))),
    "night": ((22, 28, 48), (3, 5, 12), ((56, 190, 206), (212, 66, 136), (238, 216, 82), (74, 84, 196))),
    "sea": ((216, 226, 224), (14, 40, 58), ((16, 108, 130), (232, 112, 72), (108, 188, 180), (28, 58, 108))),
}
ORDER = ("primary", "dusk", "sage", "night", "sea")
# where a picture goes: (x, y, w, h)
FULL = (X0, 0, X1 - X0 + 1, H)
HUNG = (28, 5, 104, 66)

# ---------------------------------------------------------------- compositions
class Dice:
    """Repeatable choices for one composition: viz_rand in a row, so the same number always paints the same picture."""
    def __init__(self, seed):
        self.seed, self.i = seed, 0
    def f(self):
        self.i += 1
        return viz_rand(self.i, self.seed)
    def n(self, k):
        return int(self.f() * k)
    def pick(self, seq):
        return seq[self.n(len(seq))]

def split_cells(d, x, y, w, h, depth=0):
    """Cut a rectangle again and again; the pieces stay big enough to be seen on the keyboard."""
    wide, tall = w >= 36, h >= 30
    if depth >= 4 or not (wide or tall) or (depth >= 2 and d.f() < 0.22):
        return [(x, y, w, h)]
    across = wide and (not tall or w * d.f() > h * 0.5)
    if across:
        cut = int(w * (0.3 + 0.4 * d.f()))
        return split_cells(d, x, y, cut, h, depth + 1) + split_cells(d, x + cut, y, w - cut, h, depth + 1)
    cut = int(h * (0.3 + 0.4 * d.f()))
    return split_cells(d, x, y, w, cut, depth + 1) + split_cells(d, x, y + cut, w, h - cut, depth + 1)

def composition(seed, palette, box):
    """(style, palette name, [cells]) of composition number `seed`, fitted into box. A cell is
    (x, y, w, h, kind, turn, ground colour, figure colour)."""
    d = Dice(seed)
    style = STYLES[(seed + d.n(2)) % len(STYLES)]
    name = palette if palette in PALETTES else ORDER[(seed * 3 + d.n(2)) % len(ORDER)]
    paper, ink, cols = PALETTES[name]
    bx, by, bw, bh = box
    cells = []
    if style == "grid":
        rects = split_cells(d, bx, by, bw, bh)
        big = sorted(range(len(rects)), key=lambda i: -rects[i][2] * rects[i][3])
        tinted = {}
        order = sorted(range(len(rects)), key=lambda i: d.f())
        for k, i in enumerate(order[:max(3, len(rects) // 2)]):
            tinted[i] = cols[k % 3] if d.f() < 0.85 else cols[3]
        tinted[big[1 + d.n(2) if len(big) > 2 else 0]] = cols[d.n(3)]      # one large field always has a colour
        for i, (x, y, w, h) in enumerate(rects):
            cells.append((x, y, w, h, "block", 0, tinted.get(i, paper), ink))
    elif style == "tiles":
        nx, ny = d.pick(((4, 3), (4, 3), (3, 2), (5, 4)))
        grounds = (paper, paper, paper, ink) + cols
        for j in range(ny):
            for i in range(nx):
                x, y = bx + bw * i // nx, by + bh * j // ny
                w, h = bx + bw * (i + 1) // nx - x, by + bh * (j + 1) // ny - y
                ground = d.pick(grounds)
                figure = d.pick([c for c in cols + (paper,) if c != ground])
                kind = d.pick(("quarter", "quarter", "quarter", "half", "half", "tri", "disc", "block"))
                cells.append((x, y, w, h, kind, d.n(4), ground, figure))
    else:
        nx, ny = d.pick(((3, 2), (3, 2), (2, 1), (4, 3)))
        for j in range(ny):
            for i in range(nx):
                x, y = bx + bw * i // nx, by + bh * j // ny
                w, h = bx + bw * (i + 1) // nx - x, by + bh * (j + 1) // ny - y
                a = d.n(4)
                b = (a + 1 + d.n(3)) % 4
                cells.append((x, y, w, h, "nest", d.n(4), cols[a], paper if d.f() < 0.45 else cols[b]))
    return style, name, cells

def span(cv, y, xa, xb, c):
    """One row of a shape from xa to xb (fractions), the two end pixels only partly covered."""
    if xb <= xa:
        return
    ia, ib = int(math.ceil(xa)), int(math.floor(xb))
    if ia > ib:
        cv.blend(ib, y, c, xb - xa)
        return
    cv.rect(ia, y, ib - ia, 1, c)
    if ia > xa:
        cv.blend(ia - 1, y, c, ia - xa)
    if xb > ib:
        cv.blend(ib, y, c, xb - ib)

def draw_cell(cv, cell, gap_x, gap_y):
    """One cell, gap_x / gap_y pixels of ink left at its right / bottom edge (the lines of the grid)."""
    x, y, w, h, kind, turn, ground, figure = cell
    w, h = w - gap_x, h - gap_y
    if w <= 0 or h <= 0:
        return
    cv.rect(x, y, w, h, ground)
    if kind == "quarter":                                  # a quarter disc around one corner
        for r in range(h):
            v = (r + 0.5) / h
            v = 1 - v if turn >= 2 else v                  # turns 2 and 3 sit on the lower corners
            reach = w * math.sqrt(max(0.0, 1 - v * v))
            if turn in (0, 3):
                span(cv, y + r, x, x + reach, figure)
            else:
                span(cv, y + r, x + w - reach, x + w, figure)
    elif kind == "half":                                   # a half disc standing on one side
        for r in range(h):
            v = (r + 0.5) / h
            if turn < 2:                                   # flat side at the top or the bottom
                u = v if turn == 0 else 1 - v
                reach = w / 2.0 * math.sqrt(max(0.0, 1 - u * u))
                span(cv, y + r, x + w / 2.0 - reach, x + w / 2.0 + reach, figure)
            else:
                u = 2 * v - 1
                reach = w * math.sqrt(max(0.0, 1 - u * u))
                if turn == 2:
                    span(cv, y + r, x, x + reach, figure)
                else:
                    span(cv, y + r, x + w - reach, x + w, figure)
    elif kind == "tri":
        for r in range(h):
            v = (r + 0.5) / h
            reach = w * (v if turn < 2 else 1 - v)
            if turn in (0, 2):
                span(cv, y + r, x, x + reach, figure)
            else:
                span(cv, y + r, x + w - reach, x + w, figure)
    elif kind == "disc":
        rx, ry = w * 0.34, h * 0.34
        rx = ry = min(rx, ry)
        for r in range(int(h / 2.0 - ry), int(h / 2.0 + ry) + 1):
            u = (r + 0.5 - h / 2.0) / ry
            if abs(u) < 1:
                reach = rx * math.sqrt(1 - u * u)
                span(cv, y + r, x + w / 2.0 - reach, x + w / 2.0 + reach, figure)
    elif kind == "nest":                                   # squares inside squares, pushed towards one corner
        sx, sy = ((0.5, 0.5), (0.25, 0.7), (0.75, 0.3), (0.5, 0.82))[turn]
        rings = 3 if min(w, h) >= 24 else 2
        cx, cy, cw, ch = x, y, w, h
        for k in range(rings):
            step = max(4, int(min(w, h) * 0.3 / (rings - 1)) * 2)
            nw, nh = cw - step, ch - step
            if nw < 3 or nh < 3:
                break
            cx, cy, cw, ch = cx + int(step * sx + 0.5), cy + int(step * sy + 0.5), nw, nh
            cv.rect(cx, cy, cw, ch, figure if k % 2 == 0 else ground)

def paint(cv, comp, box, upto=1.0, over=None):
    """Draw a composition into box. upto < 1: only that share of its cells has arrived, each growing from its middle
    on top of `over` (the composition before)."""
    if upto < 1 and over is not None:
        paint(cv, over, box)
    style, name, cells = comp
    paper, ink, _ = PALETTES[name]
    bx, by, bw, bh = box
    gap = 2 if style == "grid" else 0
    n = len(cells)
    order = sorted(range(n), key=lambda i: (cells[i][0] - bx) + (cells[i][1] - by) * 1.3)     # sweeps from top left
    for k, i in enumerate(order):
        p = max(0.0, min(1.0, upto * (n + 1.5) - k)) if upto < 1 else 1.0
        if p <= 0:
            continue
        x, y, w, h = cells[i][:4]
        if p >= 1:
            cv.rect(x, y, w, h, ink)
            # lines only between cells: none along the right and bottom edge, as there is none at the left and top
            draw_cell(cv, cells[i], gap if x + w < bx + bw else 0, gap if y + h < by + bh else 0)
        else:                                              # arriving: a bright rim around the growing block
            gw, gh = max(4, int(w * (0.35 + 0.65 * p))), max(4, int(h * (0.35 + 0.65 * p)))
            gx, gy = x + (w - gw) // 2, y + (h - gh) // 2
            cv.rect(gx - 1, gy - 1, gw + 2, gh + 2, ink)
            cv.rect(gx, gy, gw, gh, cells[i][6] if cells[i][6] != ink else cells[i][7])
            cv.frame(gx, gy, gw, gh, (255, 255, 255))

def draw_wall(cv, box, number, name):
    """The hanging: a dark wall with a soft light from above, a wooden frame with a pale mat, and a small label."""
    bx, by, bw, bh = box
    for y in range(H):
        cv.rect(X0, y, X1 - X0 + 1, 1, viz_ramp(((46, 42, 40), (24, 22, 24), (10, 10, 12)), y / (H - 1.0)))
    cv.rect(bx - 3, by - 2, bw + 10, bh + 9, (6, 5, 6))                        # shadow of the frame
    cv.rect(bx - 5, by - 5, bw + 10, bh + 10, (128, 92, 54))
    cv.rect(bx - 5, by - 5, bw + 10, 1, (196, 156, 104))
    cv.rect(bx - 3, by - 3, bw + 6, bh + 6, (70, 48, 28))
    cv.rect(bx - 2, by - 2, bw + 4, bh + 4, (236, 232, 222))
    cv.rrect(54, 76, 53, 10, 2, (186, 154, 100))
    ctext(cv, "NO. %04d" % number, 78, 1, (30, 20, 8), 81)

def render(s):
    cv = Canvas()
    box = HUNG if s["display"] == "frame" else FULL
    comp = composition(s["seed"], s["palette"], box)
    if s["display"] == "frame":
        draw_wall(cv, box, s["seed"] % 10000, comp[1])
    over = composition(s["prev"], s["palette"], box) if s["step"] < REVEAL_S else None
    paint(cv, comp, box, s["step"] / float(REVEAL_S), over)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- the app
def options(d):
    """The store settings with anything unexpected put back to the default."""
    o = dict(DEFAULTS)
    if d.get("every") in (1, 3, 5, 10, 30, 60):
        o["every"] = int(d["every"])
    if d.get("display") in ("frame", "full"):
        o["display"] = d["display"]
    if d.get("palette") == "auto" or d.get("palette") in PALETTES:
        o["palette"] = d["palette"]
    return o

def kept_offset(n):
    """The saved paging position; it is negative after paging back. A nonsense value starts from zero."""
    return n if -1000000 < n < 1000000 else 0

class App:
    def __init__(self, clock=time.time, mono=time.monotonic, persist=True, opts=None):
        self.clock, self.mono, self.persist = clock, mono, persist
        self.fixed = opts
        self.opt = options(opts if opts is not None else (load_options(DEFAULTS) if persist else {}))
        saved = load_settings({"offset": 0}) if persist else {"offset": 0}
        self.offset = kept_offset(saved["offset"])
        self.next_opt = mono() + OPT_EVERY
        self.seed = self.number()
        self.prev = self.seed - 1
        self.since = mono()
    def start(self): pass
    def stop(self): pass
    def number(self):
        return int(self.clock() // (self.opt["every"] * 60)) + self.offset
    def on_key(self, key):
        if key not in ("F13", "F14"):
            return
        self.offset += 1 if key == "F13" else -1
        if self.persist:
            save_settings({"offset": self.offset})
        self.turn(self.number())
    def turn(self, seed):
        if seed != self.seed:
            self.prev, self.seed, self.since = self.seed, seed, self.mono()
    def snapshot(self):
        now = self.mono()
        if self.persist and self.fixed is None and now >= self.next_opt:
            self.opt, self.next_opt = options(load_options(DEFAULTS)), now + OPT_EVERY
        self.turn(self.number())
        step = max(1, min(REVEAL_S, int(now - self.since) + 1))
        return dict(seed=self.seed, prev=self.prev if step < REVEAL_S else 0, step=step,
                    palette=self.opt["palette"], display=self.opt["display"])

def shot(seed, palette="auto", display="frame", step=REVEAL_S, prev=0):
    return dict(seed=seed, prev=prev, step=step, palette=palette, display=display)

def seed_of(style, start, palette="auto"):
    """The first composition from `start` on that has this style (previews and demos choose their pictures with it)."""
    n = start
    while composition(n, palette, HUNG)[0] != style:
        n += 1
    return n

def previews():
    return [("1_grid.png", shot(seed_of("grid", 210), "primary")),
            ("2_tiles.png", shot(seed_of("tiles", 388), "dusk", "full")),
            ("3_nest.png", shot(seed_of("nest", 512), "sea"))]

def demo():
    t = [0.0]
    start = seed_of("grid", 210, "primary")
    a = App(clock=lambda: start * 300 + t[0], mono=lambda: t[0], persist=False, opts={"every": 5, "palette": "primary"})
    a.since = -100.0
    frames = [a.snapshot(), a.snapshot()]
    for style, first, display, palette in (("tiles", 388, "frame", "dusk"), ("nest", 512, "frame", "sea"),
                                           ("tiles", 1207, "full", "auto")):
        a.opt.update(display=display, palette=palette)
        seed = seed_of(style, first, palette)
        a.offset = seed - int(a.clock() // 300)            # "next composition" until this one
        for _ in range(REVEAL_S + 2 if display == "full" else REVEAL_S + 1):
            frames.append(a.snapshot())
            t[0] += 1.0
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    check("keys are chord only", all(0x7C <= k <= 0x7F for k in KEYS), True)
    check("F12 is left alone", QUIT_KEY, False)
    check("same number, same picture", composition(77, "auto", FULL), composition(77, "auto", FULL))
    seen = set()
    for n in range(300):
        for box in (FULL, HUNG):
            style, name, cells = composition(n, "auto", box)
            seen.add((style, name))
            x, y, w, h = box
            check("cells inside the box", all(cx >= x and cy >= y and cx + cw <= x + w and cy + ch <= y + h
                                               for cx, cy, cw, ch, *_ in cells), True)
            check("cells cover the box", sum(c[2] * c[3] for c in cells), w * h)
    check("every style appears", {s for s, _ in seen}, set(STYLES))
    check("every palette appears", {p for _, p in seen}, set(PALETTES))
    check("chosen palette", composition(5, "sage", FULL)[1], "sage")
    check("paging back is remembered", (kept_offset(-3), kept_offset(8), kept_offset(10 ** 9)), (-3, 8, 0))
    check("bad options", options({"every": 0, "display": "x", "palette": 3}), DEFAULTS)
    check("good options", options({"every": 10, "display": "full", "palette": "night"}),
          {"every": 10, "display": "full", "palette": "night"})
    t = [0.0]
    a = App(clock=lambda: 3000.0 + t[0], mono=lambda: t[0], persist=False)
    first = a.seed
    check("starts growing", a.snapshot()["step"], 1)
    t[0] = 20.0
    s = a.snapshot()
    check("then holds still", (s["step"], s["prev"]), (REVEAL_S, 0))
    t[0] = 25.0
    check("unchanged while it holds", a.snapshot(), s)
    a.on_key("F13")
    check("next", (a.seed, a.prev), (first + 1, first))
    a.on_key("F14")
    check("back", a.seed, first)
    a.on_key("F9")
    check("other names ignored", a.seed, first)
    t[0] = 320.0
    check("a new one after the period", a.snapshot()["seed"], first + 1)
    black = bytes(3)
    for _, snap in previews() + [("", f) for f in demo()]:
        cv = render(snap)
        side = [cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)]
        check("side strips stay black", all(p == black for p in side), True)
    t0 = time.perf_counter()
    for f in demo():
        render(f)
    check("renders quickly", (time.perf_counter() - t0) / 25 < 0.08, True)
    print("geogallery sim:", "ok" if ok else "FAIL")
    return ok
