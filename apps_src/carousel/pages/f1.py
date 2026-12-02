"""ROG AZOTH II Formula 1 -- the next race and the championship tables.

Three views: the next Grand Prix (name, place, a countdown and the start in this PC's local time), the top of
the drivers' championship and the top of the constructors' championship, five rows a page. Between seasons the
first view says so and the tables keep the final standings.
Keys (only these are swallowed, normal typing is untouched):
  F9 next view   F10 next session of the weekend / next page of the table   F12 quit
Data: the Jolpica F1 API (api.jolpi.ca, the community successor of the Ergast API), read once an hour.
Unofficial; not associated with Formula 1. Text only: no logos or team artwork.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, unicodedata
# uses: net
KEYS = {0x78: "F9", 0x79: "F10"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10"}
HOST = "https://api.jolpi.ca/ergast/f1/current/"
PATHS = ("next.json", "driverstandings.json", "constructorstandings.json")
POLL_S, ROWS = 3600, 5
RACE_S = 3 * 3600                              # how long after its start a race counts as going on
SESSIONS = (("FirstPractice", "PRACTICE 1"), ("SecondPractice", "PRACTICE 2"), ("ThirdPractice", "PRACTICE 3"),
            ("SprintQualifying", "SPRINT QUALI"), ("SprintShootout", "SPRINT QUALI"), ("Sprint", "SPRINT"),
            ("Qualifying", "QUALIFYING"))
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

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

def start_time(d):
    """{'date': '2026-12-06', 'time': '13:00:00Z'} -> (seconds since 1970, True); a date alone -> (its midnight
    UTC, False); anything else -> (None, False)."""
    d = _dict(d)
    try:
        day = datetime.datetime.strptime(str(d.get("date"))[:10], "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None, False
    try:
        h = datetime.datetime.strptime(str(d.get("time"))[:5], "%H:%M")
    except ValueError:
        return day.timestamp(), False
    return day.timestamp() + h.hour * 3600 + h.minute * 60, True

def parse_next(j):
    """The answer of current/next.json -> dict(name, place, round, sessions) or None between seasons.
    sessions: [(label, time, has a clock time)] in the order they happen, the race among them."""
    table = _dict(_dict(_dict(j).get("MRData")).get("RaceTable"))
    races = [r for r in _list(table.get("Races")) if isinstance(r, dict)]
    if not races:
        return None
    r = races[0]
    t, clock = start_time(r)
    if t is None:
        return None
    loc = _dict(_dict(r.get("Circuit")).get("Location"))
    place = ", ".join(x for x in (clean(loc.get("locality")), clean(loc.get("country"))) if x)
    sessions = [("RACE", t, clock)]
    for key, label in SESSIONS:
        st, sc = start_time(r.get(key))
        if st is not None:
            sessions.append((label, st, sc))
    sessions.sort(key=lambda x: x[1])
    return dict(name=clean(r.get("raceName")) or "GRAND PRIX", place=place, round=clean(str(r.get("round") or "")),
                sessions=sessions)

def parse_table(j, drivers):
    """The answer of current/driverstandings.json or constructorstandings.json -> dict(season, round, rows);
    a row is (position, name, points). Rows without a name are left out."""
    table = _dict(_dict(_dict(j).get("MRData")).get("StandingsTable"))
    first = _dict((_list(table.get("StandingsLists")) or [None])[0])
    rows = []
    for e in _list(first.get("DriverStandings" if drivers else "ConstructorStandings")):
        e = _dict(e)
        if drivers:
            who = _dict(e.get("Driver"))
            name = clean(who.get("familyName")) or clean(who.get("code")) or clean(who.get("driverId"))
        else:
            name = clean(_dict(e.get("Constructor")).get("name"))
        if not name:
            continue
        pos = clean(str(e.get("position") or e.get("positionText") or "-"))[:2]
        pts = clean(str(e.get("points") if e.get("points") is not None else "-"))[:6]
        rows.append((pos, name, pts[:-2] if pts.endswith(".0") else pts))
    return dict(season=clean(str(first.get("season") or table.get("season") or "")),
                round=clean(str(first.get("round") or table.get("round") or "")), rows=rows)

def parse(answers):
    """The three answers (next race, drivers, constructors) -> what the page keeps."""
    return dict(next=parse_next(answers[0]), drivers=parse_table(answers[1], True), teams=parse_table(answers[2], False))

def countdown(secs):
    """4D 5H, 5H 12M, 12M: two units at most, rounded down."""
    secs = max(0, int(secs))
    if secs >= 86400: return "%dD %dH" % (secs // 86400, secs % 86400 // 3600)
    if secs >= 3600: return "%dH %dM" % (secs // 3600, secs % 3600 // 60)
    return "%dM" % (secs // 60)

def local_text(t, clock, local=time.localtime):
    """SUN 6 DEC 13:00 in local time; without a clock time only the date (of the UTC day, which is all we know)."""
    try:
        lt = local(t) if clock else time.gmtime(t)
    except (OverflowError, OSError, ValueError):
        return ""
    day = "%s %d %s" % (DAYS[lt.tm_wday], lt.tm_mday, MONTHS[lt.tm_mon - 1])
    return "%s %02d:%02d" % (day, lt.tm_hour, lt.tm_min) if clock else day

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, local=time.localtime, fetch=None):
        self.persist, self.now, self.mono, self.local = persist, now, mono, local
        d = {"view": 0}
        self.s = load_settings(d) if persist else d
        if not 0 <= self.s["view"] <= 2: self.s["view"] = 0
        self.get_json = fetch or http_json
        self.poller = Poller(lambda: parse([self.get_json(HOST + p) for p in PATHS]), POLL_S)
        self.page, self.session = 0, None          # page of a table; session of the weekend (None = the race)
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def on_key(self, key, data=None):
        if data is None:
            data = self.poller.get()[0]
        if key == "F9":
            self.s["view"] = (self.s["view"] + 1) % 3
            self.page, self.session = 0, None
            if self.persist:
                save_settings(self.s)
        elif key == "F10" and data:
            if self.s["view"] == 0:
                labels = [x[0] for x in (data["next"] or {}).get("sessions", [])]
                if labels:
                    i = labels.index(self.session) if self.session in labels else labels.index("RACE")
                    self.session = labels[(i + 1) % len(labels)]
            else:
                rows = data["drivers" if self.s["view"] == 1 else "teams"]["rows"]
                self.page = (self.page + 1) % max(1, -(-len(rows) // ROWS))
        self.hint_until = self.mono() + 5
    def view(self, data, at, err, now, mono=0.0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        base = dict(view=self.s["view"], hint=mono < self.hint_until)
        if data is None:
            return dict(base, wait=True, err=err)
        base.update(wait=False, old=now - at > 3 * POLL_S)
        if self.s["view"]:
            t = data["drivers" if self.s["view"] == 1 else "teams"]
            pages = max(1, -(-len(t["rows"]) // ROWS))
            page = self.page = min(self.page, pages - 1)
            return dict(base, rows=t["rows"][page * ROWS:(page + 1) * ROWS], page=page + 1, pages=pages,
                        season=t["season"], round=t["round"])
        n = data["next"]
        if not n:
            return dict(base, off=True, season=data["drivers"]["season"])
        label, t, clock = next((x for x in n["sessions"] if x[0] == self.session), None) or \
            next(x for x in n["sessions"] if x[0] == "RACE")
        left = t - now
        if not clock:                              # only the day is known: count whole days
            state, count = ("soon", "%dD" % (left // 86400 + 1)) if left > 0 else ("now", "TODAY") if left > -86400 \
                else ("over", "")
        else:
            state = "soon" if left > 0 else "now" if left > -(RACE_S if label == "RACE" else 3600) else "over"
            count = countdown(left) if left > 0 else ""
        return dict(base, off=False, name=n["name"], place=n["place"], round=n["round"], label=label, state=state,
                    count=count, when=local_text(t, clock, self.local))
    def snapshot(self):
        data, at, err, ver = self.poller.get()
        return self.view(data, at, err, self.now(), self.mono())

ACCENT = SYS_RED
TITLES = ("F1", "F1 DRIVERS", "F1 TEAMS")

def clip(s, width, size, weight=0.15):
    """The text cut at the right until it fits the width."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
    """Left-aligned text at the largest of the sizes that fits (cut when even the smallest is too wide); y is its top
    at the largest size, smaller sizes sit on the same base line."""
    size = fit_size(s, width, sizes, weight)
    draw_smooth(cv, clip(s, width, size, weight), x, y + sizes[0] - size, size, color, weight)

