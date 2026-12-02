"""ROG AZOTH II rain -- will it rain in the next two hours?

A headline such as RAIN IN 25 MIN, RAIN STOPS IN 40 MIN or NO RAIN 2H, and under it the next two hours of
precipitation as eight 15-minute bars. Inside the carousel the page comes to the front for a minute when rain is
about to start within 15 minutes while it is still dry.
Your location is found once from your internet address (city level only) and remembered; or pick a city.
Keys (only these are swallowed, normal typing is untouched):
  F10 millimetres / inches   F11 next location (AUTO, then built-in cities)   F12 quit
Weather data by Open-Meteo.com (free, no key; only coordinates are sent), refreshed every 10 minutes. Outside
Europe and North America the 15-minute values are interpolated from hourly forecasts.
Location lookup: ipwho.is, with get.geojs.io as the fallback.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar, unicodedata
# uses: net
KEYS = {0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F11", "INS+RIGHT": "F11", "INS+ENTER": "F10"}
POLL_S, GEO_MAX_AGE = 600, 7 * 86400
SLOT, BARS = 900, 8                            # one bar is 15 minutes; eight of them are shown
WET = 0.1                                      # millimetres in 15 minutes from which a slot counts as rain
ALERT_S, REARM_S = 60, 3600                    # how long the page asks for attention; not again within the hour
CITIES = [("NEW YORK", 40.71, -74.01), ("LOS ANGELES", 34.05, -118.24), ("CHICAGO", 41.88, -87.63),
          ("TORONTO", 43.65, -79.38), ("MEXICO CITY", 19.43, -99.13), ("SAO PAULO", -23.55, -46.63),
          ("LONDON", 51.51, -0.13), ("PARIS", 48.86, 2.35), ("BERLIN", 52.52, 13.41), ("MADRID", 40.42, -3.70),
          ("ROME", 41.90, 12.50), ("MOSCOW", 55.76, 37.62), ("ISTANBUL", 41.01, 28.98), ("CAIRO", 30.04, 31.24),
          ("LAGOS", 6.52, 3.38), ("JO'BURG", -26.20, 28.05), ("DUBAI", 25.20, 55.27), ("DELHI", 28.61, 77.21),
          ("BANGKOK", 13.76, 100.50), ("SINGAPORE", 1.35, 103.82), ("HONG KONG", 22.32, 114.17),
          ("TAIPEI", 25.03, 121.56), ("TOKYO", 35.68, 139.69), ("SEOUL", 37.57, 126.98), ("SYDNEY", -33.87, 151.21),
          ("AUCKLAND", -36.85, 174.76)]
LOCS = ["AUTO"] + [c[0] for c in CITIES]
URL = ("https://api.open-meteo.com/v1/forecast?latitude=%.2f&longitude=%.2f&timezone=auto&timeformat=unixtime"
       "&minutely_15=precipitation&forecast_minutely_15=16&hourly=precipitation&forecast_hours=5")

def ascii_name(s, fallback="LOCAL"):
    """A place name in the letters this screen can draw: accents folded away, upper case."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if ch.isascii() and (ch.isalnum() or ch in " '-.")).strip().upper()
    return s or fallback

def locate():
    """(name, lat, lon) of this PC's internet address, city level."""
    try:
        j = http_json("https://ipwho.is/?fields=success,city,country_code,latitude,longitude")
        if j.get("success") and j.get("latitude") is not None:
            return ascii_name(j.get("city"), j.get("country_code") or "LOCAL"), float(j["latitude"]), float(j["longitude"])
    except Exception:
        pass
    j = http_json("https://get.geojs.io/v1/ip/geo.json")
    return ascii_name(j.get("city"), j.get("country_code") or "LOCAL"), float(j["latitude"]), float(j["longitude"])

