"""ROG AZOTH II Bundesliga.

The German Bundesliga and your club, drawn on a football pitch: your club's place, points and form; the last result and
the next match; the points race with all eighteen teams standing on the pitch; and the table. No club logos.
Keys (only INS chords, no ordinary key is ever taken):
  INS or INS+RIGHT next view   INS+LEFT previous   INS+ENTER next part of the table   INS+ESC quit
  F8-F12 stay with other programs. Ctrl+Alt+Q or the store's stop button also quit.
Data: OpenLigaDB (api.openligadb.de), a community project: results can be late or wrong. No key, nothing personal sent.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
# uses: net, viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}            # codes no keyboard has: reached through INS chords only
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15"}
OPTIONS = {"club": "bayern", "rotate": 12}
API = "https://api.openligadb.de/%s/bl1/%d"
LIMIT = 6_000_000
EVERY_S, LIVE_S, HOLD_S, HINT_S = 900, 180, 30, 5
MATCH_S = 2.5 * 3600                                       # an unfinished match counts as running this long
VIEWS = ("club", "last", "next", "race", "table")
WEEK = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
# search key inside the team's name (upper case, umlauts written out) -> (screen name, 3 letters)
CLUBS = {"bayern": ("BAYERN", "FCB"), "dortmund": ("DORTMUND", "BVB"), "leverkusen": ("LEVERKUSEN", "B04"),
         "leipzig": ("LEIPZIG", "RBL"), "stuttgart": ("STUTTGART", "VFB"), "frankfurt": ("FRANKFURT", "SGE"),
         "freiburg": ("FREIBURG", "SCF"), "hoffenheim": ("HOFFENHEIM", "TSG"), "wolfsburg": ("WOLFSBURG", "WOB"),
         "gladbach": ("GLADBACH", "BMG"), "mainz": ("MAINZ", "M05"), "augsburg": ("AUGSBURG", "FCA"),
         "unionberlin": ("UNION", "FCU"), "bremen": ("BREMEN", "SVW"), "koeln": ("KOELN", "KOE"),
         "hamburg": ("HAMBURG", "HSV"), "stpauli": ("ST. PAULI", "STP"), "heidenheim": ("HEIDENHEIM", "FCH"),
         "schalke": ("SCHALKE", "S04"), "elversberg": ("ELVERSBERG", "SVE"), "paderborn": ("PADERBORN", "SCP"),
         "hertha": ("HERTHA", "BSC"), "bochum": ("BOCHUM", "BOC"), "kiel": ("KIEL", "KSV"),
         "darmstadt": ("DARMSTADT", "D98"), "hannover": ("HANNOVER", "H96"), "nuernberg": ("NUERNBERG", "FCN"),
         "duesseldorf": ("FORTUNA", "F95"), "kaiserslautern": ("K'LAUTERN", "FCK")}
ZONE_CL, ZONE_EL, ZONE_ECL, ZONE_PO, ZONE_DOWN = SYS_CYAN, SYS_ORANGE, SYS_YELLOW, (255, 120, 90), SYS_RED

def plain(s):
    """Upper case with German letters written out, only what the screen can show."""
    s = str(s or "").upper()
    for a, b in (("Ä", "AE"), ("Ö", "OE"), ("Ü", "UE"), ("É", "E")):
        s = s.replace(a, b)
    return "".join(c for c in s if c in GLYPHS).strip()

def key_of(name):
    return "".join(c for c in plain(name) if c.isalnum()).lower()

def names_of(team, short):
    """(screen name, 3 letters) for a team as the service names it."""
    k = key_of(team)
    for part, names in CLUBS.items():
        if part in k:
            return names
    name = plain(short or team)[:11] or "?"
    return name, "".join(c for c in name if c.isalnum())[:3]

def low(d):
    """The service has written its field names both ways over the years: compare them in lower case."""
    return {str(k).lower(): v for k, v in d.items()} if isinstance(d, dict) else {}

def num(v, default=0):
    return v if type(v) is int and -100_000 < v < 100_000 else default      # a huge number would break the drawing

def parse_table(doc):
    if not isinstance(doc, list):
        raise ValueError("no table")
    rows = []
    for e in map(low, doc):
        if not e.get("teamname"):
            continue
        name, code = names_of(e.get("teamname"), e.get("shortname"))
        rows.append({"id": num(e.get("teaminfoid")), "name": name, "code": code, "key": key_of(e.get("teamname")),
                     "pts": num(e.get("points")), "played": num(e.get("matches")),
                     "gd": num(e.get("goaldiff"), num(e.get("goals")) - num(e.get("opponentgoals")))})
    return rows

def parse_time(s):
    try:
        d = datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)).timestamp()

def score_of(m, done):
    """The final result of a finished match, else the latest goal's score. None when a finished match has neither:
    a half-time result (type 1) is never shown as the final one."""
    results = [low(r) for r in m.get("matchresults") or []]
    pair = lambda r: (num(r.get("pointsteam1")), num(r.get("pointsteam2")))
    finals = [r for r in results if r.get("resulttypeid") == 2]
    if done and finals:
        return pair(finals[-1])
    best = None
    for g in map(low, m.get("goals") or []):
        sc = (num(g.get("scoreteam1")), num(g.get("scoreteam2")))
        if best is None or sum(sc) >= sum(best):
            best = sc
    if best is not None:
        return best
    if not done:
        return pair(results[-1]) if results else (0, 0)
    other = [r for r in results if r.get("resulttypeid") != 1]
    return pair(other[-1]) if other else None

def parse_matches(doc):
    if not isinstance(doc, list):
        raise ValueError("no matches")
    out = []
    for m in map(low, doc):
        t1, t2 = low(m.get("team1")), low(m.get("team2"))
        ko = parse_time(m.get("matchdatetimeutc"))
        if ko is None or not 0 < ko < 4_102_444_800 or not t1.get("teamname") or not t2.get("teamname"):
            continue
        done = bool(m.get("matchisfinished"))
        out.append({"ko": ko, "done": done, "day": num(low(m.get("group")).get("grouporderid")),
                    "home": key_of(t1["teamname"]), "away": key_of(t2["teamname"]),
                    "hn": names_of(t1["teamname"], t1.get("shortname")),
                    "an": names_of(t2["teamname"], t2.get("shortname")), "score": score_of(m, done)})
    return sorted(out, key=lambda m: m["ko"])

def season_of(now):
    d = time.gmtime(now)
    return d.tm_year if d.tm_mon >= 7 else d.tm_year - 1

def fetch_json(url):
    return http_json(url, timeout=25, limit=LIMIT)

def club_games(matches, club, now):
    """(last finished or None, running or None, next or None, form of the last five as "WDL")."""
    mine = [m for m in matches if club in m["home"] or club in m["away"]]
    done = [m for m in mine if m["done"]]
    running = next((m for m in mine if not m["done"] and m["ko"] <= now < m["ko"] + MATCH_S), None)
    coming = next((m for m in mine if not m["done"] and m["ko"] > now), None)
    form = ""
    for m in [m for m in done if m["score"] is not None][-5:]:
        us, them = m["score"] if club in m["home"] else m["score"][::-1]
        form += "W" if us > them else "D" if us == them else "L"
    return (done[-1] if done else None), running, coming, form

class App:
    def __init__(self, now=time.time, persist=True, options=None, fetch=fetch_json, local=time.localtime):
        self.now, self.fetch, self.local = now, fetch, local
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        self.opts, self.read_at = dict(OPTIONS), -1e9
        self.poller = Poller(self._fetch, EVERY_S)
        t = now()
        self.view, self.page, self.since, self.hold_until, self.hint_until = 0, None, t, 0.0, t + HINT_S
        self.sample = False                                    # True for invented data: the screen says SAMPLE

    def start(self):
        self.poller.start()

    def stop(self):
        pass

    def _fetch(self):
        season = season_of(self.now())
        table = parse_table(self.fetch(API % ("getbltable", season)))
        matches = parse_matches(self.fetch(API % ("getmatchdata", season)))
        return table, matches, self.now()

    def on_key(self, key):
        now = self.now()
        self.hint_until, self.hold_until = now + HINT_S, now + HOLD_S
        if key in ("F13", "F14"):
            self.view = (self.view + (1 if key == "F13" else -1)) % len(VIEWS)
            self.since, self.page = now, None
        elif key == "F15":
            if VIEWS[self.view] == "table" and self.page is not None:
                self.page = (self.page + 1) % 3
            else:
                self.view, self.since = VIEWS.index("table"), now

    def _stamp(self, ts):
        d = self.local(ts)
        return "%s %d.%d. %02d:%02d" % (WEEK[d.tm_wday], d.tm_mday, d.tm_mon, d.tm_hour, d.tm_min)

    def _match(self, m, club, live=False):
        if m is None:
            return None
        return {"home": m["hn"][1], "away": m["an"][1], "hname": m["hn"][0], "aname": m["an"][0], "day": m["day"],
                "at_home": club in m["home"], "done": m["done"],
                "score": list(m["score"]) if (m["done"] or live) and m["score"] is not None else None,
                "when": self._stamp(m["ko"]), "live": live}

    def snapshot(self):
        now = self.now()
        if not 0 <= now - self.read_at < 3:
            self.opts, self.read_at = self.options(), now
        club = self.opts.get("club") if self.opts.get("club") in CLUBS else "bayern"
        data, _, err, _ = self.poller.get()
        s = {"state": "wait", "view": VIEWS[self.view], "hint": now < self.hint_until, "club": CLUBS[club][0],
             "vt": 0, "err": err, "old": False, "sample": self.sample}
        if data is None:
            self.since = now                                   # the first page gets its full time once data is there
            s["state"] = "error" if err else "wait"
            s["vt"] = 0 if err else int(now) % 8
            return s
        table, matches, at = data
        if not table:
            s["state"] = "empty"
            return s
        last, running, coming, form = club_games(matches, club, now)
        every = LIVE_S if running or (coming and coming["ko"] - now < EVERY_S) else EVERY_S
        if every < self.poller.every and now - at >= every:
            self.poller.poke()                                 # do not sit out the long wait at kick-off
        self.poller.every = every
        rotate = self.opts.get("rotate")
        if rotate in (8, 12, 20) and now >= self.hold_until and now - self.since >= rotate:
            self.view, self.since, self.page = (self.view + 1) % len(VIEWS), now, None
            s["view"] = VIEWS[self.view]
        pos = next((i for i, r in enumerate(table) if club in r["key"]), None)
        if self.page is None:
            self.page = 0 if pos is None else min(2, pos // 6)
        view = s["view"]
        s.update(state="ok", old=now - at > 2 * EVERY_S + 600, pos=None if pos is None else pos + 1,
                 form=form, pts=None if pos is None else table[pos]["pts"],
                 gd=None if pos is None else table[pos]["gd"], played=None if pos is None else table[pos]["played"],
                 live=self._match(running, club, True))
        if view == "club":
            s["next"] = self._match(coming, club)
        elif view == "last":
            s["match"] = s["live"] or self._match(last, club)
        elif view == "next":
            s["match"] = self._match(coming, club)
            if coming:
                left = max(0, int(coming["ko"] - now))
                s["left"] = "%dD %dH" % (left // 86400, left % 86400 // 3600) if left >= 86400 else \
                    "%dH %02dM" % (left // 3600, left % 3600 // 60)
        elif view == "race":
            s["vt"] = min(4, int(now - self.since))
            s["rows"] = [(r["code"], r["pts"], i + 1, club in r["key"]) for i, r in enumerate(table)]
        else:
            start = self.page * 6
            s["rows"] = [(i + 1, r["name"], r["played"], r["gd"], r["pts"], club in r["key"])
                         for i, r in enumerate(table)][start:start + 6]
            s["page"] = self.page + 1
        return s

_PITCH = {}

def pitch(top=10, bottom=70):
    """A mown pitch with its lines between the rows top..bottom, made once and copied."""
    px = _PITCH.get((top, bottom))
    if px is None:
        cv = Canvas()
        h = bottom - top
        for i, x in enumerate(range(X0, X1 + 1, 12)):
            cv.rect(x, top, min(12, X1 + 1 - x), h, (20, 104, 50) if i % 2 else (25, 118, 57))
        line = (190, 232, 200)
        mid = top + h // 2
        cv.frame(X0 + 2, top + 2, VIZ_W - 4, h - 4, line)
        cv.rect(CX, top + 2, 1, h - 4, line)
        cv.ring(CX + 0.5, mid, 19, 1.0, line)
        for x, goal in ((X0 + 2, X0), (X1 - 18, X1 - 2)):
            cv.frame(x, mid - 16, 17, 33, line)
            cv.frame(goal, mid - 7, 3, 15, line)
        px = _PITCH[(top, bottom)] = bytes(cv.px)
    out = Canvas()
    out.px[:] = px
    return out

def zone(pos):
    return ZONE_CL if pos <= 4 else ZONE_EL if pos == 5 else ZONE_ECL if pos == 6 else \
        ZONE_PO if pos == 16 else ZONE_DOWN if pos >= 17 else LABEL

def chip(cv, x, y, w, h, color=(6, 30, 18), a=0.82):
    cv.rrect(x, y, w, h, 4, color, a)

def title_bar(cv, s, text, color=LABEL, right=""):
    draw_smooth(cv, text, 23, 1, 7, color, 0.17)
    if s["old"]:
        right, color = "OLD", SYS_ORANGE
    elif s.get("sample"):
        right = "SAMPLE"
    if right:
        rsmooth(cv, right, 137, 1, 7, color if s["old"] else LABEL2, 0.15)

def signed(v):
    return "+%d" % v if v > 0 else str(v)

def club_page(s):
    cv = pitch(10, 70)
    title_bar(cv, s, s["club"], SYS_YELLOW, "%d PLAYED" % s["played"] if s["pos"] else "")
    live = s["live"]
    if s["pos"] is None:
        chip(cv, 28, 24, 105, 32)
        csmooth(cv, "NOT IN THE", 29, 9, LABEL, 0.17)
        csmooth(cv, "BUNDESLIGA", 42, 9, LABEL, 0.17)
    else:
        cv.dot(CX + 0.5, 40, 17, (6, 30, 18))
        cv.ring(CX + 0.5, 40, 17, 2.0, zone(s["pos"]))
        csmooth(cv, str(s["pos"]), 31 if s["form"] else 33, 18, LABEL, 0.17, CX + 1)
        for x, value, word in ((41, str(s["pts"]), "PTS"), (120, signed(s["gd"]), "DIFF")):
            chip(cv, x - 16, 23, 33, 33)
            csmooth(cv, value, 28, fit_size(value, 29, (14, 12, 10), 0.17), LABEL, 0.17, x)
            ctext(cv, word, 45, 1, (150, 220, 170), x)
    n = len(s["form"])
    for i, r in enumerate(s["form"]):
        x = CX - n * 11 // 2 + 1 + i * 11
        cv.rrect(x, 59, 9, 10, 3, SYS_GREEN if r == "W" else SYS_RED if r == "L" else GRAY1)
        draw_text(cv, r, x + 2, 60, 1, BLACK)
    nxt = s["next"]
    if live:
        cv.rrect(21, 71, 119, 15, 4, SYS_RED)
        csmooth(cv, "%s %d:%d %s" % (live["home"], live["score"][0], live["score"][1], live["away"]), 74, 9,
                LABEL, 0.18)
    elif s["hint"]:
        ctext(cv, "INS > NEXT", 75, 1, LABEL2)
    elif nxt:
        ctext(cv, nxt["when"], 71, 1, LABEL2)
        ctext(cv, "%s %s" % ("V" if nxt["at_home"] else "AT", nxt["aname"] if nxt["at_home"] else nxt["hname"]),
              79, 1, LABEL)
    else:
        ctext(cv, "NO MATCH LISTED", 75, 1, LABEL2)

    return cv

def match_page(s):
    cv = pitch(10, 67)
    m = s["match"]
    word = "NEXT MATCH" if s["view"] == "next" else "LIVE NOW" if m and m["live"] else "LAST RESULT"
    title_bar(cv, s, word, SYS_RED if m and m["live"] else SYS_YELLOW, "ROUND %d" % m["day"] if m and m["day"] else "")
    if not m:
        chip(cv, 28, 26, 105, 28)
        csmooth(cv, "NONE LISTED", 35, 9, LABEL, 0.17)
        return cv
    for x, code, us in ((43, m["home"], m["at_home"]), (118, m["away"], not m["at_home"])):
        cv.dot(x, 33, 15, SYS_YELLOW if us else (236, 244, 238))
        csmooth(cv, code, 29, fit_size(code, 25, (9, 8, 7), 0.19), BLACK, 0.19, x)
    if m["score"] is None:
        chip(cv, 62, 25, 37, 17)
        csmooth(cv, "-:-" if m["done"] else "VS", 28, 11, LABEL, 0.17)          # finished, but no result given
    else:
        chip(cv, 60, 22, 41, 23, BLACK, 0.9)
        csmooth(cv, "%d:%d" % tuple(m["score"]), 26, 15, SYS_RED if m["live"] else LABEL, 0.18)
    chip(cv, 25, 48, 111, 17)
    pair = "%s - %s" % (m["hname"], m["aname"])
    if len(pair) <= 18:
        ctext(cv, pair, 53, 1, LABEL)
    else:
        ctext(cv, m["hname"][:18], 49, 1, LABEL)
        ctext(cv, m["aname"][:18], 57, 1, LABEL)
    ctext(cv, m["when"], 69, 1, LABEL)
    if s["view"] == "next":
        ctext(cv, "KICK-OFF IN " + s["left"], 78, 1, SYS_YELLOW)
    elif not m["live"]:
        ctext(cv, "FULL TIME", 78, 1, LABEL2)
    return cv

def race_page(s):
    """All teams on the pitch, further to the right the more points; they run out from their own goal."""
    cv = pitch(10, 77)
    title_bar(cv, s, "POINTS RACE", SYS_YELLOW)
    rows = s["rows"]
    lo, hi = min(r[1] for r in rows), max(r[1] for r in rows)
    ease = min(1.0, s["vt"] / 3.0)
    ease = 1 - (1 - ease) ** 2
    taken, spots = [], []
    for code, pts, pos, mine in rows:
        x = 27 + (pts - lo) * 104.0 / max(1, hi - lo)
        free = ((x + dx, y) for dx in (0, 6, -6, 12, -12, 18) for y in (44, 37, 51, 30, 58)
                if 27 <= x + dx <= 133 and all(abs(x + dx - ox) >= 6 or abs(y - oy) >= 6 for ox, oy in taken))
        x, y = next(free, (x, 44))                  # many level on points (season start): the dots stand beside
        taken.append((x, y))
        spots.append((27 + (x - 27) * ease, y, code, pos, mine))
    for x, y, code, pos, mine in spots:
        cv.dot(x, y, 3.6, (6, 30, 18))
        cv.dot(x, y, 2.8, zone(pos))
    # names on their own two lines: the leader and the last above, your club below, each tied to its dot
    top_end = 0
    for x, y, code, pos, mine in sorted(spots):
        if not (mine or pos in (1, len(spots))):
            continue
        ly = 65 if mine else 16
        w = text_width(code, 1) + 6
        lx = max(24, min(136 - w, int(x) - w // 2))
        if not mine:
            lx = max(lx, top_end + 2)                          # the leader's and the last one's names never overlap
            top_end = lx + w
        ink = SYS_YELLOW if mine else (235, 245, 238)
        cv.polyline([(x, y), (x, ly + 5)], 1.0, ink, 0.8)
        if mine:
            cv.ring(x, y, 5.4, 1.4, SYS_YELLOW)
        cv.rrect(lx, ly, w, 11, 4, ink if mine else (6, 30, 18))
        draw_text(cv, code, lx + 3, ly + 2, 1, BLACK if mine else LABEL)
    draw_text(cv, "%d" % lo, 23, 79, 1, LABEL2)
    ctext(cv, "POINTS >", 79, 1, LABEL2)
    rtext(cv, "%d" % hi, 137, 79, 1, LABEL2)
    return cv

GD_RIGHT = 121                                             # "LEVERKUSEN" and a goal difference of -25 both fit

def table_page(s):
    cv = Canvas()
    cv.rect(X0, 0, VIZ_W, H, (9, 40, 24))
    title_bar(cv, dict(s, sample=False), "TABLE", SYS_YELLOW, "GD PTS")
    if s.get("sample"):
        csmooth(cv, "SAMPLE", 1, 7, LABEL2, 0.15, 75)
    for i, (pos, name, played, gd, pts, mine) in enumerate(s["rows"]):
        y = 11 + i * 11
        if mine:
            cv.rrect(25, y, 114, 11, 3, SYS_YELLOW)
        elif i % 2 == 0:
            cv.rect(25, y, 114, 11, (15, 60, 36))
        ink = BLACK if mine else LABEL
        cv.rect(22, y + 1, 2, 9, zone(pos) if zone(pos) != LABEL else (60, 100, 78))
        rtext(cv, str(pos), 37, y + 2, 1, ink)
        draw_text(cv, name[:10], 41, y + 2, 1, ink)
        rtext(cv, signed(gd), GD_RIGHT, y + 2, 1, ink if mine else LABEL2)
        rtext(cv, str(pts), 137, y + 2, 1, ink)
    for i in range(3):
        cv.dot(72.5 + i * 8, 81, 2.2, SYS_YELLOW if i + 1 == s["page"] else (60, 100, 78))
    return cv

def render(s):
    if s["state"] != "ok":
        cv = pitch(10, 70)
        csmooth(cv, "BUNDESLIGA", 1, 7, SYS_YELLOW, 0.17)
        chip(cv, 28, 25, 105, 30)
        if s["state"] == "wait":
            csmooth(cv, "LOADING", 31, 9, LABEL, 0.17)
            for i in range(3):
                cv.dot(70 + i * 10, 47, 2.6, LABEL if s["vt"] % 3 == i else (60, 100, 78))
        elif s["state"] == "empty":
            csmooth(cv, "NO TABLE", 30, 9, LABEL, 0.17)
            csmooth(cv, "YET", 43, 8, LABEL2)
        else:
            csmooth(cv, "NO DATA", 29, 10, SYS_ORANGE, 0.17)
            ctext(cv, plain(s["err"])[:17], 45, 1, LABEL2)
        ctext(cv, "OPENLIGADB", 75, 1, LABEL2)
        return cv
    view = s["view"]
    cv = club_page(s) if view == "club" else race_page(s) if view == "race" else \
        table_page(s) if view == "table" else match_page(s)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample data (an invented season, not real results)
SAMPLE_NOW = 1_798_221_600.0                               # 2026-12-25 18:00 UTC
SAMPLE_TEAMS = (("FC Bayern München", 37), ("Borussia Dortmund", 33), ("RB Leipzig", 31), ("Bayer 04 Leverkusen", 29),
                ("VfB Stuttgart", 27), ("Eintracht Frankfurt", 25), ("SC Freiburg", 23), ("1. FSV Mainz 05", 22),
                ("Borussia Mönchengladbach", 21), ("SV Werder Bremen", 19), ("1. FC Köln", 18),
                ("TSG Hoffenheim", 17), ("1. FC Union Berlin", 16), ("FC Augsburg", 14), ("Hamburger SV", 13),
                ("FC Schalke 04", 11), ("SV Elversberg", 9), ("SC Paderborn 07", 7))

def sample_table(boost=0):
    return [{"teamInfoId": i, "teamName": n, "points": p + (boost if i == 1 else 0), "matches": 15,
             "goals": 40 - i * 2, "opponentGoals": 10 + i, "goalDiff": 30 - i * 3}
            for i, (n, p) in enumerate(SAMPLE_TEAMS)]

def sample_match(home, away, days, score=None, goals=(), day=15):
    ko = datetime.datetime.fromtimestamp(SAMPLE_NOW + days * 86400, datetime.timezone.utc)
    return {"matchDateTimeUTC": ko.strftime("%Y-%m-%dT%H:%M:%SZ"), "matchIsFinished": score is not None,
            "group": {"groupOrderID": day}, "team1": {"teamName": SAMPLE_TEAMS[home][0]},
            "team2": {"teamName": SAMPLE_TEAMS[away][0]},
            "matchResults": [] if score is None else [{"resultTypeID": 2, "pointsTeam1": score[0],
                                                       "pointsTeam2": score[1]}],
            "goals": [{"scoreTeam1": a, "scoreTeam2": b} for a, b in goals]}

def sample_matches(extra=()):
    past = [sample_match(1, k, -35 + 7 * i, sc, day=10 + i) for i, (k, sc) in
            enumerate(((4, (2, 1)), (6, (1, 1)), (3, (3, 2)), (9, (0, 1)), (2, (2, 0))))]
    return past + list(extra) + [sample_match(0, 1, 15 + 20.5 / 24, day=16)]

def fed(view="club", table=None, matches=None, err="", since=-10, rotate=0):
    """An app that has already read an invented season, following Dortmund."""
    a = App(now=lambda: SAMPLE_NOW, persist=False, fetch=lambda url: [], local=time.gmtime,
            options=lambda: dict(OPTIONS, club="dortmund", rotate=rotate))
    a.hint_until, a.view, a.since, a.sample = 0.0, VIEWS.index(view), SAMPLE_NOW + since, True
    if table != 0:
        a.poller.data = (parse_table(sample_table() if table is None else table),
                         parse_matches(sample_matches() if matches is None else matches), SAMPLE_NOW)
    a.poller.err = err
    return a

def previews():
    return [("1_club.png", fed("club").snapshot()), ("2_race.png", fed("race").snapshot()),
            ("3_last.png", fed("last").snapshot())]

def demo():
    live = [sample_matches([sample_match(12, 1, -0.0208, goals=g)]) for g in ((), ((0, 1),))]
    frames = [fed("club").snapshot() for _ in range(2)]
    for i, f in enumerate(frames):
        f["hint"] = i == 0
    frames += [fed("club", matches=live[0]).snapshot(), fed("club", matches=live[1]).snapshot()]
    frames += [fed("last", matches=live[1]).snapshot()] * 2
    frames += [fed("race", since=-v).snapshot() for v in (0, 1, 2, 3, 3, 3)]
    frames += [fed("next").snapshot()] * 2
    t = fed("table")
    frames += [t.snapshot()] * 2
    t.on_key("F15")
    frames += [dict(t.snapshot(), hint=False)] * 2
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("bundesliga sim FAIL:", name, "got", repr(got), "want", repr(want))
    check("names", (names_of("1. FC Köln", ""), names_of("Borussia Mönchengladbach", "Gladbach")),
          (("KOELN", "KOE"), ("GLADBACH", "BMG")))
    half = sample_match(1, 2, -1, (2, 1))
    half["matchResults"] = [{"resultTypeID": 1, "pointsTeam1": 1, "pointsTeam2": 0}]
    none = dict(half, matchResults=[])
    check("half time is not full time", [m["score"] for m in parse_matches([half, none])], [None, None])
    check("unknown result has no form letter", club_games(parse_matches([half]), "dortmund", SAMPLE_NOW)[3], "")
    check("huge numbers", parse_table([{"teamName": "X", "points": 10 ** 400}])[0]["pts"], 0)
    check("unknown team", names_of("SpVgg Greuther Fürth", "Fürth"), ("FUERTH", "FUE"))
    check("season", (season_of(SAMPLE_NOW), season_of(SAMPLE_NOW + 90 * 86400)), (2026, 2026))
    rows = parse_table(sample_table())
    check("table", (len(rows), rows[1]["name"], rows[1]["pts"], rows[1]["gd"]), (18, "DORTMUND", 33, 27))
    pascal = parse_table([{"TeamName": "RB Leipzig", "Points": 3, "Goals": 2, "OpponentGoals": 1}])
    check("other field spelling", (pascal[0]["code"], pascal[0]["pts"], pascal[0]["gd"]), ("RBL", 3, 1))
    check("empty and junk", (parse_table([]), parse_matches([{}, {"team1": None}])), ([], []))
    # the fields the service sent on 25.12.2026, with invented numbers
    real = parse_table([{"teamInfoId": 198, "teamName": "SV 07 Elversberg", "shortName": "Elversberg", "teamIconUrl": "x",
                         "points": 20, "opponentGoals": 17, "goals": 16, "matches": 14, "won": 6, "lost": 6, "draw": 2,
                         "goalDiff": -1, "teamId": 198, "tla": None, "wikidataId": "Q0"}])
    check("real table row", [(r["name"], r["code"], r["pts"], r["played"], r["gd"]) for r in real],
          [("ELVERSBERG", "SVE", 20, 14, -1)])
    def team(i, name, short):
        return {"teamId": i, "teamName": name, "shortName": short, "teamIconUrl": "x", "teamGroupName": None, "tla": None}
    def result(kind, a, b):
        return {"resultID": kind, "pointsTeam1": a, "pointsTeam2": b, "resultOrderID": kind, "resultTypeID": kind,
                "resultTypeKind": ("HalfTime", "After90Minutes")[kind - 1]}
    game = {"matchID": 1, "matchDateTime": "2026-12-18T20:30:00", "timeZoneID": None, "leagueSeason": 2026,
            "matchDateTimeUTC": "2026-12-18T19:30:00Z", "group": {"groupName": "14. Spieltag", "groupOrderID": 14},
            "team1": team(40, "FC Bayern München", "Bayern"), "team2": team(134, "SV Werder Bremen", "Bremen"),
            "matchIsFinished": True, "matchResults": [result(1, 1, 0), result(2, 3, 1)],
            "goals": [{"goalID": 1, "scoreTeam1": 1, "scoreTeam2": 0, "matchMinute": 21, "comment": None}]}
    m = parse_matches([game])[0]
    check("real match", (m["ko"], m["day"], m["score"], m["hn"][1], m["an"][1]),
          (parse_time("2026-12-18T19:30:00+00:00"), 14, (3, 1), "FCB", "SVW"))
    for name, _ in CLUBS.values():
        check("table name clear of the goal difference: " + name,
              41 + text_width(name[:10], 1) < GD_RIGHT - text_width("-25", 1), True)
    ms = parse_matches(sample_matches([sample_match(12, 1, -0.02, goals=((0, 1), (1, 1), (1, 0)))]))
    last, running, coming, form = club_games(ms, "dortmund", SAMPLE_NOW)
    check("form", form, "WDWLW")
    check("running score from goals", running["score"], (1, 1))
    check("next", (coming["an"][1], coming["day"]), ("BVB", 16))
    check("away form", club_games(ms, "leipzig", SAMPLE_NOW)[3], "L")
    s = fed("club").snapshot()
    check("club", (s["pos"], s["pts"], s["next"]["at_home"], s["next"]["hname"]), (2, 33, False, "BAYERN"))
    a = fed("club")
    a.on_key("F13"); check("next view", a.snapshot()["view"], "last")
    a.on_key("F14"); a.on_key("F14"); check("wraps back", a.snapshot()["view"], "table")
    check("table starts at the club", [r[0] for r in a.snapshot()["rows"]], [1, 2, 3, 4, 5, 6])
    a.on_key("F15"); check("page", a.snapshot()["rows"][0][0], 7)
    check("auto rotate", fed("club", since=-13, rotate=12).snapshot()["view"], "last")
    check("states", (fed(table=0).snapshot()["state"], fed(table=0, err="URLError").snapshot()["state"],
                     fed(table=[]).snapshot()["state"]), ("wait", "error", "empty"))
    out = fed("club", table=sample_table()[2:])
    check("club not in the league", out.snapshot()["pos"], None)
    every = [fed(v).snapshot() for v in VIEWS] + demo() + [out.snapshot(), fed(table=0).snapshot(),
             fed(table=0, err="X").snapshot(), fed(table=[]).snapshot(), fed("last", matches=[]).snapshot(),
             fed("next", matches=[]).snapshot(), fed("club", matches=[]).snapshot()]
    for i, f in enumerate(every):
        cv = render(f)
        lit = [x for x in range(W) for y in range(H) if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
        check("safe area %d" % i, (min(lit) >= X0, max(lit) <= X1), (True, True))
    check("keys are chords only", (sorted(KEYS) == [0x7C, 0x7D, 0x7E], QUIT_KEY), (True, False))
    if ok:
        print("bundesliga sim: ok")
    return ok
