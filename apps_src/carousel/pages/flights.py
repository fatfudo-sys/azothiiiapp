"""ROG AZOTH II Flights Overhead.

The aircraft in the air nearest to you: its callsign, which way it is flying, altitude, speed, how far away and
in which direction it is, and the country it is registered in. Browse on to the next nearest; the top line counts
all aircraft in the air within about 100 km.
Your location is found once from your internet address (city level only) and remembered; or pick a city.
Keys (only these are swallowed, normal typing is untouched; hold F9 to browse quickly):
  F9 next aircraft   F10 feet, knots, nautical miles / metres, km/h, km   F11 next location (AUTO, then cities)
  F12 quit
Aircraft positions: The OpenSky Network, https://opensky-network.org (free, no key; only a box of coordinates
is sent), refreshed every 5 minutes because anonymous use is limited to a few hundred requests a day.
Location lookup: ipwho.is, with get.geojs.io as the fallback.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: unicodedata
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78,)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+U": "F10", "INS+C": "F11"}    # U: units, C: city
POLL_S, GAP_S, GEO_MAX_AGE, KEEP = 300, 20, 7 * 86400, 12   # GAP_S: never two requests closer together than this
BOX_DEG = 1.0                                               # the box asked for reaches this far north and south
URL = "https://opensky-network.org/api/states/all?lamin=%.2f&lomin=%.2f&lamax=%.2f&lomax=%.2f"
ACCENT = SYS_BLUE
CITIES = [("NEW YORK", 40.71, -74.01), ("LOS ANGELES", 34.05, -118.24), ("CHICAGO", 41.88, -87.63),
          ("TORONTO", 43.65, -79.38), ("MEXICO CITY", 19.43, -99.13), ("SAO PAULO", -23.55, -46.63),
          ("LONDON", 51.51, -0.13), ("PARIS", 48.86, 2.35), ("BERLIN", 52.52, 13.41), ("MADRID", 40.42, -3.70),
          ("ROME", 41.90, 12.50), ("MOSCOW", 55.76, 37.62), ("ISTANBUL", 41.01, 28.98), ("CAIRO", 30.04, 31.24),
          ("LAGOS", 6.52, 3.38), ("JO'BURG", -26.20, 28.05), ("DUBAI", 25.20, 55.27), ("DELHI", 28.61, 77.21),
          ("BANGKOK", 13.76, 100.50), ("SINGAPORE", 1.35, 103.82), ("HONG KONG", 22.32, 114.17),
          ("TAIPEI", 25.03, 121.56), ("TOKYO", 35.68, 139.69), ("SEOUL", 37.57, 126.98), ("SYDNEY", -33.87, 151.21),
          ("AUCKLAND", -36.85, 174.76)]
LOCS = ["AUTO"] + [c[0] for c in CITIES]
POINTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
# long names of countries of registration as OpenSky writes them, shortened to fit a line
LANDS = {"KINGDOM OF THE NETHERLANDS": "NETHERLANDS", "UNITED ARAB EMIRATES": "UAE", "RUSSIAN FEDERATION": "RUSSIA",
         "REPUBLIC OF KOREA": "SOUTH KOREA", "REPUBLIC OF MOLDOVA": "MOLDOVA", "ISLAMIC REPUBLIC OF IRAN": "IRAN",
         "SYRIAN ARAB REPUBLIC": "SYRIA", "LIBYAN ARAB JAMAHIRIYA": "LIBYA", "DEMOCRATIC REPUBLIC OF THE CONGO": "DR CONGO",
         "LAO PEOPLE'S DEMOCRATIC REPUBLIC": "LAOS", "UNITED REPUBLIC OF TANZANIA": "TANZANIA", "VIET NAM": "VIETNAM",
         "BRUNEI DARUSSALAM": "BRUNEI", "DEMOCRATIC PEOPLE'S REPUBLIC OF KOREA": "NORTH KOREA",
         "THE FORMER YUGOSLAV REPUBLIC OF MACEDONIA": "N. MACEDONIA", "BOSNIA AND HERZEGOVINA": "BOSNIA",
         "SAINT VINCENT AND THE GRENADINES": "ST VINCENT", "TRINIDAD AND TOBAGO": "TRINIDAD"}

def land(s):
    """A country of registration, upper case and short enough for its row."""
    s = ascii_name(s, "")
    return LANDS.get(s, s)

class RateLimited(Exception):
    """OpenSky answered 429: today's anonymous allowance is used up."""