def err_words(err):
    """'URLError' -> 'URL ERROR'."""
    return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                   for i, c in enumerate(err)).upper()

def message(cv, title, color, lines):
    """A state without data: a word in the middle and up to two small lines under it."""
    size = fit_size(title, R - L + 1, (12, 11, 10, 9), 0.17)
    csmooth(cv, title, 26, size, color, 0.17)
    for i, (text, col) in enumerate(lines):
        csmooth(cv, clip(text, R - L + 1, 7), 46 + i * 11, 7, col)

def render(s):
    cv = Canvas()
    view = ins_label("F9", INS_KEYS) + " VIEW"
    hint = "%s  %s %s" % (view, ins_label("F10", INS_KEYS), "PAGE" if s["view"] else "SESSION")
    if smooth_width(hint, 7) > R - L + 1:          # INS+1/2 inside the carousel
        hint = hint.replace("SESSION", "NEXT")
    if s["wait"]:
        header(cv, TITLES[s["view"]], ACCENT)
        if s["err"]:
            message(cv, "NO DATA", SYS_ORANGE, [(err_words(s["err"]), LABEL2), ("RETRYING", GRAY2)])
        else:
            message(cv, "LOADING", LABEL2, [("API.JOLPI.CA", GRAY2)])
        if s["hint"]:
            footer(cv, view)
        return cv
    if s["view"]:                                  # a championship table: five rows on rounded cards
        right = "OLD" if s["old"] else "%d/%d" % (s["page"], s["pages"])
        header(cv, TITLES[s["view"]], ACCENT, right, SYS_ORANGE if s["old"] else LABEL2)
        for i, (pos, name, pts) in enumerate(s["rows"]):
            y, lead = 13 + i * 12, pos == "1"
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY5 if lead else GRAY6)
            rsmooth(cv, pos, L + 12, y + 2, 8, ACCENT if lead else GRAY1, 0.16)
            rsmooth(cv, pts, R - 3, y + 2, 8, LABEL, 0.16)
            fitted(cv, name, L + 17, y + 2, R - L - 25 - smooth_width(pts, 8, 0.16), (8, 7), LABEL if lead else LABEL2,
                   0.17 if lead else 0.15)
        if not s["rows"]:
            message(cv, "NO STANDINGS", LABEL2, [("NOTHING PUBLISHED YET", GRAY2)])
        if s["hint"]:
            footer(cv, hint)
        elif s["season"]:
            footer(cv, "%s AFTER ROUND %s" % (s["season"], s["round"]) if s["round"] else "SEASON %s" % s["season"], GRAY2)
        return cv
    if s["off"]:
        header(cv, "F1", ACCENT, "OLD" if s["old"] else "", SYS_ORANGE)
        message(cv, "OFF SEASON", LABEL, [("NO RACE ON THE CALENDAR", LABEL2)] +
                ([("%s: %s STANDINGS" % (ins_label("F9", INS_KEYS), s["season"]), GRAY2)] if s["season"] else []))
        if s["hint"]:
            footer(cv, view)
        return cv
    right = "OLD" if s["old"] else "ROUND %s" % s["round"] if s["round"] else ""
    header(cv, "F1", ACCENT, right, SYS_ORANGE if s["old"] else LABEL2)
    fitted(cv, s["name"], L, 14, R - L + 1, (10, 9, 8, 7), LABEL, 0.16)
    draw_smooth(cv, clip(s["place"], R - L + 1, 7), L, 27, 7, LABEL2)
    if s["state"] == "soon":
        draw_smooth(cv, s["label"] + " IN", L, 39, 7, ACCENT)
        fitted(cv, s["count"], L, 48, R - L + 1, (16, 14, 12), LABEL, 0.17)
    else:
        draw_smooth(cv, s["label"], L, 39, 7, ACCENT)
        word = "UNDER WAY" if s["state"] == "now" and s["count"] != "TODAY" else "TODAY" if s["state"] == "now" else "FINISHED"
        fitted(cv, word, L, 48, R - L + 1, (16, 14, 12), SYS_GREEN if s["state"] == "now" else LABEL2, 0.17)
    if s["hint"]:
        footer(cv, hint)
    else:
        draw_smooth(cv, clip(s["when"], R - L + 1, 8), L, 68, 8, LABEL2)
    return cv

