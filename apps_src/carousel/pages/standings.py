"""ROG AZOTH II standings -- the table of one league, five teams a page.

Rank, team abbreviation and record: wins-losses and the share of games won for the NBA, NFL and MLB,
wins-losses-overtime losses and points for the NHL, games played and points for the Premier League, La Liga and
the Champions League. Leagues with conferences show one after the other, the conference named at the top.
Keys (only these are swallowed, normal typing is untouched):
  F9 next page   F10 previous page   F11 next league   F12 quit
Data: ESPN's public standings (site.api.espn.com), an unofficial source without any guarantee, read once an
hour. Text only: no logos or league artwork.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: unicodedata
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+3": "F11", "INS+ENTER": "F11",
            "INS+BACKSPACE": None}                                           # used when it runs on its own
URL = "https://site.api.espn.com/apis/v2/sports/%s/%s/standings"
LEAGUES = [("NBA", "basketball", "nba"), ("NFL", "football", "nfl"), ("MLB", "baseball", "mlb"), ("NHL", "hockey", "nhl"),
           ("EPL", "soccer", "eng.1"), ("LA LIGA", "soccer", "esp.1"), ("UCL", "soccer", "uefa.champions")]
POLL_S, ROWS = 3600, 5
CAPTIONS = {"soccer": "PLAYED / POINTS", "hockey": "W-L-OTL / POINTS"}     # what the two columns are; else:
CAPTION = "WON-LOST / WIN PCT"

def clean(s):
    """Text in the letters this screen can draw: accents folded away, upper case, other signs dropped."""
    s = unicodedata.normalize("NFKD", s if isinstance(s, str) else "")
    s = "".join(ch if ch.isascii() and (ch.isalnum() or ch in " :-+./%,'!?$=<>()#&_") else " " for ch in s
                if not unicodedata.combining(ch)).upper()
    return " ".join(s.split())

def _dict(v):
    return v if isinstance(v, dict) else {}

def _list(v):
    return v if isinstance(v, list) else []

def _whole(stats, *names):
    """The first of the named statistics that is a whole number >= 0, else None."""
    for name in names:
        v = stats.get(name)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v < 1e6:
            return int(round(v))
    return None

def _n(v):
    return "-" if v is None else str(v)

def row(entry, sport):
    """One entry of a standings list -> dict(rank, team, rec, val) with the two columns as text, or None when it
    names no team. Statistics that are missing show as -."""
    entry = _dict(entry)
    team = _dict(entry.get("team"))
    name = (clean(team.get("abbreviation")) or clean(team.get("shortDisplayName")) or clean(team.get("displayName")))[:5]
    if not name.strip():
        return None
    stats = {}
    for st in _list(entry.get("stats")):
        if isinstance(st, dict) and isinstance(st.get("name"), str):
            stats[st["name"]] = st.get("value")
    w, lo, t, pts = _whole(stats, "wins"), _whole(stats, "losses"), _whole(stats, "ties"), _whole(stats, "points")
    if sport == "soccer":
        gp = _whole(stats, "gamesPlayed")
        if gp is None and None not in (w, lo, t):
            gp = w + lo + t
        rec, val = "P" + _n(gp), _n(pts)
    elif sport == "hockey":
        rec, val = "%s-%s-%s" % (_n(w), _n(lo), _n(_whole(stats, "otLosses", "overtimeLosses"))), _n(pts)
    else:
        rec = "%s-%s" % (_n(w), _n(lo)) + ("-%d" % t if t else "")
        pct = stats.get("winPercent")
        if not (isinstance(pct, (int, float)) and not isinstance(pct, bool) and 0 <= pct <= 1):
            pct = (w + 0.5 * (t or 0)) / (w + lo + (t or 0)) if None not in (w, lo) and w + lo + (t or 0) else None
        val = "-" if pct is None else "1.000" if pct >= 0.9995 else ("%.3f" % pct)[1:]
    return dict(rank=_whole(stats, "rank", "playoffSeed"), team=name.strip(), rec=rec, val=val)

def parse(j, sport):
    """ESPN standings -> [(group name, rows)], one group per conference (or one nameless group for a single table).
    Rows are in table order with ranks 1..n: ESPN's own rank when every team has one, else the order it sent."""
    groups = []
    def walk(node, depth):
        node = _dict(node)
        entries = _list(_dict(node.get("standings")).get("entries"))
        rows = [r for r in (row(e, sport) for e in entries) if r]
        if rows:
            if all(r["rank"] for r in rows):
                rows.sort(key=lambda r: r["rank"])             # stable: equal ranks keep ESPN's order
            for i, r in enumerate(rows):
                r["rank"] = i + 1
            groups.append((clean(node.get("abbreviation")) or clean(node.get("name")), rows))
        if depth < 4:
            for child in _list(node.get("children")):
                walk(child, depth + 1)
    walk(j, 0)
    return [("", groups[0][1])] if len(groups) == 1 else groups

