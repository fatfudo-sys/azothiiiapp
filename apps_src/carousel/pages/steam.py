"""ROG AZOTH II steam players -- how many people are playing your games on Steam right now.

One game at a time: the number of players in game, the change since this page started, a small line of the
polls so far and the lowest and highest count seen. A second view lists all games with their counts.
Keys (only these are swallowed, normal typing is untouched):
  F9 next game   F10 previous game   F11 one game / list   F12 quit
The games are the `games` setting in the save file: a list of [appid, name] pairs (the appid is the number in
the game's store address). Default: Counter-Strike 2 (CS2), Dota 2, PUBG, Apex Legends, Rust, GTA V.
Data: Steam Web API, GetNumberOfCurrentPlayers (public, no key; only the appid is sent). Each game is asked
every five minutes, one request at a time. Not affiliated with Valve.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+DOWN": "F9", "INS+UP": "F10", "INS+RIGHT": "F9", "INS+LEFT": "F10",
            "INS+3": "F11", "INS+ENTER": "F11", "INS+BACKSPACE": None}      # used when it runs on its own
URL = "https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid=%d"
DEFAULT_GAMES = [[730, "CS2"], [570, "Dota 2"], [578080, "PUBG"], [1172470, "Apex Legends"],
                 [252490, "Rust"], [271590, "GTA V"]]
MAX_GAMES, ROWS, KEEP = 18, 6, 40                             # games kept; rows per list page; polls kept per game
POLL_S, RETRY_S, TICK_S, OLD_S = 300, 300, 5, 1800            # per game; after a failure; between requests; marked OLD
SP_H = 28
DRAWABLE = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=()#&_"

def clean_games(raw):
    """The `games` setting -> [(appid, NAME), ...]: bad entries are dropped, the defaults stand in for an empty list."""
    out, seen = [], set()
    for e in raw if isinstance(raw, list) else []:
        if not (isinstance(e, (list, tuple)) and e and isinstance(e[0], int) and not isinstance(e[0], bool)):
            continue
        appid = e[0]
        if not 0 < appid < 2 ** 31 or appid in seen:
            continue
        name = e[1] if len(e) > 1 and isinstance(e[1], str) else ""
        name = " ".join("".join(c for c in name.upper() if c in DRAWABLE).split())[:24]
        seen.add(appid)
        out.append((appid, name or "APP %d" % appid))
        if len(out) == MAX_GAMES:
            break
    return out or clean_games(DEFAULT_GAMES)

def parse_players(j):
    """API answer -> player count. Raises when the answer is not a success with a sensible number."""
    r = j["response"]
    if r.get("result") != 1:
        raise ValueError("result %r" % (r.get("result"),))
    n = r["player_count"]
    if isinstance(n, bool) or not isinstance(n, (int, float, str)):
        raise ValueError("bad count")
    n = int(float(n))
    if n < 0:
        raise ValueError("negative count")
    return n

def fetch(appid):
    return parse_players(http_json(URL % appid))

def add_poll(entry, n, now):
    """A game's record after one more poll: the count, when, the first count, lowest, highest and the last polls."""
    if not entry:
        return dict(count=n, at=now, first=n, lo=n, hi=n, hist=[n])
    return dict(count=n, at=now, first=entry["first"], lo=min(entry["lo"], n), hi=max(entry["hi"], n),
                hist=(entry["hist"] + [n])[-KEEP:])

def pick(now, ats, tried, sel):
    """Which game to ask now: one that is due (never loaded or older than POLL_S) and did not just fail;
    the stalest first, the one on screen before others of the same age. None when nothing is due."""
    due = [i for i in range(len(ats)) if now - ats[i] >= POLL_S and now - tried[i] >= RETRY_S]
    return min(due, key=lambda i: (ats[i], i != sel, i)) if due else None