# real answers, trimmed to what the page reads plus a little it must ignore
NEXT = {"MRData": {"series": "f1", "total": "1", "RaceTable": {"season": "2026", "round": "23", "Races": [{
    "season": "2026", "round": "23", "raceName": "Abu Dhabi Grand Prix",
    "Circuit": {"circuitId": "yas_marina", "circuitName": "Yas Marina Circuit",
                "Location": {"lat": "24.4672", "long": "54.6031", "locality": "Abu Dhabi", "country": "UAE"}},
    "date": "2026-12-06", "time": "13:00:00Z", "FirstPractice": {"date": "2026-12-04", "time": "09:30:00Z"},
    "SecondPractice": {"date": "2026-12-04", "time": "13:00:00Z"}, "ThirdPractice": {"date": "2026-12-05", "time": "10:30:00Z"},
    "Qualifying": {"date": "2026-12-05", "time": "14:00:00Z"}}]}}}

def _drivers(*rows):
    return {"MRData": {"total": str(len(rows)), "StandingsTable": {"season": "2026", "round": "22", "StandingsLists": [{
        "season": "2026", "round": "22", "DriverStandings": [
            {"position": str(i + 1), "positionText": str(i + 1), "points": pts, "wins": "0",
             "Driver": {"driverId": name.lower(), "code": name[:3].upper(), "givenName": "X", "familyName": name},
             "Constructors": [{"constructorId": "t", "name": "Team"}]} for i, (name, pts) in enumerate(rows)]}]}}}

