"""ROG AZOTH II ISS tracker -- where the International Space Station is right now.

A small world map with the station as a dot, the path it flew in the last ten minutes and the path of the next
three quarters of an hour; below it latitude and longitude, whether it is over land or ocean, altitude and speed.
The top line says whether the station is in sunlight or in the Earth's shadow.
Keys (only these are swallowed, normal typing is untouched):
  F9 kilometres / miles   F12 quit
Position from wheretheiss.at (free, no key; nothing about you is sent), read every 20 seconds. The path is worked
out on the PC from the station's orbit (a circle tilted 51.6 degrees, one round in about 93 minutes), so it is a
good sketch, not a prediction to the kilometre. Coastlines: Natural Earth (public domain), 3 degrees per pixel.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, math, unicodedata
# uses: net
KEYS = {0x78: "F9"}
REPEAT = ()
URL = "https://api.wheretheiss.at/v1/satellites/25544"
POLL_S, STALE_S = 20, 120
INCLINATION, PERIOD, SIDEREAL = math.radians(51.64), 5570.0, 86164.1      # the orbit; seconds per round; per Earth turn
TRAIL_MIN, PATH_MIN, STEP_MIN = 10, 46, 2      # minutes of path behind and ahead, and between its points
MILE = 1.609344
# land mask, equirectangular: MAP_W x MAP_H pixels, longitude -180..180, latitude MAP_N..MAP_S, one bit per pixel,
# rows from the north, packed, zlib, base64 (from Natural Earth 1:110m land)
MAP_W, MAP_H, MAP_N, MAP_S = 115, 42, 78.0, -60.0
MAP = ("eNp1kT1KxFAUhU8SmBdEyFjZBF/AwnZKi4FxKQNuYHaQiNazCTfgBsSghY2gK9A3tYIZLRKYmOt5942ghY+Q5Lvn/pybAHlmxcVIkz4BYF6f"
       "bA+M9qRbwL4PL3cDjNsXkU3LW17mkehpSpFLE6FVGjKRlSswVXpGUYoFTm88jdhV2g4Hoa4CSvkCQp0fKTJHpkiN8RqmXZLeSPSGaFU+iqxJiXQM"
       "nVP7mBNnwlDH0mGiYr3t6uDF1Cdciy8Be4AzNmudCOQX4B6DnSlFzqe2Z/e3ikY91ZPpieJhTcN9HKVK6L2IoqqUrCM6HAcy7F52SBYhlaN95GgZ"
       "UrkerxhqL5EGtgHGOyrOehricxdBrFA+sN9VEBtkn7QZvBv+n4HrhzXBoOV0G0RbI2p8AxUNX6dQT8F6OFlI3RLqwo+stpTqnu5HjPVz4feJ/hDG"
       "+Od8Aw72wHM=")
_cache = {}

def land_bits():
    """The mask as bytes, unpacked once."""
    if "bits" not in _cache:
        try:
            _cache["bits"] = zlib.decompress(base64.b64decode(MAP))
        except Exception:
            _cache["bits"] = b""
    return _cache["bits"]

def is_land(x, y):
    i, bits = y * MAP_W + x, land_bits()
    return 0 <= x < MAP_W and 0 <= y < MAP_H and (i >> 3) < len(bits) and bool(bits[i >> 3] & (0x80 >> (i & 7)))

def to_xy(lat, lon):
    """Map pixel of a place (clamped to the map: the station never leaves latitudes 52 N..52 S anyway)."""
    x = int((lon + 180.0) % 360.0 * MAP_W / 360.0)
    y = int((MAP_N - lat) * MAP_H / (MAP_N - MAP_S))
    return max(0, min(MAP_W - 1, x)), max(0, min(MAP_H - 1, y))

def _real(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v

def parse(j):
    """wheretheiss.at JSON -> dict(lat, lon, alt km, vel km/h, vis, ts); alt, vel and ts may be None, vis empty."""
    lat, lon = j.get("latitude"), j.get("longitude")
    if not (_real(lat) and _real(lon) and -90 <= lat <= 90 and -360 <= lon <= 360):
        raise ValueError("no position in the answer")
    vis = unicodedata.normalize("NFKD", j.get("visibility") if isinstance(j.get("visibility"), str) else "")
    vis = "".join(ch for ch in vis if ch.isascii() and (ch.isalpha() or ch == " ")).strip().lower()
    alt, vel = j.get("altitude"), j.get("velocity")
    if j.get("units") == "miles":                          # we never ask for miles, but an answer may say so
        alt, vel = (alt * MILE if _real(alt) else alt), (vel * MILE if _real(vel) else vel)
    ts = j.get("timestamp")
    return dict(lat=float(lat), lon=(float(lon) + 180.0) % 360.0 - 180.0, alt=float(alt) if _real(alt) else None,
                vel=float(vel) if _real(vel) else None, vis=vis, ts=float(ts) if _real(ts) else None)

def heading(prev, cur):
    """Is the station flying north (True) or south (False)? Told from two fixes; None when there is only one."""
    if not prev:
        return None
    dt = (cur.get("ts") or 0) - (prev.get("ts") or 0)
    if 0 < dt < 900 and abs(cur["lat"] - prev["lat"]) > 0.005:
        return cur["lat"] > prev["lat"]
    return prev.get("asc")                                 # at the turning point, or odd clocks: keep what was known

def along(lat, lon, north, secs):
    """(lat, lon) `secs` seconds later (or earlier, if negative) on a circular orbit over the turning Earth."""
    s = max(-1.0, min(1.0, math.sin(math.radians(lat)) / math.sin(INCLINATION)))
    u = math.asin(s) if north else math.pi - math.asin(s)      # angle flown since crossing the equator northwards
    u2 = u + 2.0 * math.pi * secs / PERIOD
    def east(a):                                               # longitude on the orbit, from that crossing
        return math.atan2(math.cos(INCLINATION) * math.sin(a), math.cos(a))
    lon2 = lon + math.degrees(east(u2) - east(u)) - 360.0 * secs / SIDEREAL
    return math.degrees(math.asin(math.sin(INCLINATION) * math.sin(u2))), (lon2 + 180.0) % 360.0 - 180.0

def track(lat, lon, north, minutes_from, minutes_to):
    """Map pixels along the orbit between two offsets in minutes, without repeats and without the fix itself."""
    here, out = to_xy(lat, lon), []
    for m in range(minutes_from, minutes_to + 1, STEP_MIN):
        p = to_xy(*along(lat, lon, north, m * 60.0))
        if m and p != here and p not in out:
            out.append(p)
    return out

def coord(v, pos, neg):
    return "%.1f\u00b0%s" % (abs(v), pos if v >= 0 else neg)

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic):
        self.persist, self.now, self.mono = persist, now, mono
        d = {"unit": "KM"}
        self.s = load_settings(d) if persist else d
        if self.s["unit"] not in ("KM", "MI"): self.s["unit"] = "KM"
        self.last = None
        self.poller = Poller(self._fetch, POLL_S)
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def _fetch(self):
        d = parse(http_json(URL))
        if d["ts"] is None:
            d["ts"] = time.time()
        d["asc"] = heading(self.last, d)
        self.last = d
        return d
    def on_key(self, key):
        if key == "F9":
            self.s["unit"] = "MI" if self.s["unit"] == "KM" else "KM"
            if self.persist:
                save_settings(self.s)
        self.hint_until = self.mono() + 5
    def view(self, d, at, err, now, mono=0.0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        u = self.s["unit"]
        base = dict(unit=u, hint=mono < self.hint_until)
        if not d:
            return dict(base, wait=True, err=err)
        k = MILE if u == "MI" else 1.0
        x, y = to_xy(d["lat"], d["lon"])
        known = d.get("asc") is not None
        return dict(base, wait=False, err=err, lat=coord(d["lat"], "N", "S"), lon=coord(d["lon"], "E", "W"), x=x, y=y,
                    alt=None if d["alt"] is None else int(round(d["alt"] / k)),
                    vel=None if d["vel"] is None else int(round(d["vel"] / k / 10.0)) * 10, vis=d["vis"],
                    over="LAND" if is_land(x, y) else "OCEAN",
                    trail=track(d["lat"], d["lon"], d["asc"], -TRAIL_MIN, 0) if known else [],
                    path=track(d["lat"], d["lon"], d["asc"], 0, PATH_MIN) if known else [],
                    old=max(1, int((now - at) // 60)) if now - at > STALE_S else 0)
    def snapshot(self):
        d, at, err, _ = self.poller.get()
        return self.view(d, at, err, self.now(), self.mono())

ACCENT, LAND = SYS_MINT, (46, 54, 60)
MAP_X, MAP_Y = L, 12                           # the map's top left corner on the screen
SKY = {"daylight": ("IN SUNLIGHT", SYS_YELLOW), "eclipsed": ("IN SHADOW", LABEL2), "visible": ("VISIBLE", SYS_YELLOW)}

def age_text(minutes):
    if minutes < 60: return "UPDATED %dM AGO" % minutes
    if minutes < 2880: return "UPDATED %dH AGO" % (minutes // 60)
    return "UPDATED %dD AGO" % (minutes // 1440)

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "ISS", 10, 14, ACCENT, 0.17)
        csmooth(cv, "SPACE STATION", 32, 8, LABEL, 0.15)
        if s["err"]:
            csmooth(cv, "OFFLINE", 48, 8, SYS_ORANGE, 0.17)
            csmooth(cv, s["err"].upper()[:20], 60, 7, GRAY1)
        else:
            csmooth(cv, "LOADING", 50, 8, LABEL2)
        footer(cv, "WHERETHEISS.AT", GRAY2)
        return cv
    sky, colour = SKY.get(s["vis"], (s["vis"].upper()[:12], LABEL2))
    header(cv, "ISS", ACCENT, sky, colour)
    for y in range(MAP_H):
        for x in range(MAP_W):
            if is_land(x, y):
                cv.pset(MAP_X + x, MAP_Y + y, LAND)
    for x, y in s["trail"]:
        cv.blend(MAP_X + x, MAP_Y + y, GRAY1, 0.8)
    for x, y in s["path"]:
        cv.blend(MAP_X + x, MAP_Y + y, ACCENT, 0.85)
    dot = GRAY1 if s["old"] else ACCENT        # a position minutes old is no longer where the station is
    cv.dot(MAP_X + s["x"] + 0.5, MAP_Y + s["y"] + 0.5, 3.6, BLACK)
    cv.dot(MAP_X + s["x"] + 0.5, MAP_Y + s["y"] + 0.5, 2.5, dot)
    draw_smooth(cv, s["lat"] + " " + s["lon"], L, 57, 7, LABEL, 0.17)
    rsmooth(cv, s["over"], R, 57, 7, ACCENT if s["over"] == "LAND" else LABEL2, 0.15)
    unit = "MI" if s["unit"] == "MI" else "KM"
    draw_smooth(cv, "\u25b2 " + ("--" if s["alt"] is None else str(s["alt"])) + " " + unit, L, 67, 7, LABEL2, 0.15)
    if s["vel"] is not None:
        rsmooth(cv, "%d %s" % (s["vel"], "MPH" if unit == "MI" else "KM/H"), R, 67, 7, LABEL2, 0.15)
    if s["hint"]:
        footer(cv, ins_label("F9") + " KM / MILES")
    elif s["old"]:
        footer(cv, age_text(s["old"]), SYS_ORANGE)
    return cv

# one real answer
SAMPLE = {"name": "iss", "id": 25544, "latitude": 11.413804206659, "longitude": -166.12673639273,
          "altitude": 416.58461075743, "velocity": 27590.318059711, "visibility": "eclipsed", "footprint": 4490.0465164422,
          "timestamp": 1796192202, "daynum": 2461376.7615972, "solar_lat": -21.958044747278,
          "solar_lon": 83.14846912943, "units": "kilometers"}

def _app(**kw):
    a = App(persist=False, now=lambda: 1000.0, mono=lambda: 1000.0)
    a.s.update(kw)
    a.hint_until = 0
    return a

def _fix(lat, lon, north, vis="daylight", alt=418.2, vel=27571.0):
    return dict(lat=lat, lon=lon, alt=alt, vel=vel, vis=vis, ts=1000.0, asc=north)

def previews():
    one = _app().view(dict(parse(SAMPLE), asc=True), 1000.0, "", 1000.0)
    two = _app(unit="MI").view(_fix(47.3, 8.5, False), 1000.0, "", 1010.0)
    three = _app().view(_fix(-33.9, -58.4, True, "eclipsed"), 1000.0, "URLError", 1000.0 + 260)
    return [("1_pacific.png", one), ("2_europe_miles.png", two), ("3_old.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    d = parse(SAMPLE)
    check("a real answer", (round(d["lat"], 3), round(d["lon"], 3), round(d["alt"]), round(d["vel"]), d["vis"], d["ts"]),
          (11.414, -166.127, 417, 27590, "eclipsed", 1796192202.0))
    m = parse({"latitude": 0, "longitude": 190.0, "altitude": 260.0, "velocity": "fast", "units": "miles", "visibility": 5})
    check("odd fields", (m["lon"], round(m["alt"], 1), m["vel"], m["vis"], m["ts"]), (-170.0, 418.4, None, "", None))
    for bad in ({}, {"latitude": "x", "longitude": 3}, {"latitude": 95, "longitude": 3}, {"latitude": None}):
        try:
            parse(bad); check("no position is an error", "no error", "ValueError")
        except ValueError:
            pass
    # the mask: a few places everybody knows
    check("mask size", len(land_bits()), (MAP_W * MAP_H + 7) // 8)
    spots = (("Sahara", 23, 10), ("Amazon", -5, -62), ("Siberia", 60, 100), ("Australia", -25, 134), ("Kansas", 38, -98),
             ("mid Pacific", 0, -150), ("mid Atlantic", 30, -40), ("Indian Ocean", -30, 80), ("Southern Ocean", -55, 0))
    check("land and ocean", [is_land(*to_xy(la, lo)) for _, la, lo in spots], [True] * 5 + [False] * 4)
    check("map corners", (to_xy(78, -180), to_xy(-60, 179.9), to_xy(90, 180), to_xy(-90, 540), to_xy(0, 0)),
          ((0, 0), (114, 41), (0, 0), (0, 41), (57, 23)))
    # the orbit
    lat, lon = along(0.0, 0.0, True, PERIOD / 4.0)
    check("a quarter round after the equator: the northern turning point", (round(lat, 2), round(lon, 1)), (51.64, 84.2))
    lat, lon = along(11.4, -166.1, True, PERIOD)
    check("one round later: the same latitude, 23 degrees further west", (round(lat, 2), round(lon, 1)), (11.4, 170.6))
    lat, lon = along(11.4, -166.1, False, 600.0)
    check("flying south for ten minutes", (lat < -15, -150 < lon < -130), (True, True))
    back = along(*along(30.0, 20.0, True, 300.0), True, -300.0)
    check("there and back", (round(back[0], 4), round(back[1], 4)), (30.0, 20.0))
    check("never beyond the turning latitude",
          max(abs(along(51.0, 0.0, True, t)[0]) for t in range(0, 6000, 60)) <= 51.65, True)
    check("heading from two fixes", [heading(p, c) for p, c in (
        (None, dict(lat=1.0, ts=20.0)), (dict(lat=1.0, ts=0.0), dict(lat=2.0, ts=20.0)),
        (dict(lat=1.0, ts=0.0), dict(lat=0.2, ts=20.0)), (dict(lat=51.6, ts=0.0, asc=True), dict(lat=51.6, ts=20.0)),
        (dict(lat=1.0, ts=0.0, asc=False), dict(lat=9.0, ts=5000.0)))], [None, True, False, True, False])
    tr, pa = track(11.4, -166.1, True, -TRAIL_MIN, 0), track(11.4, -166.1, True, 0, PATH_MIN)
    here = to_xy(11.4, -166.1)
    check("the path leads east and north, the trail lies behind",
          (pa[0][0] > here[0], pa[0][1] <= here[1], tr[-1][0] <= here[0], here in tr + pa, len(pa) > 15, len(tr) >= 3),
          (True, True, True, False, True, True))
    check("every point is on the map", all(0 <= x < MAP_W and 0 <= y < MAP_H for x, y in tr + pa), True)
    check("coordinates", (coord(11.41, "N", "S"), coord(-166.13, "E", "W"), coord(-0.04, "N", "S")),
          ("11.4\u00b0N", "166.1\u00b0W", "0.0\u00b0S"))
    a = _app()
    w = a.view(None, 0.0, "URLError", 1000.0)
    check("nothing fetched yet", (w["wait"], w["err"]), (True, "URLError"))
    v = a.view(dict(d, asc=None), 1000.0, "", 1000.0)
    check("the first fix: a dot, no path yet",
          (v["lat"], v["lon"], v["alt"], v["vel"], v["over"], v["path"], v["trail"], v["old"]),
          ("11.4\u00b0N", "166.1\u00b0W", 417, 27590, "OCEAN", [], [], 0))
    v = a.view(dict(d, asc=True), 1000.0, "", 1000.0 + STALE_S)
    check("with a heading: the path", (len(v["path"]) > 15, v["old"]), (True, 0))
    a.on_key("F9")
    v = a.view(dict(d, asc=True), 1000.0, "", 1000.0)
    check("F9: miles", (v["unit"], v["alt"], v["vel"]), ("MI", 259, 17140))
    a.on_key("F10"); a.on_key("F9")
    check("and back; other keys do nothing", a.s["unit"], "KM")
    old = a.view(dict(d, asc=True), 1000.0, "TimeoutError", 1000.0 + STALE_S + 1)
    check("stale after two minutes", (old["old"], age_text(old["old"]), age_text(75)), (2, "UPDATED 2M AGO", "UPDATED 1H AGO"))
    b = _app()
    b.last = None
    got = []
    for fix in ({"latitude": 10.0, "longitude": 5.0, "timestamp": 100}, {"latitude": 11.0, "longitude": 6.0, "timestamp": 120}):
        f = parse(fix); f["asc"] = heading(b.last, f); b.last = f; got.append(f["asc"])     # what _fetch does
    check("the second fix gives the heading", got, [None, True])
    shots = [x[1] for x in previews()] + [w, v, old, dict(old, hint=True), a.view(None, 0.0, "", 0.0),
                                           a.view(dict(m, asc=False), 1000.0, "", 1000.0),
                                           a.view(_fix(51.6, 179.9, True, "a very odd visibility word"), 1000.0, "", 1000.0),
                                           a.view(_fix(-51.6, -180.0, False, "", None, None), 1000.0, "", 1000.0)]
    for sn in shots:
        render(sn)
    print("iss sim:", "ok" if ok else "FAILED")
    return ok
