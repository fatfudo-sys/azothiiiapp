"""ROG AZOTH II US Weather Alerts.

The active weather alerts of the United States National Weather Service for one state or one point: a hazard-striped
banner with the event, WARNING / WATCH / ADVISORY, and until when. Alerts of the same kind are counted together. With
no alert it shows a quiet sky. It is not a warning system: keep the official alerts on your phone or weather radio.
Keys (only INS chords, no ordinary key is ever taken):
  INS or INS+RIGHT next alert   INS+LEFT previous   INS+ENTER banner / areas / list   INS+ESC quit
  F8-F12 stay with other programs. Ctrl+Alt+Q or the store's stop button also quit.
Data: api.weather.gov (National Weather Service, public, no key). Only the state code or your point is sent.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, unicodedata
# uses: net, viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}            # codes no keyboard has: reached through INS chords only
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15"}
OPTIONS = {"state": "DC", "point": "", "level": 0, "every": 5, "beep": False}
API = "https://api.weather.gov/alerts/active?status=actual&"
LIMIT = 8_000_000                                          # a large state with many alerts and their outlines
ROTATE_S, HOLD_S, HINT_S, DT_MAX = 8, 25, 5, 50
VIEWS = ("banner", "areas", "list")
STATES = dict(x.split(":") for x in (
    "AL:ALABAMA AK:ALASKA AZ:ARIZONA AR:ARKANSAS CA:CALIFORNIA CO:COLORADO CT:CONNECTICUT DE:DELAWARE "
    "DC:WASHINGTON_DC FL:FLORIDA GA:GEORGIA HI:HAWAII ID:IDAHO IL:ILLINOIS IN:INDIANA IA:IOWA KS:KANSAS KY:KENTUCKY "
    "LA:LOUISIANA ME:MAINE MD:MARYLAND MA:MASSACHUSETTS MI:MICHIGAN MN:MINNESOTA MS:MISSISSIPPI MO:MISSOURI "
    "MT:MONTANA NE:NEBRASKA NV:NEVADA NH:NEW_HAMPSHIRE NJ:NEW_JERSEY NM:NEW_MEXICO NY:NEW_YORK NC:NORTH_CAROLINA "
    "ND:NORTH_DAKOTA OH:OHIO OK:OKLAHOMA OR:OREGON PA:PENNSYLVANIA RI:RHODE_ISLAND SC:SOUTH_CAROLINA "
    "SD:SOUTH_DAKOTA TN:TENNESSEE TX:TEXAS UT:UTAH VT:VERMONT VA:VIRGINIA WA:WASHINGTON WV:WEST_VIRGINIA "
    "WI:WISCONSIN WY:WYOMING PR:PUERTO_RICO VI:VIRGIN_ISLANDS GU:GUAM").split())
STATES = {k: v.replace("_", " ") for k, v in STATES.items()}
SEV = {"Extreme": (4, "EXTREME", SYS_PURPLE), "Severe": (3, "SEVERE", SYS_RED),
       "Moderate": (2, "MODERATE", SYS_ORANGE), "Minor": (1, "MINOR", SYS_YELLOW)}
SEV_UNKNOWN = (0, "NOTICE", SYS_BLUE)
SEV_BY_RANK = {v[0]: v for v in list(SEV.values()) + [SEV_UNKNOWN]}
TAGS = ("WARNING", "WATCH", "ADVISORY", "STATEMENT", "EMERGENCY", "OUTLOOK", "MESSAGE", "ALERT", "FORECAST")
DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

def clean(s, most=60):
    """What the screen can show of a text from the service: no accents, and never more than `most` characters (a huge
    value would take seconds to lay out, and the keyboard hook waits for the drawing)."""
    s = unicodedata.normalize("NFKD", str(s or "")[:4 * most]).upper()
    return " ".join("".join(c for c in s if c in GLYPHS).split())[:most].rstrip()

def area_of(opts):
    """(query string, label) from the options, or None when the point cannot be read."""
    point = str(opts.get("point") or "").strip()
    if point:
        try:
            lat, lon = [float(v) for v in point.replace(";", ",").split(",")]
        except ValueError:
            return None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return None
        return "point=%s,%s" % (round(lat, 4), round(lon, 4)), "MY POINT"
    st = str(opts.get("state") or "").strip().upper()
    return ("area=" + st, STATES[st]) if st in STATES else None

def parse_time(s):
    try:
        d = datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)

def over(p):
    """The "active" list still carries messages saying an alert was cancelled or replaced, with its old end time."""
    codes = vtec(p)
    return (p.get("messageType") == "Cancel" or p.get("urgency") == "Past" or p.get("response") == "AllClear"
            or bool(codes) and all(c.split(".")[1:2] in (["CAN"], ["UPG"]) for c in codes))

def vtec(p):
    """The NWS event codes of a message, such as "/O.CON.KTAE.FL.W.0018.000000T0000Z-000000T0000Z/"."""
    params = p.get("parameters")
    codes = params.get("VTEC") if isinstance(params, dict) else None
    return [str(c) for c in codes[:20]] if isinstance(codes, list) else []

def parse(doc):
    """The API's GeoJSON -> one plain record per alert. Test messages and alerts no longer in force are left out."""
    feats = doc.get("features") if isinstance(doc, dict) else None
    if not isinstance(feats, list):
        raise ValueError("no features")
    out = []
    for f in feats:
        p = f.get("properties") if isinstance(f, dict) else None
        if not isinstance(p, dict) or p.get("status", "Actual") != "Actual" or over(p):
            continue
        event = clean(p.get("event"))
        if not event:
            continue
        # without "ends", "expires" is only when this message lapses: a river flood "until further notice" runs on
        forever = not p.get("ends") and any(c.rstrip("/").endswith("-000000T0000Z") for c in vtec(p))
        end = None if forever else parse_time(p.get("ends") or p.get("expires") or "")
        out.append({"event": event, "sev": SEV.get(str(p.get("severity")), SEV_UNKNOWN)[0], "end": end, "open": forever,
                    "areas": [a for a in (clean(x) for x in str(p.get("areaDesc") or "").split(";")[:500]) if a]})
    return out