def ascii_name(s, fallback="LOCAL"):
    """A name in the letters this screen can draw: accents folded away, upper case."""
    s = unicodedata.normalize("NFKD", s if isinstance(s, str) else "")
    s = " ".join("".join(ch for ch in s if ch.isascii() and (ch.isalnum() or ch in " '-.")).upper().split())
    return s or fallback

def clip(s, width, size, weight=0.15):
    """The text shortened until it is at most `width` pixels wide."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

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

def box(lat, lon):
    """(lamin, lomin, lamax, lomax) around a place: BOX_DEG north and south, and as many km east and west."""
    lat = max(-89.0 + BOX_DEG, min(89.0 - BOX_DEG, lat))
    dlon = min(3.0, BOX_DEG / max(0.2, math.cos(math.radians(lat))))
    return lat - BOX_DEG, max(-180.0, lon - dlon), lat + BOX_DEG, min(180.0, lon + dlon)

def num(v):
    """A JSON number as float; None for null, text, true/false and NaN."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None

def away(lat, lon, plat, plon):
    """(km, compass bearing in degrees) from a place to an aircraft."""
    p1, p2, dl = math.radians(lat), math.radians(plat), math.radians(plon - lon)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    brg = math.degrees(math.atan2(math.sin(dl) * math.cos(p2),
                                  math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)))
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h))), brg % 360

def parse(j, lat, lon, keep=KEEP):
    """OpenSky's /states/all answer -> dict(count=aircraft in the air, planes=the `keep` nearest, nearest first).
    A state vector is a list: 0 icao24, 1 callsign, 2 origin_country, 5 longitude, 6 latitude, 7 baro_altitude (m),
    8 on_ground, 9 velocity (m/s), 10 true_track (degrees), 11 vertical_rate (m/s), 13 geo_altitude (m)."""
    states = j.get("states") if isinstance(j, dict) else None
    planes = []
    for st in states if isinstance(states, list) else ():
        if not isinstance(st, (list, tuple)) or len(st) < 9 or st[8] is not False:
            continue                                         # malformed, or on the ground
        plon, plat = num(st[5]), num(st[6])
        if plon is None or plat is None or not (-90 <= plat <= 90 and -180 <= plon <= 180) or not isinstance(st[0], str):
            continue                                         # no position: nothing to say about it
        get = lambda i: num(st[i]) if len(st) > i else None
        alt = get(7) if get(7) is not None else get(13)
        track = get(10)
        dist, brg = away(lat, lon, plat, plon)
        call = ascii_name(st[1], "")
        planes.append(dict(id=st[0].strip().lower(), call=call.replace(" ", "") or st[0].strip().upper()[:8],
                           country=land(st[2]), alt=alt, spd=get(9), vr=get(11),
                           track=None if track is None else track % 360, dist=dist, brg=brg))
    planes.sort(key=lambda p: (p["dist"], p["id"]))
    return dict(count=len(planes), planes=planes[:keep])

def retry_after(headers):
    """Seconds to stay away after a 429, from the answer's headers; between 5 minutes and 6 hours, 15 minutes if unsaid."""
    for name in ("X-Rate-Limit-Retry-After-Seconds", "Retry-After"):
        try:
            return max(POLL_S, min(6 * 3600, int(float(headers.get(name)))))
        except (AttributeError, TypeError, ValueError):
            pass
    return 900

def compass(deg):
    return POINTS[int((deg % 360) / 45.0 + 0.5) % 8]

def alt_text(m, unit):
    if m is None:
        return "--"
    return "%d FT" % (int(round(m * 3.28084 / 25.0)) * 25) if unit == "FT" else "%d M" % (int(round(m / 10.0)) * 10)

def spd_text(v, unit):
    if v is None:
        return "--"
    return "%d KT" % round(v * 1.943844) if unit == "FT" else "%d KM/H" % round(v * 3.6)

