"""ROG AZOTH II earthquakes -- the latest strong earthquakes around the world.

The most recent earthquake of the past day in large print: magnitude, how long ago, depth and the place.
F9 and F10 walk through the list (the page goes back to the latest after two minutes); F11 sets the smallest
magnitude shown: 4.5, 5 or 6. Inside the carousel the page comes to the front for a minute when a new earthquake
of magnitude 6 or more is reported.
Keys (only these are swallowed, normal typing is untouched):
  F9 older   F10 newer   F11 magnitude 4.5+ / 5+ / 6+   F12 quit
Data: U.S. Geological Survey, "M4.5+ earthquakes, past day" feed (earthquake.usgs.gov, public domain),
read every 5 minutes. Reports arrive some minutes after an earthquake and magnitudes may be revised.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: re, unicodedata
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+M": "F11"}    # M: smallest magnitude
REPEAT = ()
URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson"
POLL_S = 300
MAGS = (4.5, 5.0, 6.0)                         # the choices of F11
BIG, ALERT_S, NEWS_S = 6.0, 60, 6 * 3600       # what interrupts, for how long, and how fresh it must be
BROWSE_S = 120                                 # seconds until a page left on an older entry shows the latest again

def clean(s):
    """Text in the letters this screen can draw: accents folded away, curly quotes straightened, upper case."""
    s = unicodedata.normalize("NFKD", str(s or "").replace("\u2019", "'").replace("\u2018", "'"))
    s = "".join(ch for ch in s if ch.isascii() and (ch.isalnum() or ch in " '-.,/")).upper()
    return " ".join(s.split())

def _real(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v

def parse(j):
    """USGS GeoJSON -> [dict(id, mag, place, t, depth)], newest first. Entries without a magnitude or a time,
    and things that are not earthquakes (blasts, collapses), are left out."""
    out = []
    for f in j.get("features") or []:
        if not isinstance(f, dict):
            continue
        p = f.get("properties") if isinstance(f.get("properties"), dict) else {}
        g = f.get("geometry") if isinstance(f.get("geometry"), dict) else {}
        xyz = g.get("coordinates") if isinstance(g.get("coordinates"), list) else []
        if not _real(p.get("mag")) or not _real(p.get("time")) or p.get("type", "earthquake") != "earthquake":
            continue
        depth = xyz[2] if len(xyz) > 2 and _real(xyz[2]) else None
        out.append(dict(id=str(f.get("id") or p.get("code") or p["time"]), mag=round(float(p["mag"]), 1),
                        place=clean(p.get("place")) or "PLACE UNKNOWN", t=int(p["time"] // 1000),
                        depth=None if depth is None else int(round(max(0.0, depth)))))
    out.sort(key=lambda q: -q["t"])
    return out

def split_place(place):
    """("156 KM S OF", "SEVERO-KURIL'SK, RUSSIA") -- the distance part apart from the name; ("", place) without one."""
    m = re.match(r"^(\d+ ?KM [NSEW]{1,3} OF) (.+)$", place)
    return (m.group(1), m.group(2)) if m else ("", place)

def ago(secs):
    m = max(0, int(secs)) // 60
    if m < 1: return "JUST NOW"
    if m < 60: return "%d MIN AGO" % m
    if m < 1440: return "%dH %02dM AGO" % (m // 60, m % 60)
    return "%dD AGO" % (m // 1440)

def age_text(minutes):
    if minutes < 60: return "UPDATED %dM AGO" % minutes
    if minutes < 2880: return "UPDATED %dH AGO" % (minutes // 60)
    return "UPDATED %dD AGO" % (minutes // 1440)

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic):
        self.persist, self.now, self.mono = persist, now, mono
        d = {"minmag": 0}
        self.s = load_settings(d) if persist else d
        if not 0 <= self.s["minmag"] < len(MAGS): self.s["minmag"] = 0
        self.poller = Poller(lambda: parse(http_json(URL)), POLL_S)
        self.sel, self.browse_until = None, 0.0           # id of the entry being looked at; None = the latest
        self.seen, self.ver, self.alert_until = None, -1, 0.0
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def shown(self, quakes):
        return [q for q in quakes or [] if q["mag"] >= MAGS[self.s["minmag"]]]
    def pos(self, rows):
        return next((i for i, q in enumerate(rows) if q["id"] == self.sel), 0)
    def on_key(self, key, quakes=None):
        if quakes is None:
            quakes = self.poller.get()[0]
        rows, now = self.shown(quakes), self.mono()
        if key in ("F9", "F10") and rows:
            i = (self.pos(rows) + (1 if key == "F9" else -1)) % len(rows)
            self.sel = rows[i]["id"]
        elif key == "F11":
            self.s["minmag"] = (self.s["minmag"] + 1) % len(MAGS)
            self.sel = None
            if self.persist:
                save_settings(self.s)
        self.alert_until = 0.0                 # any key answers the alert
        self.browse_until, self.hint_until = now + BROWSE_S, now + 5
    def notice(self, quakes, now, mono):
        """Remember what has been reported; a strong, recent earthquake that was not there before starts the alert.
        The first answer only fills the memory: what is already known when the page starts is not news."""
        ids = set(q["id"] for q in quakes)
        if self.seen is not None:
            fresh = [q for q in quakes if q["id"] not in self.seen and q["mag"] >= BIG and now - q["t"] <= NEWS_S]
            if fresh:
                self.alert_until, self.sel, self.browse_until = mono + ALERT_S, fresh[0]["id"], mono + ALERT_S
        self.seen = ids if self.seen is None or len(self.seen) > 2000 else self.seen | ids
    def view(self, quakes, at, err, now, mono=0.0, ver=0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        base = dict(minmag=self.s["minmag"], hint=mono < self.hint_until, alert=False)
        if quakes is None:
            return dict(base, wait=True, err=err)
        if ver != self.ver:
            self.ver = ver
            self.notice(quakes, now, mono)
        if self.sel is not None and mono >= self.browse_until:
            self.sel = None
        rows = self.shown(quakes)
        old = int((now - at) // 60) if now - at > 3 * POLL_S else 0
        if not rows:
            return dict(base, wait=False, err=err, n=0, old=old)
        i = self.pos(rows)
        q = rows[i]
        near, place = split_place(q["place"])
        return dict(base, wait=False, err=err, n=len(rows), i=i, mag=int(round(q["mag"] * 10)), near=near, place=place,
                    ago=ago(now - q["t"]), depth=q["depth"], old=old, alert=mono < self.alert_until and q["mag"] >= BIG)
    def snapshot(self):
        quakes, at, err, ver = self.poller.get()
        return self.view(quakes, at, err, self.now(), self.mono(), ver)

def attention(s):
    """Inside the carousel: come to the front for a minute when a new earthquake of magnitude 6+ is reported."""
    return bool(s.get("alert"))

ACCENT = SYS_ORANGE

def mag_colour(tenths):
    return SYS_YELLOW if tenths < 50 else SYS_ORANGE if tenths < 60 else SYS_RED if tenths < 70 else SYS_PURPLE

def mag_label(i):
    return "M%g+" % MAGS[i]

def place_lines(place, width, weight=0.16):
    """(size, lines): the place in one line as large as it fits, else in two lines, the second cut if it must be."""
    for size in (11, 10, 9):
        if smooth_width(place, size, weight) <= width:
            return size, [place]
    for marks in (" ", " -"):                  # break at spaces; only if that fails, after a hyphen too
        for size in (9, 8, 7):
            text, lines = place, [""]
            for ch in marks:
                text = text.replace(ch, ch + "\n")
            for w in text.split("\n"):
                if smooth_width((lines[-1] + w).rstrip(), size, weight) <= width or not lines[-1]:
                    lines[-1] += w
                else:
                    lines.append(w)
            lines = [ln.rstrip() for ln in lines]
            if len(lines) <= 2 and all(smooth_width(ln, size, weight) <= width for ln in lines):
                return size, lines
    lines = lines[:2]
    for k in range(len(lines)):
        while lines[k] and smooth_width(lines[k], 7, weight) > width:
            lines[k] = lines[k][:-1].rstrip()
    return 7, lines

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "EARTHQUAKES", 10, 12, ACCENT, 0.17)
        csmooth(cv, "PAST 24 HOURS", 30, 8, LABEL, 0.15)
        if s["err"]:
            csmooth(cv, "OFFLINE", 48, 8, SYS_ORANGE, 0.17)
            csmooth(cv, s["err"].upper()[:20], 60, 7, GRAY1)
        else:
            csmooth(cv, "LOADING", 50, 8, LABEL2)
        footer(cv, "USGS.GOV", GRAY2)
        return cv
    if s["n"] == 0:
        header(cv, "QUAKES", ACCENT, mag_label(s["minmag"]))
        csmooth(cv, "NONE", 22, 16, LABEL, 0.17)
        csmooth(cv, "OF %s IN 24 HOURS" % mag_label(s["minmag"]), 46, 8, LABEL2)
        if s["hint"]:
            footer(cv, ins_label("F11", INS_KEYS) + " MAGNITUDE")
        elif s["old"]:
            footer(cv, age_text(s["old"]), SYS_ORANGE)
        return cv
    mag = "%d.%d" % divmod(s["mag"], 10)
    alert = s["alert"]
    ink, soft, colour = (BLACK, BLACK, BLACK) if alert else (LABEL, LABEL2, mag_colour(s["mag"]))
    if alert:                                  # the minute of attention: red fills the page
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, SYS_RED)
        draw_smooth(cv, "NEW EARTHQUAKE", L + 2, 3, 8, BLACK, 0.18)
    else:
        header(cv, "QUAKES", ACCENT, "%d/%d  %s" % (s["i"] + 1, s["n"], mag_label(s["minmag"])))
    draw_smooth(cv, mag, L + (2 if alert else 0), 15, 22, colour, 0.17)
    x = L + smooth_width(mag, 22, 0.17) + 9
    draw_smooth(cv, s["ago"], x, 15, fit_size(s["ago"], R - x - 1, (9, 8, 7), 0.16), ink, 0.16)
    deep = "NO DEPTH" if s["depth"] is None else "%d KM DEEP" % s["depth"]
    draw_smooth(cv, deep, x, 29, 7, soft, 0.15)
    size, lines = place_lines(s["place"], R - L - (3 if alert else 0))
    two = len(lines) > 1
    y = 41 if s["near"] or two else 46
    if s["near"]:
        draw_smooth(cv, s["near"], L + (2 if alert else 0), y, 7, soft, 0.15)
        y += 10 if two else 11
    for ln in lines:
        draw_smooth(cv, ln, L + (2 if alert else 0), y, size, ink, 0.16)
        y += size + 3
    if alert:
        return cv
    if s["hint"]:
        older, newer = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)
        walk = older + "/" + newer[4:] + " LIST" if older[:4] == newer[:4] == "INS+" else older + " OLDER"
        footer(cv, "%s  %s MAG" % (walk, ins_label("F11", INS_KEYS)))
    elif s["old"]:
        footer(cv, age_text(s["old"]), SYS_ORANGE)
    else:
        footer(cv, "USGS  PAST 24 HOURS", GRAY2)
    return cv

def feature(qid, mag, place, t, depth=10.0, kind="earthquake"):
    """One entry in the shape of the USGS feed (only the fields that matter here)."""
    return {"type": "Feature", "id": qid, "properties": {"mag": mag, "place": place, "time": t * 1000, "type": kind},
            "geometry": {"type": "Point", "coordinates": [0.0, 0.0, depth]}}

T0 = 1796192135                                # when the sample below was generated (2026-12-02 06:15 UTC)
# the first entries of one real answer, trimmed to the fields that are read
SAMPLE = {"type": "FeatureCollection", "metadata": {"generated": T0 * 1000, "count": 6}, "features": [
    {"type": "Feature", "id": "aka2026xvdqji", "geometry": {"type": "Point", "coordinates": [-150.122, 61.414, 38.1]},
     "properties": {"mag": 4.8, "place": "9 km NW of Point MacKenzie, Alaska", "time": 1796188155116, "tsunami": 1,
                    "type": "earthquake"}},
    {"type": "Feature", "id": "us6000uez8", "geometry": {"type": "Point", "coordinates": [156.032, 49.2675, 40.353]},
     "properties": {"mag": 4.8, "place": "156 km S of Severo-Kuril\u2019sk, Russia", "time": 1796184647885,
                    "type": "earthquake"}},
    {"type": "Feature", "id": "us6000ueyv", "geometry": {"type": "Point", "coordinates": [161.5842, -10.2983, 71.25]},
     "properties": {"mag": 4.6, "place": "40 km WNW of Kirakira, Solomon Islands", "time": 1796181527226,
                    "type": "earthquake"}},
    {"type": "Feature", "id": "us6000ueys", "geometry": {"type": "Point", "coordinates": [149.7926, 45.357, 79.83]},
     "properties": {"mag": 4.6, "place": "150 km E of Kuril\u2019sk, Russia", "time": 1796180311877,
                    "type": "earthquake"}},
    {"type": "Feature", "id": "aka2026xuzgkh", "geometry": {"type": "Point", "coordinates": [-152.47, 59.243, 69.7]},
     "properties": {"mag": 5.2, "place": "33 km WSW of Nanwalek, Alaska", "time": 1796180245806, "type": "earthquake"}},
    {"type": "Feature", "id": "us6000ueye", "geometry": {"type": "Point", "coordinates": [176.7419, 51.4991, 35]},
     "properties": {"mag": 4.5, "place": "285 km ESE of Attu Station, Alaska", "time": 1796177729307,
                    "type": "earthquake"}}]}
STRONG = feature("us7000zzzz", 6.4, "58 km SSE of Hualien City, Taiwan", T0 - 240, 22.4)

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(**kw):
    f = FakeTime()
    a = App(persist=False, now=f.now, mono=f.mono)
    a.s.update(kw)
    a.hint_until = 0
    return a, f

def previews():
    rows = parse(SAMPLE)
    a, f = _app()
    one = a.view(rows, T0, "", f.now(), f.mono(), 1)
    b, f = _app(minmag=1)
    two = b.view(rows, T0, "", f.now() + 3600, f.mono(), 1)
    c, f = _app()
    c.view(rows, T0, "", f.now(), f.mono(), 1)
    f.go(300)
    three = c.view(parse(dict(SAMPLE, features=[STRONG] + SAMPLE["features"])), f.now(), "", f.now(), f.mono(), 2)
    return [("1_latest.png", one), ("2_m5_old.png", two), ("3_alert.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    rows = parse(SAMPLE)
    check("a real answer", (len(rows), rows[0], rows[1]["place"]),
          (6, dict(id="aka2026xvdqji", mag=4.8, place="9 KM NW OF POINT MACKENZIE, ALASKA", t=1796188155, depth=38),
           "156 KM S OF SEVERO-KURIL'SK, RUSSIA"))
    check("newest first", [q["id"] for q in rows] == [f["id"] for f in SAMPLE["features"]], True)
    odd = parse({"features": [feature("a", None, "x", T0), feature("b", 5.04, "Região de Coquimbo, Chile", T0, None),
                              feature("c", 4.9, "x", T0, kind="explosion"), "junk", {"properties": None},
                              {"id": 7, "properties": {"mag": 6, "time": (T0 + 5) * 1000.0, "place": None}},
                              feature("d", 5.5, "x", T0 - 9, -1.2)]})
    check("odd entries", odd, [dict(id="7", mag=6.0, place="PLACE UNKNOWN", t=T0 + 5, depth=None),
                               dict(id="b", mag=5.0, place="REGIAO DE COQUIMBO, CHILE", t=T0, depth=None),
                               dict(id="d", mag=5.5, place="X", t=T0 - 9, depth=0)])
    check("an empty feed is an empty list", (parse({}), parse({"features": None})), ([], []))
    check("place and distance", [split_place(p) for p in ("156 KM S OF SEVERO-KURIL'SK, RUSSIA", "SOUTH OF THE FIJI ISLANDS",
                                                           "9 KM NW OF POINT MACKENZIE, ALASKA", "MID-INDIAN RIDGE")],
          [("156 KM S OF", "SEVERO-KURIL'SK, RUSSIA"), ("", "SOUTH OF THE FIJI ISLANDS"),
           ("9 KM NW OF", "POINT MACKENZIE, ALASKA"), ("", "MID-INDIAN RIDGE")])
    check("time ago", [ago(x) for x in (-5, 59, 60, 3599, 3600, 7500, 86399, 90000)],
          ["JUST NOW", "JUST NOW", "1 MIN AGO", "59 MIN AGO", "1H 00M AGO", "2H 05M AGO", "23H 59M AGO", "1D AGO"])
    names = ("ALASKA", "SOUTH SANDWICH ISLANDS REGION", "SEVERO-KURIL'SK, RUSSIA", "PETROPAVLOVSK-KAMCHATSKY, RUSSIA",
             "CENTRAL MID-ATLANTIC RIDGE " * 3)
    check("long places take two lines and stay inside",
          [all(smooth_width(ln, sz, 0.16) <= 114 for ln in lines) and len(lines) <= 2
           for sz, lines in (place_lines(p, 114) for p in names)], [True] * 5)
    check("short ones one line, large", (place_lines("ALASKA", 114), place_lines(names[1], 114)[1]),
          ((11, ["ALASKA"]), ["SOUTH SANDWICH", "ISLANDS REGION"]))
    check("a long name breaks at its hyphen", place_lines(names[3], 114)[1], ["PETROPAVLOVSK-", "KAMCHATSKY, RUSSIA"])
    check("but not when spaces are enough", place_lines("CENTRAL MID-ATLANTIC RIDGE", 114)[1],
          ["CENTRAL", "MID-ATLANTIC RIDGE"])
    a, f = _app()
    w = a.view(None, 0.0, "URLError", f.now(), f.mono())
    check("nothing fetched yet", (w["wait"], w["err"], attention(w)), (True, "URLError", False))
    def snap(r=rows, ver=1):
        return a.view(r, T0, "", f.now(), f.mono(), ver)
    v = snap()
    check("the latest first", (v["i"], v["n"], v["mag"], v["near"], v["place"], v["ago"], v["depth"], v["alert"]),
          (0, 6, 48, "9 KM NW OF", "POINT MACKENZIE, ALASKA", "1H 06M AGO", 38, False))
    a.on_key("F9", rows); a.on_key("F9", rows)
    check("F9 goes to older ones", (snap()["i"], snap()["place"]), (2, "KIRAKIRA, SOLOMON ISLANDS"))
    a.on_key("F10", rows)
    check("F10 back", snap()["i"], 1)
    more = parse(dict(SAMPLE, features=[feature("new1", 5.1, "Tonga", T0 + 60)] + SAMPLE["features"]))
    v = snap(more, 2)
    check("a new entry does not move the one being read", (v["i"], v["n"], v["place"], v["alert"]),
          (2, 7, "SEVERO-KURIL'SK, RUSSIA", False))
    f.go(BROWSE_S)
    check("left alone, the latest comes back", (snap(more, 2)["i"], snap(more, 2)["place"]), (0, "TONGA"))
    a.on_key("F10", more)
    check("F10 from the latest wraps to the oldest", snap(more, 2)["i"], 6)
    a.on_key("F11", more)
    v = snap(more, 2)
    check("F11: magnitude 5 and up", (a.s["minmag"], v["n"], v["i"], v["mag"]), (1, 2, 0, 51))
    a.on_key("F11", more)
    v = snap(more, 2)
    check("magnitude 6 and up: none today", (v["n"], attention(v)), (0, False))
    a.on_key("F9", more)
    check("browsing an empty list is harmless", snap(more, 2)["n"], 0)
    a.on_key("F11", more)
    check("and round to 4.5", (a.s["minmag"], snap(more, 2)["n"]), (0, 7))
    # attention: only for a strong earthquake that appears after the first load
    b, f = _app()
    first = parse(dict(SAMPLE, features=[STRONG] + SAMPLE["features"]))
    v = b.view(first, T0, "", f.now(), f.mono(), 1)
    check("already known at the first load: no alert", (v["mag"], attention(v)), (64, False))
    a, f = _app()
    snap()
    f.go(POLL_S)
    v = snap(more, 2)
    check("a new 5.1 is no reason", (v["place"], attention(v)), ("TONGA", False))
    f.go(POLL_S)
    big = parse(dict(SAMPLE, features=[feature("big", 6.0, "12 km E of Somewhere", int(f.now()) - 400, 9.6)]
                     + SAMPLE["features"]))
    v = snap(big, 3)
    check("a new 6.0: attention, and it is the one shown", (v["mag"], v["near"], v["ago"], v["depth"], attention(v)),
          (60, "12 KM E OF", "6 MIN AGO", 10, True))
    f.go(ALERT_S - 1); check("for a minute", attention(snap(big, 3)), True)
    f.go(1); check("then no longer", attention(snap(big, 3)), False)
    f.go(POLL_S); check("not again for the same one", attention(snap(big, 4)), False)
    late = parse(dict(SAMPLE, features=[feature("late", 7.1, "Old news", int(f.now()) - NEWS_S - 60)]))
    check("a strong one reported many hours late does not interrupt", attention(snap(late, 5)), False)
    f.go(POLL_S)
    two = parse({"features": [feature("x1", 6.2, "A", int(f.now()) - 100), feature("x2", 4.6, "B", int(f.now()) - 50)]})
    v = snap(two, 6)
    check("the strong one is shown, not the newer small one", (v["mag"], v["i"], attention(v)), (62, 1, True))
    a.on_key("F9", two)
    check("a key answers the alert", attention(snap(two, 6)), False)
    old = a.view(rows, T0, "TimeoutError", T0 + 4 * POLL_S, f.mono(), 6)
    check("stale data is flagged", (old["old"], age_text(old["old"]), a.view(rows, T0, "", T0 + POLL_S, f.mono(), 6)["old"]),
          (20, "UPDATED 20M AGO", 0))
    check("labels", ([mag_label(i) for i in range(3)], [mag_colour(m) for m in (45, 50, 60, 70)]),
          (["M4.5+", "M5+", "M6+"], [SYS_YELLOW, SYS_ORANGE, SYS_RED, SYS_PURPLE]))
    shots = [x[1] for x in previews()] + [w, v, old, dict(old, hint=True), a.view(None, 0.0, "", 0.0),
                                           dict(v, alert=True), dict(old, n=0), dict(old, n=0, hint=True)]
    for q in odd + parse({"features": [feature("l", 8.9, "1234 km WSW of " + "Central Mid-Atlantic Ridge " * 2, T0)]}):
        c, f = _app()
        shots.append(c.view([q], T0, "", T0 + 99999, 0.0, 1))
        shots.append(dict(shots[-1], alert=True))
    for sn in shots:
        render(sn)
        check("attention answers yes or no", attention(sn) in (True, False), True)
    print("earthquakes sim:", "ok" if ok else "FAILED")
    return ok
