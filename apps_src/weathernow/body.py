"""ROG AZOTH II Weather Now -- current weather where you are, anywhere in the world.

NOW page: temperature, weather icon, feels-like and humidity, then the next 12 hours in six columns (hour, icon,
temperature, chance of rain). WEEK page: seven days with high / low and chance of rain.
Your location is found once from your internet address (city level only) and remembered; or pick a city.
Keys (only these are swallowed, normal typing is untouched):
  F9 NOW / WEEK   F10 Celsius / Fahrenheit   F11 next location (AUTO, then built-in cities)   F12 quit
Weather data by Open-Meteo.com (free, no key; only coordinates are sent), refreshed every 15 minutes.
Location lookup: ipwho.is, with get.geojs.io as the fallback.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, unicodedata
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
POLL_S, GEO_MAX_AGE = 900, 7 * 86400
CITIES = [("NEW YORK", 40.71, -74.01), ("LOS ANGELES", 34.05, -118.24), ("CHICAGO", 41.88, -87.63),
          ("TORONTO", 43.65, -79.38), ("MEXICO CITY", 19.43, -99.13), ("SAO PAULO", -23.55, -46.63),
          ("LONDON", 51.51, -0.13), ("PARIS", 48.86, 2.35), ("BERLIN", 52.52, 13.41), ("MADRID", 40.42, -3.70),
          ("ROME", 41.90, 12.50), ("MOSCOW", 55.76, 37.62), ("ISTANBUL", 41.01, 28.98), ("CAIRO", 30.04, 31.24),
          ("LAGOS", 6.52, 3.38), ("JO'BURG", -26.20, 28.05), ("DUBAI", 25.20, 55.27), ("DELHI", 28.61, 77.21),
          ("BANGKOK", 13.76, 100.50), ("SINGAPORE", 1.35, 103.82), ("HONG KONG", 22.32, 114.17),
          ("TAIPEI", 25.03, 121.56), ("TOKYO", 35.68, 139.69), ("SEOUL", 37.57, 126.98), ("SYDNEY", -33.87, 151.21),
          ("AUCKLAND", -36.85, 174.76)]
LOCS = ["AUTO"] + [c[0] for c in CITIES]
WD = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")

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

def kind_of(code, day=True):
    if code == 0: return "sun" if day else "moon"
    if code in (1, 2): return "partly" if day else "partly_n"
    if code == 3: return "cloud"
    if code in (45, 48): return "fog"
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82): return "rain"
    if code in (71, 73, 75, 77, 85, 86): return "snow"
    if code >= 95: return "storm"
    return "cloud"

def parse(j, name):
    """Open-Meteo forecast JSON -> what the screen needs (temperatures stay in Celsius here)."""
    c, h, d = j["current"], j["hourly"], j["daily"]
    hours = []
    for i in range(1, len(h["time"]), 2)[:6]:                  # +1 h, +3 h ... +11 h
        hours.append((int(h["time"][i][11:13]), h["temperature_2m"][i], h["precipitation_probability"][i] or 0,
                      kind_of(h["weather_code"][i], bool(h["is_day"][i]))))
    days = []
    for i, ds in enumerate(d["time"][:7]):
        days.append((datetime.date.fromisoformat(ds).weekday(), kind_of(d["weather_code"][i]),
                     d["temperature_2m_max"][i], d["temperature_2m_min"][i], d["precipitation_probability_max"][i] or 0))
    return dict(name=name, t=c["temperature_2m"], feel=c["apparent_temperature"], hum=c["relative_humidity_2m"],
                wind=c["wind_speed_10m"], kind=kind_of(c["weather_code"], bool(c["is_day"])), hours=hours, days=days,
                at=c["time"][11:16])

URL = ("https://api.open-meteo.com/v1/forecast?latitude=%.2f&longitude=%.2f&timezone=auto"
       "&current=temperature_2m,apparent_temperature,relative_humidity_2m,is_day,weather_code,wind_speed_10m"
       "&hourly=temperature_2m,precipitation_probability,weather_code,is_day&forecast_hours=12"
       "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max&forecast_days=7")

def conv(c, unit):
    return int(round(c * 9 / 5 + 32)) if unit == "F" else int(round(c))

class App:
    def __init__(self, persist=True):
        self.persist = persist
        d = {"unit": "C", "loc": "AUTO", "page": 0, "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
        self.s = load_settings(d) if persist else d
        if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
        if self.s["unit"] not in ("C", "F"): self.s["unit"] = "C"
        self.poller = Poller(self._fetch, POLL_S)
        self.hint_until = time.monotonic() + 8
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
                        raise                                  # never located: nothing to show yet
            name, lat, lon = self.s["geo_name"], self.s["geo_lat"], self.s["geo_lon"]
        else:
            name, lat, lon = next(c for c in CITIES if c[0] == loc)
        return dict(parse(http_json(URL % (lat, lon)), name), loc=loc)
    def on_key(self, key):
        if key == "F9":
            self.s["page"] ^= 1
        elif key == "F10":
            self.s["unit"] = "F" if self.s["unit"] == "C" else "C"
        elif key == "F11":
            self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
            self.poller.poke()
        self.hint_until = time.monotonic() + 5
        self._save()
    def view(self, data, at, err, now):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        u = self.s["unit"]
        base = dict(page=self.s["page"], unit=u, hint=time.monotonic() < self.hint_until)
        if not data or data["loc"] != self.s["loc"]:           # nothing yet for the chosen place
            return dict(base, wait=self.s["loc"], err=err)
        return dict(base, wait="", err=err, name=data["name"], t=conv(data["t"], u), feel=conv(data["feel"], u),
                    hum=int(data["hum"]), kind=data["kind"], at=data["at"], old=now - at > 3 * POLL_S,
                    hours=[(h, conv(t, u), int(p), k) for h, t, p, k in data["hours"]],
                    days=[(w, k, conv(hi, u), conv(lo, u), int(p)) for w, k, hi, lo, p in data["days"]])
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err, time.time())

# 9x9 pixel icons: y sun, m moon, w cloud, g grey cloud / fog, b rain, s snow, z lightning
ICONS = {
    "sun": "....y.... .y.....y. ...yyy... ..yyyyy.. y.yyyyy.y ..yyyyy.. ...yyy... .y.....y. ....y....",
    "moon": "...mmm... ..mm..... .mm...... .mm...... .mm...... .mmm..... ..mmm..m. ...mmmm.. .........",
    "cloud": "......... ...ww.... ..wwww... .wwwwwww. wwwwwwwww wwwwwwwww .wwwwwww. ......... .........",
    "partly": "..y..y... ...yy..y. .y.yyy... ...yww... ..wwwwww. .wwwwwwww .wwwwwwww ..wwwwww. .........",
    "partly_n": "....mm... ...mm.... ...mm.... ...mww... ..wwwwww. .wwwwwwww .wwwwwwww ..wwwwww. .........",
    "fog": "......... ..ggggg.. ......... ggggggggg ......... .ggggggg. ......... ..ggggg.. .........",
    "rain": "...gg.... ..gggg... .ggggggg. ggggggggg .ggggggg. ......... .b..b..b. b..b..b.. .........",
    "snow": "...gg.... ..gggg... .ggggggg. ggggggggg .ggggggg. ......... .s..s..s. ......... ..s..s...",
    "storm": "...gg.... ..gggg... .ggggggg. ggggggggg .ggggggg. ....zz... ...zz.... ..zzzz... ....z....",
}
INK = {"y": (255, 200, 40), "m": (230, 225, 170), "w": (225, 230, 240), "g": (150, 158, 172), "b": (70, 160, 255),
       "s": (240, 248, 255), "z": (255, 230, 60)}
WARM, COOL, WET = (255, 150, 90), (110, 170, 255), (70, 160, 255)

def draw_icon(cv, kind, x, y, sc=1):
    for r, row in enumerate(ICONS[kind].split()):
        for c, ch in enumerate(row):
            if ch != ".":
                cv.rect(x + c * sc, y + r * sc, sc, sc, INK[ch])

def render(s):
    cv = Canvas()
    if s["wait"]:
        ctext(cv, "WEATHER NOW", 10, 1, CYAN)
        ctext(cv, "LOCATING" if s["wait"] == "AUTO" else s["wait"], 30, 2 if len(s["wait"]) < 9 else 1, WHITE)
        ctext(cv, ("NO DATA: " + s["err"])[:19] if s["err"] else "LOADING", 52, 1, AMBER if s["err"] else GRAY)
        ctext(cv, "OPEN-METEO.COM", 74, 1, DIM)
        return cv
    if s["page"] == 0:                                         # NOW
        if s["hint"]:
            draw_text(cv, "F9 WEEK F10 C/F F11", L, 2, 1, GRAY)
        else:
            draw_text(cv, s["name"][:12], L, 2, 1, CYAN)
            rtext(cv, "OLD" if s["old"] else s["at"], R, 2, 1, AMBER if s["old"] or s["err"] else GRAY)
        draw_icon(cv, s["kind"], L + 2, 13, 3)
        t = str(s["t"])
        x = L + 38
        draw_big(cv, t, x, 14, 5, WHITE)
        x += big_width(t, 5) + 3
        cv.frame(x, 14, 5, 5, WHITE)                           # degree sign
        draw_text(cv, s["unit"], x + 7, 14, 1, GRAY)
        draw_text(cv, "FEELS %d  HUM %d%%" % (s["feel"], s["hum"]), L, 43, 1, GRAY)
        cv.rect(X0, 52, X1 - X0 + 1, 1, DIM)
        for i, (h, temp, pop, kind) in enumerate(s["hours"]):
            x = L + i * 19
            draw_text(cv, "%02d" % h, x + 2, 55, 1, GRAY)
            draw_icon(cv, kind, x + 3, 64)
            tt = str(temp)
            draw_text(cv, tt, x + 8 - text_width(tt, 1) // 2, 75, 1, WHITE)
            cv.rect(x + 1, 84, 15, 1, DIM)
            cv.rect(x + 1, 84, int(15 * pop / 100 + 0.5), 1, WET)
    else:                                                      # WEEK
        for i, (wd, kind, hi, lo, pop) in enumerate(s["days"]):
            x = X0 + i * 17
            draw_text(cv, WD[wd], x + 3, 2, 1, WHITE if i == 0 else GRAY)
            draw_icon(cv, kind, x + 4, 13)
            for val, y, col in ((hi, 27, WARM), (lo, 38, COOL)):
                tt = str(val)
                draw_text(cv, tt, x + 8 - text_width(tt, 1) // 2, y, 1, col)
            cv.rect(x + 2, 49, 13, 3, DIM)
            cv.rect(x + 2, 49, int(13 * pop / 100 + 0.5), 3, WET)
            if pop >= 30:
                tt = str(pop)
                draw_text(cv, tt, x + 8 - text_width(tt, 1) // 2, 55, 1, WET)
        cv.rect(X0, 66, X1 - X0 + 1, 1, DIM)
        if s["hint"]:
            draw_text(cv, "F9 NOW F10 C/F F11", L, 72, 1, GRAY)
        else:
            draw_text(cv, s["name"][:12], L, 72, 1, CYAN)
            rtext(cv, "°" + s["unit"], R, 72, 1, GRAY)
    return cv

# one real Open-Meteo response (trimmed), used by the previews and the checks
SAMPLE = {"current": {"time": "2026-12-02T14:30", "temperature_2m": 12.8, "apparent_temperature": 10.6,
                      "relative_humidity_2m": 90, "is_day": 1, "weather_code": 3, "wind_speed_10m": 17.6},
          "hourly": {"time": ["2026-12-02T%02d:00" % h for h in range(14, 24)] + ["2026-12-03T00:00", "2026-12-03T01:00"],
                     "temperature_2m": [12.9, 12.8, 12.9, 12.4, 11.6, 10.9, 10.1, 9.4, 9.0, 8.8, 8.7, 8.9],
                     "precipitation_probability": [5, 11, 18, 23, 45, 60, 71, 80, 64, 30, None, 8],
                     "weather_code": [3, 3, 51, 3, 61, 63, 63, 61, 61, 3, 2, 1],
                     "is_day": [1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]},
          "daily": {"time": ["2026-12-%02d" % d for d in range(2, 9)], "weather_code": [63, 55, 51, 3, 0, 71, 95],
                    "temperature_2m_max": [13.3, 10.9, 10.0, 8.4, 6.1, 1.2, 4.4],
                    "temperature_2m_min": [8.7, 8.7, 7.4, 3.1, -0.6, -3.4, 0.5],
                    "precipitation_probability_max": [99, 61, 0, 12, 0, 70, 85]}}

def _app(**kw):
    a = App(persist=False)
    a.s.update(kw)
    a.hint_until = 0
    return a

def previews():
    data = dict(parse(SAMPLE, "LONDON"), loc="AUTO")
    one = _app().view(data, 1000.0, "", 1000.0)
    two = _app(unit="F", page=1).view(data, 1000.0, "", 1000.0)
    night = dict(data, kind="moon", t=-3.2, feel=-8.0, hum=41, name="HELSINKI", at="23:10",
                 hours=[(1, -4.0, 0, "moon"), (3, -5.1, 0, "partly_n"), (5, -5.6, 20, "cloud"), (7, -5.0, 55, "snow"),
                        (9, -3.4, 80, "snow"), (11, -1.9, 40, "partly")])
    three = _app().view(night, 1000.0, "", 1000.0)
    return [("1_now.png", one), ("2_week.png", two), ("3_night.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    d = parse(SAMPLE, "LONDON")
    check("current", (d["t"], d["feel"], d["hum"], d["kind"], d["at"]), (12.8, 10.6, 90, "cloud", "14:30"))
    check("six hourly columns, every second hour", [h[0] for h in d["hours"]], [15, 17, 19, 21, 23, 1])
    check("hourly values", d["hours"][2], (19, 10.9, 60, "rain"))
    check("a missing rain chance counts as 0", [h[2] for h in d["hours"]][-1], 8)
    check("seven days", (len(d["days"]), d["days"][0], d["days"][5]), (7, (2, "rain", 13.3, 8.7, 99), (0, "snow", 1.2, -3.4, 70)))
    check("weather codes", [kind_of(c, dy) for c, dy in ((0, True), (0, False), (2, False), (48, True), (81, True),
                                                           (86, True), (99, True), (4, True))],
          ["sun", "moon", "partly_n", "fog", "rain", "snow", "storm", "cloud"])
    check("fahrenheit", (conv(12.8, "F"), conv(-3.4, "F"), conv(12.4, "C"), conv(-0.6, "C")), (55, 26, 12, -1))
    check("names", (ascii_name("São Paulo"), ascii_name("台北", "TW"), ascii_name(None), ascii_name("Xi'an")),
          ("SAO PAULO", "TW", "LOCAL", "XI'AN"))
    a = _app()
    v = a.view(None, 0.0, "URLError", 1000.0)
    check("nothing fetched yet", (v["wait"], v["err"]), ("AUTO", "URLError"))
    data = dict(d, loc="AUTO")
    v = a.view(data, 1000.0, "", 1000.0 + 4 * POLL_S)
    check("stale data is flagged", (v["old"], v["t"]), (True, 13))
    a.on_key("F11")
    check("another place waits for its own data", (a.s["loc"], a.view(data, 1000.0, "", 1000.0)["wait"]),
          ("NEW YORK", "NEW YORK"))
    a.on_key("F10"); a.on_key("F9")
    check("unit and page", (a.s["unit"], a.s["page"]), ("F", 1))
    check("url", URL % (51.512, -0.127), URL.replace("%.2f&longitude=%.2f", "51.51&longitude=-0.13"))
    for _, sn in previews() + [("", v), ("", a.view(None, 0.0, "", 0.0))]:
        render(sn)
    print("weathernow sim:", "ok" if ok else "FAILED")
    return ok
