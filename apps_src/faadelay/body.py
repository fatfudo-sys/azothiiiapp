"""ROG AZOTH II US Airport Delays.

A split-flap airport board of what the FAA reports right now: ground stops, ground delay programs, arrival and
departure delays and closures, your own airports first. One airport can be opened for the reason and the minutes.
Keys (only INS chords, no ordinary key is ever taken):
  INS or INS+RIGHT next page or airport   INS+LEFT previous   INS+ENTER board / my airports / details   INS+ESC quit
  F8-F12 stay with other programs. Ctrl+Alt+Q or the store's stop button also quit.
Data: FAA National Airspace System status (nasstatus.faa.gov, public, no key). Nothing personal is sent.
Not for flight decisions: ask your airline.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar, re, xml.etree.ElementTree
# uses: net, viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}            # codes no keyboard has: reached through INS chords only
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15"}
OPTIONS = {"airports": ["JFK", "LAX", "ORD", "ATL"], "start": "board", "rotate": 10}
URL = "https://nasstatus.faa.gov/api/airport-status-information"
LIMIT = 2_000_000
EVERY_S, HOLD_S, HINT_S, OLD_S, FLIP_S = 300, 30, 5, 20 * 60, 2.4
VIEWS = ("board", "mine", "detail")
AMBER = (255, 204, 20)
# kind -> (rank, word on the board, colour)
KINDS = {"closed": (5, "CLOSED", SYS_RED), "stop": (4, "GND STOP", SYS_RED), "gdp": (3, "GND DELAY", SYS_ORANGE),
         "delay": (2, "DELAYS", AMBER), "limited": (1, "LIMITED", LABEL2)}
CITIES = dict(x.split(":") for x in (
    "ATL:ATLANTA AUS:AUSTIN BNA:NASHVILLE BOS:BOSTON BWI:BALTIMORE CLT:CHARLOTTE DAL:DALLAS_LOVE DCA:WASHINGTON "
    "DEN:DENVER DFW:DALLAS_FT_WORTH DTW:DETROIT EWR:NEWARK FLL:FT_LAUDERDALE HNL:HONOLULU HOU:HOUSTON_HOBBY "
    "IAD:WASHINGTON_DULLES IAH:HOUSTON JFK:NEW_YORK_JFK LAS:LAS_VEGAS LAX:LOS_ANGELES LGA:NEW_YORK_LGA MCO:ORLANDO "
    "MDW:CHICAGO_MIDWAY MIA:MIAMI MSP:MINNEAPOLIS OAK:OAKLAND ORD:CHICAGO_O'HARE PDX:PORTLAND PHL:PHILADELPHIA "
    "PHX:PHOENIX SAN:SAN_DIEGO SEA:SEATTLE SFO:SAN_FRANCISCO SJC:SAN_JOSE SLC:SALT_LAKE_CITY STL:ST._LOUIS "
    "TPA:TAMPA ANC:ANCHORAGE SJU:SAN_JUAN TEB:TETERBORO").split())
CITIES = {k: v.replace("_", " ") for k, v in CITIES.items()}

def clean(s):
    return " ".join("".join(c if c in GLYPHS else " " for c in str(s or "").upper()).split())

def minutes(s):
    """"1 hour and 45 minutes" -> 105; None when there is no number."""
    s = str(s or "").lower()
    h, m = re.search(r"(\d+)\s*(?:hour|hr)", s), re.search(r"(\d+)\s*min", s)
    return None if not h and not m else (int(h.group(1)) * 60 if h else 0) + (int(m.group(1)) if m else 0)

def short_time(mins):
    if mins is None:
        return ""
    return "%dM" % mins if mins < 60 else "%dH%02d" % (mins // 60, mins % 60)

def update_time(s):
    """"Thu Dec 25 17:00:00 2026 GMT" -> seconds, or None."""
    try:
        return calendar.timegm(time.strptime(str(s).strip(), "%a %b %d %H:%M:%S %Y GMT"))
    except ValueError:
        return None

def short_when(s):
    """"Jan 05 at 23:59 UTC." -> "JAN 5 23:59Z", which fits its row; other wordings keep their first whole words."""
    m = re.search(r"([A-Za-z]{3})[A-Za-z]*\.? +(\d{1,2}) +at +(\d{1,2}:\d\d) +UTC", s)
    if m:
        return "%s %d %sZ" % (m.group(1).upper(), int(m.group(2)), m.group(3))
    words = clean(s).split()
    while len(words) > 1 and len(" ".join(words)) > 13:
        words.pop()
    return " ".join(words)

def notice_words(s):
    """A closure's reason is the raw notice, "!LAS 10/160 LAS AD AP CLSD ... 2610281926-2701272300": keep the words."""
    s = re.sub(r"^![A-Z0-9]{3,4} +\d{1,2}/\d{1,4} +[A-Z0-9]{3,4} +", "", s)
    return re.sub(r" +\d{10}-(\d{10}(EST)?|PERM)$", "", s)

