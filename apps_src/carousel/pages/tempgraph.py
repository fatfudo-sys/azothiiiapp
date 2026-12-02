"""ROG AZOTH II temperature graph -- the next 24 hours as one curve.

A smooth curve from two hours ago to 22 hours ahead, with the highest and lowest value written at their points,
a marker at now, the night hours shaded and the value right now in figures.
F9 changes what is drawn: temperature, feels-like temperature or the chance of rain.
Your location is found once from your internet address (city level only) and remembered; or pick a city.
Keys (only these are swallowed, normal typing is untouched):
  F9 temperature / feels like / chance of rain   F10 Celsius / Fahrenheit
  F11 next location (AUTO, then built-in cities)   F12 quit
Weather data by Open-Meteo.com (free, no key; only coordinates are sent), refreshed every 15 minutes.
Location lookup: ipwho.is, with get.geojs.io as the fallback.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar, unicodedata
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS+2": "F10", "INS+RIGHT": "F11"}          # used when it runs on its own
POLL_S, GEO_MAX_AGE = 900, 7 * 86400
BACK, POINTS = 2, 25                           # hours shown before the current one; points on the curve (24 hours)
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
       "&hourly=temperature_2m,apparent_temperature,precipitation_probability,is_day&past_hours=2&forecast_hours=24")
MODES = (("TEMP", "NEXT 24H", SYS_ORANGE), ("FEELS", "NEXT 24H", SYS_PINK), ("RAIN %", "NEXT 24H", SYS_CYAN))
CHART_W = 115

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

def _real(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v

def parse(j):
    """Open-Meteo JSON -> dict(off, hours=[(time, temp C, feels C, rain chance %, is day)]) in time order.
    An hour without a temperature is left out; a missing feels-like is the temperature, a missing chance is 0."""
    off = j.get("utc_offset_seconds")
    off = int(off) if _real(off) else 0
    h = j.get("hourly") if isinstance(j.get("hourly"), dict) else {}
    times, temps = h.get("time") or [], h.get("temperature_2m") or []
    def col(key, i):
        c = h.get(key) or []
        return c[i] if i < len(c) and _real(c[i]) else None
    hours = []
    for i, (t, v) in enumerate(zip(times, temps)):
        if not _real(v):
            continue
        try:
            ts = stamp(t, off)
        except (ValueError, TypeError, OverflowError):
            continue
        feel, pop, day = col("apparent_temperature", i), col("precipitation_probability", i), col("is_day", i)
        hours.append((ts, float(v), float(v if feel is None else feel), max(0.0, min(100.0, float(pop or 0))),
                      1 if day is None else int(bool(day))))
    if len(hours) < 2:
        raise ValueError("no hourly temperatures in the answer")
    return dict(off=off, hours=sorted(hours))

def conv(c, unit):
    return int(round(c * 9 / 5 + 32)) if unit == "F" else int(round(c))

def window(hours, now):
    """The hours to draw: from BACK hours before the one that contains `now`, POINTS of them."""
    i = next((k for k, h in enumerate(hours) if h[0] + 3600 > now), len(hours))
    return hours[max(0, i - BACK):max(0, i - BACK) + POINTS]

def graph(d, now, mode, unit):
    """Everything the chart needs at a moment, or None when fewer than six hours of the forecast are left."""
    win = window(d["hours"], now)
    if len(win) < 6 or win[-1][0] < now:
        return None
    vals = [int(round(h[3])) if mode == 2 else conv(h[1 + mode], unit) for h in win]
    t0, span = win[0][0], float(win[-1][0] - win[0][0])
    xs = [int(round((h[0] - t0) / span * (CHART_W - 1))) for h in win]
    f = max(0.0, min(1.0, (now - t0) / span))
    k = max(0, max(i for i, h in enumerate(win) if h[0] <= now) if win[0][0] <= now else 0)
    k = min(k, len(win) - 2)
    part = max(0.0, min(1.0, (now - win[k][0]) / float(win[k + 1][0] - win[k][0])))
    raw = [h[3] if mode == 2 else h[1 + mode] for h in win]
    cur = raw[k] + (raw[k + 1] - raw[k]) * part
    if mode != 2 and unit == "F":
        raw = [c * 9 / 5 + 32 for c in raw]
    ticks = []
    for x, h in zip(xs, win):                  # a label every six hours of local time
        hh = (h[0] + d["off"]) // 3600 % 24
        if hh % 6 == 0 and (h[0] + d["off"]) % 3600 == 0:
            ticks.append((x, "%02d" % hh))
    plot = [int(round(v * 10)) for v in raw]
    return dict(vals=vals, plot=plot, xs=xs, night=[1 - h[4] for h in win], nowx=int(round(f * (CHART_W - 1))),
                cur=int(round(cur)) if mode == 2 else conv(cur, unit), hi=plot.index(max(plot)),
                lo=plot.index(min(plot)), ticks=ticks)

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic):
        self.persist, self.now, self.mono = persist, now, mono
        d = {"unit": "C", "loc": "AUTO", "mode": 0, "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
        self.s = load_settings(d) if persist else d
        if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
        if self.s["unit"] not in ("C", "F"): self.s["unit"] = "C"
        if self.s["mode"] not in (0, 1, 2): self.s["mode"] = 0
        self.poller = Poller(self._fetch, POLL_S)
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
        if key == "F9":
            self.s["mode"] = (self.s["mode"] + 1) % len(MODES)
        elif key == "F10":
            self.s["unit"] = "F" if self.s["unit"] == "C" else "C"
        elif key == "F11":
            self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
            self.poller.poke()
        self.hint_until = self.mono() + 5
        self._save()
    def view(self, data, at, err, now, mono=0.0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        u, mode = self.s["unit"], self.s["mode"]
        base = dict(unit=u, mode=mode, hint=mono < self.hint_until)
        if not data or data.get("loc") != self.s["loc"]:
            return dict(base, wait=self.s["loc"], err=err)
        g = graph(data, now - now % 300, mode, u)          # the picture moves every five minutes, not every second
        if g is None:                                      # the forecast we hold has run out: as good as none
            return dict(base, wait=self.s["loc"], err=err or "FORECAST TOO OLD")
        return dict(base, wait="", err=err, name=data["name"], old=int((now - at) // 60) if now - at > 3 * POLL_S else 0, **g)
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err, self.now(), self.mono())

NIGHT = (20, 22, 40)
TOP, BOT = 37, 56                              # the curve lives between these lines; the labels just outside

def short(name, room, size=8, weight=0.14):
    """The name cut to fit `room` pixels."""
    while name and smooth_width(name, size, weight) > room:
        name = name[:-1].rstrip()
    return name

def smooth_path(pts, steps=4):
    """A Catmull-Rom curve through the points, as a list of points for polyline."""
    if len(pts) < 3:
        return list(pts)
    out = []
    ext = [pts[0]] + list(pts) + [pts[-1]]
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for k in range(steps):
            t = k / float(steps)
            out.append(tuple(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t
                                    + (3 * b - a - 3 * c + d) * t ** 3) for a, b, c, d in zip(p0, p1, p2, p3)))
    return out + [pts[-1]]

def render(s):
    cv = Canvas()
    title, words, accent = MODES[s["mode"]]
    if s["wait"]:
        csmooth(cv, "NEXT 24 HOURS", 10, 11, accent, 0.17)
        place = "LOCATING" if s["wait"] == "AUTO" else s["wait"]
        csmooth(cv, place, 32, fit_size(place, R - L, (12, 10, 8)), LABEL)
        if s["err"]:
            csmooth(cv, "OFFLINE", 50, 8, SYS_ORANGE, 0.17)
            csmooth(cv, short(s["err"].upper(), R - L, 7, 0.15), 62, 7, GRAY1)
        else:
            csmooth(cv, "LOADING", 52, 8, LABEL2)
        footer(cv, ins_label("F11", INS_KEYS) + " CITY" if s["hint"] else "OPEN-METEO.COM", GRAY1 if s["hint"] else GRAY2)
        return cv
    unit = "%" if s["mode"] == 2 else "\u00b0"
    right = ins_label("F11", INS_KEYS) + " CITY" if s["hint"] else short(s["name"], R - L - smooth_width(title, 8, 0.17) - 6)
    header(cv, title, accent, right,
           GRAY1 if s["hint"] else LABEL2)
    draw_smooth(cv, "NOW", L, 15, 7, LABEL2, 0.15)
    now_text = "%d%s" % (s["cur"], unit)
    draw_smooth(cv, now_text, L + 22, 13, 11, LABEL, 0.17)
    end = L + 22 + smooth_width(now_text, 11, 0.17)
    if s["mode"] != 2:
        draw_smooth(cv, s["unit"], end + 2, 13, 7, LABEL2, 0.16)
        end += 2 + smooth_width(s["unit"], 7, 0.16)
    if end + 8 + smooth_width(words, 7, 0.15) <= R:      # what the curve is, in full, when there is room
        rsmooth(cv, words, R, 15, 7, GRAY2, 0.15)
    vals, xs = s["vals"], s["xs"]
    lo, hi = (0, 100) if s["mode"] == 2 else (min(s["plot"]) / 10.0, max(s["plot"]) / 10.0)
    if hi - lo < 4:                            # an even day: do not blow one degree up to the full height
        mid = (hi + lo) / 2.0
        lo, hi = mid - 2, mid + 2
    def yy(v):
        return BOT - (v - lo) * (BOT - TOP) / float(hi - lo)
    for i, dark in enumerate(s["night"]):      # night hours as a faint band behind the curve
        if dark:
            a = L + (xs[i] + xs[i - 1] + 1) // 2 if i else L
            b = L + (xs[i] + xs[i + 1] + 1) // 2 if i + 1 < len(xs) else L + CHART_W
            cv.rect(a, 26, b - a, 41, NIGHT)
    for yv in range(26, 67, 2):
        cv.pset(L + s["nowx"], yv, GRAY1)
    pts = [(L + x + 0.5, max(TOP - 0.5, min(BOT + 0.5, yy(v / 10.0)))) for x, v in zip(xs, s["plot"])]
    path = [(x, max(TOP - 1.0, min(BOT + 1.0, y))) for x, y in smooth_path(pts)]
    cv.polyline(path, 1.6, accent)
    near = min(path, key=lambda p: abs(p[0] - (L + s["nowx"] + 0.5)))
    cv.dot(L + s["nowx"] + 0.5, near[1], 3.2, BLACK)
    cv.dot(L + s["nowx"] + 0.5, near[1], 2.2, LABEL)
    marks = [(s["hi"], -11)] + ([(s["lo"], 5)] if s["mode"] != 2 and vals[s["lo"]] != vals[s["hi"]] else [])
    for i, dy in marks:
        text = "%d%s" % (vals[i], unit)
        w = smooth_width(text, 7, 0.17)
        x = max(L, min(R - w + 1, L + xs[i] - w // 2))
        cv.dot(pts[i][0], pts[i][1], 1.6, LABEL)
        draw_smooth(cv, text, x, int(round(pts[i][1])) + dy, 7, LABEL, 0.17)
    for x, label in s["ticks"]:
        w = smooth_width(label, 7, 0.15)
        draw_smooth(cv, label, max(L, min(R - w + 1, L + x - w // 2)), 69, 7, GRAY2, 0.15)
    if s["hint"]:                              # the third key is named in the top line, where the city is
        footer(cv, "%s VIEW  %s C/F" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)))
    elif s["old"]:
        footer(cv, age_text(s["old"]), SYS_ORANGE)
    return cv

def sample(t0, off, temps, feels=None, pops=None, sunrise=7, sunset=17):
    """An answer in Open-Meteo's shape: hourly values from t0 (seconds since 1970, a full local hour) on."""
    times = [t0 + i * 3600 for i in range(len(temps))]
    return {"utc_offset_seconds": off,
            "hourly": {"time": times, "temperature_2m": list(temps),
                       "apparent_temperature": list(feels or [t - 2.0 for t in temps]),
                       "precipitation_probability": list(pops or [0] * len(temps)),
                       "is_day": [1 if sunrise <= (t + off) // 3600 % 24 < sunset else 0 for t in times]}}

T0 = 1796184000                                # 2026-12-02 04:00 UTC
MILD = (12.8, 12.9, 13.0, 13.0, 12.9, 12.8, 13.0, 13.0, 13.0, 13.1, 13.4, 13.9, 12.6, 11.2, 10.3, 9.8, 9.6, 9.3, 9.1,
        9.0, 8.8, 8.7, 8.8, 8.8, 8.9, 9.1)
FROST = (-9.5, -10.4, -11.0, -11.6, -11.9, -11.2, -9.0, -6.5, -4.4, -3.1, -2.6, -3.0, -4.2, -6.0, -7.4, -8.3, -9.0,
         -9.8, -10.5, -11.1, -11.8, -12.4, -12.9, -13.3, -13.6, -13.0)
POPS = (5, 5, 10, 15, 20, 35, 55, 70, 85, 90, 80, 60, 45, 30, 20, 15, 10, 10, 5, 5, 0, 0, 5, 10, 20, 30)
# the start of one real answer as saved (London, ISO local times)
REAL = {"utc_offset_seconds": 0,
        "hourly": {"time": ["2026-12-02T%02d:00" % h for h in range(6, 14)],
                   "temperature_2m": [12.8, 12.9, 13.0, 13.0, 12.9, 12.8, 13.0, 13.0]}}

def _app(**kw):
    a = App(persist=False, now=lambda: 1000.0, mono=lambda: 1000.0)
    a.s.update(kw)
    a.hint_until = 0
    return a

def _data(temps, off=0, name="LONDON", loc="AUTO", pops=None, t0=T0, **kw):
    return dict(parse(sample(t0 - off, off, temps, pops=pops, **kw)), name=name, loc=loc)

def previews():
    now = T0 + 2 * 3600 + 900
    one = _app().view(_data(MILD, sunrise=8, sunset=16), now, "", now)
    frost = _data(FROST, 7200, "HELSINKI", "AUTO", sunrise=9, sunset=15)
    two = _app(unit="F", mode=1).view(frost, now - 7200, "", now - 7200)
    wet = _data(MILD, 28800, "TAIPEI", "TAIPEI", POPS, sunrise=6, sunset=17)
    three = _app(mode=2, loc="TAIPEI").view(wet, now - 28800 - 3600, "", now - 28800)
    return [("1_temperature.png", one), ("2_feels_f.png", two), ("3_rain_old.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    d = parse(sample(T0, 0, MILD, pops=POPS))
    check("parsed", (len(d["hours"]), d["hours"][0], d["hours"][9]),
          (26, (T0, 12.8, 10.8, 5.0, 0), (T0 + 9 * 3600, 13.1, 11.1, 90.0, 1)))
    r = parse(REAL)
    check("a real answer: ISO times, columns missing", (len(r["hours"]), r["hours"][1]),
          (8, (1796194800, 12.9, 12.9, 0.0, 1)))
    odd = parse({"hourly": {"time": [T0, "junk", T0 + 7200, T0 + 3600], "temperature_2m": [1, 2, None, 4.4],
                            "precipitation_probability": [None, 3], "is_day": [0]}})
    check("odd rows are dropped, gaps filled, order restored", odd["hours"],
          [(T0, 1.0, 1.0, 0.0, 0), (T0 + 3600, 4.4, 4.4, 0.0, 1)])
    for bad in ({}, {"hourly": None}, {"hourly": {"time": [T0], "temperature_2m": [3]}}):
        try:
            parse(bad); check("too little is an error", "no error", "ValueError")
        except ValueError:
            pass
    now = T0 + 2 * 3600 + 900
    g = graph(d, now, 0, "C")
    check("24 hours from two hours back", (len(g["vals"]), g["vals"][0], g["vals"][-1], g["xs"][0], g["xs"][-1]),
          (25, 13, 9, 0, 114))
    check("now sits two and a quarter hours in", (g["nowx"], g["cur"]), (11, 13))
    check("the curve is drawn from tenths, in the unit shown", (g["plot"][:2], graph(d, now, 0, "F")["plot"][0]),
          ([128, 129], 550))
    check("highest and lowest", (g["vals"][g["hi"]], g["hi"], g["vals"][g["lo"]]), (14, 11, 9))
    check("ticks every six local hours", g["ticks"], [(10, "06"), (38, "12"), (66, "18"), (95, "00")])
    check("night from the answer", (g["night"][:5], g["night"][12:15]), ([1, 1, 1, 0, 0], [0, 1, 1]))
    check("fahrenheit", (graph(d, now, 0, "F")["cur"], conv(-12.4, "F"), conv(-0.6, "C")), (55, 10, -1))
    check("feels like", graph(d, now, 1, "C")["cur"], 11)
    g2 = graph(d, now, 2, "F")
    check("rain chance ignores the unit", (g2["cur"], g2["vals"][g2["hi"]], g2["vals"][:3]), (11, 90, [5, 5, 10]))
    later = graph(d, T0 + 5 * 3600, 0, "C")
    check("three hours later the window has moved and is shorter", (len(later["vals"]), later["vals"][0]), (23, 13))
    check("a forecast that has run out", (graph(d, T0 + 23 * 3600, 0, "C"), graph(d, T0 + 40 * 3600, 0, "C")), (None, None))
    check("before the first hour", graph(d, T0 - 1800, 0, "C")["nowx"], 0)
    half = parse(sample(T0 - 19800, 19800, MILD))          # a zone half an hour off: hours on the local grid
    check("half-hour zones get their ticks", [t[1] for t in graph(half, T0 - 19800 + 7200, 0, "C")["ticks"]],
          ["06", "12", "18", "00"])
    path = smooth_path([(0.0, 0.0), (10.0, 10.0), (20.0, 0.0)])
    check("the curve passes through its points", (path[0], path[4], path[-1], len(path)),
          ((0.0, 0.0), (10.0, 10.0), (20.0, 0.0), 9))
    a = _app()
    w = a.view(None, 0.0, "URLError", 1000.0)
    check("nothing fetched yet", (w["wait"], w["err"]), ("AUTO", "URLError"))
    data = dict(d, name="LONDON", loc="AUTO")
    v = a.view(data, now, "", now)
    check("the view", (v["mode"], v["unit"], v["cur"], v["old"], v["name"]), (0, "C", 13, 0, "LONDON"))
    check("the same five minutes give the same picture", a.view(data, now, "", now + 299), v)
    a.on_key("F9"); a.on_key("F10")
    v = a.view(data, now, "", now)
    check("F9 and F10", (v["mode"], v["unit"], v["cur"]), (1, "F", 52))
    a.on_key("F9"); a.on_key("F9")
    check("three views, then round", (a.s["mode"], a.view(data, now, "", now)["cur"]), (0, 55))
    old = a.view(data, now, "TimeoutError", now + 3600)
    gone = a.view(data, now, "", now + 30 * 3600)
    check("stale data is flagged", (old["old"], age_text(old["old"])), (60, "UPDATED 1H AGO"))
    check("and dropped when it no longer covers now", (gone["wait"], gone["err"]), ("AUTO", "FORECAST TOO OLD"))
    a.on_key("F11")
    check("another place waits for its own data", (a.s["loc"], a.view(data, now, "", now)["wait"]), ("NEW YORK", "NEW YORK"))
    check("url", URL % (51.512, -0.127), URL.replace("%.2f&longitude=%.2f", "51.51&longitude=-0.13"))
    b = _app()
    flat = dict(parse(sample(T0, 0, (5.0,) * 26)), name="FLAT", loc="AUTO")
    shots = [x[1] for x in previews()] + [w, old, gone, dict(old, hint=True), a.view(None, 0.0, "", 0.0),
                                           b.view(flat, now, "", now), b.view(dict(odd, name="X", loc="AUTO"), T0, "", T0),
                                           b.view(data, now, "", T0 + 20 * 3600)]
    for m in range(3):
        b.s["mode"] = m
        shots += [b.view(flat, now, "", now), b.view(data, now, "", now)]
    for sn in shots:
        render(sn)
    print("tempgraph sim:", "ok" if ok else "FAILED")
    return ok
