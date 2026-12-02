"""ROG AZOTH II 7-day weather forecast for Taiwan.

One column per day (today first, on a card): weekday, weather icon, high / low temperature (deg C) and the chance
of rain (%). Top line: city, current temperature and the local time of the data. Taipei by default; INS steps
through 16 Taiwan cities and the choice is remembered.
Keys (only these are swallowed, normal typing is untouched):
  INS next city   INS+RIGHT / INS+LEFT next / previous city   INS+BACKSPACE back to Taipei
  spare keys: F9 next city   F10 previous city   F11 Taipei   F12 quit
Weather data by Open-Meteo.com (free, no key; only the city's coordinates are sent), refreshed every 10 minutes.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): tap = next city, INS+RIGHT / LEFT = next / previous, INS+BACKSPACE = Taipei
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+BACKSPACE": "F11", "INS+ENTER": None}
POLL_S = 600
CITIES = [("TAIPEI", 25.03, 121.56), ("NEW TAIPEI", 25.01, 121.47), ("KEELUNG", 25.13, 121.74),
          ("TAOYUAN", 24.99, 121.30), ("HSINCHU", 24.80, 120.97), ("MIAOLI", 24.56, 120.82),
          ("TAICHUNG", 24.15, 120.67), ("CHANGHUA", 24.08, 120.54), ("NANTOU", 23.91, 120.68),
          ("CHIAYI", 23.48, 120.45), ("TAINAN", 22.99, 120.21), ("KAOHSIUNG", 22.63, 120.30),
          ("PINGTUNG", 22.67, 120.49), ("YILAN", 24.75, 121.75), ("HUALIEN", 23.99, 121.60), ("TAITUNG", 22.76, 121.14)]
NAMES = [c[0] for c in CITIES]
URL = ("https://api.open-meteo.com/v1/forecast?latitude=%.2f&longitude=%.2f&timezone=auto&forecast_days=7"
       "&current=temperature_2m&daily=weather_code,temperature_2m_max,temperature_2m_min,"
       "precipitation_probability_max")
WD = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")

def kind_of(code):
    if code == 0: return "sun"
    if code in (1, 2): return "partly"
    if code == 3: return "cloud"
    if code in (45, 48): return "fog"
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82): return "rain"
    if code in (71, 73, 75, 77, 85, 86): return "snow"
    if code >= 95: return "storm"
    return "cloud"

def parse(j):
    """Open-Meteo forecast JSON -> {now, at, days: [(weekday 0-6, kind, high, low, rain %)]}."""
    d = j["daily"]
    days = []
    for i, ds in enumerate(d["time"][:7]):
        days.append((datetime.date.fromisoformat(ds).weekday(), kind_of(d["weather_code"][i]),
                     d["temperature_2m_max"][i], d["temperature_2m_min"][i], d["precipitation_probability_max"][i] or 0))
    if not days:
        raise ValueError("no days")
    c = j["current"]
    return dict(now=c["temperature_2m"], at=str(c.get("time", ""))[11:16], days=days)

def fetch(city):
    _, lat, lon = CITIES[NAMES.index(city)]
    return dict(parse(http_json(URL % (lat, lon))), city=city)

class App:
    def __init__(self, persist=True, saved=None, mono=time.monotonic):
        self.persist, self.mono = persist, mono
        d = {"city": "TAIPEI"}
        s = saved if saved is not None else load_settings(d) if persist else d
        self.s = {"city": s.get("city") if s.get("city") in NAMES else "TAIPEI"}
        self.poller = Poller(lambda: fetch(self.s["city"]), POLL_S)
        self.cache, self.ver = {}, -1                          # city -> (data, fetched at): switching back is instant
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def on_key(self, key):
        i = NAMES.index(self.s["city"])
        if key in ("F9", "F10"):
            self.s["city"] = NAMES[(i + (1 if key == "F9" else -1)) % len(NAMES)]
        elif key == "F11":
            self.s["city"] = "TAIPEI"
        if NAMES.index(self.s["city"]) != i:
            self.poller.poke()
            if self.persist:
                save_settings(self.s)
        self.hint_until = self.mono() + 5
    def view(self, data, at, err, ver, now):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        if ver != self.ver:
            self.ver = ver
            if data:
                self.cache[data["city"]] = (data, at)
        city = self.s["city"]
        hint = self.mono() < self.hint_until
        got = self.cache.get(city)
        if not got:
            return dict(wait=True, city=city, err=err, hint=hint)
        d, t = got
        return dict(wait=False, city=city, err=bool(err), hint=hint, now=int(round(d["now"])), at=d["at"],
                    old=now - t > 3 * POLL_S,
                    days=[(w, k, int(round(hi)), int(round(lo)), min(99, int(p))) for w, k, hi, lo, p in d["days"]])
    def snapshot(self):
        data, at, err, ver = self.poller.get()
        return self.view(data, at, err, ver, time.time())

ACCENT = SYS_CYAN
SUN, CLOUD, RAINCLOUD = SYS_YELLOW, (228, 232, 240), (150, 156, 168)

def _cloud(cv, cx, cy, s, c):
    """A cloud about two s wide: three bumps on a flat base."""
    cv.dot(cx - 0.45 * s, cy + 0.10 * s, 0.42 * s, c)
    cv.dot(cx + 0.05 * s, cy - 0.20 * s, 0.56 * s, c)
    cv.dot(cx + 0.60 * s, cy + 0.12 * s, 0.40 * s, c)
    cv.rrect(int(cx - 0.86 * s), int(cy + 0.06 * s), int(1.86 * s + 0.5), max(2, int(0.50 * s + 0.5)), 0.25 * s, c)

def draw_icon(cv, kind, cx, cy, s):
    """A weather symbol drawn from smooth shapes, about 2 s across, centred on (cx, cy) (as in Weather Now)."""
    pen = max(1.0, 0.17 * s)
    if kind in ("sun", "partly"):
        ox, oy, r = (cx, cy, 0.50 * s) if kind == "sun" else (cx + 0.42 * s, cy - 0.38 * s, 0.36 * s)
        cv.dot(ox, oy, r, SUN)
        for i in range(8):
            a = math.pi / 4 * i
            cv.polyline([(ox + math.cos(a) * r * 1.5, oy + math.sin(a) * r * 1.5),
                         (ox + math.cos(a) * r * 2.0, oy + math.sin(a) * r * 2.0)], pen, SUN)
    if kind == "partly":
        _cloud(cv, cx - 0.12 * s, cy + 0.28 * s, 0.80 * s, CLOUD)
    elif kind == "cloud":
        _cloud(cv, cx, cy, s, CLOUD)
    elif kind == "fog":
        for i in range(3):
            w = (0.85, 0.65, 0.80)[i] * s
            cv.polyline([(cx - w, cy - 0.5 * s + i * 0.5 * s), (cx + w, cy - 0.5 * s + i * 0.5 * s)], pen * 1.2, RAINCLOUD)
    elif kind in ("rain", "snow", "storm"):
        _cloud(cv, cx, cy - 0.32 * s, 0.88 * s, RAINCLOUD)
        if kind == "storm":
            cv.polyline([(cx + 0.18 * s, cy + 0.22 * s), (cx - 0.16 * s, cy + 0.62 * s), (cx + 0.14 * s, cy + 0.62 * s),
                         (cx - 0.12 * s, cy + 1.02 * s)], pen, SYS_YELLOW)
        for i in (-1, 0, 1) if kind != "storm" else ():
            x = cx + i * 0.52 * s
            if kind == "rain":
                cv.polyline([(x + 0.10 * s, cy + 0.42 * s), (x - 0.10 * s, cy + 0.86 * s)], pen, SYS_CYAN)
            else:
                cv.dot(x, cy + 0.62 * s + (0.16 * s if i == 0 else 0), max(0.9, 0.14 * s), LABEL)

HINT = "INS CITY  INS+< BACK"

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "WEATHER", 10, 12, ACCENT, 0.17)
        csmooth(cv, s["city"], 32, fit_size(s["city"], R - L, (12, 10, 8)), LABEL)
        note = ("NO DATA: " + s["err"].upper())[:20] if s["err"] else "LOADING"
        csmooth(cv, note, 52, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, HINT if s["hint"] else "OPEN-METEO.COM", GRAY1 if s["hint"] else GRAY2)
        return cv
    warn = s["old"] or s["err"]
    right = ("OLD  " if s["old"] else "NOW ") + "%d\u00b0" % s["now"]
    header(cv, s["city"], ACCENT, right, SYS_ORANGE if warn else LABEL2)
    for i, (wd, kind, hi, lo, pop) in enumerate(s["days"]):
        x0 = X0 + i * 17
        x = x0 + 8.5                                           # centre of the column
        if i == 0:
            cv.rrect(x0, 12, 17, 63, 5, GRAY6)                 # today
        csmooth(cv, WD[wd], 15, 7, LABEL if i == 0 else LABEL2, 0.16, x)
        draw_icon(cv, kind, x, 31, 4.6)
        csmooth(cv, str(hi), 40, 8, LABEL, 0.16, x)
        csmooth(cv, str(lo), 51, 8, LABEL2, 0.15, x)
        bar(cv, int(x - 6), 62, 12, 3, pop / 100.0, SYS_CYAN, GRAY4 if i == 0 else GRAY5)
        csmooth(cv, str(pop), 67, 7, SYS_CYAN if pop >= 30 else GRAY1, 0.15, x)
    footer(cv, HINT if s["hint"] else "%s  OPEN-METEO" % s["at"], GRAY1 if s["hint"] else GRAY2)
    return cv

# the shape of a real Open-Meteo answer for Taipei (trimmed), used by the previews and the checks
SAMPLE = {"latitude": 25.0, "longitude": 121.5625, "timezone": "Asia/Taipei", "timezone_abbreviation": "GMT+8",
          "current_units": {"time": "iso8601", "interval": "seconds", "temperature_2m": "°C"},
          "current": {"time": "2026-12-02T14:30", "interval": 900, "temperature_2m": 19.6},
          "daily": {"time": ["2026-12-%02d" % d for d in range(2, 9)], "weather_code": [61, 3, 80, 2, 0, 95, 45],
                    "temperature_2m_max": [21.4, 22.8, 20.1, 23.5, 25.2, 21.9, 19.0],
                    "temperature_2m_min": [17.2, 17.9, 16.4, 16.8, 18.1, 17.5, 14.6],
                    "precipitation_probability_max": [80, 35, 65, 10, 0, 90, None]}}
SUNNY = dict(SAMPLE, current={"time": "2026-12-02T14:30", "temperature_2m": 26.4},
             daily=dict(SAMPLE["daily"], weather_code=[0, 1, 2, 0, 3, 80, 0],
                        temperature_2m_max=[28.1, 27.5, 26.9, 27.8, 26.0, 24.7, 26.3],
                        temperature_2m_min=[21.0, 20.4, 20.8, 21.6, 21.1, 20.2, 19.8],
                        precipitation_probability_max=[0, 5, 10, 0, 20, 60, 5]))

class FakeMono:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def _app(**kw):
    a = App(persist=False, mono=FakeMono(), **kw)
    a.hint_until = 0
    return a

def previews():
    a = _app()
    one = a.view(dict(parse(SAMPLE), city="TAIPEI"), 1000.0, "", 1, 1000.0)
    b = _app(saved={"city": "KAOHSIUNG"})
    b.on_key("F9"); b.on_key("F10")
    two = b.view(dict(parse(SUNNY), city="KAOHSIUNG"), 1000.0, "", 1, 1000.0)
    c = _app(saved={"city": "HUALIEN"})
    three = c.view(dict(parse(SAMPLE), city="HUALIEN"), 1000.0, "HTTPError", 1, 1000.0 + 4 * POLL_S)
    return [("1_taipei.png", one), ("2_city_keys.png", two), ("3_offline_old.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    d = parse(SAMPLE)
    check("current", (d["now"], d["at"]), (19.6, "14:30"))
    check("seven days", (len(d["days"]), d["days"][0], d["days"][6]),
          (7, (2, "rain", 21.4, 17.2, 80), (1, "fog", 19.0, 14.6, 0)))
    check("weather codes", [kind_of(c) for c in (0, 2, 3, 48, 81, 86, 99, 4)],
          ["sun", "partly", "cloud", "fog", "rain", "snow", "storm", "cloud"])
    try:
        parse({"daily": {"time": []}, "current": {}}); check("empty answer is refused", "accepted", "error")
    except (ValueError, KeyError):
        pass
    check("url, the first version's coordinates", URL % (25.03, 121.56),
          "https://api.open-meteo.com/v1/forecast?latitude=25.03&longitude=121.56&timezone=auto&forecast_days=7"
          "&current=temperature_2m&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max")
    a = _app()
    v = a.view(None, 0.0, "URLError", 1, 1000.0)
    check("nothing yet: waits for Taipei", (v["wait"], v["city"], v["err"]), (True, "TAIPEI", "URLError"))
    v = a.view(dict(d, city="TAIPEI"), 1000.0, "", 2, 1000.0)
    check("columns", (v["now"], v["days"][0], v["days"][6], v["old"]),
          (20, (2, "rain", 21, 17, 80), (1, "fog", 19, 15, 0), False))
    check("stale data is flagged", a.view(None, 0.0, "URLError", 3, 1000.0 + 3 * POLL_S + 1)["old"], True)
    a.on_key("F9")
    check("next city waits for its own data", (a.s["city"], a.view(None, 0, "", 3, 1000.0)["wait"]), ("NEW TAIPEI", True))
    a.on_key("F10")
    check("back: cached at once", (a.s["city"], a.view(None, 0, "", 3, 1000.0)["wait"]), ("TAIPEI", False))
    a.on_key("F10")
    check("previous wraps", a.s["city"], "TAITUNG")
    a.on_key("F11")
    check("F11: Taipei", a.s["city"], "TAIPEI")
    check("a late answer for another city is kept for it", (a.view(dict(d, city="YILAN"), 1.0, "", 4, 1.0)["city"],
                                                            "YILAN" in a.cache), ("TAIPEI", True))
    check("saved city", _app(saved={"city": "TAINAN"}).s["city"], "TAINAN")
    check("unknown saved city: Taipei", (_app(saved={"city": "LONDON"}).s["city"], _app(saved={"city": 3}).s["city"]),
          ("TAIPEI", "TAIPEI"))
    check("all names fit the header", all(smooth_width(n, 8, 0.17) + smooth_width("OLD  -10\u00b0", 8, 0.14) < R - L - 4
                                          for n in NAMES), True)
    check("footers fit", [smooth_width(t, 7) <= R - L + 1 for t in (HINT, "23:45  OPEN-METEO")], [True, True])
    check("INS chords", ins_table(KEYS, INS_KEYS),
          {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+BACKSPACE": "F11", "INS+1": "F9", "INS+2": "F10",
           "INS+3": "F11", "INS+ESC": "QUIT"})
    for _, sn in previews() + [("", v), ("", dict(v, hint=True)), ("", a.view(None, 0, "", 4, 0)),
                               ("", dict(a.view(None, 0, "", 4, 0), wait=True, err="HTTPError", city="NEW TAIPEI"))]:
        render(sn)
    print("weather sim:", "ok" if ok else "FAILED")
    return ok
