"""ROG AZOTH II Rocket Launches.

The next rocket launch anywhere in the world: a countdown to lift-off, the rocket, its mission, who launches it,
from where, and whether it is GO. Browse on through the launches after it. The countdown runs on the PC's clock;
when a launch time is only known to the hour or the day, no seconds are shown.
In the carousel the page comes to the front for the last 60 seconds before a confirmed lift-off.
Keys (only these are swallowed, normal typing is untouched; hold to browse quickly):
  F9 next launch   F10 previous launch   F12 quit      (it returns to the next launch after two minutes)
Launch data: Launch Library 2 by The Space Devs (ll.thespacedevs.com, free, no key), fetched every 30 minutes.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, unicodedata
# uses: net
KEYS = {0x78: "F9", 0x79: "F10"}
REPEAT = (0x78, 0x79)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10"}
URL = "https://ll.thespacedevs.com/2.2.0/launch/upcoming/?limit=10&mode=list"
POLL_S, ALERT_S, BACK_S = 1800, 60, 120
LEAD_S, AFTER_S = 120, 900                               # after lift-off a launch leads, then stays listed, this long
ACCENT = SYS_ORANGE
WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

def hint_text():
    """The key hint, with the chords as they are pressed here (worked out when drawn: the kit's INS table comes later)."""
    return "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

# long words in place names, shortened so that a launch site fits one line
SHORT = (("PEOPLE'S REPUBLIC OF CHINA", "CHINA"), ("RUSSIAN FEDERATION", "RUSSIA"), ("UNITED STATES OF AMERICA", "USA"),
         ("SATELLITE LAUNCH CENTER", "SLC"), ("SPACE LAUNCH COMPLEX", "SLC"), ("SPACE LAUNCH SITE", "SLS"),
         ("LAUNCH COMPLEX", "LC"), ("SPACE FORCE STATION", "SFS"), ("SPACE FORCE BASE", "SFB"), ("SPACE CENTER", "SC"),
         ("SPACE CENTRE", "SC"), ("KENNEDY SC", "KSC"), ("NEW ZEALAND", "NZ"), ("FRENCH GUIANA", "FR. GUIANA"))

# characters the typeface lacks, turned into ones it has (everything else unknown is dropped)
SWAP = {chr(0x2013): "-", chr(0x2014): "-", chr(0x2018): "'", chr(0x2019): "'", chr(0x201C): "'", chr(0x201D): "'",
        '"': "'", chr(0xA0): " ", chr(0x2026): "...", ";": ",", "[": "(", "]": ")", chr(0xA3): "GBP ",
        chr(0x20AC): "EUR ", "\n": " ", "\t": " ", "|": "/"}
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def clean(s):
    """Any text -> upper case in the characters this screen can draw: accents folded away, the rest dropped."""
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", "".join(SWAP.get(ch, ch) for ch in s)).upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def clip(s, width, size, weight=0.15):
    """The text shortened until it is at most `width` pixels wide."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s
def when(s):
    """An ISO time such as 2026-12-04T12:55:00Z -> seconds since 1970 (UTC when no zone is given), or None."""
    try:
        d = datetime.datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return int(d.timestamp())

def place(loc, width):
    """A launch site on one line of size 7: long terms shortened, then the middle, then the country left out."""
    loc = clean(loc)
    for long, short in SHORT:
        loc = loc.replace(long, short)
    parts = [p.strip() for p in loc.split(",") if p.strip()]
    tries = [", ".join(parts)]
    if len(parts) > 2:
        tries.append(parts[0] + ", " + parts[-1])
    tries.append(parts[0] if parts else "")
    for t in tries:
        if smooth_width(t, 7) <= width:
            return t
    return clip(tries[-1], width, 7)

def parse(j):
    """Launch Library's answer -> launches as plain dicts, soonest first. Entries without an id or a time are skipped."""
    out, seen = [], set()
    results = j.get("results") if isinstance(j, dict) else None
    for x in results if isinstance(results, list) else ():
        if not isinstance(x, dict):
            continue
        net, key = when(x.get("net")), x.get("id")
        if net is None or not isinstance(key, str) or not key or key in seen:
            continue
        seen.add(key)
        name = x.get("name") if isinstance(x.get("name"), str) else ""
        rocket, _, mission = name.partition("|")
        status = x.get("status") if isinstance(x.get("status"), dict) else {}
        prec = x.get("net_precision") if isinstance(x.get("net_precision"), dict) else {}
        out.append(dict(id=key, net=net, rocket=clean(rocket) or "ROCKET", mission=clean(mission) or clean(x.get("mission")),
                        who=clean(x.get("lsp_name")), where=place(x.get("location"), R - L + 1),
                        status=clean(status.get("abbrev"))[:9],
                        prec=prec.get("id") if type(prec.get("id")) is int else 1))
    return sorted(out, key=lambda d: (d["net"], d["id"]))

def countdown(left, prec):
    """(prefix, text) for the seconds left until lift-off. prec is how well the time is known: 0 or 1 to the second
    or minute (a real countdown), 2 to the hour (no seconds), 3 and more only the day or worse (days only)."""
    if left <= 0:
        m, s = divmod(-left, 60)
        return "T+", "%d:%02d:%02d" % (m // 60, m % 60, s) if m >= 60 else "%02d:%02d" % (m, s)
    d, h, m, s = left // 86400, left % 86400 // 3600, left % 3600 // 60, left % 60
    if prec >= 3:
        return "NET", "TODAY" if left < 43200 else "1 DAY" if left < 129600 else "%d DAYS" % ((left + 43200) // 86400)
    if d:
        return "T-", "%dD %02dH %02dM" % (d, h, m)
    if prec == 2:
        return "T-", "%dH %02dM" % (h, m)
    return "T-", "%02d:%02d:%02d" % (h, m, s)

class App:
    def __init__(self, now=time.time, mono=time.monotonic, local=time.localtime, persist=True):
        self.now, self.mono, self.local, self.persist = now, mono, local, persist     # no settings: nothing is saved
        self.poller = Poller(lambda: parse(http_json(URL)), POLL_S, 600)
        self.sel, self.ids, self.back_at = None, [], 0.0     # the launch chosen (None: the next one) and those listed
        self.shown, self.alerting = None, False              # the launch on screen; True during a last minute
        self.alerts = {}                                     # launch id -> monotonic time its one alert ends
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def on_key(self, key):
        m, ids = self.mono(), self.ids
        if ids and key in ("F9", "F10") and not self.alerting:
            i = ids.index(self.shown) if self.shown in ids else 0      # browsing starts from the launch on screen
            self.sel = self.shown = ids[(i + (1 if key == "F9" else -1)) % len(ids)]
        self.back_at = m + BACK_S
        self.hint_until = m + 5
    def view(self, data, at, err):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        now, m = self.now(), self.mono()
        hint = m < self.hint_until
        if data is None:
            return dict(wait=True, err=err, hint=hint, alert=False)
        live = [x for x in data if x["net"] > now - AFTER_S]
        self.ids = [x["id"] for x in live]
        base = dict(wait=False, err=bool(err), hint=hint, old=now - at > 3 * POLL_S, n=len(live), alert=False)
        if not live:
            self.alerting = False
            return dict(base, i=0)
        if self.sel is not None and (m > self.back_at or self.sel not in self.ids):
            self.sel = None                                  # back to the next launch after a while without a key
        # the alert: once for each launch, from 60 seconds before a confirmed lift-off, never longer than 60 seconds
        ahead = [x for x in live if x["net"] > now]
        nxt = ahead[0] if ahead else None
        sure = bool(nxt) and nxt["status"] == "GO" and nxt["prec"] <= 1
        if sure and nxt["net"] - now <= ALERT_S and nxt["id"] not in self.alerts:
            if len(self.alerts) > 50:
                self.alerts.clear()
            self.alerts[nxt["id"]] = m + min(ALERT_S, nxt["net"] - now)
            self.sel = None                                  # afterwards the lift-off is shown, not what was browsed
        alert = self.alerting = bool(nxt) and m < self.alerts.get(nxt["id"], 0.0)
        flown = [x for x in live if now - LEAD_S < x["net"] <= now]       # just lifted off: it leads a little longer
        x = nxt if alert else live[self.ids.index(self.sel)] if self.sel else flown[-1] if flown else (nxt or live[-1])
        self.shown = x["id"]
        left = int(math.ceil(x["net"] - now))
        if alert:
            return dict(base, alert=True, secs=left, rocket=x["rocket"], mission=x["mission"])
        prefix, text = countdown(left, x["prec"])
        t = self.local(x["net"])
        return dict(base, i=self.ids.index(x["id"]) + 1, prefix=prefix, count=text, soon=left < 3600, rocket=x["rocket"],
                    mission=x["mission"], who=x["who"], where=x["where"], status="LIFTOFF" if left <= 0 else x["status"],
                    date="%s %d %s %02d:%02d" % (WDAYS[t.tm_wday], t.tm_mday, MONTHS[t.tm_mon - 1], t.tm_hour, t.tm_min))
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err)

def attention(s):
    """Inside the carousel: come to the front for the last minute before a confirmed lift-off."""
    return bool(s.get("alert"))

def chip(cv, text, xr, y):
    """A small status pill ending at xr; returns the x where it starts."""
    fill, ink = ((SYS_GREEN, BLACK) if text in ("GO", "LIFTOFF", "SUCCESS")
                 else (SYS_RED, BLACK) if text in ("HOLD", "FAILURE") else (GRAY4, LABEL))
    w = smooth_width(text, 7, 0.17) + 8
    cv.rrect(xr - w + 1, y, w, 11, 5.5, fill)
    draw_smooth(cv, text, xr - w + 5, y + 2, 7, ink, 0.17)
    return xr - w + 1

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "LAUNCHES", 10, 12, ACCENT, 0.17)
        csmooth(cv, "NEXT LIFTOFF", 32, 10, LABEL)
        note = clip("NO DATA: " + s["err"].upper(), R - L, 7) if s["err"] else "LOADING"
        csmooth(cv, note, 52, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, "THESPACEDEVS.COM", GRAY2)
        return cv
    if s["alert"]:                                           # the last minute: the whole safe area in the accent
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
        size = fit_size(s["rocket"], R - L - 4, (9, 8, 7), 0.17)
        csmooth(cv, clip(s["rocket"], R - L - 4, size, 0.17), 6, size, BLACK, 0.17)
        csmooth(cv, "LIFTOFF IN", 21, 7, BLACK, 0.16)
        csmooth(cv, str(s["secs"]), 32, 30, BLACK, 0.17)
        csmooth(cv, clip(s["mission"], R - L - 4, 8, 0.16), 70, 8, BLACK, 0.16)
        return cv
    warn = s["old"] or s["err"]
    header(cv, "LAUNCHES", ACCENT, "OLD" if s["old"] else "%d/%d" % (s["i"], s["n"]) if s["n"] else "",
           SYS_ORANGE if warn else LABEL2)
    if not s["n"]:
        csmooth(cv, "NO LAUNCHES", 28, 10, LABEL)
        csmooth(cv, "ON THE LIST", 46, 8, LABEL2)
        return cv
    pw = smooth_width(s["prefix"], 8, 0.16)
    size = fit_size(s["count"], R - L - pw - 3, (18, 16, 14, 12, 10), 0.17)
    x = CX - (pw + 4 + smooth_width(s["count"], size, 0.17)) // 2
    y = 13 + (18 - size) // 2
    draw_smooth(cv, s["prefix"], x, y + size - 8, 8, LABEL2, 0.16)
    draw_smooth(cv, s["count"], x + pw + 4, y, size, ACCENT if s["soon"] else LABEL, 0.17)
    size = fit_size(s["rocket"], R - L + 1, (9, 8), 0.17)
    csmooth(cv, clip(s["rocket"], R - L + 1, size, 0.17), 34, size, LABEL, 0.17)
    csmooth(cv, clip(s["mission"], R - L + 1, 8), 45, 8, ACCENT, 0.15)
    xr = chip(cv, s["status"], R, 54) - 4 if s["status"] else R
    draw_smooth(cv, clip(s["who"], xr - L, 7), L, 56, 7, LABEL2, 0.15)
    draw_smooth(cv, s["where"], L, 67, 7, LABEL2, 0.15)
    footer(cv, hint_text() if s["hint"] else s["date"], GRAY1 if s["hint"] else GRAY2)
    return cv

# a real answer (trimmed to the fields that are read), plus entries that test the parser
SAMPLE = {"count": 467, "next": "https://ll.thespacedevs.com/2.2.0/launch/upcoming/?limit=3&mode=list&offset=3", "results": [
    {"id": "8bf5f61e-a7e1-41e6-aede-7b87e4beebab", "name": "Falcon 9 Block 5 | CHORUS",
     "status": {"id": 1, "name": "Go for Launch", "abbrev": "Go"}, "net": "2026-12-04T12:55:00Z",
     "net_precision": {"id": 1, "name": "Minute", "abbrev": "MIN"}, "lsp_name": "SpaceX", "mission": "CHORUS",
     "mission_type": "Earth Science", "pad": "Space Launch Complex 40", "location": "Cape Canaveral SFS, FL, USA"},
    {"id": "e2523821-9760-4cb4-ad1f-7ce2e30419bd", "name": "Kuaizhou 11 | Unknown Payload",
     "status": {"id": 1, "name": "Go for Launch", "abbrev": "Go"}, "net": "2026-12-02T11:55:00Z",
     "net_precision": {"id": 2, "name": "Hour", "abbrev": "HR"}, "lsp_name": "ExPace", "mission": "Unknown Payload",
     "pad": "Launch Area 95A", "location": "Jiuquan Satellite Launch Center, People's Republic of China"},
    {"id": "5591cfa3-6336-41ab-a37a-7c57aa28ab5f", "name": "Falcon 9 Block 5 | NROL-132",
     "status": {"id": 1, "name": "Go for Launch", "abbrev": "Go"}, "net": "2026-12-04T20:02:00Z",
     "net_precision": {"id": 1, "name": "Minute", "abbrev": "MIN"}, "lsp_name": "SpaceX", "mission": "NROL-132",
     "pad": "Space Launch Complex 4E", "location": "Vandenberg SFB, CA, USA"},
    {"id": "aaaa", "name": "Ariane 64 | Kuiper (LE-03) – Étoile", "status": {"abbrev": "TBC"},
     "net": "2026-12-09T03:10:00Z", "net_precision": {"id": 5, "name": "Day"}, "lsp_name": "Arianespace",
     "location": "Guiana Space Centre, French Guiana"},
    {"id": "bbbb", "name": "Electron", "status": None, "net": "2026-12-06T07:00:00+13:00", "net_precision": None,
     "lsp_name": None, "mission": "A Sky Full Of SARs", "location": None},
    {"id": "aaaa", "name": "A repeat | Again", "net": "2026-12-09T03:10:00Z"},
    {"id": "cccc", "name": "No time | X", "net": None}, {"id": "dddd", "name": "Bad time | X", "net": "soon"},
    {"name": "No id | X", "net": "2026-12-09T03:10:00Z"}, "text", None, 5]}
T0 = 1796192201                                              # 2026-12-02 06:16:41 UTC, when the sample was fetched

class FakeClock:
    def __init__(self, wall=T0):
        self.t, self.w0 = 1000.0, wall - 1000.0
    def mono(self): return self.t
    def wall(self): return self.w0 + self.t
    def to(self, wall): self.t = wall - self.w0

def _app(wall=T0):
    c = FakeClock(wall)
    a = App(now=c.wall, mono=c.mono, local=time.gmtime, persist=False)
    a.hint_until = 0
    return a, c

def previews():
    data = parse(SAMPLE)
    a, c = _app()
    one = a.view(data, c.wall(), "")
    a, c = _app(when("2026-12-04T12:13:28Z"))
    two = a.view(data, c.wall(), "")
    b, c = _app(when("2026-12-04T12:54:18Z"))
    three = b.view(data, c.wall(), "")
    return [("1_next.png", one), ("2_countdown.png", two), ("3_last_minute.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    data = parse(SAMPLE)
    check("five launches, soonest first", [(x["rocket"], x["mission"]) for x in data],
          [("KUAIZHOU 11", "UNKNOWN PAYLOAD"), ("FALCON 9 BLOCK 5", "CHORUS"), ("FALCON 9 BLOCK 5", "NROL-132"),
           ("ELECTRON", "A SKY FULL OF SARS"), ("ARIANE 64", "KUIPER (LE-03) - ETOILE")])
    check("fields", (data[1]["net"], data[1]["who"], data[1]["where"], data[1]["status"], data[1]["prec"]),
          (1796388900, "SPACEX", "CAPE CANAVERAL SFS", "GO", 1))
    check("missing fields", (data[3]["who"], data[3]["where"], data[3]["status"], data[3]["prec"], data[3]["net"]),
          ("", "", "", 1, when("2026-12-05T18:00:00Z")))
    check("places fit one line", ([x["where"] for x in data][0], [x["where"] for x in data][4],
                                  all(smooth_width(x["where"], 7) <= R - L + 1 for x in data)),
          ("JIUQUAN SLC, CHINA", "GUIANA SC, FR. GUIANA", True))
    check("a long place", (place("Rocket Lab Launch Complex 1, Mahia Peninsula, New Zealand", 115),
                           smooth_width(place("X" * 80 + ", Y", 115), 7) <= 115, place(None, 115), place(", ,", 115)),
          ("ROCKET LAB LC 1, NZ", True, "", ""))
    check("odd answers", [parse(x) for x in (None, {}, [], {"results": None}, {"results": "x"}, {"detail": "throttled"})],
          [[]] * 6)
    check("when()", [when(x) for x in ("2026-12-02T06:16:41Z", "2026-12-02T06:16:41", "2026-12-02T07:16:41+01:00", "",
                                       None, 5)],
          [T0, T0, T0, None, None, None])
    check("countdown", [countdown(*x) for x in ((15332, 1), (59, 0), (86400 + 3660, 1), (86399, 1), (15332, 2), (3 * 86400, 2),
                                                (0, 1), (-75, 1), (-3700, 1))],
          [("T-", "04:15:32"), ("T-", "00:00:59"), ("T-", "1D 01H 01M"), ("T-", "23:59:59"), ("T-", "4H 15M"),
           ("T-", "3D 00H 00M"), ("T+", "00:00"), ("T+", "01:15"), ("T+", "1:01:40")])
    check("countdown to a day only", [countdown(x, 5)[1] for x in (3600, 50000, 129599, 129600, 6 * 86400 + 50000)],
          ["TODAY", "1 DAY", "1 DAY", "2 DAYS", "7 DAYS"])
    a, c = _app()
    v = a.view(None, 0.0, "URLError")
    check("nothing yet", (v["wait"], v["err"], attention(v)), (True, "URLError", False))
    v = a.view(data, c.wall(), "")
    check("the next launch", (v["i"], v["n"], v["prefix"], v["count"], v["rocket"], v["status"], v["date"], v["soon"]),
          (1, 5, "T-", "5H 38M", "KUAIZHOU 11", "GO", "WED 2 DEC 11:55", False))
    c.t += 10
    check("no seconds shown: the same picture ten seconds later", a.view(data, c.wall() - 10, ""), v)
    a.on_key("F9")
    v = a.view(data, c.wall(), "")
    check("F9: the one after", (v["i"], v["count"], v["mission"], v["hint"]), (2, "2D 06H 38M", "CHORUS", True))
    a.on_key("F10"); a.on_key("F10")
    check("F10 goes back round the start", a.view(data, c.wall(), "")["i"], 5)
    c.t += BACK_S + 1
    check("back to the next launch after a while", a.view(data, c.wall(), "")["i"], 1)
    a.on_key("F9"); a.on_key("F9")
    newer = [x for x in data if x["id"] != data[2]["id"]]
    check("the launch shown has left the list: the next one", a.view(newer, c.wall(), "")["i"], 1)
    # lift-off of the first one: known to the hour only, so no alert
    c.to(data[0]["net"] - 30)
    v = a.view(data, c.wall(), "")
    check("a time known to the hour never alerts", (v["alert"], v["count"], v["soon"]), (False, "0H 00M", True))
    c.to(data[0]["net"] + 75)
    v = a.view(data, c.wall(), "")
    check("counting up after lift-off", (v["i"], v["prefix"], v["count"], v["status"]), (1, "T+", "01:15", "LIFTOFF"))
    c.to(data[0]["net"] + LEAD_S)
    v = a.view(data, c.wall(), "")
    check("then the next one leads, the old one is still listed", (v["i"], v["n"], v["mission"]), (2, 5, "CHORUS"))
    a.on_key("F10")
    v = a.view(data, c.wall(), "")
    check("F10 from there: the one that flew", (v["i"], v["count"], v["status"]), (1, "02:00", "LIFTOFF"))
    c.to(data[0]["net"] + AFTER_S)
    v = a.view(data, c.wall(), "")
    check("then it drops out", (v["i"], v["n"], v["mission"]), (1, 4, "CHORUS"))
    # the last minute of a confirmed launch
    b, c = _app(data[1]["net"] - 3700)
    v = b.view(data, c.wall(), "")
    check("an hour before", (v["count"], v["soon"], attention(v)), ("01:01:40", False, False))
    c.to(data[1]["net"] - 61)
    v = b.view(data, c.wall(), "")
    check("61 seconds before", (v["count"], v["soon"], attention(v)), ("00:01:01", True, False))
    c.to(data[1]["net"] - 60)
    v = b.view(data, c.wall(), "")
    check("60 seconds before: to the front", (attention(v), v["secs"], v["rocket"]), (True, 60, "FALCON 9 BLOCK 5"))
    b.on_key("F9")
    c.to(data[1]["net"] - 0.5)
    v = b.view(data, c.wall(), "")
    check("half a second before; keys do not browse now", (attention(v), v["secs"], b.sel), (True, 1, None))
    c.to(data[1]["net"])
    v = b.view(data, c.wall(), "")
    check("lift-off ends it", (attention(v), v["prefix"], v["count"], v["status"]), (False, "T+", "00:00", "LIFTOFF"))
    slipped = [dict(x, net=x["net"] + 600) if x["id"] == data[1]["id"] else x for x in data]
    c.to(data[1]["net"] + 600 - 20)
    check("a launch that slips does not alert twice", attention(b.view(slipped, c.wall(), "")), False)
    b, c = _app(data[1]["net"] - 40)
    b.view(data, c.wall(), "")
    late = [dict(x, net=x["net"] + 3600) if x["id"] == data[1]["id"] else x for x in data]
    c.t += 61
    check("an alert never lasts longer than a minute, even if the time moves", attention(b.view(late, c.wall(), "")), False)
    b, c = _app(data[1]["net"] - 40)
    hold = [dict(x, status="HOLD") for x in data]
    check("no alert unless it is GO", attention(b.view(hold, c.wall(), "")), False)
    v = b.view(data, c.wall(), "")
    check("joining 40 seconds before: 40 seconds of alert", (attention(v), b.alerts[data[1]["id"]] - c.t), (True, 40.0))
    e, c = _app(T0 + 10 * 86400)
    v = e.view(data, c.wall() - 4 * POLL_S, "URLError")
    check("everything has flown: empty, old", (v["n"], v["old"], v["err"], attention(v)), (0, True, True, False))
    e.on_key("F9"); e.on_key("F10"); e.on_key("F11")
    check("keys on an empty list do no harm", e.sel, None)
    check("the hint fits", smooth_width(hint_text(), 7) <= R - L + 1, True)
    one = previews()[0][1]
    shots = [x[1] for x in previews()] + [v, a.view(None, 0.0, ""), a.view(None, 0.0, "HTTPError"), dict(one, hint=True),
                                          dict(one, status="", who="W" * 40, rocket="R" * 60, mission="M" * 60, old=True),
                                          dict(one, status="HOLD", count="12D 23H 59M"), dict(one, status="PARTIAL F")]
    for sn in shots:
        render(sn)
        check("attention answers yes or no", attention(sn) in (True, False), True)
    print("launches sim:", "ok" if ok else "FAILED")
    return ok