class Feed:
    """Background thread: one record per game, one request per tick, slower after errors."""
    def __init__(self, games):
        self.games = games
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.data, self.err, self.sel = {}, "", 0
        self.tried = [0.0] * len(games)
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def select(self, i):
        with self.lock:
            self.sel = i
    def _run(self):
        fails = 0
        while True:
            self.wake.clear()
            now = time.time()
            with self.lock:
                ats = [self.data[i]["at"] if i in self.data else 0.0 for i in range(len(self.games))]
                t = pick(now, ats, self.tried, self.sel)
            if t is not None:
                try:
                    n = fetch(self.games[t][0])
                    with self.lock:
                        self.data[t] = add_poll(self.data.get(t), n, time.time()); self.err = ""
                    fails = 0
                except Exception as e:
                    fails += 1
                    with self.lock:
                        self.err = type(e).__name__
                        self.tried[t] = time.time()
            self.wake.wait(min(600, TICK_S * (1 + fails * fails)))
    def get(self):
        with self.lock:
            return {i: dict(d) for i, d in self.data.items()}, self.err

def full(n):
    """465427 -> 465,427"""
    return "{:,}".format(int(n))

def compact(n):
    """465427 -> 465K, 1234567 -> 1.23M: three digits and a unit."""
    n = float(n)
    if n < 1000:
        return str(int(n))
    for div, unit in ((1e3, "K"), (1e6, "M"), (1e9, "B"), (1e12, "T")):
        v = n / div
        if v < 999.5 or unit == "T":
            return ("%.2f" if v < 9.995 else "%.1f" if v < 99.95 else "%.0f") % v + unit

def chart_ys(vals, level):
    """Pixel rows (0 = top) for the counts, and for `level` (the first count) when there is one."""
    if len(vals) < 2:
        return [], None
    lo, hi = (min(vals + [level]), max(vals + [level])) if level is not None else (min(vals), max(vals))
    span = (hi - lo) or 1.0
    f = lambda v: int(round((SP_H - 1) * (1 - (v - lo) / float(span))))
    return [f(v) for v in vals], (f(level) if level is not None else None)

class App:
    def __init__(self, persist=True):
        self.persist = persist
        d = {"sel": 0, "list": False, "games": DEFAULT_GAMES}
        self.s = load_settings(d) if persist else dict(d)
        self.games = clean_games(self.s["games"])
        self.s["sel"] %= len(self.games)
        self.feed = Feed(self.games)
        self.feed.sel = self.s["sel"]
        self.hint_until = time.monotonic() + 8
    def start(self):
        self.feed.start()
    def stop(self): pass
    def on_key(self, key):
        if key in ("F9", "F10"):
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(self.games)
            self.feed.select(self.s["sel"])
        elif key == "F11":
            self.s["list"] = not self.s["list"]
        self.hint_until = time.monotonic() + 5
        if self.persist:
            save_settings(self.s)
    def view(self, data, err, now):
        sel, n = self.s["sel"], len(self.games)
        hint = time.monotonic() < self.hint_until
        if self.s["list"]:
            first = sel // ROWS * ROWS
            rows = [(self.games[i][1], compact(data[i]["count"]) if i in data else "--", i == sel)
                    for i in range(first, min(first + ROWS, n))]
            return dict(list=True, rows=rows, page=sel // ROWS + 1, pages=-(-n // ROWS), hint=hint)
        d = data.get(sel)
        base = dict(list=False, name=self.games[sel][1], pos="%d/%d" % (sel + 1, n), err=err, hint=hint)
        if not d:
            return dict(base, wait=True)
        ys, level = chart_ys(d["hist"], d["first"])
        chg = round((d["count"] - d["first"]) * 100.0 / d["first"], 2) if len(d["hist"]) > 1 and d["first"] > 0 else None
        return dict(base, wait=False, count=full(d["count"]), chg=chg, ys=ys, level=level, lo=compact(d["lo"]),
                    hi=compact(d["hi"]), old=now - d["at"] > OLD_S)
    def snapshot(self):
        data, err = self.feed.get()
        return self.view(data, err, time.time())

ACCENT = SYS_CYAN
def hint(what="LIST"):
    return "%s GAME  %s %s" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS), what)

def trend(chg, unknown):
    """Green for up, red for down, the given gray when the change is not known."""
    return unknown if chg is None else SYS_GREEN if chg >= 0 else SYS_RED