def dist_text(km, brg, unit):
    d, name = (km / 1.852, "NM") if unit == "FT" else (km, "KM")
    return "%s %s %s" % ("%.1f" % d if d < 9.95 else "%d" % round(d), name, compass(brg))

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, sleep=time.sleep, get=None, find=None):
        self.persist, self.now, self.mono, self.sleep = persist, now, mono, sleep
        self.get, self.find = get, find                      # stand-ins for http_json and locate (checks only)
        d = {"unit": "FT", "loc": "AUTO", "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
        self.s = load_settings(d) if persist else d
        if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
        if self.s["unit"] not in ("FT", "M"): self.s["unit"] = "FT"
        self.poller = Poller(self._fetch, POLL_S, POLL_S)    # after an error, too, never sooner than every 5 minutes
        self.last_req, self.hold_until = 0.0, 0.0
        self.sel, self.shown, self.ids = None, None, []      # the aircraft chosen (None: the nearest), on screen, listed
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def _fetch(self):
        wait = self.last_req + GAP_S - self.now()            # F11 pressed several times: one request, for the last choice
        if 0 < wait <= GAP_S:
            self.sleep(wait)
        loc = self.s["loc"]
        if loc == "AUTO":
            if not self.s["geo_name"] or self.now() - self.s["geo_ts"] > GEO_MAX_AGE:
                try:
                    name, lat, lon = (self.find or locate)()
                    self.s.update(geo_name=name, geo_lat=lat, geo_lon=lon, geo_ts=self.now()); self._save()
                except Exception:
                    if not self.s["geo_name"]:
                        raise                                # never located: nothing to show yet
            name, lat, lon = self.s["geo_name"], self.s["geo_lat"], self.s["geo_lon"]
        else:
            name, lat, lon = next(c for c in CITIES if c[0] == loc)
        if self.now() < self.hold_until:
            raise RateLimited()                              # told to stay away: do not even ask
        self.last_req = self.now()
        try:
            j = (self.get or http_json)(URL % box(lat, lon))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                self.hold_until = self.now() + retry_after(e.headers)
                raise RateLimited() from None
            raise
        return dict(parse(j, lat, lon), name=name, loc=loc)
    def on_key(self, key):
        if key == "F9":
            ids = self.ids
            if ids:
                self.sel = self.shown = ids[((ids.index(self.shown) if self.shown in ids else -1) + 1) % len(ids)]
        elif key == "F10":
            self.s["unit"] = "M" if self.s["unit"] == "FT" else "FT"
        elif key == "F11":
            self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
            self.sel = None
            self.poller.poke()
        self.hint_until = self.mono() + 5
        self._save()
    def view(self, data, at, err):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        u = self.s["unit"]
        base = dict(unit=u, hint=self.mono() < self.hint_until)
        if not data or data["loc"] != self.s["loc"]:         # nothing yet for the chosen place
            self.ids = []
            return dict(base, wait=self.s["loc"], err=err)
        planes = data["planes"]
        self.ids = [p["id"] for p in planes]
        base.update(wait="", err=err, name=data["name"], count=data["count"], n=len(planes),
                    old=self.now() - at > 3 * POLL_S)
        if not planes:
            return dict(base, i=0)
        if self.sel not in self.ids:
            self.sel = None                                  # it has flown out of range: back to the nearest
        i = self.ids.index(self.sel) if self.sel else 0
        p = planes[i]
        self.shown = p["id"]
        return dict(base, i=i + 1, call=p["call"], country=p["country"], alt=alt_text(p["alt"], u), spd=spd_text(p["spd"], u),
                    dist=dist_text(p["dist"], p["brg"], u), track=None if p["track"] is None else int(round(p["track"])) % 360,
                    climb=0 if p["vr"] is None or abs(p["vr"]) < 1.0 else 1 if p["vr"] > 0 else -1)
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err)