def split_event(event):
    words = event.split()
    if len(words) > 1 and words[-1] in TAGS:
        return " ".join(words[:-1]), words[-1]
    return event, "ALERT"

def group(alerts, now, level):
    """Alerts of the same event counted together, the most serious first; ended ones and those below `level` dropped."""
    groups = {}
    for a in alerts:
        if (a["end"] is not None and a["end"].timestamp() <= now) or a["sev"] < level:
            continue
        g = groups.setdefault(a["event"], {"event": a["event"], "sev": 0, "end": None, "open": False, "areas": {}, "n": 0})
        g["sev"] = max(g["sev"], a["sev"])
        g["n"] += 1
        g["open"] = g["open"] or a["open"]
        if a["end"] is not None and (g["end"] is None or a["end"] > g["end"]):
            g["end"] = a["end"]
        g["areas"].update(dict.fromkeys(a["areas"]))          # a dict keeps the order and drops repeats quickly
    order = lambda g: (-g["sev"], TAGS.index(split_event(g["event"])[1]), g["event"])
    return [dict(g, areas=list(g["areas"])) for g in sorted(groups.values(), key=order)]

def clock_words(d):
    h = d.hour % 12 or 12
    return "%d%s %s" % (h, ":%02d" % d.minute if d.minute else "", "PM" if d.hour >= 12 else "AM")