def stamp(v, off):
    """Seconds since 1970 of an Open-Meteo time: already a number, or local ISO text with the zone's offset."""
    if isinstance(v, (int, float)):
        return int(v)
    return calendar.timegm(time.strptime(str(v)[:16], "%Y-%m-%dT%H:%M")) - off

def age_text(minutes):
    if minutes < 60: return "UPDATED %dM AGO" % minutes
    if minutes < 2880: return "UPDATED %dH AGO" % (minutes // 60)
    return "UPDATED %dD AGO" % (minutes // 1440)

def _series(block, span, off):
    """[(start, millimetres)] from one block of the answer. Open-Meteo stamps a sum with the END of its period."""
    block = block if isinstance(block, dict) else {}
    out = []
    for t, p in zip(block.get("time") or [], block.get("precipitation") or []):
        if isinstance(p, (int, float)) and not isinstance(p, bool):
            try:
                out.append((stamp(t, off) - span, max(0.0, float(p))))
            except (ValueError, TypeError, OverflowError):
                pass
    return out

def parse(j):
    """Open-Meteo JSON -> dict(slots=[(start of a quarter hour, mm in it)], src="15" or "60")."""
    off = j.get("utc_offset_seconds")
    off = int(off) if isinstance(off, (int, float)) else 0
    slots, src = _series(j.get("minutely_15"), SLOT, off), "15"
    if not slots:                              # no 15-minute model here: spread each hour over four slots
        src = "60"
        for t, p in _series(j.get("hourly"), 3600, off):
            slots += [(t + k * SLOT, p / 4.0) for k in range(4)]
    if not slots:
        raise ValueError("no precipitation in the answer")
    return dict(slots=sorted(slots), src=src)

def outlook(slots, now):
    """What the next two hours look like from `now`: state is "starts" (dry, rain coming), "stops" (raining, a
    dry slot coming), "dry", "raining" (all eight slots wet) or "none" (the forecast has run out)."""
    cur = [(t, p) for t, p in slots if t + SLOT > now][:BARS]
    if not cur or cur[0][0] > now + SLOT:
        return dict(state="none", secs=0, bars=[], event=0)
    bars = [p for _, p in cur]
    wet_now = bars[0] >= WET
    change = next((t for t, p in cur[1:] if (p >= WET) != wet_now), None)
    if change is None:
        return dict(state="raining" if wet_now else "dry", secs=0, bars=bars, event=0)
    return dict(state="stops" if wet_now else "starts", secs=max(0, int(change - now)), bars=bars, event=change)

def minutes(secs):
    """Shown in steps of five, rounded up: never promises more dry time than there is... and never 0."""
    return max(5, -(-int(secs) // 300) * 5)

def headline(state, mins):
    if state == "starts": return "RAIN IN %d MIN" % mins
    if state == "stops": return "RAIN STOPS IN %d MIN" % mins
    if state == "raining": return "RAIN FOR 2H+"
    if state == "dry": return "NO RAIN 2H"
    return "NO FORECAST"

def amount(mm, unit):
    """A sum of rain as text in the chosen unit ("F" means inches)."""
    return "%.2f INCH" % (mm / 25.4) if unit == "F" else "%.1f MM" % mm

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic):
        self.persist, self.now, self.mono = persist, now, mono
        d = {"unit": "C", "loc": "AUTO", "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
        self.s = load_settings(d) if persist else d
        if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
        if self.s["unit"] not in ("C", "F"): self.s["unit"] = "C"
        self.poller = Poller(self._fetch, POLL_S)
        self.was_soon, self.alerted, self.alert_until = False, -1e18, 0.0
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def _fetch(self):
        loc = self.s["loc"]
        if loc == "AUTO":
            if not self.s["geo_name"] or time.time() - self.s["geo_ts"] > GEO_MAX_AGE:
                try:
                    name, lat, lon = locate()
                    self.s.update(geo_name=name, geo_lat=lat, geo_lon=lon, geo_ts=time.time()); self._save()
                except Exception:
                    if not self.s["geo_name"]:
                        raise                  # never located: nothing to show yet
            name, lat, lon = self.s["geo_name"], self.s["geo_lat"], self.s["geo_lon"]
        else:
            name, lat, lon = next(c for c in CITIES if c[0] == loc)
        return dict(parse(http_json(URL % (lat, lon))), name=name, loc=loc)
    def on_key(self, key):
        if key == "F10":
            self.s["unit"] = "F" if self.s["unit"] == "C" else "C"
        elif key == "F11":
            self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
            self.was_soon = True               # rain in a city just chosen by hand is not news
            self.poller.poke()
        self.alert_until = 0.0                 # any key answers the alert
        self.hint_until = self.mono() + 5
        self._save()
    def alert(self, o, mono):
        """True for at most ALERT_S seconds from the moment rain comes within 15 minutes while it is dry."""
        soon = o["state"] == "starts" and o["secs"] <= SLOT
        if soon and not self.was_soon and mono - self.alerted >= REARM_S:
            self.alerted, self.alert_until = mono, mono + ALERT_S
        if not soon:
            self.alert_until = 0.0
        self.was_soon = soon
        return mono < self.alert_until
    def view(self, data, at, err, now, mono=0.0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        u = self.s["unit"]
        base = dict(unit=u, hint=mono < self.hint_until, alert=False)
        if not data or data.get("loc") != self.s["loc"]:
            return dict(base, wait=self.s["loc"], err=err)
        o = outlook(data["slots"], now)
        old = now - at > 3 * POLL_S
        return dict(base, wait="", err=err, name=data["name"], state=o["state"], mins=minutes(o["secs"]),
                    bars=[int(round(p * 10)) for p in o["bars"]], total=amount(sum(o["bars"]), u),
                    old=int((now - at) // 60) if old else 0, alert=self.alert(o, mono))
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err, self.now(), self.mono())

def attention(s):
    """Inside the carousel: come to the front for a minute when rain is about to start."""
    return bool(s.get("alert"))

ACCENT, DRY = SYS_BLUE, GRAY4
BAR_W, BAR_GAP, BAR_Y, BAR_H = 12, 2, 37, 28   # the chart: eight capsules standing on y = BAR_Y + BAR_H

def short(name, room, size=8, weight=0.14):
    """The name cut to fit `room` pixels."""
    while name and smooth_width(name, size, weight) > room:
        name = name[:-1].rstrip()
    return name

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "RAIN", 10, 12, ACCENT, 0.17)
        place = "LOCATING" if s["wait"] == "AUTO" else s["wait"]
        csmooth(cv, place, 32, fit_size(place, R - L, (12, 10, 8)), LABEL)
        if s["err"]:
            csmooth(cv, "OFFLINE", 50, 8, SYS_ORANGE, 0.17)
            csmooth(cv, short(s["err"].upper(), R - L, 7, 0.15), 62, 7, GRAY1)
        else:
            csmooth(cv, "LOADING", 52, 8, LABEL2)
        footer(cv, ins_label("F11", INS_KEYS) + " CITY" if s["hint"] else "OPEN-METEO.COM", GRAY1 if s["hint"] else GRAY2)
        return cv
    head = headline(s["state"], s["mins"])
    if s["alert"]:                             # the minute of attention: the accent fills the page
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
        csmooth(cv, "RAIN IN", 12, 12, BLACK, 0.17)
        csmooth(cv, "%d MIN" % s["mins"], 31, 22, BLACK, 0.17)
        csmooth(cv, short(s["name"], R - L - 8, 8, 0.17), 64, 8, BLACK, 0.17)
        return cv
    header(cv, "RAIN", ACCENT, short(s["name"], R - L - 34))
    wet = s["state"] in ("stops", "raining")
    size = fit_size(head, R - L + 1, (12, 11, 10, 9), 0.17)
    if smooth_width(head, size, 0.17) <= R - L + 1:
        csmooth(cv, head, 13, size, LABEL, 0.17)
        sub = s["total"] + " IN 2H" if any(s["bars"]) else "DRY ALL THE WAY" if s["state"] == "dry" else ""
        csmooth(cv, sub, 27, 7, ACCENT if wet else LABEL2, 0.15)
    else:                                      # RAIN STOPS IN 40 MIN: two lines instead of small print
        cut = head.index(" IN ")
        csmooth(cv, head[:cut], 12, 10, LABEL, 0.17)
        csmooth(cv, head[cut + 1:], 24, 10, ACCENT, 0.17)
    x0 = CX - (BARS * (BAR_W + BAR_GAP) - BAR_GAP) // 2
    top = max(10, max(s["bars"] or [0]))       # a full-height bar is 1 mm in 15 minutes, or the wettest slot
    for i in range(BARS):
        x = x0 + i * (BAR_W + BAR_GAP)
        v = s["bars"][i] if i < len(s["bars"]) else None
        if v is None:                          # the forecast ends before the two hours do
            cv.dot(x + BAR_W / 2.0, BAR_Y + BAR_H - 1.5, 1.0, GRAY5)
        elif v < WET * 10:
            cv.rrect(x, BAR_Y + BAR_H - 3, BAR_W, 3, 1.5, DRY)
        else:
            h = max(5, int(round(BAR_H * min(1.0, v / float(top)))))
            cv.rrect(x, BAR_Y + BAR_H - h, BAR_W, h, 3, ACCENT)
    for i, label in ((0, "NOW"), (4, "+1H")):
        draw_smooth(cv, label, x0 + i * (BAR_W + BAR_GAP), 68, 7, LABEL2 if i == 0 else GRAY2, 0.15)
    rsmooth(cv, "+2H", x0 + BARS * (BAR_W + BAR_GAP) - BAR_GAP - 1, 68, 7, GRAY2, 0.15)
    if s["hint"]:
        city, unit = ins_label("F11", INS_KEYS), ins_label("F10", INS_KEYS)
        options = [fmt % (city, unit) for fmt in
                   ("%s CITY  %s MM/IN", "%s CITY %s MM/IN", "%s CITY  %s UNIT", "%s CITY %s UNIT")]
        footer(cv, next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1]))
    elif s["old"]:
        footer(cv, age_text(s["old"]), SYS_ORANGE)
    return cv

def sample(t0, mm, off=0):
    """An answer in Open-Meteo's shape: 15-minute sums (stamped with the end of each period) from t0 on."""
    return {"utc_offset_seconds": off,
            "minutely_15": {"time": [t0 + (i + 1) * SLOT for i in range(len(mm))], "precipitation": list(mm)},
            "hourly": {"time": [t0 + (i + 1) * 3600 for i in range(len(mm) // 4)],
                       "precipitation": [round(sum(mm[i * 4:i * 4 + 4]), 2) for i in range(len(mm) // 4)]}}

T0 = 1796192100                                # 2026-12-02 06:15 UTC, the start of a quarter hour
SOON = (0.0, 0.0, 0.3, 0.9, 1.6, 1.1, 0.4, 0.2, 0.0, 0.0, 0.0, 0.0)
STOPS = (1.4, 2.1, 0.8, 0.2, 0.0, 0.0, 0.0, 0.1, 0.0, 0.0, 0.0, 0.0)
DRYDAY = (0.0,) * 12
# the start of one real answer (London, a dry morning), as saved: ISO local times instead of numbers
REAL = {"utc_offset_seconds": 0, "timezone": "Europe/London",
        "minutely_15": {"time": ["2026-12-02T06:15", "2026-12-02T06:30", "2026-12-02T06:45", "2026-12-02T07:00",
                                 "2026-12-02T07:15", "2026-12-02T07:30", "2026-12-02T07:45", "2026-12-02T08:00"],
                        "precipitation": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
                        "precipitation_probability": [19, 21, 22, 23, 24, 26, 27, 28]}}

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(t=T0, **kw):
    f = FakeTime(t)
    a = App(persist=False, now=f.now, mono=f.mono)
    a.s.update(kw)
    a.hint_until = 0
    return a, f

def _data(mm, name="LONDON", loc="AUTO", t0=T0):
    return dict(parse(sample(t0, mm)), name=name, loc=loc)

def previews():
    a, f = _app()
    a.was_soon = True                          # a plain page, not the minute of attention
    one = a.view(_data(SOON), T0, "", T0 + 300, f.mono())
    b, f = _app(loc="TAIPEI")
    two = b.view(_data(STOPS, "TAIPEI", "TAIPEI"), T0, "", T0 + 1260, f.mono())
    c, f = _app(loc="MADRID")
    three = c.view(_data(DRYDAY, "MADRID", "MADRID"), T0, "", T0 + 40 * 60, f.mono())
    return [("1_soon.png", one), ("2_stops.png", two), ("3_dry_old.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    d = parse(sample(T0, SOON))
    check("slots start where their period starts", (d["src"], len(d["slots"]), d["slots"][0], d["slots"][2]),
          ("15", 12, (T0, 0.0), (T0 + 1800, 0.3)))
    r = parse(REAL)
    check("ISO times with the zone offset", (r["slots"][0][0], len(r["slots"]), r["src"]), (T0 - SLOT, 8, "15"))
    check("offset east of Greenwich", stamp("2026-12-02T14:15", 8 * 3600), T0)
    h = parse({"utc_offset_seconds": 0, "hourly": {"time": [T0 + 3600, T0 + 7200], "precipitation": [2.0, None]}})
    check("hourly fallback: a quarter each", (h["src"], h["slots"]), ("60", [(T0 + k * SLOT, 0.5) for k in range(4)]))
    h = parse({"minutely_15": {"time": [T0], "precipitation": [None]},
               "hourly": {"time": ["2026-12-02T07:15"], "precipitation": [0.4]}})
    check("15-minute values that are all missing count as absent", (h["src"], len(h["slots"])), ("60", 4))
    for bad in ({}, {"minutely_15": None, "hourly": {"time": []}}, {"minutely_15": {"time": ["x"], "precipitation": [1]}}):
        try:
            parse(bad); check("an empty answer is an error", "no error", "ValueError")
        except ValueError:
            pass
    def look(mm, after=0):
        o = outlook(parse(sample(T0, mm))["slots"], T0 + after)
        return o["state"], o["secs"], headline(o["state"], minutes(o["secs"]))
    check("rain in 25 minutes", look(SOON, 300), ("starts", 1500, "RAIN IN 25 MIN"))
    check("minutes round up to five", look(SOON, 301), ("starts", 1499, "RAIN IN 25 MIN"))
    check("almost there", look(SOON, 1790), ("starts", 10, "RAIN IN 5 MIN"))
    check("it rains: until when", look(SOON, 1800), ("stops", 5400, "RAIN STOPS IN 90 MIN"))
    check("stops in 40", look(STOPS, 1260), ("stops", 2340, "RAIN STOPS IN 40 MIN"))
    check("a trace does not count", look((0.0, 0.05, 0.09) + (0.0,) * 9), ("dry", 0, "NO RAIN 2H"))
    check("dry", look(DRYDAY), ("dry", 0, "NO RAIN 2H"))
    check("rain all the way", look((0.5,) * 12), ("raining", 0, "RAIN FOR 2H+"))
    check("only eight slots count", look((0.0,) * 8 + (2.0,) * 4), ("dry", 0, "NO RAIN 2H"))
    check("the same forecast an hour later", look((0.0,) * 8 + (2.0,) * 4, 3600), ("starts", 3600, "RAIN IN 60 MIN"))
    check("a forecast that has run out", look(SOON, 4 * 3600), ("none", 0, "NO FORECAST"))
    check("amounts", (amount(2.44, "C"), amount(2.54, "F"), amount(0.0, "C")), ("2.4 MM", "0.10 INCH", "0.0 MM"))
    check("age", [age_text(m) for m in (31, 59, 60, 150, 2880)],
          ["UPDATED 31M AGO", "UPDATED 59M AGO", "UPDATED 1H AGO", "UPDATED 2H AGO", "UPDATED 2D AGO"])
    # the app: attention once, for a minute, when rain is 15 minutes away
    a, f = _app()
    data = _data(SOON)
    def snap():
        return a.view(data, T0, "", f.now(), f.mono())
    v = a.view(None, 0.0, "URLError", f.now(), f.mono())
    check("nothing fetched yet", (v["wait"], v["err"], attention(v)), ("AUTO", "URLError", False))
    f.go(300); v = snap()
    check("25 minutes ahead: no alert", (v["state"], v["mins"], v["bars"][:4], v["total"], attention(v)),
          ("starts", 25, [0, 0, 3, 9], "4.5 MM", False))
    f.go(599); check("a second before the quarter hour", attention(snap()), False)
    f.go(1); v = snap()
    check("15 minutes ahead: attention", (v["mins"], v["alert"], attention(v)), (15, True, True))
    f.go(ALERT_S - 1); check("for a minute", attention(snap()), True)
    f.go(1); v = snap()
    check("then no longer", (attention(v), v["mins"]), (False, 15))
    f.go(600); check("not again for the same rain", attention(snap()), False)
    f.go(240); v = snap()
    check("now it rains", (v["state"], attention(v)), ("stops", False))
    data = _data((0.0, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), t0=f.now())
    check("a shower right after: not within the hour", (snap()["state"], attention(snap())), ("starts", False))
    f.go(1800); data = _data(DRYDAY, t0=f.now()); snap()
    f.go(REARM_S); data = _data((0.0, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), t0=f.now())
    check("an hour later a new one counts", attention(snap()), True)
    a.on_key("F10")
    check("a key answers it, and switches to inches", (attention(snap()), snap()["total"]), (False, "0.01 INCH"))
    b, f = _app()
    data2 = _data(SOON)
    f.go(900)
    check("rain already near at the first look", attention(b.view(data2, T0, "", f.now(), f.mono())), True)
    b.on_key("F11")
    v = b.view(data2, T0, "", f.now(), f.mono())
    check("another place waits for its own data", (b.s["loc"], v["wait"], attention(v)), ("NEW YORK", "NEW YORK", False))
    v = b.view(_data(SOON, "NEW YORK", "NEW YORK"), T0, "", f.now(), f.mono())
    check("a city picked by hand does not interrupt", (v["state"], attention(v)), ("starts", False))
    v = b.view(_data(SOON, "NEW YORK", "NEW YORK"), T0, "TimeoutError", T0 + 2400, f.mono())
    check("stale data is flagged", (v["old"], age_text(v["old"])), (40, "UPDATED 40M AGO"))
    check("fresh data is not", b.view(_data(SOON, "NEW YORK", "NEW YORK"), T0, "", T0 + 1800, f.mono())["old"], 0)
    check("url", URL % (51.512, -0.127), URL.replace("%.2f&longitude=%.2f", "51.51&longitude=-0.13"))
    shots = [x[1] for x in previews()] + [v, snap(), a.view(None, 0.0, "", 0.0), a.view(None, 0.0, "URLError", 0.0, -1),
                                           dict(snap(), alert=True), dict(snap(), hint=True),
                                           a.view(_data(SOON), T0, "", T0 + 5 * 3600, 0.0)]
    for sn in shots:
        render(sn)
        check("attention answers yes or no", attention(sn) in (True, False), True)
    print("rain sim:", "ok" if ok else "FAILED")
    return ok