def dial(cv, cx, cy, r, track):
    """A compass ring with north marked and an arrow showing where the aircraft is heading."""
    cv.ring(cx, cy, r, 1.2, GRAY4)
    cv.dot(cx, cy - r, 1.4, LABEL2)
    if track is None:
        return
    a = math.radians(track)
    dx, dy = math.sin(a), -math.cos(a)                       # 0 degrees is north, which is up
    tip, tail = (cx + dx * (r - 3), cy + dy * (r - 3)), (cx - dx * (r - 3.5), cy - dy * (r - 3.5))
    wing = r * 0.55
    left = (tip[0] - dx * wing - dy * wing * 0.7, tip[1] - dy * wing + dx * wing * 0.7)
    right = (tip[0] - dx * wing + dy * wing * 0.7, tip[1] - dy * wing - dx * wing * 0.7)
    cv.polyline([tail, tip], 1.6, ACCENT)
    cv.polyline([left, tip, right], 1.6, ACCENT)

def hint_text():
    """The keys, short: the first chord in full, the others as +key ("INS> +U UNIT +C CITY", "INS+1> +2 UNIT +3 CITY")."""
    nxt, unit, city = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
    return "%s> %s UNIT %s CITY" % (nxt, unit[3:] if unit[:4] == "INS+" else unit, city[3:] if city[:4] == "INS+" else city)