def pct(chg, unit="%"):
    """The change with its sign, -- when it is not known."""
    return "--" if chg is None else "%+.2f" % (chg + 0.0) + unit           # + 0.0 turns a rounded -0.0 into 0.0

def short(s, width, size, weight=0.15):
    """The text cut to at most `width` pixels."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def waiting(cv, err, source, hint):
    """Until the first count arrives: LOADING, or NO DATA with the name of the error ("URLError" -> URL ERROR)."""
    if err:
        words = "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                        for i, c in enumerate(err)).upper()
        lines = wrap_text(words, 19)[:2]
        y = 24 if len(lines) < 2 else 18
        csmooth(cv, "NO DATA", y, 12, SYS_ORANGE, 0.17)
        for i, ln in enumerate(lines):
            csmooth(cv, short(ln, R - L + 1, 7), y + 18 + i * 11, fit_size(ln, R - L + 1, (8, 7)), LABEL2)
        csmooth(cv, "RETRYING", y + 21 + len(lines) * 11, 7, GRAY2)
    else:
        csmooth(cv, "LOADING", 30, 12, LABEL2, 0.17)
        csmooth(cv, source, 50, 7, GRAY2)
    footer(cv, hint)

def big_number(cv, t):
    """The one big number of the page, at the largest size that fits the width."""
    size = fit_size(t, R - L + 1, range(20, 9, -1), 0.17)
    draw_smooth(cv, t, L, 33 - size, size, LABEL, 0.17)

def change_pill(cv, chg, tag, tag_color=LABEL2):
    """Under the number: the change as a rounded tag (black on green or red), and a word about it on the right."""
    t = pct(chg)
    w = smooth_width(t, 8, 0.17) + 10
    cv.rrect(L, 37, w, 12, 6, trend(chg, GRAY5))
    draw_smooth(cv, t, L + 5, 39, 8, LABEL2 if chg is None else BLACK, 0.17)
    size = fit_size(tag, R - L - w - 4, (8, 7), 0.14)
    rsmooth(cv, tag, R, 47 - size, size, tag_color, 0.14)

def draw_chart(cv, ys, level, col):
    """The polls so far as a smooth line with a dot at its end; a dotted line marks the row `level` (the first poll)."""
    y0, k = 52, 20.0 / (SP_H - 1)                              # ys are rows 0..SP_H-1: here they share 21 rows
    if level is not None:
        for x in range(L, R, 4):
            cv.rect(x, int(y0 + level * k + 0.5), 2, 1, GRAY3)
    pts = [(L + 1 + (R - L - 3) * i / (len(ys) - 1.0), y0 + 0.5 + y * k) for i, y in enumerate(ys)]
    cv.polyline(pts, 1.5, col)
    cv.dot(pts[-1][0], pts[-1][1], 2.2, col)

def page_dots(cv, page, pages, x, y):
    """One dot per page from x to the right, the current page bright."""
    for i in range(pages):
        cv.dot(x + 6 * i, y, 1.6, LABEL if i == page - 1 else GRAY3)

def render(s):
    cv = Canvas()
    if s["list"]:                                              # six games, each on its own rounded card
        for i, (name, count, sel) in enumerate(s["rows"]):
            y, weight = 2 + i * 12, 0.17 if sel else 0.15
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY4 if sel else GRAY6)
            wc = smooth_width(count, 8, 0.16)
            size = fit_size(name, R - L - 12 - wc, (8, 7), weight)
            draw_smooth(cv, short(name, R - L - 12 - wc, size, weight), L + 3, y + 10 - size, size,
                        LABEL if sel else LABEL2, weight)
            rsmooth(cv, count, R - 3, y + 2, 8, ACCENT if count != "--" else GRAY2, 0.16)
        if s["hint"]:
            footer(cv, hint("ONE"))
        elif s["pages"] > 1:
            page_dots(cv, s["page"], s["pages"], CX + 0.5 - 3 * (s["pages"] - 1), 80.5)
        else:
            footer(cv, "STEAM PLAYERS IN GAME", GRAY2)
        return cv
    room = R - L - smooth_width(s["pos"], 8, 0.14) - 5
    size = fit_size(s["name"], room, (8, 7), 0.17)
    draw_smooth(cv, short(s["name"], room, size, 0.17), L, 10 - size, size, ACCENT, 0.17)
    rsmooth(cv, s["pos"], R, 2, 8, LABEL2, 0.14)
    if s["wait"]:
        waiting(cv, s["err"], "STEAM PLAYERS IN GAME", hint())
        return cv
    big_number(cv, s["count"])
    change_pill(cv, s["chg"], "OLD" if s["old"] else "SINCE START" if s["chg"] is not None else "PLAYERS NOW",
                SYS_ORANGE if s["old"] else LABEL2)
    if len(s["ys"]) >= 2:                                      # the dotted line is the count when the page started
        draw_chart(cv, s["ys"], s["level"], trend(s["chg"], GRAY1))
    else:
        csmooth(cv, "TREND AFTER THE NEXT POLL", 59, 7, GRAY2)
    if s["hint"]:
        footer(cv, hint())
    else:
        draw_smooth(cv, "LOW " + s["lo"], L, 77, 7, GRAY1)
        rsmooth(cv, "HIGH " + s["hi"], R, 77, 7, GRAY1)
    return cv

# the shape of a real answer, used by the previews and the checks
def _sample(n):
    return {"response": {"player_count": n, "result": 1}}

def _app(**kw):
    a = App(persist=False)
    a.s.update(kw)
    a.hint_until = 0
    return a

def _canned():
    data = {}
    cs = [1213400 + 2300 * i + 5200 * ((i * 5) % 7 - 3) for i in range(30)] + [1287654]
    dota = [489257 - 900 * i + 1800 * ((i * 3) % 5 - 2) for i in range(24)] + [465427]
    for i, counts in enumerate((cs, dota, [612345], [98765, 101234], [87410, 86950, 88120], [9432, 9500])):
        e = None
        for k, n in enumerate(counts):
            e = add_poll(e, parse_players(_sample(n)), 1000.0 - POLL_S * (len(counts) - 1 - k))
        data[i] = e
    return data

def previews():
    data = _canned()
    return [("1_game.png", _app().view(data, "", 1000.0)),
            ("2_falling.png", _app(sel=1).view(data, "", 1000.0)),
            ("3_list.png", _app(sel=2, list=True).view(data, "", 1000.0))]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("answer", parse_players({"response": {"player_count": 465427, "result": 1}}), 465427)
    check("count as text", parse_players({"response": {"player_count": "1200", "result": 1}}), 1200)
    for name, bad in (("unknown app", {"response": {"result": 42}}), ("empty", {}), ("no count", {"response": {"result": 1}}),
                      ("negative", _sample(-5)), ("not a number", _sample("many")), ("null", _sample(None)),
                      ("a list", [1]), ("true", _sample(True))):
        try:
            parse_players(bad); check(name + " raises", False, True)
        except (KeyError, ValueError, TypeError, AttributeError):
            pass
    check("thousands", [full(0), full(999), full(465427), full(1287654)], ["0", "999", "465,427", "1,287,654"])
    check("compact", [compact(v) for v in (0, 999, 1000, 9432, 98765, 465427, 999499, 999600, 1234567, 252477519,
                                           1489038863)],
          ["0", "999", "1.00K", "9.43K", "98.8K", "465K", "999K", "1.00M", "1.23M", "252M", "1.49B"])
    check("games setting", clean_games([[730, "Counter-Strike 2"], [730, "again"], ["570", "Dota"], [0, "zero"], 5, None,
                                        [10], [20, 7], [30, "\u65e5\u672c"], [40, "  a  b\u00e9 "], [True, "x"], [-3, "neg"]]),
          [(730, "COUNTER-STRIKE 2"), (10, "APP 10"), (20, "APP 20"), (30, "APP 30"), (40, "A B")])
    check("bad setting falls back to the defaults", (clean_games("x")[0], len(clean_games([])), len(clean_games(None))),
          ((730, "CS2"), 6, 6))
    check("at most 18 games", len(clean_games([[i, "G"] for i in range(1, 60)])), MAX_GAMES)
    e = add_poll(None, 100, 1.0)
    check("first poll", e, dict(count=100, at=1.0, first=100, lo=100, hi=100, hist=[100]))
    e = add_poll(add_poll(e, 140, 2.0), 90, 3.0)
    check("session high and low", (e["count"], e["first"], e["lo"], e["hi"], e["hist"], e["at"]),
          (90, 100, 90, 140, [100, 140, 90], 3.0))
    for i in range(60):
        e = add_poll(e, 95, 4.0 + i)
    check("only the last polls are kept", (len(e["hist"]), e["hi"], e["first"]), (KEEP, 140, 100))
    check("on-screen game first", pick(1e6, [0.0] * 6, [0.0] * 6, 4), 4)
    ats = [1e6 - 10] * 6; ats[1] = 1e6 - 400; ats[5] = 1e6 - 700
    check("then the stalest due one", pick(1e6, ats, [0.0] * 6, 0), 5)
    tried = [0.0] * 6; tried[5] = 1e6 - 60
    check("one that just failed waits", pick(1e6, ats, tried, 0), 1)
    check("nothing due within five minutes", pick(1e6, [1e6 - 299] * 6, [0.0] * 6, 0), None)
    check("chart rows", chart_ys([100, 200], 100), ([27, 0], 27))
    check("flat chart", chart_ys([5, 5, 5], 5), ([27, 27, 27], 27))
    data = _canned()
    a = _app()
    v = a.view(data, "", 1000.0)
    check("card", (v["name"], v["pos"], v["count"], v["chg"], v["lo"], v["hi"], v["old"], v["wait"], len(v["ys"])),
          ("CS2", "1/6", "1,287,654", 7.5, "1.20M", "1.29M", False, False, 31))
    one = _app(sel=2).view(data, "", 1000.0)
    check("one poll: no change, no chart yet", (one["chg"], one["ys"], one["lo"], one["hi"]), (None, [], "612K", "612K"))
    a.on_key("F10")
    check("F10 goes back and wraps", (a.s["sel"], a.feed.sel), (5, 5))
    a.on_key("F9"); a.on_key("F9")
    check("F9 next", a.s["sel"], 1)
    check("falling game", a.view(data, "", 1000.0)["chg"], -4.17)
    a.on_key("F11")
    b = a.view(data, "", 1000.0)
    check("F11 list", (b["list"], len(b["rows"]), b["rows"][0], b["rows"][1], b["page"], b["pages"]),
          (True, 6, ("CS2", "1.29M", False), ("DOTA 2", "465K", True), 1, 1))
    a.on_key("F7")
    check("other keys change nothing", (a.s["sel"], a.s["list"]), (1, True))
    part = _app(list=True).view({1: data[1]}, "URLError", 1000.0)
    check("rows without data", [r[1] for r in part["rows"]], ["--", "465K", "--", "--", "--", "--"])
    w = _app(sel=3).view({1: data[1]}, "HTTPError", 1000.0)
    check("card waits for its own count", (w["wait"], w["err"]), (True, "HTTPError"))
    check("old count is flagged", _app().view(data, "", 1000.0 + OLD_S + 1)["old"], True)
    many = _app()
    many.games = clean_games([[i, "GAME NUMBER %d WITH A LONG NAME" % i] for i in range(1, 15)])
    many.s["sel"] = 13; many.s["list"] = True
    m = many.view({}, "", 0.0)
    check("second and third list pages", (m["page"], m["pages"], len(m["rows"]), m["rows"][1][2]), (3, 3, 2, True))
    many.s["list"] = False
    for _, sn in previews() + [("", v), ("", one), ("", b), ("", part), ("", w), ("", dict(w, err="")), ("", m),
                               ("", many.view({13: data[0]}, "", 9e9)), ("", dict(v, hint=True, old=True)),
                               ("", dict(b, hint=True)), ("", dict(m, hint=True))]:
        render(sn)
    print("steam sim:", "ok" if ok else "FAILED")
    return ok
