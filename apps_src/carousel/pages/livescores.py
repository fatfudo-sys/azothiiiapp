"""ROG AZOTH II live scores -- today's games of one league, one game per screen.

The two teams' abbreviations and the score in large print, and under them the state of the game: LIVE with
the period and the clock in red, FINAL, or the start time in this PC's local time. Games in play come first,
then the finished ones, then those still to start. F11 walks through the leagues: NBA, NFL, MLB, NHL,
Premier League, La Liga and the Champions League.
Keys (only these are swallowed, normal typing is untouched):
  F9 next game   F10 previous game   F11 next league   F12 quit
Data: ESPN's public scoreboard (site.api.espn.com), an unofficial source without any guarantee; read every
minute while a game is in play, otherwise every 10 minutes. Text only: no logos or league artwork.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, unicodedata
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+DOWN": "F11", "INS+ENTER": "F11"}
URL = "https://site.api.espn.com/apis/site/v2/sports/%s/%s/scoreboard"
LEAGUES = [("NBA", "basketball", "nba"), ("NFL", "football", "nfl"), ("MLB", "baseball", "mlb"), ("NHL", "hockey", "nhl"),
           ("EPL", "soccer", "eng.1"), ("LA LIGA", "soccer", "esp.1"), ("UCL", "soccer", "uefa.champions")]
LIVE_S, IDLE_S = 60, 600                       # seconds between two requests: a game in play / none
BROWSE_S = 120                                 # seconds until a page left on some game shows the first one again
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

def clean(s):
    """Text in the letters this screen can draw: accents folded away, upper case, other signs dropped."""
    s = unicodedata.normalize("NFKD", s if isinstance(s, str) else "")
    s = "".join(ch if ch.isascii() and (ch.isalnum() or ch in " :-+./%,'!?$=<>()#&_") else " " for ch in s
                if not unicodedata.combining(ch)).upper()
    return " ".join(s.split())

def iso_time(s):
    """'2026-12-02T00:00Z' or '2026-12-02T00:00:00Z' -> seconds since 1970, None when it is not such a text."""
    try:
        d = datetime.datetime.strptime(str(s)[:16], "%Y-%m-%dT%H:%M")
    except ValueError:
        return None
    return d.replace(tzinfo=datetime.timezone.utc).timestamp()

def _dict(v):
    return v if isinstance(v, dict) else {}

def live_text(sport, status):
    """What to print after LIVE: Q3 5:42, P2 11:05, 67', TOP 5TH, HALFTIME ..."""
    kind = _dict(status.get("type"))
    short = clean(kind.get("shortDetail"))
    period, clock = status.get("period"), clean(status.get("displayClock"))
    if not isinstance(period, int) or isinstance(period, bool) or period < 1:
        return short
    running = kind.get("name") in ("STATUS_IN_PROGRESS", "STATUS_FIRST_HALF", "STATUS_SECOND_HALF", "STATUS_OVERTIME")
    if sport == "soccer":
        return clock if running and clock and clock != "0'" else short
    if not running or not clock or sport not in ("basketball", "football", "hockey"):
        return short                               # baseball (TOP 5TH), HALFTIME, END OF 3RD, DELAYED
    if sport == "hockey":
        part = "P%d" % period if period <= 3 else "OT" if period == 4 else "SO"
    else:
        part = "Q%d" % period if period <= 4 else "OT" if period == 5 else "%dOT" % (period - 4)
    return part if part == "SO" else "%s %s" % (part, clock)

def _score(v):
    s = "".join(ch for ch in str(v) if ch.isdigit()) if isinstance(v, (str, int)) and not isinstance(v, bool) else ""
    return s[:3] or "-"