def note_of(err):
    return "QUOTA USED UP" if err == "RateLimited" else clip("NO DATA: " + err.upper(), R - L, 7)

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "FLIGHTS", 10, 12, ACCENT, 0.17)
        place = "LOCATING" if s["wait"] == "AUTO" else s["wait"]
        csmooth(cv, place, 32, fit_size(place, R - L, (12, 10, 8)), LABEL)
        csmooth(cv, note_of(s["err"]) if s["err"] else "LOADING", 52, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, hint_text() if s["hint"] else "OPENSKY NETWORK", GRAY1 if s["hint"] else GRAY2)
        return cv
    warn = s["old"] or s["err"]
    header(cv, "FLIGHTS", ACCENT, "OLD" if s["old"] else "%d/%d" % (s["i"], s["count"]) if s["n"] else "",
           SYS_ORANGE if warn else LABEL2)
    over = clip("%d OVER %s" % (s["count"], s["name"]), R - L + 1, 7)
    if not s["n"]:
        csmooth(cv, "CLEAR SKY", 24, 12, LABEL, 0.16)
        csmooth(cv, "NO AIRCRAFT NEAR", 44, 7, LABEL2)
        csmooth(cv, clip(s["name"], R - L, 8, 0.16), 55, 8, ACCENT, 0.16)
        footer(cv, hint_text() if s["hint"] else note_of(s["err"]) if s["err"] else "OPENSKY NETWORK",
               GRAY1 if s["hint"] else SYS_ORANGE if s["err"] else GRAY2)
        return cv
    size = fit_size(s["call"], R - L - 26, (16, 14, 12, 10), 0.17)
    draw_smooth(cv, clip(s["call"], R - L - 26, size, 0.17), L, 13 + (16 - size) // 2, size, LABEL, 0.17)
    dial(cv, R - 9.5, 22.5, 8.5, s["track"])
    rows = (("ALT", s["alt"]), ("SPEED", s["spd"]), ("AWAY", s["dist"]), ("REG", s["country"] or "--"))
    for k, (cap, val) in enumerate(rows):
        y = 34 + k * 10
        draw_smooth(cv, cap, L, y + 1, 7, LABEL2, 0.15)
        room = R - L - smooth_width(cap, 7) - 5
        size = fit_size(val, room, (8, 7), 0.16)
        val = clip(val, room, size, 0.16)
        rsmooth(cv, val, R, y + 8 - size, size, LABEL, 0.16)
        if k == 0 and s["climb"]:                            # climbing or descending: a small triangle before the altitude
            rsmooth(cv, chr(0x25B2) if s["climb"] > 0 else chr(0x25BC), R - smooth_width(val, 8, 0.16) - 3, y, 8, ACCENT, 0.16)
    footer(cv, hint_text() if s["hint"] else note_of(s["err"]) if s["err"] and not s["old"] else over,
           GRAY1 if s["hint"] else SYS_ORANGE if s["err"] and not s["old"] else GRAY2)
    return cv

# An answer in the format OpenSky documents for /states/all (built by hand around London: the service could not be
# reached where this page was written), plus state vectors that test the parser.
SAMPLE = {"time": 1796192200, "states": [
    ["4ca7b5", "RYR82KP ", "Ireland", 1796192199, 1796192199, -0.4611, 51.6903, 3352.8, False, 141.3, 301.2, 9.75,
     None, 3406.14, "4553", False, 0],
    ["400f02", "BAW117  ", "United Kingdom", 1796192198, 1796192199, -0.2104, 51.4702, 1150.62, False, 92.1, 269.8, -4.2,
     None, 1203.96, "2231", False, 0],
    ["3c6753", "DLH9EN  ", "Germany", 1796192190, 1796192197, 0.6123, 51.9304, 11277.6, False, 236.4, 94.5, 0.0,
     None, 11353.8, "1000", False, 0],
    ["a4f2c1", "", "United States", 1796192195, 1796192196, -0.9012, 51.2011, None, False, None, None, None,
     None, 10972.8, None, False, 0],
    ["406a93", "EZY45GX ", "United Kingdom", 1796192199, 1796192199, -0.1823, 51.1512, 0, True, 4.1, 80.0, None,
     None, None, "7000", False, 0],
    ["4b1805", "SWR32M  ", "Switzerland", None, 1796192100, None, None, 10058.4, False, 221.0, 130.0, 0.0,
     None, None, None, False, 0],
    ["48415e", "KLM1009 ", "Kingdom of the Netherlands", 1796192199, 1796192199, 0.3312, 51.3409, 5791.2, False, 180.2,
     365.0, -9.1],
    ["short"], "text", None, 7,
    [None, "NOID", "Nowhere", 0, 0, 0.0, 51.5, 1000.0, False, 100.0, 10.0, 0.0],
    ["abc123", "BAD", "Nowhere", 0, 0, "x", 51.5, 1000.0, False, 100.0, 10.0, 0.0],
    ["abc124", "FAR", "Nowhere", 0, 0, 0.0, 951.5, 1000.0, False, 100.0, 10.0, 0.0]]}
LONDON = (51.51, -0.13)

class FakeClock:
    def __init__(self):
        self.t, self.naps = 1000.0, []
    def mono(self): return self.t
    def sleep(self, secs):
        self.naps.append(secs); self.t += secs

def _app(get=None, find=None, **kw):
    c = FakeClock()
    a = App(persist=False, now=c.mono, mono=c.mono, sleep=c.sleep, get=get, find=find)
    a.s.update(kw)
    a.hint_until = 0
    return a, c

def previews():
    data = dict(parse(SAMPLE, *LONDON), name="LONDON", loc="AUTO")
    a, c = _app()
    one = a.view(data, 1000.0, "")
    b, c = _app(unit="M")
    b.view(data, 1000.0, ""); b.on_key("F9"); b.on_key("F9"); b.hint_until = 0
    two = b.view(data, 1000.0, "")
    e, c = _app(loc="AUCKLAND")
    three = e.view(dict(count=0, planes=[], name="AUCKLAND", loc="AUCKLAND"), 1000.0, "")
    return [("1_nearest.png", one), ("2_metric.png", two), ("3_clear.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    d = parse(SAMPLE, *LONDON)
    check("airborne with a position, nearest first", (d["count"], [p["call"] for p in d["planes"]]),
          (5, ["BAW117", "RYR82KP", "KLM1009", "A4F2C1", "DLH9EN"]))
    p = d["planes"][0]
    check("fields", (p["id"], p["country"], p["alt"], p["spd"], p["track"], p["vr"], round(p["dist"], 1), round(p["brg"])),
          ("400f02", "UNITED KINGDOM", 1150.62, 92.1, 269.8, -4.2, 7.1, 232))
    q = d["planes"][3]
    check("no callsign: its address; no barometer: GPS altitude; no speed or track",
          (q["call"], q["alt"], q["spd"], q["track"]),
          ("A4F2C1", 10972.8, None, None))
    check("a short state vector and a track past 360", (d["planes"][2]["vr"], d["planes"][2]["track"]), (-9.1, 5.0))
    check("only the nearest are kept, all are counted", (len(parse(SAMPLE, *LONDON, keep=2)["planes"]),
                                                         parse(SAMPLE, *LONDON, keep=2)["count"]), (2, 5))
    check("odd answers", [parse(x, 0.0, 0.0) for x in (None, {}, [], {"states": None}, {"time": 1, "states": "x"})],
          [dict(count=0, planes=[])] * 5)
    check("distance and bearing", [(round(a), round(b)) for a, b in (away(0, 0, 1, 0), away(0, 0, 0, 1), away(51.5, 0, 50.5, 0),
                                                                   away(0, 0, 0, -1), away(10, 10, 10, 10))],
          [(111, 0), (111, 90), (111, 180), (111, 270), (0, 0)])
    check("compass", [compass(x) for x in (0, 22, 23, 90, 180, 225, 337, 338, 359.9, 720)],
          ["N", "N", "NE", "E", "S", "SW", "NW", "N", "N", "N"])
    check("box", ([round(v, 2) for v in box(0.0, 10.0)], [round(v, 2) for v in box(60.0, 179.5)], box(89.9, 0.0)[2] <= 90,
                  [round(v, 2) for v in box(-36.85, -179.9)][1]),
          ([-1.0, 9.0, 1.0, 11.0], [59.0, 177.5, 61.0, 180.0], True, -180.0))
    check("url", URL % box(51.51, -0.13),
          "https://opensky-network.org/api/states/all?lamin=50.51&lomin=-1.74&lamax=52.51&lomax=1.48")
    check("units", (alt_text(10668.0, "FT"), alt_text(10668.0, "M"), alt_text(None, "FT"), alt_text(-12.0, "FT"),
                    spd_text(231.5, "FT"), spd_text(231.5, "M"), spd_text(None, "M"),
                    dist_text(7.1, 232, "FT"), dist_text(7.1, 232, "M"), dist_text(64.4, 5, "FT"), dist_text(18.45, 90, "FT")),
          ("35000 FT", "10670 M", "--", "-50 FT", "450 KT", "833 KM/H", "--", "3.8 NM SW", "7.1 KM SW", "35 NM N", "10 NM E"))
    check("retry_after", [retry_after(h) for h in ({"X-Rate-Limit-Retry-After-Seconds": "4321"}, {"Retry-After": "30"},
                                                   {"Retry-After": "999999"}, {"Retry-After": "soon"}, {}, None)],
          [4321, POLL_S, 6 * 3600, 900, 900, 900])
    check("names", (ascii_name("São Paulo"), ascii_name("台北", "TW"), ascii_name(None), ascii_name(" baw117  ", "")),
          ("SAO PAULO", "TW", "LOCAL", "BAW117"))
    check("countries", (land("Kingdom of the Netherlands"), land("Türkiye"), land(None), land(7), d["planes"][2]["country"],
                        all(clip(v, R - L - 23, 7, 0.16) == v for v in LANDS.values())),
          ("NETHERLANDS", "TURKIYE", "", "", "NETHERLANDS", True))
    check("the hint fits", smooth_width(hint_text(), 7) <= R - L + 1, True)
    # the screen
    a, c = _app()
    v = a.view(None, 0.0, "URLError")
    check("nothing fetched yet", (v["wait"], v["err"]), ("AUTO", "URLError"))
    data = dict(d, name="LONDON", loc="AUTO")
    v = a.view(data, 1000.0, "")
    check("the nearest",
          (v["i"], v["n"], v["count"], v["call"], v["alt"], v["spd"], v["dist"], v["track"], v["climb"], v["old"]),
          (1, 5, 5, "BAW117", "3775 FT", "179 KT", "3.8 NM SW", 270, -1, False))
    a.on_key("F9")
    v = a.view(data, 1000.0, "")
    check("F9: the next nearest", (v["i"], v["call"], v["climb"], v["hint"]), (2, "RYR82KP", 1, True))
    a.on_key("F10")
    v = a.view(data, 1000.0, "")
    check("F10: metric", (v["unit"], v["alt"], v["spd"], v["dist"]), ("M", "3350 M", "509 KM/H", "30 KM NW"))
    gone = dict(data, planes=[p for p in data["planes"] if p["call"] != "RYR82KP"])
    turned = dict(data, planes=data["planes"][::-1])
    check("the same aircraft stays chosen when the list changes", a.view(turned, 1000.0, "")["i"], 4)
    check("it has flown away: the nearest again", a.view(gone, 1000.0, "")["i"], 1)
    a.view(data, 1000.0, "")
    for _ in range(5):
        a.on_key("F9")
    check("F9 goes round", a.view(data, 1000.0, "")["i"], 1)
    a.on_key("F9"); a.on_key("F9"); a.on_key("F9")
    q = a.view(data, 1000.0, "")
    check("missing values show as --", (q["call"], q["alt"], q["spd"], q["track"], q["climb"]),
          ("A4F2C1", "10970 M", "--", None, 0))
    c.t += 3 * POLL_S + 1
    v = a.view(data, 1000.0, "RateLimited")
    check("stale data is flagged", (v["old"], v["err"], v["wait"]), (True, "RateLimited", ""))
    a.on_key("F11")
    v = a.view(data, 1000.0, "")
    check("another place waits for its own data", (a.s["loc"], v["wait"], a.sel), ("NEW YORK", "NEW YORK", None))
    a.on_key("F9")
    check("F9 with nothing listed does no harm", a.sel, None)
    v = a.view(dict(count=0, planes=[], name="NEW YORK", loc="NEW YORK"), c.t, "")
    check("an empty sky", (v["wait"], v["n"], v["i"], v["count"]), ("", 0, 0, 0))
    # fetching: the box asked for, the pause between requests, and 429
    asked = []
    def get(url):
        asked.append(url)
        if len(asked) == 2:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {"X-Rate-Limit-Retry-After-Seconds": "1800"}, None)
        if len(asked) == 3:
            raise urllib.error.HTTPError(url, 503, "Unavailable", {}, None)
        return SAMPLE
    b, c = _app(get=get, loc="LONDON")
    r = b._fetch()
    check("a fetch", (r["name"], r["loc"], r["count"], asked[0], c.naps), ("LONDON", "LONDON", 5, URL % box(51.51, -0.13), []))
    def attempt():
        try:
            return b._fetch()["count"]
        except Exception as e:
            return type(e).__name__
    c.t += 5
    check("429 becomes RateLimited, after waiting out the gap", (attempt(), len(asked), c.naps),
          ("RateLimited", 2, [GAP_S - 5]))
    c.t += 1700
    check("told to stay away: nothing is sent", (attempt(), len(asked)), ("RateLimited", 2))
    c.t += 101
    check("afterwards it asks again; another error keeps its name", (attempt(), len(asked)), ("HTTPError", 3))
    c.t += POLL_S
    check("and works again", (attempt(), len(asked), c.naps), (5, 4, [GAP_S - 5]))
    found = []
    def find():
        found.append(1)
        if len(found) == 2:
            raise OSError("offline")
        return "TESTVILLE", 10.0, 20.0
    e, c = _app(get=lambda url: SAMPLE, find=find)
    r = e._fetch()
    check("AUTO: located once and remembered", (r["name"], r["loc"], e.s["geo_lat"], e.s["geo_ts"], len(found)),
          ("TESTVILLE", "AUTO", 10.0, 1000.0, 1))
    c.t += POLL_S; e._fetch()
    check("not located again while fresh", len(found), 1)
    c.t += GEO_MAX_AGE + 1
    check("a failed refresh keeps the old place", (e._fetch()["name"], len(found)), ("TESTVILLE", 2))
    def nowhere():
        raise OSError("offline")
    f, c = _app(get=lambda url: SAMPLE, find=nowhere)
    try:
        f._fetch(); check("never located", "data", "error")
    except OSError:
        pass
    one = previews()[0][1]
    shots = [x[1] for x in previews()] + [v, q, a.view(None, 0.0, ""), a.view(None, 0.0, "RateLimited"), dict(one, hint=True),
                                          dict(one, err="RateLimited"), dict(one, err="URLError", old=True),
                                          dict(one, call="W" * 20, country="W" * 40, alt="-99999 FT", dist="9999 KM NW"),
                                          dict(v, err="RateLimited"), dict(v, hint=True),
                                          dict(a.view(None, 0.0, "X" * 40), hint=True)]
    shots += [dict(one, track=t) for t in range(0, 360, 45)]
    for sn in shots:
        render(sn)
    print("flights sim:", "ok" if ok else "FAILED")
    return ok
