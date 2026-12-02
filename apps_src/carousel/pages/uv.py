"""ROG AZOTH II UV index -- how strong the sun is today.

The UV index right now as a big number with its category in words and colour (LOW, MODERATE, HIGH, VERY HIGH,
EXTREME), today's maximum and the hour it is reached, and the curve of the whole day with a marker at now.
Your location is found once from your internet address (city level only) and remembered; or pick a city.
Keys (only these are swallowed, normal typing is untouched):
  F11 next location (AUTO, then built-in cities)   F12 quit
Weather data by Open-Meteo.com (free, no key; only coordinates are sent), refreshed every 15 minutes.
Location lookup: ipwho.is, with get.geojs.io as the fallback.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar, unicodedata
# uses: net
KEYS = {0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F11", "INS+RIGHT": "F11"}            # used when it runs on its own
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
URL = ("https://api.open-meteo.com/v1/forecast?latitude=%.2f&longitude=%.2f&timezone=auto&timeformat=unixtime"
       "&current=uv_index&hourly=uv_index&daily=uv_index_max&forecast_days=1")
# a whole-number index up to this value, the category, its colour, what to do about it
BANDS = ((2, "LOW", SYS_GREEN, "NO PROTECTION NEEDED"), (5, "MODERATE", SYS_YELLOW, "SUNSCREEN AT MIDDAY"),
         (7, "HIGH", SYS_ORANGE, "SUNSCREEN AND A HAT"), (10, "VERY HIGH", SYS_RED, "AVOID THE MIDDAY SUN"),
         (10 ** 9, "EXTREME", SYS_PURPLE, "STAY IN THE SHADE"))
CHART_W = 115                                  # the curve spans L..R, one pixel for 12.5 minutes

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
    """Open-Meteo JSON -> dict(off, hours=[(time, uv)] in time order, cur, dmax); cur and dmax may be None."""
    off = j.get("utc_offset_seconds")
    off = int(off) if _real(off) else 0
    h = j.get("hourly") if isinstance(j.get("hourly"), dict) else {}
    hours = []
    for t, v in zip(h.get("time") or [], h.get("uv_index") or []):
        if _real(v):
            try:
                hours.append((stamp(t, off), max(0.0, float(v))))
            except (ValueError, TypeError, OverflowError):
                pass
    c = j.get("current") if isinstance(j.get("current"), dict) else {}
    cur = max(0.0, float(c["uv_index"])) if _real(c.get("uv_index")) else None
    d = j.get("daily") if isinstance(j.get("daily"), dict) else {}
    dm = (d.get("uv_index_max") or [None])[0]
    if not hours and cur is None:
        raise ValueError("no UV index in the answer")
    return dict(off=off, hours=sorted(hours), cur=cur, dmax=float(dm) if _real(dm) else None)

def category(uv):
    """Index of the band of a UV value; the bands are defined on the rounded index (2.5 counts as 3)."""
    n = int(uv + 0.5)
    return next(i for i, b in enumerate(BANDS) if n <= b[0])

def at_time(hours, now):
    """The curve read at `now` (straight between the hours), or None outside it."""
    for (t0, v0), (t1, v1) in zip(hours, hours[1:]):
        if t0 <= now <= t1 and t1 > t0:
            return v0 + (v1 - v0) * (now - t0) / float(t1 - t0)
    if hours and hours[-1][0] <= now < hours[-1][0] + 3600:
        return hours[-1][1]
    return None

def summary(d, now):
    """What the page shows for parsed data at a moment: the value now, the day's peak and when, the curve."""
    hours, off = d["hours"], d["off"]
    uv = at_time(hours, now)
    if uv is None:                             # the day in the answer is over (or has not begun): no curve to trust
        uv = d["cur"] if d["cur"] is not None and not hours else None
    peak, peak_at = d["dmax"], ""
    if hours:
        t, v = max(hours, key=lambda x: (x[1], -x[0]))
        peak = v if peak is None else max(peak, v)
        if v > 0:
            peak_at = time.strftime("%H:%M", time.gmtime(t + off))
    span = float(hours[-1][0] - hours[0][0]) if len(hours) > 1 else 0.0
    pts = [(int(round((t - hours[0][0]) / span * (CHART_W - 1))), int(round(v * 10))) for t, v in hours] if span else []
    nowx = int(round((now - hours[0][0]) / span * (CHART_W - 1))) if span and hours[0][0] <= now <= hours[-1][0] else -1
    ticks = []
    for t, _ in hours:                         # labels at 06, 12 and 18 local time
        hh = (t + off) // 3600 % 24
        if span and hh in (6, 12, 18) and (t + off) % 3600 == 0:
            ticks.append((int(round((t - hours[0][0]) / span * (CHART_W - 1))), "%02d" % hh))
    return dict(uv=None if uv is None else int(round(uv * 10)), peak=None if peak is None else int(round(peak * 10)),
                peak_at=peak_at, pts=pts, nowx=nowx, ticks=ticks)

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic):
        self.persist, self.now, self.mono = persist, now, mono
        d = {"loc": "AUTO", "geo_name": "", "geo_lat": 0.0, "geo_lon": 0.0, "geo_ts": 0.0}
        self.s = load_settings(d) if persist else d
        if self.s["loc"] not in LOCS: self.s["loc"] = "AUTO"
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
        if key == "F11":
            self.s["loc"] = LOCS[(LOCS.index(self.s["loc"]) + 1) % len(LOCS)]
            self.poller.poke()
            self._save()
        self.hint_until = self.mono() + 5
    def view(self, data, at, err, now, mono=0.0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        base = dict(hint=mono < self.hint_until)
        if not data or data.get("loc") != self.s["loc"]:
            return dict(base, wait=self.s["loc"], err=err)
        return dict(base, wait="", err=err, name=data["name"], old=int((now - at) // 60) if now - at > 3 * POLL_S else 0,
                    **summary(data, now))
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err, self.now(), self.mono())

ACCENT = SYS_YELLOW
PLOT_Y, PLOT_H = 44, 21                        # the curve stands on y = PLOT_Y + PLOT_H

def short(name, room, size=8, weight=0.14):
    """The name cut to fit `room` pixels."""
    while name and smooth_width(name, size, weight) > room:
        name = name[:-1].rstrip()
    return name

def index_text(tenths):
    """A UV value as people say it: a whole number."""
    return str(int(tenths / 10.0 + 0.5))

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "UV INDEX", 10, 12, ACCENT, 0.17)
        place = "LOCATING" if s["wait"] == "AUTO" else s["wait"]
        csmooth(cv, place, 32, fit_size(place, R - L, (12, 10, 8)), LABEL)
        if s["err"]:
            csmooth(cv, "OFFLINE", 50, 8, SYS_ORANGE, 0.17)
            csmooth(cv, short(s["err"].upper(), R - L, 7, 0.15), 62, 7, GRAY1)
        else:
            csmooth(cv, "LOADING", 52, 8, LABEL2)
        footer(cv, ins_label("F11", INS_KEYS) + " CITY" if s["hint"] else "OPEN-METEO.COM", GRAY1 if s["hint"] else GRAY2)
        return cv
    header(cv, "UV", ACCENT, short(s["name"], R - L - 22))
    band = BANDS[category(s["uv"] / 10.0)] if s["uv"] is not None else None
    num = index_text(s["uv"]) if band else "--"
    draw_smooth(cv, num, L, 14, 24, band[2] if band else GRAY2, 0.16)
    x = L + smooth_width(num, 24, 0.16) + 7
    word = band[1] if band else "NO DATA NOW"
    draw_smooth(cv, word, x, 15, fit_size(word, R - x + 1, (11, 10, 9, 8, 7), 0.17), band[2] if band else LABEL2, 0.17)
    if s["peak"] is not None:
        peak = "MAX " + index_text(s["peak"])
        tails = (" AT " + s["peak_at"], " " + s["peak_at"], "") if s["peak_at"] else (" TODAY", "")
        peak += next(t for t in tails if smooth_width(peak + t, 7, 0.15) <= R - x + 1 or not t)
        draw_smooth(cv, peak, x, 30, 7, LABEL2, 0.15)
    base = PLOT_Y + PLOT_H
    cv.rect(L, base, CHART_W, 1, GRAY5)
    if len(s["pts"]) > 1:
        top = max(30, max(v for _, v in s["pts"]))         # at least 0..3, so that a winter day stays a low curve
        ys, (px, pv) = {}, s["pts"][0]
        for qx, qv in s["pts"][1:]:                        # the value under every pixel column
            for xx in range(px, qx + 1):
                ys[xx] = pv + (qv - pv) * (xx - px) / float(max(1, qx - px))
            px, pv = qx, qv
        for xx, v in ys.items():                           # filled in the colour of each moment's category
            hgt = int(round(PLOT_H * v / float(top)))
            if hgt > 0:
                cv.rect(L + xx, base - hgt, 1, hgt, tuple(c * 2 // 5 for c in BANDS[category(v / 10.0)][2]))
        cv.polyline([(L + xx + 0.5, base - PLOT_H * ys[xx] / float(top)) for xx in sorted(ys)[::3] + [max(ys)]],
                    1.3, LABEL2)
        if s["nowx"] in ys:
            ny = base - PLOT_H * ys[s["nowx"]] / float(top)
            for yy in range(PLOT_Y - 2, base, 2):
                cv.pset(L + s["nowx"], yy, GRAY1)
            cv.dot(L + s["nowx"] + 0.5, ny, 3.0, BLACK)
            cv.dot(L + s["nowx"] + 0.5, ny, 2.0, LABEL)
    for xx, label in s["ticks"]:
        csmooth(cv, label, base + 3, 7, GRAY2, 0.15, L + xx)
    if s["hint"]:
        footer(cv, ins_label("F11", INS_KEYS) + " CITY")
    elif s["old"]:
        footer(cv, age_text(s["old"]), SYS_ORANGE)
    elif band:
        footer(cv, band[3], GRAY1)
    return cv

def sample(day0, off, uv, cur=None):
    """An answer in Open-Meteo's shape for one local day starting at day0 (seconds since 1970, local midnight)."""
    return {"utc_offset_seconds": off, "current": {"time": day0, "interval": 900, "uv_index": cur},
            "hourly": {"time": [day0 + i * 3600 for i in range(len(uv))], "uv_index": list(uv)},
            "daily": {"time": [day0], "uv_index_max": [max(uv)]}}

DAY0 = 1796169600                              # 2026-12-02 00:00 UTC
SUMMER = (0, 0, 0, 0, 0, 0.1, 0.6, 1.5, 2.9, 4.6, 6.3, 7.6, 8.3, 8.2, 7.3, 5.9, 4.2, 2.6, 1.2, 0.3, 0, 0, 0, 0)
TROPIC = (0, 0, 0, 0, 0, 0, 0.4, 1.9, 4.6, 7.8, 10.4, 12.1, 12.6, 11.5, 9.0, 6.1, 3.2, 1.0, 0.1, 0, 0, 0, 0, 0)
WINTER = (0, 0, 0, 0, 0, 0, 0, 0, 0.05, 0.3, 0.6, 0.85, 0.9, 0.7, 0.4, 0.1, 0, 0, 0, 0, 0, 0, 0, 0)
# the start of one real answer as saved (London in December, ISO local times, a 24-hour window from 06:00)
REAL = {"utc_offset_seconds": 0, "current": {"time": "2026-12-02T06:15", "interval": 900, "uv_index": 0.0},
        "hourly": {"time": ["2026-12-02T%02d:00" % h for h in range(6, 13)], "uv_index": [0.0, 0.0, 0.0, 0.0, 0.0, 0.15, 0.0]},
        "daily": {"time": ["2026-12-02"], "uv_index_max": [0.15]}}

def _app(**kw):
    a = App(persist=False, now=lambda: 1000.0, mono=lambda: 1000.0)
    a.s.update(kw)
    a.hint_until = 0
    return a

def _data(uv, off=0, name="LONDON", loc="AUTO"):
    return dict(parse(sample(DAY0 - off, off, uv)), name=name, loc=loc)

def previews():
    t = DAY0 + 10 * 3600 + 20 * 60                         # 10:20 local in each place
    one = _app(loc="SYDNEY").view(_data(SUMMER, 39600, "SYDNEY", "SYDNEY"), t - 39600, "", t - 39600)
    two = _app(loc="SINGAPORE").view(_data(TROPIC, 28800, "SINGAPORE", "SINGAPORE"), t - 28800 + 9000, "", t - 28800 + 9000)
    three = _app().view(_data(WINTER), t, "", t + 5 * 3600 + 1800)
    return [("1_high.png", one), ("2_extreme.png", two), ("3_winter_old.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("categories", [BANDS[category(v)][1] for v in (0, 2.4, 2.5, 5.4, 5.5, 7.4, 7.5, 10.4, 10.5, 14)],
          ["LOW", "LOW", "MODERATE", "MODERATE", "HIGH", "HIGH", "VERY HIGH", "VERY HIGH", "EXTREME", "EXTREME"])
    d = parse(sample(DAY0 - 39600, 39600, SUMMER, 6.5))
    check("parsed", (d["off"], len(d["hours"]), d["hours"][12], d["cur"], d["dmax"]),
          (39600, 24, (DAY0 - 39600 + 12 * 3600, 8.3), 6.5, 8.3))
    v = summary(d, DAY0 - 39600 + 10 * 3600 + 1200)
    check("10:20: a third of the way from 6.3 to 7.6", (v["uv"], BANDS[category(v["uv"] / 10.0)][1]), (67, "HIGH"))
    check("the peak and its local hour", (v["peak"], v["peak_at"]), (83, "12:00"))
    check("the now marker and the ticks", (v["nowx"], v["ticks"], v["pts"][0], v["pts"][-1], len(v["pts"])),
          (51, [(30, "06"), (59, "12"), (89, "18")], (0, 0), (114, 0), 24))
    check("before dawn", summary(d, DAY0 - 39600 + 3 * 3600)["uv"], 0)
    v = summary(d, DAY0 - 39600 + 30 * 3600)
    check("after the day in the answer: no value, no marker, the curve stays", (v["uv"], v["nowx"], len(v["pts"])),
          (None, -1, 24))
    r = parse(REAL)
    v = summary(r, 1796192100 + 300)
    check("a real answer with ISO times", (r["hours"][0], r["cur"], r["dmax"], v["uv"], v["peak"], v["peak_at"]),
          ((1796191200, 0.0), 0.0, 0.15, 0, 2, "11:00"))
    check("zero as people read it", (index_text(v["peak"]), index_text(67), index_text(125), index_text(24)),
          ("0", "7", "13", "2"))
    check("a dark day has no hour of maximum", summary(parse(sample(DAY0, 0, (0,) * 24)), DAY0 + 5000)["peak_at"], "")
    odd = parse({"current": {"uv_index": 3.4}, "hourly": {"time": [DAY0, "junk"], "uv_index": [None, 2]}, "daily": None})
    v = summary(odd, DAY0)
    check("only the current value", (odd["hours"], v["uv"], v["peak"], v["pts"], v["nowx"]), ([], 34, None, [], -1))
    for bad in ({}, {"hourly": {"time": [DAY0], "uv_index": [None]}}, {"current": [], "hourly": None}):
        try:
            parse(bad); check("nothing usable is an error", "no error", "ValueError")
        except ValueError:
            pass
    a = _app()
    w = a.view(None, 0.0, "URLError", 1000.0)
    check("nothing fetched yet", (w["wait"], w["err"]), ("AUTO", "URLError"))
    data = _data(SUMMER)
    old = a.view(data, DAY0, "TimeoutError", DAY0 + 4 * POLL_S)
    check("stale data is flagged", (old["old"], age_text(old["old"]), a.view(data, DAY0, "", DAY0 + POLL_S)["old"]),
          (60, "UPDATED 1H AGO", 0))
    check("the same minute gives the same picture", a.view(data, DAY0, "", DAY0 + 36000), a.view(data, DAY0, "", DAY0 + 36030))
    a.on_key("F9")
    check("a key that is not ours changes nothing", a.s["loc"], "AUTO")
    a.on_key("F11")
    check("another place waits for its own data", (a.s["loc"], a.view(data, DAY0, "", DAY0)["wait"]), ("NEW YORK", "NEW YORK"))
    check("url", URL % (51.512, -0.127), URL.replace("%.2f&longitude=%.2f", "51.51&longitude=-0.13"))
    b = _app()
    shots = [x[1] for x in previews()] + [w, old, dict(old, hint=True), a.view(None, 0.0, "", 0.0),
                                           b.view(dict(odd, name="X", loc="AUTO"), DAY0, "", DAY0),
                                           b.view(data, DAY0, "", DAY0 + 30 * 3600),
                                           b.view(_data((0,) * 24), DAY0, "", DAY0 + 40000)]
    for sn in shots:
        render(sn)
    print("uv sim:", "ok" if ok else "FAILED")
    return ok