def pages_of(groups):
    """The table cut into screens: [(group name, five rows at most)]."""
    return [(name, rows[i:i + ROWS]) for name, rows in groups for i in range(0, len(rows), ROWS)]

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None):
        self.persist, self.now, self.mono = persist, now, mono
        d = {"league": 0}
        self.s = load_settings(d) if persist else d
        if not 0 <= self.s["league"] < len(LEAGUES): self.s["league"] = 0
        self.get_json = fetch or http_json
        self.cache = {}                            # league -> its last answer, so that F11 does not ask again at once
        self.poller = Poller(self.fetch, POLL_S)
        self.page = 0
        self.hint_until = mono() + 8
    def fetch(self):
        """One request for the league on screen (none if it was read less than an hour ago)."""
        i, now = self.s["league"], self.now()
        d = self.cache.get(i)
        if not d or now - d["at"] >= POLL_S - 60:
            name, sport, league = LEAGUES[i]
            d = dict(league=i, groups=parse(self.get_json(URL % (sport, league), limit=3_000_000), sport), at=now)
            self.cache[i] = d
        return d
    def start(self):
        self.poller.start()
    def stop(self): pass
    def on_key(self, key, data=None):
        if data is None:
            data = self.poller.get()[0]
        n = len(pages_of(data["groups"])) if data and data["league"] == self.s["league"] else 0
        if key in ("F9", "F10") and n:
            self.page = (min(self.page, n - 1) + (1 if key == "F9" else -1)) % n
        elif key == "F11":
            self.s["league"] = (self.s["league"] + 1) % len(LEAGUES)
            self.page = 0
            self.poller.poke()
            if self.persist:
                save_settings(self.s)
        self.hint_until = self.mono() + 5
    def view(self, data, err, now, mono=0.0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        name, sport, _ = LEAGUES[self.s["league"]]
        base = dict(league=name, caption=CAPTIONS.get(sport, CAPTION), hint=mono < self.hint_until)
        if not data or data["league"] != self.s["league"]:
            return dict(base, wait=True, err=err)
        pages = pages_of(data["groups"])
        base.update(wait=False, pages=len(pages), old=now - data["at"] > 3 * POLL_S)
        if not pages:
            return base
        self.page = min(self.page, len(pages) - 1)
        group, rows = pages[self.page]
        return dict(base, page=self.page + 1, group=group, rows=[(str(r["rank"]), r["team"], r["rec"], r["val"]) for r in rows])
    def snapshot(self):
        data, at, err, ver = self.poller.get()
        return self.view(data, err, self.now(), self.mono())

ACCENT = SYS_MINT
def hint():
    """The key hint (F10, page back, does not fit the line)."""
    return "%s PG %s LEAGUE" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS))