def parse(j, sport):
    """ESPN scoreboard -> games in the order they are shown: in play, finished (latest first), still to start.
    A game is dict(id, t, state in/post/pre, a, b, sa, sb, win, text). Team a is on the left: the visiting team
    in the American leagues (A AT B), the home team in soccer (A V B). Events without two teams are left out."""
    out = []
    for n, ev in enumerate(j.get("events") or [] if isinstance(j, dict) else []):
        comp = _dict(ev.get("competitions")[0]) if isinstance(_dict(ev).get("competitions"), list) and ev["competitions"] \
            else {}
        teams = [c for c in comp.get("competitors") or [] if isinstance(c, dict)] \
            if isinstance(comp.get("competitors"), list) else []
        if len(teams) != 2:
            continue
        first = "home" if sport == "soccer" else "away"
        teams.sort(key=lambda c: c.get("homeAway") != first)       # stable: an odd answer keeps its own order
        names = [(clean(_dict(c.get("team")).get("abbreviation")) or clean(_dict(c.get("team")).get("shortDisplayName"))
                  or "?")[:5].strip() for c in teams]
        status = _dict(comp.get("status")) or _dict(ev.get("status"))
        kind = _dict(status.get("type"))
        state = kind.get("state") if kind.get("state") in ("in", "post") else "pre"
        g = dict(id=str(ev.get("id") or n), t=iso_time(ev.get("date") or comp.get("date")), state=state,
                 a=names[0], b=names[1], sa="", sb="", win="", text="")
        if state != "pre":
            g["sa"], g["sb"] = _score(teams[0].get("score")), _score(teams[1].get("score"))
            g["text"] = live_text(sport, status) if state == "in" else clean(kind.get("shortDetail")) or "FINAL"
        elif kind.get("name") not in (None, "STATUS_SCHEDULED"):
            g["text"] = clean(kind.get("shortDetail"))             # POSTPONED, CANCELED, TBD
        if state == "post":
            g["win"] = "a" if teams[0].get("winner") is True else "b" if teams[1].get("winner") is True else ""
        out.append(g)
    order = {"in": 0, "post": 1, "pre": 2}
    out.sort(key=lambda g: (order[g["state"]], -(g["t"] or 0) if g["state"] == "post" else (g["t"] or 9e12)))
    return out

def next_poll(games, now):
    """Seconds until the next request: a minute while a game is in play or should have just begun, the time left
    until the next start when that is sooner than the usual ten minutes."""
    if any(g["state"] == "in" for g in games):
        return LIVE_S
    starts = [g["t"] - now for g in games if g["state"] == "pre" and g["t"] is not None and not g["text"]]
    if any(-1800 < s <= 0 for s in starts):
        return LIVE_S
    return int(max(LIVE_S, min([IDLE_S] + [s for s in starts if s > 0])))

def when_text(t, now, local=time.localtime):
    """(clock, day) of a start time in local time: ('19:30', 'TODAY'), ('03:00', 'TOMORROW'), ('20:10', 'FRI 19/2')."""
    if t is None:
        return "--:--", "TIME NOT SET"
    try:
        lt, today, tomorrow = local(t), local(now), local(now + 86400)
    except (OverflowError, OSError, ValueError):
        return "--:--", "TIME NOT SET"
    day = "TODAY" if lt[:3] == today[:3] else "TOMORROW" if lt[:3] == tomorrow[:3] else \
        "%s %d/%d" % (DAYS[lt.tm_wday], lt.tm_mday, lt.tm_mon)
    return "%02d:%02d" % (lt.tm_hour, lt.tm_min), day

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, local=time.localtime, fetch=None):
        self.persist, self.now, self.mono, self.local = persist, now, mono, local
        d = {"league": 0}
        self.s = load_settings(d) if persist else d
        if not 0 <= self.s["league"] < len(LEAGUES): self.s["league"] = 0
        self.get_json = fetch or http_json
        self.cache = {}                            # league -> its last answer, so that F11 does not ask again at once
        self.poller = Poller(self.fetch, IDLE_S)
        self.sel, self.browse_until = None, 0.0    # id of the game being looked at; None = the first
        self.hint_until = mono() + 8
    def fetch(self):
        """One request for the league on screen (none if it was read less than a minute ago)."""
        i, now = self.s["league"], self.now()
        d = self.cache.get(i)
        if not d or now - d["at"] >= LIVE_S - 5:
            name, sport, league = LEAGUES[i]
            d = dict(league=i, games=parse(self.get_json(URL % (sport, league)), sport), at=now)
            self.cache[i] = d
        self.poller.every = next_poll(d["games"], now)
        return d
    def start(self):
        self.poller.start()
    def stop(self): pass
    def on_key(self, key, data=None):
        if data is None:
            data = self.poller.get()[0]
        games = data["games"] if data and data["league"] == self.s["league"] else []
        if key in ("F9", "F10") and games:
            self.sel = games[(self.pos(games) + (1 if key == "F9" else -1)) % len(games)]["id"]
        elif key == "F11":
            self.s["league"] = (self.s["league"] + 1) % len(LEAGUES)
            self.sel = None
            self.poller.poke()
            if self.persist:
                save_settings(self.s)
        self.browse_until, self.hint_until = self.mono() + BROWSE_S, self.mono() + 5
    def pos(self, games):
        return next((i for i, g in enumerate(games) if g["id"] == self.sel), 0)
    def view(self, data, err, now, mono=0.0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        base = dict(league=LEAGUES[self.s["league"]][0], soccer=LEAGUES[self.s["league"]][1] == "soccer",
                    hint=mono < self.hint_until)
        if not data or data["league"] != self.s["league"]:
            return dict(base, wait=True, err=err)
        if self.sel is not None and mono >= self.browse_until:
            self.sel = None
        games = data["games"]
        live = any(g["state"] == "in" for g in games)
        base.update(wait=False, n=len(games), old=now - data["at"] > (5 * LIVE_S if live else 3 * IDLE_S))
        if not games:
            return base
        i = self.pos(games)
        g = games[i]
        clock, day = when_text(g["t"], now, self.local) if g["state"] == "pre" else ("", "")
        return dict(base, i=i, state=g["state"], a=g["a"], b=g["b"], sa=g["sa"], sb=g["sb"], win=g["win"], text=g["text"],
                    clock=clock, day=day, lives=sum(1 for x in games if x["state"] == "in"))
    def snapshot(self):
        data, at, err, ver = self.poller.get()
        return self.view(data, err, self.now(), self.mono())

ACCENT = SYS_ORANGE

def hint_text():
    """The key hint, with the chords as they are pressed here (worked out when drawn: the kit's INS table comes later).
    The longest that fits the line: with the key for the previous game if there is room."""
    nxt, back, league = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
    options = ("%s> %s< %s LEAGUE" % (nxt, back, league), "%s NEXT  %s LEAGUE" % (nxt, league), "%s> %s LEAGUE" % (nxt, league))
    return next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1])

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
    """A state without a game: a word in the middle and up to two small lines under it."""
    size = fit_size(title, R - L + 1, (12, 11, 10, 9), 0.17)
    csmooth(cv, title, 26, size, color, 0.17)
    for i, (text, col) in enumerate(lines):
        csmooth(cv, clip(text, R - L + 1, 7), 46 + i * 11, 7, col)

