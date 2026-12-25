"""ROG AZOTH II Departure Board Clock.

An airport split-flap board that tells the time: a row of large tiles for hours and minutes with the seconds beside
them, a row for the date and a row that takes turns showing the day of the year, the week, how much of the day and the
year is gone and the days to New Year. A tile that changes flaps through the letters before it stops.
Keys (only these are taken, normal typing is untouched):
  INS+> next line on the bottom row   INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
Everything comes from this PC's clock. It is a clock in the style of a departure board: no flights, no network.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
# uses: viz
KEYS = {0x7C: "F13"}                               # a chord-only name: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                   # F12 stays with the other programs
INS_KEYS = {"INS": None, "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+UP": None, "INS+DOWN": None, "INS+RIGHT": "F13"}

STEP = 0.5                       # one flap position per half second (about one frame)
STAGGER = 0.11                   # each tile starts a little after the one to its left
FLIPS = 4                        # flap positions a tile runs through before it stops
DONE = FLIPS * STEP + 10 * STAGGER + STEP
TURN_S = 15                      # the bottom row moves on by itself
OPT_EVERY = 3.0
DEFAULTS = {"h24": True, "seconds": True}
WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
INFOS = 5
LETTERS = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789%:"
YELLOW, WHITE_INK, GREEN_INK = (255, 204, 40), (238, 238, 232), (110, 232, 140)

def before_in_reel(ch, back):
    """The character `back` positions before ch on its reel (digits have their own reel)."""
    reel = "0123456789" if ch.isdigit() else LETTERS
    return reel[(reel.index(ch) - back) % len(reel)] if ch in reel else ch

def flap_state(old, new, age):
    """(upper half character, lower half character, leaf) of a tile `age` seconds after its text changed.
    leaf is None when the tile is at rest, else how far the falling leaf has come (0..1)."""
    if old == new or age >= FLIPS * STEP:
        return new, new, None
    if age < 0:
        return old, old, None
    k = int(age / STEP)
    here = old if k == 0 else before_in_reel(new, FLIPS - k)
    there = new if k >= FLIPS - 1 else before_in_reel(new, FLIPS - 1 - k)
    return there, here, (age - k * STEP) / STEP

_tiles = {}

def tile_art(ch, w, h, size, ink):
    """A resting tile as a list of pixel rows (canvas byte order), drawn once and kept."""
    key = (ch, w, h, ink)
    art = _tiles.get(key)
    if art is None:
        cv = Canvas()
        cv.rect(0, 0, w, h, (8, 8, 10))
        cv.rrect(0, 0, w, h // 2, 2, (46, 46, 52))
        cv.rrect(0, h // 2, w, h - h // 2, 2, (30, 30, 35))
        cv.rect(0, h // 2 - 2, w, 4, (38, 38, 43))
        if ch != " ":
            gw = smooth_width(ch, size, 0.18)
            draw_smooth(cv, ch, (w - gw) // 2, (h - size) // 2, size, ink, 0.18)
        art = _tiles[key] = [bytes(cv.px[y * W * 3:(y * W + w) * 3]) for y in range(h)]
    return art

def put_row(cv, row, x, y):
    i = (y * W + x) * 3
    cv.px[i:i + len(row)] = row

def draw_tile(cv, x, y, w, h, size, ink, old, new, age):
    up, down, leaf = flap_state(old, new, age)
    top, bottom = tile_art(up, w, h, size, ink), tile_art(down, w, h, size, ink)
    half = h // 2
    for r in range(half):
        put_row(cv, top[r], x, y + r)
    for r in range(half, h):
        put_row(cv, bottom[r], x, y + r)
    if leaf is not None:
        if leaf < 0.5:                                     # the old upper half folding down to the hinge
            src, fh = tile_art(down, w, h, size, ink), max(1, int(half * (1 - 1.4 * leaf)))
            for r in range(fh):
                put_row(cv, src[r * half // fh], x, y + half - fh + r)
            cv.rect(x, y + half - fh, w, 1, (130, 130, 140))
        else:                                              # the new lower half opening under it
            src, fh = tile_art(up, w, h, size, ink), max(1, int(half * (leaf * 1.6 - 0.6)) + 1)
            for r in range(fh):
                put_row(cv, src[half + r * (h - half) // fh], x, y + half + r)
            cv.rect(x, y + half + fh - 1, w, 1, (130, 130, 140))
    big = h > 20
    for xx in range(x, x + w):                             # the hinge: faint where it crosses a small letter
        cv.blend(xx, y + half, (2, 2, 3), 0.85 if big else 0.25)
    axle = (96, 96, 104) if big else (58, 58, 66)          # the two ends of the axle, quiet between small letters
    cv.rect(x, y + half - 1, 1, 3 if big else 2, axle)
    cv.rect(x + w - 1, y + half - 1, 1, 3 if big else 2, axle)

def draw_plane(cv, x, y):
    ink = (22, 18, 6)
    cv.polyline([(x, y + 3.5), (x + 11, y + 3.5)], 2.0, ink)
    viz_poly(cv, [(x + 4, y + 3), (x + 7, y + 3), (x + 4, y - 1.5), (x + 2.6, y - 1.5)], ink)
    viz_poly(cv, [(x + 4, y + 4), (x + 7, y + 4), (x + 4, y + 8.5), (x + 2.6, y + 8.5)], ink)
    viz_poly(cv, [(x, y + 3), (x + 2.5, y + 3), (x + 0.5, y + 0.5), (x - 0.5, y + 0.5)], ink)

def render(s):
    cv = Canvas()
    cv.rect(X0, 0, X1 - X0 + 1, H, (52, 56, 66))
    cv.rect(X0, 0, X1 - X0 + 1, 12, (255, 196, 24))
    cv.rect(X0, 12, X1 - X0 + 1, 1, (14, 14, 18))
    draw_plane(cv, 25, 2)
    draw_smooth(cv, "DEPARTURES", 41, 2, 8, (22, 18, 6), 0.18)
    cv.dot(131.5, 6, 2.6, (22, 18, 6) if s["lamp"] else (176, 130, 10))
    old, new, age = s["time"]
    for k, x in enumerate((24, 42, 68, 86)):
        draw_tile(cv, x, 16, 17, 28, 20, WHITE_INK, old[k], new[k], age - k * STAGGER)
    for yy in (25, 35):
        cv.dot(63.5, yy, 2.0, YELLOW)
    if s["sec"]:
        for k, x in enumerate((111, 124)):
            draw_tile(cv, x, 27, 12, 17, 11, YELLOW, s["sec"][k], s["sec"][k], 0)
    tag = s["ampm"] or ("SEC" if s["sec"] else "")
    if tag:
        ctext(cv, tag, 18, 1, (206, 210, 222), 124)
    for row, y, ink in (("date", 48, YELLOW), ("info", 67, GREEN_INK)):
        old, new, age = s[row]
        for k in range(10):
            draw_tile(cv, 26 + k * 11, y, 10, 16, 9, ink, old[k], new[k], age - k * STAGGER)
    for x in (22, 137):                                    # screws of the frame
        for y in (15, 83):
            cv.dot(x + 0.5, y, 1.2, (150, 154, 166))
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- what the board says
def options(d):
    return {k: d[k] if isinstance(d.get(k), bool) else v for k, v in DEFAULTS.items()}

def time_text(t, h24):
    return ("%02d%02d" % (t.hour, t.minute)) if h24 else ("%2d%02d" % (t.hour % 12 or 12, t.minute))

def date_text(t):
    return ("%s %02d %s" % (WDAYS[t.weekday()], t.day, MONTHS[t.month - 1])).ljust(10)

def info_text(t, which):
    start = datetime.datetime(t.year, 1, 1)
    nxt = datetime.datetime(t.year + 1, 1, 1)
    day = t.timetuple().tm_yday
    if which == 0:
        text = "DAY %d" % day
    elif which == 1:
        text = "WEEK %02d" % t.isocalendar()[1]
    elif which == 2:
        text = "TODAY %d%%" % int((t.hour * 3600 + t.minute * 60 + t.second) / 864.0)
    elif which == 3:
        text = "YEAR %d%%" % int(100 * (t - start).total_seconds() / (nxt - start).total_seconds())
    else:
        left = (nxt.date() - t.date()).days
        text = "%d IN %dD" % (t.year + 1, left)
        if len(text) > 10:                                 # ten tiles: never cut the unit off
            text = "%d: %dD" % (t.year + 1, left)
    return text[:10].center(10)

class Row:
    """One row of tiles: what it showed before, what it shows now and since when."""
    def __init__(self, width):
        self.old = self.new = " " * width
        self.since = -100.0
    def set(self, text, now):
        if text != self.new:
            self.old, self.new, self.since = self.new, text, now
    def state(self, now):
        age = int((now - self.since) / STEP) * STEP
        if age >= DONE:
            return (self.new, self.new, DONE)
        return (self.old, self.new, round(age, 2))

class App:
    def __init__(self, clock=datetime.datetime.now, mono=time.monotonic, persist=True, opts=None):
        self.clock, self.mono, self.persist = clock, mono, persist
        self.fixed = opts
        self.opt = options(opts if opts is not None else (load_options(DEFAULTS) if persist else {}))
        self.next_opt = mono() + OPT_EVERY
        self.rows = {"time": Row(4), "date": Row(10), "info": Row(10)}
        self.info, self.turned = 0, mono()
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        if key == "F13":
            self.info, self.turned = (self.info + 1) % INFOS, self.mono()
    def snapshot(self):
        now = self.mono()
        if self.persist and self.fixed is None and now >= self.next_opt:
            self.opt, self.next_opt = options(load_options(DEFAULTS)), now + OPT_EVERY
        if now - self.turned >= TURN_S:
            self.info, self.turned = (self.info + 1) % INFOS, now
        t = self.clock()
        self.rows["time"].set(time_text(t, self.opt["h24"]), now)
        self.rows["date"].set(date_text(t), now)
        self.rows["info"].set(info_text(t, self.info), now)
        out = {k: r.state(now) for k, r in self.rows.items()}
        secs = self.opt["seconds"]
        out.update(sec="%02d" % t.second if secs else "", lamp=secs and t.second % 2 == 0,
                   ampm="" if self.opt["h24"] else ("AM" if t.hour < 12 else "PM"))
        return out

def sample(clock, info, sec="24", ampm="", age=DONE, old_info=""):
    new_info = info.center(10)
    return dict(time=(clock, clock, DONE), date=("FRI 25 DEC", "FRI 25 DEC", DONE),
                info=(old_info.center(10) if old_info else new_info, new_info, age), sec=sec, ampm=ampm, lamp=True)

def previews():
    return [("1_board.png", sample("1009", "DAY 359")),
            ("2_flipping.png", sample("1800", "2027 IN 7D", "00", "", 2.5, "WEEK 52")),
            ("3_12h.png", sample(" 945", "YEAR 98%", "", "PM"))]

def demo():
    start = datetime.datetime(2026, 12, 25, 17, 59, 56)
    t = [0.0]
    a = App(clock=lambda: start + datetime.timedelta(seconds=t[0]), mono=lambda: t[0], persist=False, opts={})
    a.snapshot()
    for row in a.rows.values():
        row.since = -100.0                                 # open on a board at rest, not on blank tiles
    frames = []
    for i in range(30):
        if i == 13 or i == 21:                             # the last change has come to rest before the loop ends
            a.on_key("F13")
        frames.append(a.snapshot())
        t[0] += STEP
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL", name, "got", got, "want", want)
    D = datetime.datetime
    check("keys are chord only", all(0x7C <= k <= 0x7F for k in KEYS), True)
    check("F12 is left alone", QUIT_KEY, False)
    check("time 24", time_text(D(2026, 12, 25, 0, 5), True), "0005")
    check("time 12", time_text(D(2026, 12, 25, 13, 5), False), " 105")
    check("date", date_text(D(2026, 12, 25)), "FRI 25 DEC")
    noon = D(2026, 12, 25, 12, 0)
    check("info lines", [info_text(noon, i).strip() for i in range(INFOS)],
          ["DAY 359", "WEEK 52", "TODAY 50%", "YEAR 98%", "2027 IN 7D"])
    check("far from new year", info_text(D(2027, 1, 1), 4).strip(), "2028: 365D")
    for k in range(366):                                   # every day of a leap year keeps its unit
        day = D(2028, 1, 1) + datetime.timedelta(days=k)
        text = info_text(day, 4).strip()
        check("days left are whole", (text.endswith("D"), int(text.split()[-1][:-1])), (True, 366 - k))
    check("every info fits", all(len(info_text(D(2028, 12, 31, 23, 59), i)) == 10 for i in range(INFOS)), True)
    check("reel", (before_in_reel("A", 1), before_in_reel("0", 2), before_in_reel("B", 0)), (" ", "8", "B"))
    check("starts from the old one", flap_state("1", "8", 0.0)[1], "1")
    check("runs the reel", flap_state("1", "8", 0.5)[1], "5")
    check("stops at the new one", flap_state("1", "8", FLIPS * STEP), ("8", "8", None))
    check("not yet started", flap_state("A", "C", -0.2), ("A", "A", None))
    check("unchanged tiles rest", flap_state("A", "A", 0.3), ("A", "A", None))
    now, t = [D(2026, 12, 25, 10, 0, 30)], [0.0]
    a = App(clock=lambda: now[0], mono=lambda: t[0], persist=False, opts={})
    check("boots from blank", a.snapshot()["time"], ("    ", "1000", 0.0))
    t[0] = 20.0
    a.turned = 20.0
    s = a.snapshot()
    a.snapshot()
    t[0] = 30.0
    check("settled", a.snapshot()["time"], ("1000", "1000", DONE))
    a.on_key("F13")
    check("next info", a.snapshot()["info"][1].strip(), "WEEK 52")
    t[0] = 30.0 + TURN_S
    check("turns by itself", a.snapshot()["info"][1].strip(), "TODAY 41%")
    b = App(clock=lambda: D(2026, 1, 1, 13, 0), mono=lambda: 0.0, persist=False, opts={"h24": False, "seconds": False})
    s = b.snapshot()
    check("options", (s["sec"], s["ampm"], s["time"][1]), ("", "PM", " 100"))
    black = bytes(3)
    for _, snap in previews() + [("", f) for f in demo()]:
        cv = render(snap)
        side = [cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)]
        check("side strips stay black", all(p == black for p in side), True)
    frames = demo()
    for f in frames:
        render(f)
    t0 = time.perf_counter()
    for f in frames:
        render(f)
    check("renders quickly", (time.perf_counter() - t0) / len(frames) < 0.06, True)
    print("splitflap sim:", "ok" if ok else "FAIL")
    return ok