def _teams(*rows):
    return {"MRData": {"total": str(len(rows)), "StandingsTable": {"season": "2026", "round": "22", "StandingsLists": [{
        "season": "2026", "round": "22", "ConstructorStandings": [
            {"position": str(i + 1), "positionText": str(i + 1), "points": pts, "wins": "0",
             "Constructor": {"constructorId": name.lower(), "name": name}} for i, (name, pts) in enumerate(rows)]}]}}}

DRIVERS = _drivers(("Antonelli", "427"), ("Verstappen", "316"), ("Russell", "282"), ("Hamilton", "275"), ("Leclerc", "256"),
                   ("Norris", "201"), ("Piastri", "187.5"), ("H\u00fclkenberg", "44"), ("P\u00e9rez", "12"),
                   ("Bortoleto", "6"), ("Lindblad", "0"))
TEAMS = _teams(("Mercedes", "709"), ("Ferrari", "531"), ("Red Bull", "456"), ("McLaren", "388"), ("Aston Martin", "143"),
               ("Williams", "97"), ("Racing Bulls", "71"), ("Haas F1 Team", "66"), ("Alpine F1 Team", "40"), ("Audi", "38"),
               ("Cadillac F1 Team", "9"))
T0 = 1796198400.0                              # 2026-12-02 08:00 UTC, a Wednesday

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(**kw):
    f = FakeTime()
    a = App(persist=False, now=f.now, mono=f.mono, local=time.gmtime)
    a.s.update(kw)
    a.hint_until = 0
    return a, f