def event_of(kind, el):
    text = lambda tag: (el.findtext(tag) or "").strip()
    reason = text("Reason")
    e = {"kind": kind, "reason": clean(reason), "mins": None, "rows": []}
    if kind == "gdp":
        avg, top = minutes(text("Avg")), minutes(text("Max"))
        e["mins"] = avg if avg is not None else top
        e["rows"] = [[w, short_time(v)] for w, v in (("AVERAGE", avg), ("MAXIMUM", top)) if v is not None]
    elif kind == "stop":
        if text("End_Time"):
            e["rows"] = [["UNTIL", clean(text("End_Time"))]]
    elif kind == "delay":
        for ad in el.findall("Arrival_Departure"):
            lo, hi = minutes(ad.findtext("Min")), minutes(ad.findtext("Max"))
            way = "ARR" if str(ad.get("Type", "")).lower().startswith("arr") else "DEP"
            span = "-".join(short_time(v) for v in (lo, hi) if v is not None)
            trend = (ad.findtext("Trend") or "").lower()
            mark = " \u25b2" if trend.startswith("inc") else " \u25bc" if trend.startswith("dec") else ""
            e["rows"].append([way, span + mark])
            worst = hi if hi is not None else lo
            if worst is not None:
                e["mins"] = max(e["mins"] or 0, worst)
    else:
        if re.search(r"\b(CLSD TO|NON ?SKED|TRANSIENT|PPR|EXC|EXCEPT)\b", reason.upper()):
            e["kind"] = "limited"                             # a notice for some flights, not a closed airport
        e["reason"] = clean(notice_words(reason))
        if text("Reopen"):
            e["rows"] = [["UNTIL", short_when(text("Reopen"))]]      # "REOPEN" would touch the date
    return e

