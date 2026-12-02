"""ROG AZOTH II air quality -- how clean the air is where you are.

The air quality index as a ring with its number, the category in words and colour (GOOD ... HAZARDOUS), and
the four pollutants behind it: fine particles PM2.5 and PM10, ozone and nitrogen dioxide in micrograms per m3.
Your location is found once from your internet address (city level only) and remembered; or pick a city.
Keys (only these are swallowed, normal typing is untouched):
  F9 US AQI (0-500) / European AQI (0-100+)   F11 next location (AUTO, then built-in cities)   F12 quit
Air quality data by Open-Meteo.com from CAMS models (free, no key; only coordinates are sent), refreshed every
30 minutes. It is a model for an area of about 11 km (45 km outside Europe), not a sensor on your street.
Location lookup: ipwho.is, with get.geojs.io as the fallback.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: unicodedata
# uses: net
KEYS = {0x78: "F9", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F11"}
POLL_S, GEO_MAX_AGE = 1800, 7 * 86400
CITIES = [("NEW YORK", 40.71, -74.01), ("LOS ANGELES", 34.05, -118.24), ("CHICAGO", 41.88, -87.63),
          ("TORONTO", 43.65, -79.38), ("MEXICO CITY", 19.43, -99.13), ("SAO PAULO", -23.55, -46.63),
          ("LONDON", 51.51, -0.13), ("PARIS", 48.86, 2.35), ("BERLIN", 52.52, 13.41), ("MADRID", 40.42, -3.70),
          ("ROME", 41.90, 12.50), ("MOSCOW", 55.76, 37.62), ("ISTANBUL", 41.01, 28.98), ("CAIRO", 30.04, 31.24),
          ("LAGOS", 6.52, 3.38), ("JO'BURG", -26.20, 28.05), ("DUBAI", 25.20, 55.27), ("DELHI", 28.61, 77.21),
          ("BANGKOK", 13.76, 100.50), ("SINGAPORE", 1.35, 103.82), ("HONG KONG", 22.32, 114.17),
          ("TAIPEI", 25.03, 121.56), ("TOKYO", 35.68, 139.69), ("SEOUL", 37.57, 126.98), ("SYDNEY", -33.87, 151.21),
          ("AUCKLAND", -36.85, 174.76)]
LOCS = ["AUTO"] + [c[0] for c in CITIES]
URL = ("https://air-quality-api.open-meteo.com/v1/air-quality?latitude=%.2f&longitude=%.2f&timezone=auto"
       "&current=us_aqi,european_aqi,pm2_5,pm10,ozone,nitrogen_dioxide")
MAROON = (190, 40, 70)
# upper end of each band, its name, its colour; the last value is where the ring is full
SCALES = {"US": (((50, "GOOD", SYS_GREEN), (100, "MODERATE", SYS_YELLOW), (150, "SENSITIVE GROUPS", SYS_ORANGE),
                  (200, "UNHEALTHY", SYS_RED), (300, "VERY UNHEALTHY", SYS_PURPLE), (10 ** 9, "HAZARDOUS", MAROON)), 300),
          "EU": (((20, "GOOD", SYS_CYAN), (40, "FAIR", SYS_GREEN), (60, "MODERATE", SYS_YELLOW), (80, "POOR", SYS_ORANGE),
                  (100, "VERY POOR", SYS_RED), (10 ** 9, "EXTREMELY POOR", SYS_PURPLE)), 120)}
PARTS = (("pm25", "PM2.5"), ("pm10", "PM10"), ("o3", "O3"), ("no2", "NO2"))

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

def age_text(minutes):
    if minutes < 60: return "UPDATED %dM AGO" % minutes
    if minutes < 2880: return "UPDATED %dH AGO" % (minutes // 60)
    return "UPDATED %dD AGO" % (minutes // 1440)

def _num(v):
    """A whole number for the screen, or None when the value is missing or not a number."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return None
    return int(round(max(0.0, min(9999.0, v))))

def parse(j):
    """Open-Meteo air quality JSON -> dict(us, eu, pm25, pm10, o3, no2); a missing value is None."""
    c = j.get("current")
    c = c if isinstance(c, dict) else {}
    d = dict(us=_num(c.get("us_aqi")), eu=_num(c.get("european_aqi")), pm25=_num(c.get("pm2_5")),
             pm10=_num(c.get("pm10")), o3=_num(c.get("ozone")), no2=_num(c.get("nitrogen_dioxide")))
    if d["us"] is None and d["eu"] is None:
        raise ValueError("no index in the answer")
    return d