def middle(cv, s, cx, y, width, sizes, color, weight=0.15):
    """Text centred on cx at the largest of the sizes that fits; y is its top at the largest size."""
    size = fit_size(s, width, sizes, weight)
    csmooth(cv, clip(s, width, size, weight), y + (sizes[0] - size) // 2, size, color, weight, cx)

def render(s):
    cv = Canvas()
    hint = hint_text()
    if s["wait"]:
        header(cv, s["league"], ACCENT)
        if s["err"]:
            message(cv, "NO DATA", SYS_ORANGE, [(err_words(s["err"]), LABEL2), ("RETRYING", GRAY2)])
        else:
            message(cv, "LOADING", LABEL2, [("ESPN SCOREBOARD", GRAY2)])
        if s["hint"]:
            footer(cv, hint)
        return cv
    right = "OLD" if s["old"] else "%d/%d" % (s["i"] + 1, s["n"]) if s["n"] else ""
    header(cv, s["league"], ACCENT, right, SYS_ORANGE if s["old"] else LABEL2)
    if not s["n"]:
        message(cv, "NO GAMES TODAY", LABEL2, [("ESPN SCOREBOARD", GRAY2)])
        if s["hint"]:
            footer(cv, hint)
        return cv
    xa, xb, state = L + 27, R - 27, s["state"]
    dim = lambda side: LABEL2 if s["win"] and s["win"] != side else LABEL
    middle(cv, s["a"], xa, 15, 46, (11, 10, 9, 8), dim("a"), 0.17)
    middle(cv, s["b"], xb, 15, 46, (11, 10, 9, 8), dim("b"), 0.17)
    csmooth(cv, "V" if s["soccer"] else "AT", 18, 7, GRAY2)
    if state == "pre":
        csmooth(cv, s["clock"], 32, 19, LABEL, 0.17)
        day = s["text"] or s["day"]
        csmooth(cv, clip(day, R - L + 1, 9), 59, 9, SYS_ORANGE if s["text"] else LABEL2, 0.16)
    else:
        middle(cv, s["sa"], xa, 31, 52, (22, 20, 18), dim("a"), 0.17)
        middle(cv, s["sb"], xb, 31, 52, (22, 20, 18), dim("b"), 0.17)
        if state == "in":                          # red capsule: the game is in play
            text = clip(("LIVE " + s["text"]).strip(), R - L - 13, 8, 0.17)
            w = smooth_width(text, 8, 0.17) + 14
            cv.rrect(CX - w // 2, 58, w, 14, 7, SYS_RED)
            csmooth(cv, text, 61, 8, BLACK, 0.17)
        else:
            csmooth(cv, clip(s["text"], R - L + 1, 9, 0.16), 60, 9, LABEL2, 0.16)
    if s["hint"]:
        footer(cv, hint)
    elif 1 < s["n"] <= 16:                         # one dot per game, red for those in play
        for k in range(s["n"]):
            col = LABEL if k == s["i"] else SYS_RED if k < s["lives"] else GRAY3
            cv.dot(CX + 0.5 - 3 * (s["n"] - 1) + 6 * k, 80.5, 1.6, col)
    return cv

# the shape of a real answer (trimmed to what the page reads, plus a little it must ignore)
def _team(abbr, score, home, winner=None):
    d = {"id": "1", "homeAway": "home" if home else "away", "score": score,
         "team": {"abbreviation": abbr, "displayName": abbr.title(), "shortDisplayName": abbr.title()}}
    if winner is not None:
        d["winner"] = winner
    return d

def _event(eid, date, away, home, state="pre", name=None, short="", period=0, clock="0:00"):
    """away / home: (abbreviation, score) or (abbreviation, score, winner)."""
    name = name or {"pre": "STATUS_SCHEDULED", "in": "STATUS_IN_PROGRESS", "post": "STATUS_FINAL"}[state]
    status = {"clock": 0.0, "displayClock": clock, "period": period,
              "type": {"id": "1", "name": name, "state": state, "completed": state == "post", "shortDetail": short}}
    return {"id": eid, "date": date, "name": "x at y", "shortName": "%s @ %s" % (away[0], home[0]), "status": status,
            "competitions": [{"id": eid, "date": date, "status": status,
                              "competitors": [_team(*home[:2], True, *home[2:]), _team(*away[:2], False, *away[2:])]}]}

T0 = 1796198400.0                              # 2026-12-02 08:00 UTC
NBA = {"leagues": [{"abbreviation": "NBA"}], "day": {"date": "2026-12-01"}, "events": [
    _event("401910068", "2026-12-02T00:00Z", ("IND", "124", True), ("CLE", "107", False), "post", short="Final", period=4),
    _event("401910072", "2026-12-02T01:30Z", ("TOR", "114", False), ("HOU", "119", True), "post", short="Final/OT",
           period=5),
    _event("401910074", "2026-12-02T03:00Z", ("UTAH", "114", True), ("GS", "110", False), "post", short="Final", period=4),
    _event("401910075", "2026-12-02T04:00Z", ("MIN", "103"), ("POR", "92"), "in", short="5:33 - 4th", period=4,
           clock="5:33"),
    _event("401910080", "2026-12-03T00:30Z", ("BOS", "0"), ("NY", "0"), short="12/2 - 7:30 PM EST")]}
EPL = {"events": [
    _event("740901", "2026-12-02T19:30Z", ("CRY", "0"), ("CHE", "0"), short="Scheduled", clock="0'"),
    _event("740902", "2026-12-02T20:15Z", ("BHA", "0"), ("BOU", "0"), short="Scheduled", clock="0'"),
    _event("740899", "2026-12-01T20:00Z", ("TOT", "1", False), ("ARS", "3", True), "post", "STATUS_FULL_TIME", "FT", 2,
           "90'+6'")]}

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
    def fetch(url):
        asked.append(url)
        if isinstance(answer, Exception):
            raise answer
        return answer
    a = App(persist=False, now=f.now, mono=f.mono, local=time.gmtime, fetch=fetch)
    a.s.update(kw)
    a.hint_until = 0
    return a, f, asked

def previews():
    a, f, _ = _app(NBA)
    one = a.view(a.fetch(), "", f.now(), f.mono())
    a.on_key("F9", a.fetch()); a.on_key("F9", a.fetch()); a.hint_until = 0
    two = a.view(a.fetch(), "", f.now(), f.mono())
    b, f, _ = _app(EPL, league=4)
    b.on_key("F9", b.fetch()); b.hint_until = 0
    three = b.view(b.fetch(), "", f.now(), f.mono())
    return [("1_live.png", one), ("2_final.png", two), ("3_upcoming.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    g = parse(NBA, "basketball")
    check("live first, then the finished ones from the latest, then those to come",
          [(x["a"], x["b"], x["state"]) for x in g],
          [("MIN", "POR", "in"), ("UTAH", "GS", "post"), ("TOR", "HOU", "post"), ("IND", "CLE", "post"), ("BOS", "NY", "pre")])
    check("live game", (g[0]["sa"], g[0]["sb"], g[0]["text"], g[0]["win"], g[0]["t"]), ("103", "92", "Q4 5:33", "", T0 - 14400))
    check("finished games", [(x["sa"], x["sb"], x["text"], x["win"]) for x in g[1:4]],
          [("114", "110", "FINAL", "a"), ("114", "119", "FINAL/OT", "b"), ("124", "107", "FINAL", "a")])
    check("game to come has no score", (g[4]["sa"], g[4]["sb"], g[4]["text"]), ("", "", ""))
    e = parse(EPL, "soccer")
    check("soccer: home team on the left", [(x["a"], x["b"], x["state"], x["sa"], x["sb"], x["text"], x["win"]) for x in e],
          [("ARS", "TOT", "post", "3", "1", "FT", "a"), ("CHE", "CRY", "pre", "", "", "", ""),
           ("BOU", "BHA", "pre", "", "", "", "")])
    st = lambda name, period, clock, short="": {"period": period, "displayClock": clock,
                                                "type": {"name": name, "state": "in", "shortDetail": short}}
    IP = "STATUS_IN_PROGRESS"
    cases = [("basketball", IP, 3, "5:42", ""), ("basketball", IP, 5, "2:10", ""), ("basketball", IP, 6, "0:40", ""),
             ("football", "STATUS_HALFTIME", 2, "0:00", "Halftime"), ("football", "STATUS_END_PERIOD", 3, "0:00", "End of 3rd"),
             ("hockey", IP, 2, "11:05", ""), ("hockey", IP, 4, "3:20", ""), ("hockey", IP, 5, "0:00", ""),
             ("soccer", "STATUS_SECOND_HALF", 2, "67'", ""), ("soccer", "STATUS_FIRST_HALF", 1, "45'+2'", ""),
             ("soccer", "STATUS_HALFTIME", 1, "45'", "HT"), ("baseball", IP, 5, "0:00", "Top 5th"),
             ("basketball", IP, None, None, "2nd Qtr"), ("basketball", IP, True, "1:00", "")]
    check("what follows LIVE", [live_text(c[0], st(*c[1:])) for c in cases] + [live_text("basketball", {})],
          ["Q3 5:42", "OT 2:10", "2OT 0:40", "HALFTIME", "END OF 3RD", "P2 11:05", "OT 3:20", "SO", "67'", "45'+2'", "HT",
           "TOP 5TH", "2ND QTR", "", ""])
    odd = {"events": [None, 5, {}, {"id": "a", "competitions": []}, {"id": "b", "competitions": [{"competitors": [{}]}]},
                      {"id": "c", "competitions": [{"competitors": [{"team": None, "score": None}, {"score": 7.5}]}]},
                      {"id": "d", "date": "soon", "status": {"type": {"state": "in"}}, "competitions": [{"competitors": [
                          {"homeAway": "home", "team": {"abbreviation": "S\u00e3o Paulo FC"}, "score": "12345"},
                          {"homeAway": "away", "team": {"shortDisplayName": "\u00d6rebro"}, "score": {"value": 2}}]}]},
                      _event("e", "2026-12-02T23:00Z", ("AAA", "0"), ("BBB", "0"), "pre", "STATUS_POSTPONED", "Postponed")]}
    o = parse(odd, "hockey")
    check("odd entries", [(x["id"], x["state"], x["a"], x["b"], x["sa"], x["sb"], x["text"], x["t"] is None) for x in o],
          [("d", "in", "OREBR", "SAO P", "-", "123", "", True), ("e", "pre", "AAA", "BBB", "", "", "POSTPONED", False),
           ("c", "pre", "?", "?", "", "", "", True)])
    check("not a scoreboard", [parse(x, "soccer") for x in ({}, [], None, "x", {"events": None}, {"events": {}})], [[]] * 6)
    check("poll: live", next_poll(g, T0), LIVE_S)
    check("poll: nothing on", (next_poll(e, T0), next_poll([], T0), next_poll(g[1:4], T0)), (IDLE_S, IDLE_S, IDLE_S))
    kick = e[1]["t"]
    check("poll: at the next start, and every minute once it should have begun",
          (next_poll(e, kick - 200), next_poll(e, kick - 20), next_poll(e, kick + 300), next_poll(e, kick + 9000)),
          (200, LIVE_S, LIVE_S, IDLE_S))
    check("poll: a postponed game is not waited for", next_poll(o[1:2], o[1]["t"] + 60), IDLE_S)
    check("start time", (when_text(T0 + 3600, T0, time.gmtime), when_text(T0 + 19 * 3600, T0, time.gmtime),
                         when_text(T0 + 80 * 86400, T0, time.gmtime), when_text(None, T0), when_text(1e30, T0)),
          (("09:00", "TODAY"), ("03:00", "TOMORROW"), ("08:00", "SAT 20/2"), ("--:--", "TIME NOT SET"),
           ("--:--", "TIME NOT SET")))
    # the page
    a, f, asked = _app(NBA)
    w = a.view(None, "", f.now(), f.mono())
    check("nothing yet", (w["wait"], w["err"], w["league"]), (True, "", "NBA"))
    w2 = a.view(None, "URLError", f.now(), f.mono())
    d = a.fetch()
    check("one request, for the league on screen", asked, [URL % ("basketball", "nba")])
    check("a minute until the next one", a.poller.every, LIVE_S)
    v = a.view(d, "", f.now(), f.mono())
    check("first game", (v["i"], v["n"], v["a"], v["b"], v["sa"], v["sb"], v["state"], v["text"], v["lives"], v["old"]),
          (0, 5, "MIN", "POR", "103", "92", "in", "Q4 5:33", 1, False))
    a.on_key("F10", d); p = a.view(d, "", f.now(), f.mono())
    check("previous wraps to the game to come", (p["i"], p["state"], p["clock"], p["day"], p["hint"]),
          (4, "pre", "00:30", "TOMORROW", True))
    a.on_key("F9", d); a.on_key("F9", d)
    check("next", a.view(d, "", f.now(), f.mono())["i"], 1)
    f.go(BROWSE_S - 1); check("stays for two minutes", a.view(d, "", f.now(), f.mono())["i"], 1)
    f.go(1); check("then back to the first", (a.view(d, "", f.now(), f.mono())["i"], a.view(d, "", f.now(), f.mono())["hint"]),
                   (0, False))
    f.go(5 * LIVE_S)
    check("a live score that stopped arriving is old", a.view(d, "TimeoutError", f.now(), f.mono())["old"], True)
    a.on_key("F11", d); w3 = a.view(d, "", f.now(), f.mono())
    check("next league waits for its own answer", (a.s["league"], w3["league"], w3["wait"]), (1, "NFL", True))
    a.fetch(); check("and asks for it", asked[-1], URL % ("football", "nfl"))
    for _ in range(len(LEAGUES) - 1):
        a.on_key("F11", d)
    a.fetch(); n = len(asked); a.fetch()
    check("league wraps, a fresh answer is not asked for again", (a.s["league"], len(asked)), (0, n))
    f.go(LIVE_S); a.fetch(); check("but after a minute it is", len(asked), n + 1)
    b, f, _ = _app({"events": []})
    v0 = b.view(b.fetch(), "", f.now(), f.mono())
    check("no games", (v0["wait"], v0["n"], b.poller.every), (False, 0, IDLE_S))
    b.on_key("F9", b.fetch()); check("keys without games", b.view(b.fetch(), "", f.now(), f.mono())["n"], 0)
    c, f, _ = _app(OSError("offline"))
    try:
        c.fetch(); check("a failed request raises for the poller", True, False)
    except OSError:
        pass
    s, f, _ = _app(EPL, league=4)
    sv = s.view(s.fetch(), "", f.now(), f.mono())
    check("soccer card", (sv["soccer"], sv["a"], sv["b"], sv["sa"], sv["sb"], sv["text"], sv["win"]),
          (True, "ARS", "TOT", "3", "1", "FT", "a"))
    f.go(3 * IDLE_S + 1); check("old after half an hour", s.view(s.cache[4], "", f.now(), f.mono())["old"], True)
    shots = [x[1] for x in previews()] + [w, w2, w3, v, p, v0, sv, dict(v, hint=True, old=True), dict(v0, hint=True),
                                          dict(w2, hint=True), dict(v, n=40, i=30), dict(sv, text="FT (4-3 PENS)")]
    for x in o:
        k, f, _ = _app()
        k.sel = x["id"]; k.browse_until = 1e9
        shots.append(k.view(dict(league=0, games=o, at=f.now()), "", f.now(), f.mono()))
    shots.append(dict(shots[-3], text="DELAYED - RAIN, RESUMES 21:30 LOCAL TIME"))
    for sn in shots:
        render(sn)
    print("livescores sim:", "ok" if ok else "FAILED")
    return ok