def parse(data):
    """The FAA's XML -> {"at": seconds or None, "airports": {code: [events, worst first]}}."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    if b"<!ENTITY" in data:
        raise ValueError("entities are not expected")
    try:
        root = xml.etree.ElementTree.fromstring(data)
    except xml.etree.ElementTree.ParseError:
        raise ValueError("not XML")
    if root.tag != "AIRPORT_STATUS_INFORMATION":
        raise ValueError("unexpected answer")
    kinds = {"Ground_Delay_List": "gdp", "Ground_Stop_List": "stop", "Arrival_Departure_Delay_List": "delay",
             "Airport_Closure_List": "closed"}
    out = {}
    for holder in root.iter():
        kind = kinds.get(holder.tag)
        for el in holder if kind else ():
            code = clean(el.findtext("ARPT"))[:4]
            if code:
                out.setdefault(code, []).append(event_of(kind, el))
    if not out and next(root.iter("ARPT"), None) is not None:
        raise ValueError("unknown lists")                     # airports are named, none read: never "no delays"
    for events in out.values():
        events.sort(key=lambda e: (-KINDS[e["kind"]][0], -(e["mins"] or 0)))
    return {"at": update_time(root.findtext("Update_Time")), "airports": out}

def watched(opts):
    seen = []
    for a in opts.get("airports") or []:
        code = "".join(c for c in str(a).upper() if c.isalnum())[:4]
        if len(code) == 4 and code[0] == "K":                 # ICAO form of a US airport
            code = code[1:]
        if len(code) >= 3 and code not in seen:
            seen.append(code)
    return seen[:12]

def order(airports, mine):
    """Board order: your airports first, then by how serious and how long."""
    key = lambda c: (c not in mine, -KINDS[airports[c][0]["kind"]][0], -(airports[c][0]["mins"] or 0), c)
    return sorted(airports, key=key)

def row_of(code, events, mine):
    e = events[0] if events else None
    return (code, e["kind"] if e else "ok", short_time(e["mins"]) if e else "", code in mine)

def fetch_xml():
    req = urllib.request.Request(URL, headers={"User-Agent": "azoth-faadelay", "Accept": "application/xml"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("response too large")
    return data

class App:
    def __init__(self, now=time.time, persist=True, options=None, fetch=fetch_xml, local=time.localtime):
        self.now, self.fetch, self.local = now, fetch, local
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        self.opts, self.read_at = self.options(), now()
        self.poller = Poller(self._fetch, EVERY_S)
        t = now()
        start = self.opts.get("start")
        self.view = VIEWS.index(start) if start in VIEWS else 0
        self.page, self.pick, self.since, self.hold_until, self.hint_until = 0, 0, t, 0.0, t + HINT_S
        self.shown = False
        self.sample = False                                    # True for invented data: the screen says SAMPLE

    def start(self):
        self.poller.start()

    def stop(self):
        pass

    def _fetch(self):
        return parse(self.fetch()), self.now()

    def on_key(self, key):
        now = self.now()
        self.hint_until, self.hold_until, self.since = now + HINT_S, now + HOLD_S, now
        step = 1 if key == "F13" else -1
        if key in ("F13", "F14"):
            if VIEWS[self.view] == "detail":
                self.pick += step
            else:
                self.page += step
        elif key == "F15":
            self.view, self.page = (self.view + 1) % len(VIEWS), 0

    def snapshot(self):
        now = self.now()
        if not 0 <= now - self.read_at < 3:
            self.opts, self.read_at = self.options(), now
        data, _, err, _ = self.poller.get()
        s = {"state": "wait", "view": VIEWS[self.view], "hint": now < self.hint_until, "err": err, "p": 1.0,
             "sample": self.sample}
        if data is None:
            s.update(state="error" if err else "wait", p=0.0 if err else int(now) % 4 / 4.0)
            return s
        doc, got = data
        if not self.shown:                                    # the first answer: let the flaps turn
            self.shown, self.since = True, now
        airports, mine = doc["airports"], watched(self.opts)
        codes = order(airports, mine)
        view = s["view"]
        pool = codes if view == "board" else mine if view == "mine" else mine + [c for c in codes if c not in mine]
        per = 4 if view != "detail" else 1
        pages = max(1, (len(pool) + per - 1) // per)
        rotate = self.opts.get("rotate")
        if rotate in (6, 10, 20) and now >= self.hold_until and now - self.since >= rotate and pages > 1:
            self.since = now
            if view == "detail":
                self.pick += 1
            else:
                self.page += 1
        stamp = doc["at"] or got
        s.update(state="ok", when=time.strftime("%H:%M", self.local(stamp)), total=len(airports),
                 old=now - got > OLD_S or now - stamp > 2 * OLD_S,
                 p=min(1.0, int((now - self.since) / FLIP_S * 4 + 1e-6) / 4.0))
        if view == "detail":
            self.pick %= max(1, len(pool))
            code = pool[self.pick] if pool else ""
            events = airports.get(code, [])
            s.update(code=code, city=CITIES.get(code, ""), at=self.pick + 1, of=len(pool),
                     events=[dict(e) for e in events[:3]], sub=0)
            if len(events) > 1:
                s["sub"] = int((now - self.since) / 4) % len(s["events"])
        else:
            self.page %= pages
            chosen = pool[self.page * 4:self.page * 4 + 4]
            s.update(rows=[row_of(c, airports.get(c), mine) for c in chosen], page=self.page + 1, pages=pages)
        return s

def plane(cv, x, y, color):
    """A small aeroplane, nose to the right."""
    viz_poly(cv, [(x, y + 3), (x + 9, y + 3), (x + 11, y + 4), (x + 9, y + 5), (x, y + 5)], color)
    viz_poly(cv, [(x + 3, y + 4), (x + 5, y - 1), (x + 7, y - 1), (x + 7, y + 4)], color)
    viz_poly(cv, [(x + 3, y + 4), (x + 5, y + 9), (x + 7, y + 9), (x + 7, y + 4)], color)
    viz_poly(cv, [(x, y + 1), (x + 2, y + 1), (x + 3, y + 4), (x, y + 4)], color)

def sign(cv, title, right):
    cv.rect(X0, 0, VIZ_W, 11, AMBER)
    plane(cv, 23, 1, BLACK)
    draw_smooth(cv, title, 38, 2, 7, BLACK, 0.19)
    rsmooth(cv, right, 137, 2, 7, BLACK, 0.17)

def shuffled(word, p, seed):
    """The word with the letters a flap has not reached yet still turning."""
    n = int(len(word) * p + 1e-6)
    tail = "".join(" " if c == " " else "ABCDEFGHKNPRSTVXYZ"[int(viz_rand(i + seed * 31 + int(p * 40), 7) * 18)]
                   for i, c in enumerate(word[n:], n))
    return word[:n] + tail

def board(cv, s):
    mine = s["view"] == "mine"
    sign(cv, "MY AIRPORTS" if mine else "US DELAYS", "OLD" if s["old"] else s["when"])
    if not s["rows"]:
        cv.dot(80, 36, 13, (16, 60, 32))
        cv.polyline([(73, 36), (78, 41), (88, 30)], 3.0, SYS_GREEN)
        csmooth(cv, "NO ENTRIES" if mine else "NO DELAYS", 56, 9, LABEL, 0.17)
        ctext(cv, "ADD IN SETTINGS" if mine else "REPORTED", 71, 1, LABEL2)
        return cv
    for i, (code, kind, value, own) in enumerate(s["rows"]):
        y = 14 + i * 16
        cv.rect(X0, y - 1, VIZ_W, 15, (20, 20, 24))
        p = max(0.0, min(1.0, s["p"] * 1.6 - i * 0.2))
        viz_flaps(cv, code[:3], y - 1, x=23, cw=10, ch=15, fg=AMBER if own else LABEL, progress=p, seed=i)
        word, color = ("NO DELAY", SYS_GREEN) if kind == "ok" else (KINDS[kind][1], KINDS[kind][2])
        draw_text(cv, shuffled(word, p, i), 59, y + 3, 1, color)
        if value and p >= 1:
            rtext(cv, value, 137, y + 3, 1, LABEL)
    if s["hint"]:
        ctext(cv, "INS > NEXT PAGE", 78, 1, LABEL2)
    else:
        note = "SAMPLE DATA" if s.get("sample") else "%d AIRPORTS" % s["total"] if not mine else "FAA REPORTS"
        draw_text(cv, note, 23, 78, 1, GRAY1)
        rtext(cv, "%d/%d" % (s["page"], s["pages"]), 137, 78, 1, GRAY1)
    return cv

def wrapped(s, cols, most):
    lines = wrap_text(s, cols)
    if len(lines) > most:
        lines = lines[:most]
        lines[-1] = lines[-1][:cols - 2].rstrip() + ".."
    return lines

def detail(cv, s):
    sign(cv, "SAMPLE" if s.get("sample") else "AIRPORT",
         "OLD" if s["old"] else "%d/%d" % (s["at"], s["of"]) if s["of"] else "")
    if not s["code"]:
        csmooth(cv, "NOTHING TO", 32, 9, LABEL, 0.17)
        csmooth(cv, "SHOW", 45, 9, LABEL, 0.17)
        return cv
    viz_flaps(cv, s["code"][:3], 14, x=23, cw=17, ch=23, fg=AMBER, progress=s["p"], seed=s["at"])
    if not s["events"]:
        draw_smooth(cv, "NO DELAY", 82, 17, 8, SYS_GREEN, 0.19)
        draw_smooth(cv, "REPORTED", 82, 29, 7, LABEL2, 0.16)
        csmooth(cv, s["city"], 49, fit_size(s["city"], 115, (9, 8, 7)), LABEL, 0.16)
        ctext(cv, "FAA AS OF " + s["when"], 68, 1, GRAY1)
        return cv
    e = s["events"][s["sub"]]
    rank, word, color = KINDS[e["kind"]]
    first, _, second = word.partition(" ")
    draw_smooth(cv, first, 80, 16, 9, color, 0.19)
    if second:
        draw_smooth(cv, second, 80, 28, 9, color, 0.19)
    elif len(s["events"]) > 1:
        draw_text(cv, "%d OF %d" % (s["sub"] + 1, len(s["events"])), 80, 29, 1, LABEL2)
    y = 41
    for label, value in e["rows"][:2]:
        cv.rect(X0, y - 1, VIZ_W, 10, (26, 26, 30))
        draw_text(cv, label[:8], 23, y + 1, 1, LABEL2)
        rtext(cv, value[:13], 137, y + 1, 1, LABEL)
        y += 11
    most = 2 if len(e["rows"]) >= 2 else 3 if e["rows"] else 4
    for i, line in enumerate(wrapped(e["reason"] or s["city"], 19, most)):
        draw_text(cv, line, 23, y + 2 + i * 9, 1, AMBER)
    return cv

def render(s):
    cv = Canvas()
    if s["state"] == "ok":
        detail(cv, s) if s["view"] == "detail" else board(cv, s)
    else:
        sign(cv, "US DELAYS", "--:--")
        if s["state"] == "wait":
            for i, word in enumerate(("FAA", "STATUS")):
                viz_flaps(cv, word, 22 + i * 23, cw=12, ch=19, fg=AMBER, progress=s["p"], seed=i)
            ctext(cv, "LOADING", 73, 1, LABEL2)
        else:
            viz_flaps(cv, "NO DATA", 28, cw=12, ch=19, fg=SYS_ORANGE, seed=1)
            ctext(cv, clean(s["err"])[:18], 57, 1, LABEL2)
            ctext(cv, "RETRYING", 70, 1, GRAY1)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample data (invented events, not real status)
SAMPLE_NOW = 1_798_221_600.0                               # 2026-12-25 18:00 UTC

def sample_xml(stamp="Fri Dec 25 17:56:00 2026 GMT"):
    gd = "".join("<Ground_Delay><ARPT>%s</ARPT><Reason>%s</Reason><Avg>%s</Avg><Max>%s</Max></Ground_Delay>" % r
                 for r in (("SFO", "low ceilings", "48 minutes", "1 hour and 45 minutes"),
                           ("BOS", "wind", "31 minutes", "55 minutes")))
    gs = "<Program><ARPT>ORD</ARPT><Reason>snow and ice</Reason><End_Time>1:30 pm CST</End_Time></Program>"
    ad = "".join('<Delay><ARPT>%s</ARPT><Reason>%s</Reason><Arrival_Departure Type="%s"><Min>%s</Min><Max>%s</Max>'
                 "<Trend>%s</Trend></Arrival_Departure></Delay>" % r
                 for r in (("JFK", "heavy traffic volume", "Departure", "16 minutes", "30 minutes", "Increasing"),
                           ("DEN", "deicing", "Departure", "31 minutes", "45 minutes", "Decreasing"),
                           ("ORD", "snow", "Arrival", "46 minutes", "1 hour", "Increasing")))
    cl = ("<Airport><ARPT>LAS</ARPT><Reason>!LAS 12/001 LAS AD AP CLSD TO NON SKED TRANSIENT ACFT EXC PPR "
          "2612201200-2701052359</Reason><Start>Dec 20 at 12:00 UTC.</Start><Reopen>Jan 05 at 23:59 UTC.</Reopen></Airport>")
    lists = (("Ground Delay Programs", "Ground_Delay_List", gd), ("Ground Stop Programs", "Ground_Stop_List", gs),
             ("Arrival/Departure", "Arrival_Departure_Delay_List", ad), ("Airport Closures", "Airport_Closure_List", cl))
    body = "".join("<Delay_type><Name>%s</Name><%s>%s</%s></Delay_type>" % (n, t, b, t) for n, t, b in lists)
    return ("<AIRPORT_STATUS_INFORMATION><Update_Time>%s</Update_Time><Dtd_File>http://www.fly.faa.gov/AirportStatus.dtd"
            "</Dtd_File>%s</AIRPORT_STATUS_INFORMATION>" % (stamp, body))

EMPTY_XML = "<AIRPORT_STATUS_INFORMATION><Update_Time>Fri Dec 25 17:56:00 2026 GMT</Update_Time></AIRPORT_STATUS_INFORMATION>"

def fed(view="board", since=-9, data=None, err="", pick=0, page=0, airports=None, now=SAMPLE_NOW):
    opts = dict(OPTIONS, rotate=0, start=view, airports=airports or ["JFK", "SFO", "ATL"])
    a = App(now=lambda: now, persist=False, fetch=lambda: b"", local=time.gmtime, options=lambda: opts)
    a.hint_until, a.since, a.pick, a.page, a.shown, a.sample = 0.0, now + since, pick, page, True, True
    if data != 0:
        a.poller.data = (parse(data or sample_xml()), SAMPLE_NOW)
    a.poller.err = err
    return a

def previews():
    return [("1_board.png", fed().snapshot()), ("2_detail.png", fed("detail", pick=1).snapshot()),
            ("3_mine.png", fed("mine").snapshot())]

def demo():
    frames = [fed(since=-v).snapshot() for v in (0, 0.7, 1.3, 1.9, 2.5, 3, 3)]
    frames += [fed(page=1, since=-v).snapshot() for v in (0, 0.7, 1.3, 2.5, 3)]
    frames += [fed("detail", pick=1, since=-v).snapshot() for v in (0, 1.3, 2.5, 3)]
    frames += [fed("detail", pick=0, since=-v).snapshot() for v in (1, 3)]
    frames += [fed("mine", since=-v).snapshot() for v in (0.7, 1.9, 3, 3)]
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("faadelay sim FAIL:", name, "got", repr(got), "want", repr(want))
    check("minutes", [minutes(x) for x in ("48 minutes", "1 hour and 45 minutes", "2 hours", "soon", None)],
          [48, 105, 120, None, None])
    check("short", (short_time(48), short_time(105), short_time(None)), ("48M", "1H45", ""))
    d = parse(sample_xml())
    check("airports", sorted(d["airports"]), ["BOS", "DEN", "JFK", "LAS", "ORD", "SFO"])
    check("worst first", [e["kind"] for e in d["airports"]["ORD"]], ["stop", "delay"])
    check("notice is not a closure", d["airports"]["LAS"][0]["kind"], "limited")
    closed = sample_xml().replace("AD AP CLSD TO NON SKED TRANSIENT ACFT EXC PPR", "AD AP CLSD")
    check("closed", parse(closed)["airports"]["LAS"][0]["kind"], "closed")
    check("reopen fits", (d["airports"]["LAS"][0]["rows"], short_when("until further notice from the tower")),
          ([["UNTIL", "JAN 5 23:59Z"]], "UNTIL FURTHER"))
    check("notice words only", (d["airports"]["LAS"][0]["reason"], parse(closed)["airports"]["LAS"][0]["reason"]),
          ("AD AP CLSD TO NON SKED TRANSIENT ACFT EXC PPR", "AD AP CLSD"))
    check("plain reason kept", notice_words("low ceilings"), "low ceilings")
    again = sample_xml().replace("</AIRPORT_STATUS_INFORMATION>", "<Delay_type><Name>Airport Closures</Name><Airport_Closure_List>"
                                 "<Airport><ARPT>CDW</ARPT><Reason>!CDW 12/002 CDW AD AP CLSD 2612241500-2612251700</Reason>"
                                 "</Airport></Airport_Closure_List></Delay_type></AIRPORT_STATUS_INFORMATION>")
    check("a second closure block", [(e["kind"], e["reason"], e["rows"]) for e in parse(again)["airports"]["CDW"]],
          [("closed", "AD AP CLSD", [])])
    check("delay rows", d["airports"]["JFK"][0]["rows"], [["DEP", "16M-30M \u25b2"]])
    check("update time", d["at"], int(SAMPLE_NOW) - 240)
    check("nothing reported", parse(EMPTY_XML)["airports"], {})
    renamed = sample_xml().replace("_List>", "_Table>")
    try:
        parse(renamed)
        check("renamed lists", "accepted", "ValueError")
    except ValueError:
        pass
    for bad in (b"<html></html>", b"oops", b'<!DOCTYPE x [<!ENTITY a "b">]><AIRPORT_STATUS_INFORMATION/>'):
        try:
            parse(bad)
            check("rejects", bad, "ValueError")
        except ValueError:
            pass
    check("watch list", watched({"airports": [" jfk ", "KSFO", "x", "JFK", "lax!"]}), ["JFK", "SFO", "LAX"])
    check("order", order(d["airports"], ["JFK"])[:3], ["JFK", "ORD", "SFO"])
    a = fed()
    check("board", [r[0] for r in a.snapshot()["rows"]], ["SFO", "JFK", "ORD", "BOS"])
    a.on_key("F13"); check("next page", [r[0] for r in a.snapshot()["rows"]], ["DEN", "LAS"])
    a.on_key("F13"); check("page wraps", a.snapshot()["page"], 1)
    a.on_key("F15")
    check("mine shows the quiet one too", [r[1] for r in a.snapshot()["rows"]], ["delay", "gdp", "ok"])
    a.on_key("F15"); a.on_key("F14"); check("detail wraps", a.snapshot()["code"], "LAS")
    check("flaps turning", fed(since=0).snapshot()["p"], 0.0)
    check("states", (fed(data=0).snapshot()["state"], fed(data=0, err="URLError").snapshot()["state"]),
          ("wait", "error"))
    check("old", fed(now=SAMPLE_NOW + 3600).snapshot()["old"], True)
    every = demo() + [fed(data=EMPTY_XML).snapshot(), fed(data=0).snapshot(), fed(data=0, err="HTTPError").snapshot(),
                      fed("detail", pick=2).snapshot(), fed("detail", pick=2, data=EMPTY_XML).snapshot(),
                      dict(fed().snapshot(), hint=True, old=True)]
    every += [fed("detail", pick=i).snapshot() for i in range(7)]
    for i, f in enumerate(every):
        cv = render(f)
        lit = [x for x in range(W) for y in range(H) if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
        check("safe area %d" % i, (min(lit) >= X0, max(lit) <= X1), (True, True))
    check("keys are chords only", (sorted(KEYS) == [0x7C, 0x7D, 0x7E], QUIT_KEY), (True, False))
    if ok:
        print("faadelay sim: ok")
    return ok