def previews():
    data = parse([NEXT, DRIVERS, TEAMS])
    a, f = _app()
    one = a.view(data, T0, "", f.now(), f.mono())
    b, f = _app(view=1)
    two = b.view(data, T0, "", f.now(), f.mono())
    c, f = _app(view=2)
    three = c.view(data, T0, "", f.now(), f.mono())
    return [("1_next_race.png", one), ("2_drivers.png", two), ("3_teams.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    race = 1796562000.0                                    # 2026-12-06 13:00 UTC
    n = parse_next(NEXT)
    check("next race", (n["name"], n["place"], n["round"]), ("ABU DHABI GRAND PRIX", "ABU DHABI, UAE", "23"))
    check("its sessions in order", n["sessions"], [
        ("PRACTICE 1", race - 185400, True), ("PRACTICE 2", race - 172800, True), ("PRACTICE 3", race - 95400, True),
        ("QUALIFYING", race - 82800, True), ("RACE", race, True)])
    off = {"MRData": {"RaceTable": {"season": "2026", "Races": []}}}
    check("between seasons", [parse_next(x) for x in (off, {}, None, [], {"MRData": None}, {"MRData": {"RaceTable": {
        "Races": [{"raceName": "No date"}]}}})], [None] * 6)
    bare = parse_next({"MRData": {"RaceTable": {"Races": [{"date": "2027-03-07", "Circuit": None, "Sprint": {"date": "x"},
                                                           "Qualifying": {"date": "2027-03-06"}}]}}})
    check("a race with a date only", (bare["name"], bare["place"], bare["round"], [x[0] for x in bare["sessions"]],
                                      bare["sessions"][1][2]), ("GRAND PRIX", "", "", ["QUALIFYING", "RACE"], False))
    check("start time", (start_time({"date": "1970-01-02", "time": "01:30:00Z"}), start_time({"date": "1970-01-02"}),
                         start_time({"date": "soon"}), start_time(None), start_time({"date": "1970-01-02", "time": 7})),
          ((91800.0, True), (86400.0, False), (None, False), (None, False), (86400.0, False)))
    d = parse_table(DRIVERS, True)
    check("drivers", (d["season"], d["round"], len(d["rows"]), d["rows"][0], d["rows"][6], d["rows"][7], d["rows"][8]),
          ("2026", "22", 11, ("1", "ANTONELLI", "427"), ("7", "PIASTRI", "187.5"), ("8", "HULKENBERG", "44"),
           ("9", "PEREZ", "12")))
    t = parse_table(TEAMS, False)
    check("constructors", (len(t["rows"]), t["rows"][2], t["rows"][10]),
          (11, ("3", "RED BULL", "456"), ("11", "CADILLAC F1 TEAM", "9")))
    odd = {"MRData": {"StandingsTable": {"season": 2026, "StandingsLists": [{"DriverStandings": [
        None, {}, {"Driver": {}}, {"positionText": "-", "points": 12.0, "Driver": {"code": "abc"}},
        {"position": "2", "Driver": {"driverId": "max_verstappen", "familyName": None}},
        {"position": "3", "points": "1234567.5", "Driver": {"familyName": "\u5468"}}]}]}}}
    check("odd rows", parse_table(odd, True),
          dict(season="2026", round="", rows=[("-", "ABC", "12"), ("2", "MAX_VERSTAPPEN", "-")]))
    check("no table", [parse_table(x, False)["rows"] for x in ({}, None, {"MRData": {"StandingsTable": {"StandingsLists": []}}},
                                                                DRIVERS)], [[]] * 4)
    check("countdown", [countdown(x) for x in (-5, 59, 60, 3599, 3600, 86399, 86400, 4 * 86400 + 5 * 3600 + 59)],
          ["0M", "0M", "1M", "59M", "1H 0M", "23H 59M", "1D 0H", "4D 5H"])
    check("local time", (local_text(race, True, time.gmtime), local_text(race, False, time.gmtime),
                         local_text(race, True, lambda x: time.gmtime(x + 8 * 3600)), local_text(1e30, True)),
          ("SUN 6 DEC 13:00", "SUN 6 DEC", "SUN 6 DEC 21:00", ""))
    data = parse([NEXT, DRIVERS, TEAMS])
    a, f = _app()
    w = a.view(None, 0.0, "", f.now(), f.mono())
    w2 = a.view(None, 0.0, "URLError", f.now(), f.mono())
    check("nothing yet", (w["wait"], w["err"], w2["err"]), (True, "", "URLError"))
    snap = lambda: a.view(data, T0, "", f.now(), f.mono())
    v = snap()
    check("race view", (v["name"], v["place"], v["round"], v["label"], v["state"], v["count"], v["when"], v["old"]),
          ("ABU DHABI GRAND PRIX", "ABU DHABI, UAE", "23", "RACE", "soon", "4D 5H", "SUN 6 DEC 13:00", False))
    a.on_key("F10", data); q = snap()
    check("F10: the next session wraps to the first practice", (q["label"], q["count"], q["when"], q["hint"]),
          ("PRACTICE 1", "2D 1H", "FRI 4 DEC 09:30", True))
    for _ in range(3):
        a.on_key("F10", data)
    check("on to qualifying", (snap()["label"], snap()["when"]), ("QUALIFYING", "SAT 5 DEC 14:00"))
    a.on_key("F10", data); check("and the race again", snap()["label"], "RACE")
    f.go(race - T0 - 61); check("a minute before the start", (snap()["state"], snap()["count"]), ("soon", "1M"))
    f.go(61); check("the race is on", (snap()["state"], snap()["count"]), ("now", ""))
    f.go(RACE_S); r3 = snap(); check("three hours later it is over", r3["state"], "over")
    f.go(3 * POLL_S); check("and the data is old", snap()["old"], True)
    a.on_key("F9", data); dv = snap()
    check("F9: drivers", (dv["view"], dv["rows"][0], len(dv["rows"]), dv["page"], dv["pages"], dv["season"], dv["round"]),
          (1, ("1", "ANTONELLI", "427"), 5, 1, 3, "2026", "22"))
    a.on_key("F10", data); a.on_key("F10", data); d3 = snap()
    check("F10: third page", (d3["page"], d3["rows"]), (3, [("11", "LINDBLAD", "0")]))
    a.on_key("F10", data); check("pages wrap", snap()["page"], 1)
    a.on_key("F10", data); a.on_key("F9", data); tv = snap()
    check("F9: constructors from the top", (tv["view"], tv["page"], tv["rows"][0]), (2, 1, ("1", "MERCEDES", "709")))
    a.on_key("F9", data); check("F9 wraps to the race", snap()["view"], 0)
    a.on_key("F11", data); a.on_key("F10", None); check("other keys and keys without data change nothing", snap()["view"], 0)
    b, f = _app()
    idle = parse([off, DRIVERS, TEAMS])
    ov = b.view(idle, T0, "", f.now(), f.mono())
    check("off season", (ov["off"], ov["season"]), (True, "2026"))
    b.on_key("F10", idle); b.on_key("F9", idle)
    check("off season still has the tables", b.view(idle, T0, "", f.now(), f.mono())["rows"][0], ("1", "ANTONELLI", "427"))
    c, f = _app(view=1)
    c.page = 2
    ev = c.view(parse([{}, {}, {}]), T0, "", f.now(), f.mono())
    check("empty answers", (ev["rows"], ev["page"], ev["pages"], ev["season"]), ([], 1, 1, ""))
    e, f = _app()
    day = e.view(dict(data, next=bare), T0, "", f.now(), f.mono())
    check("a date without a clock time counts days", (day["state"], day["count"], day["when"]), ("soon", "95D", "SUN 7 MAR"))
    long = dict(v, name="SOME EXTREMELY LONG GRAND PRIX NAME OF THE YEAR", place="A VERY LONG TOWN NAME, A LONG COUNTRY NAME",
                label="SPRINT QUALI", count="123D 23H", round="123", when="WED 30 SEP 23:59 AND MORE TEXT")
    lt = dict(tv, rows=[("11", "A VERY LONG CONSTRUCTOR NAME INDEED", "1234.5")] * 5)
    for sn in [x[1] for x in previews()] + [w, w2, v, q, r3, dv, d3, tv, ov, ev, day, long, lt, dict(long, hint=True, old=True),
                                           dict(lt, hint=True, old=True), dict(ov, hint=True, old=True, season=""),
                                           dict(w2, hint=True), dict(v, state="now", count=""),
                                           dict(day, state="now", count="TODAY"),
                                           dict(dv, season="", round=""), dict(dv, round="")]:
        render(sn)
    print("f1 sim:", "ok" if ok else "FAILED")
    return ok