def until_words(end, now):
    """("UNTIL 8 PM", "2H 10M LEFT") in the alert's own time zone."""
    if end is None:
        return "NO END TIME GIVEN", ""
    here = datetime.datetime.fromtimestamp(now, end.tzinfo)
    day = "" if here.date() == end.date() else DAYS[end.weekday()] + " "
    mins = max(1, int(end.timestamp() - now + 59) // 60)
    left = "%dM" % mins if mins < 60 else "%dH %02dM" % (mins // 60, mins % 60) if mins < 1440 else "%dD" % (mins // 1440)
    return "UNTIL " + day + clock_words(end), left + " LEFT"

class OutOfArea(ValueError):
    """A point the Weather Service does not cover: it answers 400 "Parameter point is invalid: out of bounds"."""

def fetch_alerts(query):
    req = urllib.request.Request(API + query, headers={"User-Agent": "azoth-usalerts", "Accept": "application/geo+json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read(LIMIT + 1)
    except urllib.error.HTTPError as e:
        if e.code == 400 and query.startswith("point=") and b"out of bounds" in e.read(4000):
            raise OutOfArea(query) from None
        raise
    if len(data) > LIMIT:
        raise ValueError("response too large")
    return parse(json.loads(data.decode("utf-8")))

class App:
    def __init__(self, now=time.time, persist=True, options=None, fetch=fetch_alerts):
        self.now, self.fetch, self.persist = now, fetch, persist
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        self.opts, self.area, self.read_at = dict(OPTIONS), None, -1e9
        self.poller = Poller(self._fetch, 300)
        self.view, self.sel, self.hold_until, self.hint_until = 0, 0, 0.0, now() + HINT_S
        self.turn_at, self.known = now() + ROTATE_S, None
        self.cache = (None, None, [], 0)                       # (alerts, level and second, groups, hidden by level)
        self._read_options()

    def start(self):
        self.poller.start()

    def stop(self):
        pass

    def _fetch(self):
        area = self.area
        if area is None:
            return None, [], self.now()
        return area[0], self.fetch(area[0]), self.now()

    def _read_options(self):
        if self.now() - self.read_at < 3 and self.now() >= self.read_at:
            return
        self.read_at = self.now()
        self.opts = self.options()
        area = area_of(self.opts)
        every = self.opts.get("every")
        self.poller.every = 60 * (every if every in (2, 5, 10) else 5)
        if area != self.area:
            self.area, self.sel, self.known = area, 0, None
            self.poller.err = ""                               # the last error belongs to the area just left
            self.poller.poke()

    def _groups(self):
        data, _, err, _ = self.poller.get()
        if self.area is None or not data or data[0] != self.area[0]:
            return None, 0.0, err, 0
        level = self.opts.get("level")
        level = level if level in (2, 3) else 0
        key = (level, int(self.now()))                         # grouped once a second, not on every pass of the loop
        if self.cache[0] is not data or self.cache[1] != key:
            every = group(data[1], self.now(), 0)
            shown = group(data[1], self.now(), level) if level else every
            self.cache = (data, key, shown, len(every) - len(shown))
        return self.cache[2], data[2], err, self.cache[3]

    def on_key(self, key):
        groups = self._groups()[0] or []
        now = self.now()
        self.hint_until, self.hold_until = now + HINT_S, now + HOLD_S
        if key in ("F13", "F14") and groups:
            self.sel = (self.sel + (1 if key == "F13" else -1)) % len(groups)
        elif key == "F15":
            self.view = (self.view + 1) % len(VIEWS)

    def snapshot(self):
        self._read_options()
        now = self.now()
        groups, at, err, hidden = self._groups()
        s = {"state": "config", "area": self.area[1] if self.area else "", "view": VIEWS[self.view], "t": 0,
             "hint": now < self.hint_until, "err": "", "sel": 0, "n": 0, "rows": [], "old": False, "checked": "",
             "hour": time.localtime(now).tm_hour if at else 12}
        if self.area is None:
            return s
        if groups is None:
            s.update(state="error" if err else "wait", err=err, t=0 if err else int(now))
            return s
        s["old"] = now - at > max(2.5 * self.poller.every, 900)
        s["checked"] = time.strftime("%H:%M", time.localtime(at))
        new = {g["event"] for g in groups if g["sev"] >= 3}
        if self.known is not None and new - self.known:
            self.sel, self.view, self.hold_until = 0, 0, 0.0
            if self.opts.get("beep"):
                beep((988, 180), (740, 180), (988, 260))
        self.known = new
        if not groups:
            s.update(state="clear", hidden=hidden, level=self.opts.get("level"))
            return s
        self.sel %= len(groups)
        if now >= self.turn_at:
            self.turn_at = now + ROTATE_S
            if now >= self.hold_until and s["view"] != "list":
                self.sel = (self.sel + 1) % len(groups)
        g = groups[self.sel]
        name, tag = split_event(g["event"])
        until, left = ("UNTIL FURTHER NOTICE", "") if g["open"] else until_words(g["end"], now)
        first = max(0, min(self.sel - 2, len(groups) - 4))
        s.update(state="alerts", sel=self.sel, n=len(groups), sev=g["sev"], name=name, tag=tag, count=g["n"],
                 until=until, left=left, areas=g["areas"][:40], n_areas=len(g["areas"]), first=first,
                 rows=[(split_event(x["event"])[0], split_event(x["event"])[1], x["sev"], x["n"])
                       for x in groups[first:first + 4]])
        if (s["view"] == "banner" and g["sev"] >= 3) or (s["view"] == "areas" and len(g["areas"]) > 5):
            s["t"] = int(now)                                 # moving stripes (serious only) or a scrolling list
        elif s["view"] == "banner":
            s["t"] = 5 if int(now) % 8 >= 5 else 0            # calm ones only swap "until" and "left"
        return s

def stripes(cv, y, h, color, shift):
    dark = viz_mix(BLACK, color, 0.16)
    for yy in range(y, y + h):
        cv.rect(X0, yy, VIZ_W, 1, dark)
        x = X0 - 14 + int(yy + shift) % 14
        while x <= X1:
            a, b = max(X0, x), min(X1 + 1, x + 7)
            if b > a:
                cv.rect(a, yy, b - a, 1, color)
            x += 14

def fit_text(s, width, size):
    if smooth_width(s, size) <= width:
        return s
    while s and smooth_width(s + "..", size) > width:
        s = s[:-1]
    return s.rstrip() + ".."

def two_lines(s, width, size):
    words = s.split()
    best = None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        w = max(smooth_width(a, size, 0.17), smooth_width(b, size, 0.17))
        if best is None or w < best[0]:
            best = (w, [a, b])
    return best[1] if best and best[0] <= width else None

def name_block(cv, name, color):
    """The event's name as large as it goes between the top row and the capsule: one line, else two."""
    for size in (16, 13):
        if smooth_width(name, size, 0.17) <= 115:
            csmooth(cv, name, 34 - size // 2, size, color, 0.17)
            return
    for size in (12, 10, 9):
        lines = two_lines(name, 115, size)
        if lines:
            break
    else:
        lines = two_lines(name, 999, 9) or [name]
    for i, ln in enumerate(lines):
        csmooth(cv, fit_text(ln, 115, size), 34 - size - 2 + i * (size + 3), size, color, 0.17)

def render(s):
    cv = Canvas()
    state = s["state"]
    if state == "clear":
        hour = s["hour"] + 0.5
        viz_sky(cv, hour, s["t"])
        viz_hills(cv, 0.0)
        cv.rrect(27, 25, 107, 36, 9, (6, 14, 24), 0.78)
        area_y = 47
        if s["old"]:
            csmooth(cv, "NO RECENT CHECK", 31, 9, SYS_ORANGE, 0.17)
        elif s.get("hidden"):                                 # the filter hides something: not "no alerts"
            csmooth(cv, "NONE SEVERE" if s["level"] == 3 else "NONE MODERATE", 29, 9, SYS_YELLOW, 0.17)
            ctext(cv, "%d MILDER HIDDEN" % min(99, s["hidden"]), 51, 1, LABEL2)
            area_y = 41
        else:
            csmooth(cv, "NO ALERTS", 29, 12, (170, 255, 205), 0.17)
        csmooth(cv, fit_text(s["area"], 100, 7 if area_y < 47 else 8), area_y, 7 if area_y < 47 else 8, LABEL, 0.15)
        ctext(cv, ("LAST " if s["old"] else "CHECKED ") + s["checked"], 76, 1, LABEL)
        return cv
    if state != "alerts":
        stripes(cv, 0, 5, GRAY3, 0)
        stripes(cv, 81, 5, GRAY3, 0)
        if state == "wait":
            viz_radar(cv, 80, 41, 27, s["t"] * 1.0)
            ctext(cv, "CHECKING", 72, 1, LABEL2)
        elif state == "error":
            csmooth(cv, "NO DATA", 24, 14, SYS_ORANGE, 0.17)
            why = "POINT NOT COVERED" if s["err"] == "OutOfArea" else clean(s["err"])
            csmooth(cv, fit_text(why, 112, 8), 46, 8, LABEL2)
            ctext(cv, "NOT AN ALL CLEAR", 64, 1, LABEL)
        else:
            csmooth(cv, "CHECK SETTINGS", 27, 10, SYS_ORANGE, 0.17)
            csmooth(cv, "STATE OR", 45, 8, LABEL2)
            csmooth(cv, "LAT,LON POINT", 58, 8, LABEL2)
        return cv
    rank, word, color = SEV_BY_RANK[s["sev"]]
    moving = s["t"] * 3 if rank >= 3 else 0
    if s["view"] == "list":
        ctext(cv, "%d KIND%s ACTIVE" % (s["n"], "" if s["n"] == 1 else "S"), 4, 1, LABEL2)
        for i, (name, tag, sev, count) in enumerate(s["rows"]):
            y = 13 + i * 18
            col = SEV_BY_RANK[sev][2]
            on = s["first"] + i == s["sel"]
            cv.rrect(23, y, 115, 17, 4, viz_mix(BLACK, col, 0.34) if on else GRAY6)
            cv.rrect(23, y, 6, 17, 3, col)
            short = name.replace("THUNDERSTORM", "T-STORM").replace("FREEZING", "FRZ")
            draw_smooth(cv, fit_text(short, 102, 7), 33, y + 1, 7, LABEL, 0.16)
            draw_text(cv, tag, 33, y + 10, 1, col)
            if count > 1:
                rtext(cv, "X%d" % count, 134, y + 10, 1, LABEL2)
        return cv
    if s["view"] == "areas":
        cv.rrect(X0, 0, VIZ_W, 14, 0, color)
        draw_smooth(cv, fit_text(s["name"].replace("FREEZING", "FRZ"), 113, 8), 24, 3, 8, BLACK, 0.18)
        areas = s["areas"] or ["AREA NOT GIVEN"]
        room = 5
        offset = 0 if len(areas) <= room else int(s["t"]) % len(areas)
        for i in range(min(room, len(areas))):
            a = areas[(offset + i) % len(areas)]
            y = 18 + i * 12
            cv.dot(26, y + 4, 1.8, color)
            if "WATERS FROM " in a:                           # sea zones all begin alike: show where each one is
                a = a.split("WATERS FROM ", 1)[1]
            draw_smooth(cv, fit_text(a, 103, 7), 32, y, 7, LABEL, 0.16)
        cv.rect(X0, 77, VIZ_W, 9, BLACK)
        total = s.get("n_areas", len(areas))
        ctext(cv, "%d AREA%s" % (total, "" if total == 1 else "S"), 78, 1, LABEL2)
        return cv
    stripes(cv, 0, 7, color, moving)
    stripes(cv, 79, 7, color, -moving)
    count = ("OLD " if s["old"] else "") + "%d/%d" % (s["sel"] + 1, s["n"])
    room = 136 - text_width(count) - 4 - 24
    if text_width(s["area"]) <= room:
        draw_text(cv, s["area"], 24, 10, 1, LABEL2)
    else:                                                     # a long state name: the narrower typeface
        draw_smooth(cv, fit_text(s["area"], room, 7), 24, 10, 7, LABEL2, 0.15)
    rtext(cv, count, 136, 10, 1, SYS_ORANGE if s["old"] else LABEL2)
    name_block(cv, s["name"], LABEL)
    label = s["tag"] + (" X%d" % s["count"] if s["count"] > 1 else "")
    wd = smooth_width(label, 9, 0.19) + 16
    cv.rrect(CX - wd // 2, 50, wd, 15, 7, color)
    csmooth(cv, label, 53, 9, BLACK, 0.19)
    if s["hint"]:
        ctext(cv, "INS > NEXT", 69, 1, GRAY1)
    else:
        line = s["left"] if s["left"] and s["t"] % 8 >= 5 else s["until"]
        csmooth(cv, line, 69, 7, color, 0.17)
    return cv

# ---------------------------------------------------------------- sample data (invented areas, never real alerts)
SAMPLE_NOW = 1_798_221_600.0                               # 2026-12-25 18:00 UTC

def sample(event, severity, hours, areas, **extra):
    end = datetime.datetime.fromtimestamp(SAMPLE_NOW + hours * 3600,
                                          datetime.timezone(datetime.timedelta(hours=-6))).isoformat()
    props = {"status": "Actual", "messageType": "Alert", "event": event, "severity": severity, "ends": end,
             "areaDesc": "; ".join(areas)}
    props.update(extra)
    return {"properties": props}

SAMPLE_AREAS = ["NORTH SAMPLE COUNTY", "EXAMPLE VALLEY", "DEMO HILLS", "SAMPLE COAST", "MOCK RIVER",
                "UPPER PLACEHOLDER", "TESTBED PLAINS"]
WATCH = sample("Winter Storm Watch", "Moderate", 20, SAMPLE_AREAS[:4])
STORM = sample("Severe Thunderstorm Warning", "Severe", 2.2, SAMPLE_AREAS[2:5])
FLOOD = sample("Flood Advisory", "Minor", 8, SAMPLE_AREAS[4:6])
FIRE = sample("Red Flag Warning", "Severe", 5.5, SAMPLE_AREAS)
WIND = sample("Wind Advisory", "Minor", 30, SAMPLE_AREAS[:2])

def fed(feats, at=SAMPLE_NOW, err="", view=0, sel=0):
    """An app that has already read the given sample alerts."""
    a = App(now=lambda: SAMPLE_NOW, persist=False, fetch=lambda q: [])
    a.area = ("area=XX", "DEMO STATE")
    a.read_at, a.hint_until, a.view, a.sel = SAMPLE_NOW, 0.0, view, sel
    a.turn_at = SAMPLE_NOW + 3600
    if feats is not None:
        a.poller.data = ("area=XX", parse({"features": feats}), at)
    a.poller.err = err
    return a

def previews():
    return [("1_warning.png", dict(fed([STORM, WATCH, FLOOD]).snapshot(), t=0)),
            ("2_clear.png", dict(fed([]).snapshot(), hour=10, checked="10:05")),
            ("3_list.png", dict(fed([STORM, FIRE, WATCH, FLOOD, WIND], view=2, sel=1).snapshot(), t=0))]

def demo():
    frames = []
    def shot(app, t, **kw):
        frames.append(dict(app.snapshot(), t=t, **kw))
    for i in range(3):
        shot(fed([]), i, hour=15, checked="15:00")
    for i in range(2):
        shot(fed([WATCH]), i)
    for i in range(6):
        shot(fed([STORM, WATCH, FLOOD]), i, left="2H 12M LEFT", until="UNTIL 2:12 PM")
    for i in range(3):
        shot(fed([STORM, WATCH, FLOOD]), i + 5)
    for i in range(3):
        shot(fed([FIRE, WATCH], view=1), i)
    for i in range(3):
        shot(fed([STORM, FIRE, WATCH, FLOOD, WIND], view=2, sel=i), i)
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("usalerts sim FAIL:", name, "got", repr(got), "want", repr(want))
    check("state area", area_of({"state": "tx"}), ("area=TX", "TEXAS"))
    check("point", area_of({"state": "TX", "point": "38.88999, -77.03"}), ("point=38.89,-77.03", "MY POINT"))
    check("bad point", (area_of({"point": "here"}), area_of({"point": "99,0"}), area_of({"state": "ZZ"})),
          (None, None, None))
    feats = [STORM, STORM, WATCH, FLOOD, sample("Test Message", "Unknown", 1, [], status="Test"),
             sample("Flood Warning", "Severe", 1, [], messageType="Cancel"), sample("Wind Advisory", "Minor", -1, []),
             {"properties": {}}, {"x": 1}]
    g = group(parse({"features": feats}), SAMPLE_NOW, 0)
    check("grouped and sorted", [(x["event"], x["n"]) for x in g],
          [("SEVERE THUNDERSTORM WARNING", 2), ("WINTER STORM WATCH", 1), ("FLOOD ADVISORY", 1)])
    check("level filter", [x["sev"] for x in group(parse({"features": feats}), SAMPLE_NOW, 3)], [3])
    check("no features", _raises(lambda: parse({"title": "error"})), True)
    check("split", (split_event("RED FLAG WARNING"), split_event("EVACUATION IMMEDIATE")),
          (("RED FLAG", "WARNING"), ("EVACUATION IMMEDIATE", "ALERT")))
    end = parse_time("2026-12-25T18:00:00-06:00")
    check("until today", until_words(end, end.timestamp() - 7800), ("UNTIL 6 PM", "2H 10M LEFT"))
    check("until tomorrow", until_words(end, end.timestamp() - 86400)[0], "UNTIL FRI 6 PM")
    check("no end", until_words(None, 0)[0], "NO END TIME GIVEN")
    a = fed([STORM, WATCH, FLOOD])
    check("first", a.snapshot()["name"], "SEVERE THUNDERSTORM")
    a.on_key("F13")
    check("next", a.snapshot()["name"], "WINTER STORM")
    a.on_key("F14"); a.on_key("F14")
    check("wraps", a.snapshot()["name"], "FLOOD")
    a.on_key("F15")
    check("areas view", a.snapshot()["view"], "areas")
    check("clear", fed([]).snapshot()["state"], "clear")
    f = fed([WATCH, FLOOD])
    f.options, f.read_at = lambda: dict(OPTIONS, state="ZZ", level=3), SAMPLE_NOW
    f.opts = f.options()
    filtered = f.snapshot()
    check("hidden by the filter is counted", (filtered["state"], filtered["hidden"]), ("clear", 2))
    odd = parse({"features": [sample("Flood Warning", ["x"], 1, ["Bayam\u00f3n", "A" * 9000]),
                              sample("WORD " * 5000, "Severe", 1, [])]})
    check("odd values", (odd[0]["sev"], odd[0]["areas"][0], len(odd[0]["areas"][1]), len(odd[1]["event"]) <= 60),
          (0, "BAYAMON", 60, True))
    # the live answer's shape (checked 2026-12-25): "Update" messages that only say an alert was cancelled or replaced
    # stay in the active list with the old end, and a river flood "until further notice" has no "ends" at all
    def live(event, code, **extra):
        props = dict(sample(event, "Severe", 8, ["Sample, XX"])["properties"], messageType="Update", urgency="Expected",
                     response="Avoid", expires="2026-12-25T13:00:00-05:00", parameters={"VTEC": [code]} if code else {})
        props.update(extra)
        return {"type": "Feature", "properties": props}
    got = parse({"type": "FeatureCollection", "title": "Current watches, warnings, and advisories", "features": [
        live("Freeze Watch", "/O.CAN.KXXX.FZ.A.0004.261225T0900Z-261225T1400Z/", urgency="Past", response="AllClear"),
        live("Storm Watch", "/O.UPG.KXXX.SR.A.0007.261224T1200Z-261225T0900Z/", urgency="Past", response="Monitor"),
        live("Gale Watch", "/O.UPG.KXXX.GL.A.0015.261223T1100Z-261225T1100Z/"),
        live("Flood Warning", "/O.CON.KXXX.FL.W.0018.000000T0000Z-000000T0000Z/", ends=None),
        live("Special Weather Statement", None, ends=None)]})
    check("ended messages dropped", [a["event"] for a in got], ["FLOOD WARNING", "SPECIAL WEATHER STATEMENT"])
    check("no end given", [(a["open"], a["end"] is None) for a in got], [(True, True), (False, False)])
    river = fed([live("Flood Warning", "/O.CON.KXXX.FL.W.0018.000000T0000Z-000000T0000Z/", ends=None),
                 live("Flood Warning", "/O.EXT.KXXX.FL.W.0019.000000T0000Z-261226T0000Z/")]).snapshot()
    check("until further notice", (river["count"], river["until"], river["left"]), (2, "UNTIL FURTHER NOTICE", ""))
    check("further notice fits", smooth_width(river["until"], 7, 0.17) <= X1 - X0 - 3, True)
    import io
    def refuse(req, timeout=0):
        body = io.BytesIO(b'{"title": "Invalid Parameter", "detail": "Parameter \\"point\\" is invalid: out of bounds"}')
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, body)
    real, urllib.request.urlopen, outside = urllib.request.urlopen, refuse, ""
    try:
        fetch_alerts("point=25.03,121.56")
    except OutOfArea as e:
        outside = type(e).__name__
    finally:
        urllib.request.urlopen = real
    check("point outside the service area", outside, "OutOfArea")
    render(fed(None, err=outside).snapshot())
    moved = fed(None, err=outside)
    moved.options, moved.read_at = lambda: dict(OPTIONS, state="DC"), -1e9
    check("a new area does not inherit the error", moved.snapshot()["state"], "wait")
    many = fed([sample("Flood Warning", "Severe", 1, ["COUNTY %d" % i for i in range(130)])], view=1).snapshot()
    check("all areas counted", (len(many["areas"]), many["n_areas"]), (40, 130))
    check("old clear is not green", fed([], at=SAMPLE_NOW - 4000).snapshot()["old"], True)
    check("error is not clear", fed(None, err="URLError").snapshot()["state"], "error")
    check("waiting", fed(None).snapshot()["state"], "wait")
    b = fed([STORM])
    b.options = lambda: dict(OPTIONS, point="nowhere")
    b.read_at = -1e9
    check("bad settings", b.snapshot()["state"], "config")
    c = fed([STORM])
    c.area = ("area=NY", "NEW YORK")
    check("data of another area is not shown", c.snapshot()["state"], "wait")
    every = [dict(fed([STORM, WATCH], view=v).snapshot()) for v in range(3)]
    every += [filtered, many, fed([]).snapshot(), fed([], at=0).snapshot(), fed(None, err="X").snapshot(), fed(None).snapshot(),
              b.snapshot(), dict(every[0], area="DISTRICT OF SOMETHING LONG", name="EXTREMELY LONG UNHEARD OF HAZARDOUS "
              "CONDITIONS OUTLOOK", count=99, left="", hint=True)]
    for s in every:
        cv = render(s)
        lit = [x for x in range(W) for y in range(H) if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
        check("safe area %s %s" % (s["state"], s["view"]), (min(lit) >= X0, max(lit) <= X1), (True, True))
    check("keys are chords only", (sorted(KEYS) == [0x7C, 0x7D, 0x7E], QUIT_KEY), (True, False))
    if ok:
        print("usalerts sim: ok")
    return ok

def _raises(f):
    try:
        f()
    except ValueError:
        return True
    return False