def clip(s, width, size, weight=0.15):
    """The text cut at the right until it fits the width."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def err_words(err):
    """'URLError' -> 'URL ERROR'."""
    return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                   for i, c in enumerate(err)).upper()

def message(cv, title, color, lines):
    """A state without a table: a word in the middle and up to two small lines under it."""
    size = fit_size(title, R - L + 1, (12, 11, 10, 9), 0.17)
    csmooth(cv, title, 26, size, color, 0.17)
    for i, (text, col) in enumerate(lines):
        csmooth(cv, clip(text, R - L + 1, 7), 46 + i * 11, 7, col)

def render(s):
    cv = Canvas()
    if s["wait"] or not s["pages"]:
        header(cv, s["league"], ACCENT)
        if not s["wait"]:
            message(cv, "NO TABLE", LABEL2, [("NOTHING PUBLISHED YET", GRAY2)])
        elif s["err"]:
            message(cv, "NO DATA", SYS_ORANGE, [(err_words(s["err"]), LABEL2), ("RETRYING", GRAY2)])
        else:
            message(cv, "LOADING", LABEL2, [("ESPN STANDINGS", GRAY2)])
        if s["hint"]:
            footer(cv, hint())
        return cv
    count = "%d/%d" % (s["page"], s["pages"])
    room = R - L - 8 - smooth_width(s["league"], 8, 0.17) - smooth_width(count, 8, 0.14)
    right = "OLD" if s["old"] else (clip(s["group"], room, 8, 0.14) + " " + count).strip()
    header(cv, s["league"], ACCENT, right, SYS_ORANGE if s["old"] else LABEL2)
    wide = max([smooth_width(r[3], 8, 0.16) for r in s["rows"]] + [smooth_width("00", 8, 0.16)])
    for i, (rank, team, rec, val) in enumerate(s["rows"]):
        y, lead = 13 + i * 12, rank == "1"
        cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY5 if lead else GRAY6)
        rsmooth(cv, rank, L + 13, y + 2, 8, ACCENT if lead else GRAY1, 0.16)
        draw_smooth(cv, clip(team, 34, 8, 0.17), L + 18, y + 2, 8, LABEL, 0.17 if lead else 0.15)
        rsmooth(cv, val, R - 3, y + 2, 8, LABEL, 0.16)
        size = fit_size(rec, R - L - 62 - wide, (8, 7))
        rsmooth(cv, clip(rec, R - L - 62 - wide, size), R - 9 - wide, y + 10 - size, size, LABEL2)
    footer(cv, hint() if s["hint"] else s["caption"], GRAY1 if s["hint"] else GRAY2)
    return cv

# the shape of a real answer (trimmed to what the page reads, plus a little it must ignore)
def _entry(abbr, **stats):
    return {"team": {"id": "1", "abbreviation": abbr, "displayName": abbr.title(), "shortDisplayName": abbr.title(),
                     "logos": [{"href": "https://example.invalid/x.png"}]},
            "stats": [{"name": k, "type": k.lower(), "value": v, "displayValue": str(v)} for k, v in stats.items()] +
                     [{"name": "overall", "displayValue": "1-1"}]}

def _soccer(*rows):
    """rows: (abbreviation, played, wins, draws, losses, points), in table order."""
    return {"name": "English Premier League", "abbreviation": "Premier League", "children": [{
        "name": "2026-27 English Premier League", "abbreviation": "2026-2027", "standings": {"name": "overall", "entries": [
            _entry(a, gamesPlayed=float(p), wins=float(w), ties=float(d), losses=float(lo), points=float(pts),
                   rank=float(i + 1))
            for i, (a, p, w, d, lo, pts) in enumerate(rows)]}}]}

def _conf(name, abbr, rows):
    """rows: (abbreviation, wins, losses, seed), in the scrambled order ESPN sends them."""
    return {"name": name, "abbreviation": abbr, "standings": {"entries": [
        _entry(a, wins=float(w), losses=float(lo), winPercent=w / float(w + lo), playoffSeed=float(seed), gamesBehind=0.0)
        for a, w, lo, seed in rows]}}

EPL = _soccer(("ARS", 12, 9, 2, 1, 29), ("MNC", 12, 8, 2, 2, 26), ("BHA", 12, 7, 3, 2, 24), ("LIV", 12, 7, 2, 3, 23),
              ("BOU", 12, 6, 4, 2, 22), ("CHE", 12, 6, 3, 3, 21), ("AVL", 12, 6, 2, 4, 20), ("NEW", 12, 5, 4, 3, 19),
              ("TOT", 12, 5, 3, 4, 18), ("MAN", 12, 5, 2, 5, 17), ("WOL", 12, 0, 3, 9, 3))
NBA = {"name": "National Basketball Association", "abbreviation": "NBA", "children": [
    _conf("Eastern Conference", "East", [("MIL", 4, 18, 15), ("BKN", 5, 16, 14), ("DET", 18, 4, 1), ("NY", 15, 6, 3),
                                         ("CLE", 16, 6, 2), ("BOS", 14, 8, 4), ("ORL", 13, 9, 5), ("MIA", 12, 9, 6)]),
    _conf("Western Conference", "West", [("OKC", 21, 1, 1), ("LAL", 15, 5, 3), ("DEN", 16, 5, 2), ("HOU", 14, 6, 4),
                                         ("SA", 14, 7, 5), ("UTAH", 6, 15, 6)])]}
NHL = {"children": [{"name": "Eastern Conference", "abbreviation": "East", "standings": {"entries": [
    _entry("CAR", wins=21.0, losses=3.0, otLosses=3.0, points=45.0, playoffSeed=1.0, gamesPlayed=27.0),
    _entry("NJ", wins=18.0, losses=5.0, otLosses=4.0, points=40.0, playoffSeed=2.0, gamesPlayed=27.0),
    _entry("OTT", wins=18.0, losses=6.0, otLosses=3.0, points=39.0, playoffSeed=3.0, gamesPlayed=27.0),
    _entry("FLA", wins=16.0, losses=8.0, otLosses=3.0, points=35.0, playoffSeed=4.0, gamesPlayed=27.0),
    _entry("TB", wins=15.0, losses=8.0, otLosses=4.0, points=34.0, playoffSeed=5.0, gamesPlayed=27.0)]}}]}
T0 = 1796198400.0                              # 2026-12-02 08:00 UTC

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(answer=None, **kw):
    f = FakeTime()
    asked = []
    def fetch(url, limit=0):
        asked.append(url)
        if isinstance(answer, Exception):
            raise answer
        return answer
    a = App(persist=False, now=f.now, mono=f.mono, fetch=fetch)
    a.s.update(kw)
    a.hint_until = 0
    return a, f, asked

def previews():
    a, f, _ = _app(EPL, league=4)
    one = a.view(a.fetch(), "", f.now(), f.mono())
    b, f, _ = _app(NBA)
    two = b.view(b.fetch(), "", f.now(), f.mono())
    c, f, _ = _app(NHL, league=3)
    three = c.view(c.fetch(), "", f.now(), f.mono())
    return [("1_soccer.png", one), ("2_conference.png", two), ("3_hockey.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    e = parse(EPL, "soccer")
    check("one table has no group name", (len(e), e[0][0], len(e[0][1])), (1, "", 11))
    check("soccer rows: played and points", (e[0][1][0], e[0][1][10]),
          (dict(rank=1, team="ARS", rec="P12", val="29"), dict(rank=11, team="WOL", rec="P12", val="3")))
    n = parse(NBA, "basketball")
    check("conferences", [(g, len(rows)) for g, rows in n], [("EAST", 8), ("WEST", 6)])
    check("sorted by seed although ESPN sends them mixed", [r["team"] for r in n[0][1]],
          ["DET", "CLE", "NY", "BOS", "ORL", "MIA", "BKN", "MIL"])
    check("ranks count from 1 within the list sent", [r["rank"] for r in n[0][1]], list(range(1, 9)))
    check("won-lost and share", (n[0][1][0], n[1][1][0]["val"], n[0][1][7]["val"]),
          (dict(rank=1, team="DET", rec="18-4", val=".818"), ".955", ".182"))
    h = parse(NHL, "hockey")
    check("hockey rows", h[0][1][0], dict(rank=1, team="CAR", rec="21-3-3", val="45"))
    check("football with a tie", (row(_entry("BUF", wins=10.0, losses=1.0, ties=1.0), "football"),
                                  row(_entry("NYJ", wins=0.0, losses=0.0, ties=0.0), "football"),
                                  row(_entry("KC", wins=12.0, losses=0.0, winPercent=1.0), "football")["val"]),
          (dict(rank=None, team="BUF", rec="10-1-1", val=".875"), dict(rank=None, team="NYJ", rec="0-0", val="-"), "1.000"))
    check("missing statistics", (row({"team": {"abbreviation": "abc"}}, "soccer"), row({"team": {"abbreviation": "abc"},
          "stats": [None, {"name": "wins", "value": "9"}, {"name": 5}, {"name": "losses", "value": 2.0}]}, "basketball"),
          row(_entry("X", wins=1.0, losses=1.0, ties=1.0), "soccer")["rec"], row({"team": {"abbreviation": "x"}}, "hockey")),
          (dict(rank=None, team="ABC", rec="P-", val="-"), dict(rank=None, team="ABC", rec="--2", val="-"), "P3",
           dict(rank=None, team="X", rec="-----", val="-")))
    check("no team, no row", [row(x, "soccer") for x in (None, {}, {"team": None}, {"team": {"abbreviation": "\u4e2d"}}, 7)],
          [None] * 5)
    check("names", (row({"team": {"shortDisplayName": "\u00c5lesund FK"}}, "soccer")["team"],
                    row({"team": {"abbreviation": "", "displayName": "Real Madrid"}}, "soccer")["team"]), ("ALESU", "REAL"))
    mixed = {"children": [{"abbreviation": "A", "standings": {"entries": [
        _entry("TWO", wins=1.0, losses=1.0, rank=2.0), _entry("NIL", wins=1.0, losses=1.0), _entry("ONE", wins=1.0, losses=1.0,
                                                                                               rank=1.0)]}},
        {"name": "Empty", "standings": {"entries": []}}, None,
        {"name": "Group B", "children": [{"name": "Deep", "standings": {"entries": [_entry("DD", wins=3.0, losses=0.0)]}}]}]}
    m = parse(mixed, "basketball")
    check("a rank missing: the order sent; empty groups dropped; nested groups found",
          [(g, [(r["rank"], r["team"]) for r in rows]) for g, rows in m],
          [("A", [(1, "TWO"), (2, "NIL"), (3, "ONE")]), ("DEEP", [(1, "DD")])])
    check("not a table", [parse(x, "soccer") for x in ({}, [], None, "x", {"children": None}, {"standings": {"entries": 5}})],
          [[]] * 6)
    check("pages", [(g, len(rows)) for g, rows in pages_of(n)], [("EAST", 5), ("EAST", 3), ("WEST", 5), ("WEST", 1)])
    # the page
    a, f, asked = _app(NBA)
    w = a.view(None, "", f.now(), f.mono())
    w2 = a.view(None, "URLError", f.now(), f.mono())
    check("nothing yet", (w["wait"], w["err"], w["league"], w2["err"]), (True, "", "NBA", "URLError"))
    d = a.fetch()
    check("one request, for the league on screen", asked, [URL % ("basketball", "nba")])
    snap = lambda: a.view(d, "", f.now(), f.mono())
    v = snap()
    check("first page", (v["page"], v["pages"], v["group"], v["rows"][0], len(v["rows"]), v["caption"], v["old"]),
          (1, 4, "EAST", ("1", "DET", "18-4", ".818"), 5, CAPTION, False))
    a.on_key("F9", d); p2 = snap()
    check("F9: the rest of the conference", (p2["page"], p2["group"], [r[0] for r in p2["rows"]], p2["hint"]),
          (2, "EAST", ["6", "7", "8"], True))
    a.on_key("F9", d); p3 = snap()
    check("then the next conference from rank 1", (p3["page"], p3["group"], p3["rows"][0][:2]), (3, "WEST", ("1", "OKC")))
    a.on_key("F9", d); a.on_key("F9", d); check("wraps", snap()["page"], 1)
    a.on_key("F10", d); check("F10 goes back and wraps", (snap()["page"], snap()["group"]), (4, "WEST"))
    f.go(6); check("the hint goes away", snap()["hint"], False)
    a.fetch(); f.go(POLL_S - 120); a.fetch(); check("no second request within the hour", len(asked), 1)
    f.go(120); d = a.fetch(); check("then one", len(asked), 2)
    f.go(3 * POLL_S + 1); check("old after three hours without an answer", snap()["old"], True)
    a.on_key("F11", d); w3 = snap()
    check("F11: next league, first page, waits for its answer", (a.s["league"], a.page, w3["league"], w3["wait"]),
          (1, 0, "NFL", True))
    a.fetch(); check("and asks for it", asked[-1], URL % ("football", "nfl"))
    for _ in range(len(LEAGUES) - 1):
        a.on_key("F11", d)
    check("league wraps", a.s["league"], 0)
    a.on_key("F9", None); check("keys without data", a.page, 0)
    b, f, _ = _app({"children": []}, league=2)
    v0 = b.view(b.fetch(), "", f.now(), f.mono())
    check("no table", (v0["wait"], v0["pages"]), (False, 0))
    b.on_key("F9", b.fetch()); b.on_key("F10", b.fetch())
    c, f, _ = _app(OSError("offline"))
    try:
        c.fetch(); check("a failed request raises for the poller", True, False)
    except OSError:
        pass
    s, f, _ = _app(EPL, league=4)
    s.page = 99
    sv = s.view(s.fetch(), "", f.now(), f.mono())
    check("soccer page, a page number past the end is pulled back",
          (sv["page"], sv["pages"], sv["group"], sv["rows"], sv["caption"]),
          (3, 3, "", [("11", "WOL", "P12", "3")], "PLAYED / POINTS"))
    k, f, _ = _app(NHL, league=3)
    hv = k.view(k.fetch(), "", f.now(), f.mono())
    check("hockey page", (hv["rows"][1], hv["caption"]), (("2", "NJ", "18-5-4", "40"), "W-L-OTL / POINTS"))
    wide = dict(v, group="AMERICAN FOOTBALL CONFERENCE", page=12, pages=12,
                rows=[("36", "WWWWW", "123-123-12", "1.000")] * 5, league="LA LIGA")
    for sn in [x[1] for x in previews()] + [w, w2, w3, v, p2, p3, v0, sv, hv, wide, dict(wide, hint=True, old=True),
                                           dict(v0, hint=True), dict(w2, hint=True), dict(v, rows=[])]:
        render(sn)
    print("standings sim:", "ok" if ok else "FAILED")
    return ok