def category(aqi, scale):
    """Index of the band a value falls in (0 = the best)."""
    bands = SCALES[scale][0]
    return next(i for i, b in enumerate(bands) if aqi <= b[0])

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic):
        self.persist, self.now, self.mono = persist, now, mono
        d = {"scale": "US", "loc": "AUTO", "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
        self.s = load_settings(d) if persist else d
        if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
        if self.s["scale"] not in SCALES: self.s["scale"] = "US"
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
            self.s["scale"] = "EU" if self.s["scale"] == "US" else "US"
        elif key == "F11":
            self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
            self.poller.poke()
        self.hint_until = self.mono() + 5
        self._save()
    def view(self, data, at, err, now, mono=0.0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        sc = self.s["scale"]
        base = dict(scale=sc, hint=mono < self.hint_until)
        if not data or data.get("loc") != self.s["loc"]:
            return dict(base, wait=self.s["loc"], err=err)
        aqi = data["us" if sc == "US" else "eu"]
        return dict(base, wait="", err=err, name=data["name"], aqi=aqi, cat=-1 if aqi is None else category(aqi, sc),
                    parts=[data[k] for k, _ in PARTS], old=int((now - at) // 60) if now - at > 3 * POLL_S else 0)
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err, self.now(), self.mono())

ACCENT = SYS_GREEN

def short(name, room, size=8, weight=0.14):
    """The name cut to fit `room` pixels."""
    while name and smooth_width(name, size, weight) > room:
        name = name[:-1].rstrip()
    return name

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "AIR QUALITY", 10, 12, ACCENT, 0.17)
        place = "LOCATING" if s["wait"] == "AUTO" else s["wait"]
        csmooth(cv, place, 32, fit_size(place, R - L, (12, 10, 8)), LABEL)
        if s["err"]:
            csmooth(cv, "OFFLINE", 50, 8, SYS_ORANGE, 0.17)
            csmooth(cv, short(s["err"].upper(), R - L, 7, 0.15), 62, 7, GRAY1)
        else:
            csmooth(cv, "LOADING", 52, 8, LABEL2)
        footer(cv, ins_label("F11", INS_KEYS) + " CITY" if s["hint"] else "OPEN-METEO.COM", GRAY1 if s["hint"] else GRAY2)
        return cv
    bands, full = SCALES[s["scale"]]
    header(cv, "AIR", ACCENT, short(s["name"], R - L - 26))
    cx, cy, rad = L + 21, 34, 18
    if s["cat"] < 0:                           # this index is missing from the answer (the other may be there)
        cv.ring(cx, cy, rad, 5, GRAY5)
        csmooth(cv, "--", cy - 6, 12, GRAY2, 0.17, cx)
        words, colour = ["NO INDEX"], LABEL2
    else:
        colour = bands[s["cat"]][2]
        cv.ring(cx, cy, rad, 5, tuple(v // 5 for v in colour))
        cv.ring(cx, cy, rad, 5, colour, max(0.03, min(1.0, s["aqi"] / float(full))))
        num = str(s["aqi"])
        size = fit_size(num, 25, (15, 13, 11, 9), 0.17)
        csmooth(cv, num, cy - size // 2, size, LABEL, 0.17, cx)
        words = bands[s["cat"]][1].split()
    x = L + 47
    size = min(fit_size(w, R - x + 1, (11, 10, 9, 8, 7), 0.17) for w in words)
    y = 15 if len(words) > 1 else 20
    for i, w in enumerate(words):
        draw_smooth(cv, w, x, y + i * (size + 3), size, colour, 0.17)
    draw_smooth(cv, "US AQI" if s["scale"] == "US" else "EUROPEAN AQI", x, y + len(words) * (size + 3) + 2, 7, LABEL2, 0.15)
    for i, ((_, label), v) in enumerate(zip(PARTS, s["parts"])):
        (x0, x1), y = ((L, CX - 5) if i % 2 == 0 else (CX + 5, R)), 57 + (i // 2) * 9
        draw_smooth(cv, label, x0, y, 7, LABEL2, 0.15)
        rsmooth(cv, "--" if v is None else str(v), x1, y, 7, LABEL if v is not None else GRAY2, 0.17)
    if s["hint"]:
        footer(cv, "%s US/EU  %s CITY" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)))
    elif s["old"]:
        footer(cv, age_text(s["old"]), SYS_ORANGE)
    else:
        footer(cv, "MICROGRAMS PER M3", GRAY2)
    return cv

# one real answer (London, a clean morning), trimmed; the others are the same shape with other numbers
SAMPLE = {"latitude": 51.5, "longitude": -0.1, "utc_offset_seconds": 0, "timezone": "Europe/London",
          "current": {"time": "2026-12-02T06:00", "interval": 3600, "us_aqi": 31, "european_aqi": 25, "pm2_5": 3.3,
                      "pm10": 9.1, "ozone": 69.0, "nitrogen_dioxide": 7.6}}
SMOG = {"current": {"us_aqi": 168, "european_aqi": 96, "pm2_5": 88.4, "pm10": 141.7, "ozone": 12.0,
                    "nitrogen_dioxide": 61.3}}
HAZE = {"current": {"us_aqi": 112, "european_aqi": 67, "pm2_5": 39.6, "pm10": 58.2, "ozone": 104.0,
                    "nitrogen_dioxide": 33.8}}

def _app(**kw):
    a = App(persist=False, now=lambda: 1000.0, mono=lambda: 1000.0)
    a.s.update(kw)
    a.hint_until = 0
    return a

def previews():
    one = _app().view(dict(parse(SAMPLE), name="LONDON", loc="AUTO"), 1000.0, "", 1000.0)
    two = _app(loc="DELHI").view(dict(parse(SMOG), name="DELHI", loc="DELHI"), 1000.0, "", 1000.0)
    three = _app(loc="BANGKOK", scale="EU").view(dict(parse(HAZE), name="BANGKOK", loc="BANGKOK"), 1000.0, "", 1000.0)
    return [("1_good.png", one), ("2_unhealthy.png", two), ("3_european.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    d = parse(SAMPLE)
    check("a real answer", d, dict(us=31, eu=25, pm25=3, pm10=9, o3=69, no2=8))
    d2 = parse({"current": {"us_aqi": 40, "european_aqi": None, "pm2_5": "x", "pm10": float("nan"), "ozone": True}})
    check("odd and missing values become None", d2, dict(us=40, eu=None, pm25=None, pm10=None, o3=None, no2=None))
    for bad in ({}, {"current": None}, {"current": {"pm2_5": 3}}, {"current": [1]}):
        try:
            parse(bad); check("no index at all is an error", "no error", "ValueError")
        except ValueError:
            pass
    def names(scale, values):
        return [SCALES[scale][0][category(v, scale)][1] for v in values]
    check("US bands", names("US", (0, 50, 51, 100, 101, 150, 151, 200, 201, 300, 301, 500, 9999)),
          ["GOOD", "GOOD", "MODERATE", "MODERATE", "SENSITIVE GROUPS", "SENSITIVE GROUPS", "UNHEALTHY", "UNHEALTHY",
           "VERY UNHEALTHY", "VERY UNHEALTHY", "HAZARDOUS", "HAZARDOUS", "HAZARDOUS"])
    check("European bands", names("EU", (0, 20, 21, 40, 41, 60, 61, 80, 81, 100, 101, 250)),
          ["GOOD", "GOOD", "FAIR", "FAIR", "MODERATE", "MODERATE", "POOR", "POOR", "VERY POOR", "VERY POOR",
           "EXTREMELY POOR", "EXTREMELY POOR"])
    a = _app()
    v = a.view(None, 0.0, "URLError", 1000.0)
    check("nothing fetched yet", (v["wait"], v["err"]), ("AUTO", "URLError"))
    data = dict(d, name="LONDON", loc="AUTO")
    v = a.view(data, 1000.0, "", 1000.0)
    check("US view", (v["aqi"], v["cat"], v["parts"], v["old"], v["scale"]), (31, 0, [3, 9, 69, 8], 0, "US"))
    a.on_key("F9")
    v = a.view(data, 1000.0, "", 1000.0)
    check("F9: European index, FAIR", (v["aqi"], v["cat"], v["scale"], a.s["scale"]), (25, 1, "EU", "EU"))
    v = a.view(dict(d2, name="X", loc="AUTO"), 1000.0, "", 1000.0)
    check("an index that is missing shows as such", (v["aqi"], v["cat"]), (None, -1))
    a.on_key("F9")
    old = a.view(data, 1000.0, "TimeoutError", 1000.0 + 3 * POLL_S + 60)
    check("stale data is flagged", (old["old"], age_text(old["old"]), a.view(data, 1000.0, "", 1000.0 + POLL_S)["old"]),
          (91, "UPDATED 1H AGO", 0))
    a.on_key("F11")
    check("another place waits for its own data", (a.s["loc"], a.view(data, 1000.0, "", 1000.0)["wait"]),
          ("NEW YORK", "NEW YORK"))
    check("url", URL % (51.512, -0.127), URL.replace("%.2f&longitude=%.2f", "51.51&longitude=-0.13"))
    shots = [x[1] for x in previews()] + [v, old, dict(old, hint=True), a.view(None, 0.0, "", 0.0),
                                           a.view(None, 0.0, "URLError", 0.0, -1)]
    for scale in SCALES:
        for top, _, _ in SCALES[scale][0]:
            n = min(top, 500)
            shots.append(dict(old, scale=scale, aqi=n, cat=category(n, scale), old=0))
    for sn in shots:
        render(sn)
    print("airquality sim:", "ok" if ok else "FAILED")
    return ok
