"""ROG AZOTH II Pegel (German river water levels).

The water level of one to four German river gauges, drawn as a gauge staff standing in the water: the river on the
screen rises and falls with the real one. Shows the value, the change over 24 hours, the mean high water mark when the
station publishes one, and the last three days as a curve.
Data: PEGELONLINE, the gauge service of the German Federal Waterways and Shipping Administration (WSV), REST API v2,
no key or account. These are unchecked raw readings, not a flood warning: for warnings use the official flood portals.
Keys: hold INS (only INS chords are taken, normal typing is untouched; F12 is not taken):
  INS staff / curve   INS+RIGHT next station   INS+LEFT previous station   INS+ESC quit
  Ctrl+Alt+Q or the store's stop button quit too.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, urllib.error, urllib.parse
# uses: net, viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}       # chord-only names: the keyboard has no F13-F15, no real key is taken
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F14", "INS+LEFT": "F15"}

API = "https://www.pegelonline.wsv.de/webservices/rest-api/v2/stations/"
DEFAULTS = {"stations": ["K\u00d6LN"], "every": 15}
MAX_STATIONS = 4
OLD_S = 3 * 3600                                      # a reading older than this is marked OLD
DAYS_BACK = 3
POINTS = 72                                           # points of the curve

# ---------------------------------------------------------------- data
def names_of(value):
    """The store's list of stations, cleaned; the default when nothing usable is left."""
    out = []
    for s in value if isinstance(value, list) else []:
        s = " ".join(str(s).split()).upper()[:40]
        if s and "/" not in s and s not in out:
            out.append(s)
    return out[:MAX_STATIONS] or list(DEFAULTS["stations"])

class NoLevel(ValueError):
    """The station answers but has no water level to show."""

def latin(s):
    """A German name in the letters the screen can draw."""
    for a, b in (("\u00c4", "AE"), ("\u00d6", "OE"), ("\u00dc", "UE"), ("\u1e9e", "SS"), ("-", "-")):
        s = s.upper().replace(a, b)
    return "".join(c for c in s if c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -+.()/'")[:40]

def url_info(name):
    return API + urllib.parse.quote(name, safe="") + \
        ".json?includeTimeseries=true&includeCurrentMeasurement=true&includeCharacteristicValues=true"

def url_history(name):
    return API + urllib.parse.quote(name, safe="") + "/W/measurements.json?start=P%dD" % DAYS_BACK

def stamp(s):
    """"2026-01-02T14:30:00+01:00" -> seconds since 1970, or None."""
    try:
        d = datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d.timestamp() if d.tzinfo else None
    except (ValueError, OverflowError, OSError):
        return None

def number(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and -1e6 < v < 1e6 else None

def tendency(points, at, value, unit, change):
    """Which way the water is going now (-1, 0, 1). The service sends no trend: compare with the reading of about two
    hours ago (a tidal gauge can be falling although it is higher than yesterday); without one, the 24 h change."""
    before = [p[1] for p in points if at - 4 * 3600 <= p[0] <= at - 2 * 3600]
    if before:
        change = value - before[-1]
    if change is None or abs(change) < (0.9 if unit == "cm" else 0.009):
        return 0
    return 1 if change > 0 else -1

def parse(info, history):
    """The two answers of the API -> plain data. NoLevel when the station has no water level."""
    series = [t for t in info.get("timeseries") or [] if isinstance(t, dict) and t.get("shortname") == "W"]
    if not series:
        raise NoLevel("no water level")
    w = series[0]
    points = []
    for m in history if isinstance(history, list) else []:
        if not isinstance(m, dict):
            continue
        at, v = stamp(m.get("timestamp")), number(m.get("value"))
        if at is not None and v is not None:
            points.append((at, v, str(m.get("timestamp"))))
    points.sort()
    cur = w.get("currentMeasurement") or {}
    at, value, text = stamp(cur.get("timestamp")), number(cur.get("value")), str(cur.get("timestamp"))
    if value is None or at is None:
        if not points:
            raise NoLevel("no reading")
        at, value, text = points[-1]
    change = None
    before = [p for p in points if at - 26 * 3600 < p[0] <= at - 23.5 * 3600]
    if before:                  # the reading nearest to 24 h ago: in half an hour a tide moves tens of centimetres
        change = value - min(before, key=lambda p: abs(at - 24 * 3600 - p[0]))[1]
    step = max(1, (len(points) + POINTS - 1) // POINTS)
    curve = [p[1] for p in points[::-1][::step]][::-1]
    marks = {}
    for c in w.get("characteristicValues") or []:
        if isinstance(c, dict) and c.get("shortname") in ("MNW", "MHW", "HSW") and number(c.get("value")) is not None:
            marks[c["shortname"]] = number(c["value"])
    unit = str(w.get("unit", "cm"))[:8]
    trend = cur.get("trend")
    if trend not in (-1, 0, 1):
        trend = tendency(points, at, value, unit, change)
    water = info.get("water") or {}
    every = [p[1] for p in points] or [value]           # the range is of all readings, not only of those drawn
    return {"name": latin(str(info.get("shortname", ""))), "water": latin(str(water.get("shortname", ""))),
            "lo": min(every), "hi": max(every),
            "value": value, "unit": unit, "at": at, "hm": text[11:16], "trend": trend,
            "change": change, "curve": curve, "mhw": marks.get("MHW"), "mnw": marks.get("MNW"), "hsw": marks.get("HSW")}

def fetch_all(names, old, get):
    """{name: {"d": data or None, "err": text}}. Raises only when nothing at all could be reached."""
    out, reached, fail = {}, False, None
    for name in names:
        keep = (old.get(name) or {}).get("d")
        try:
            out[name] = {"d": parse(get(url_info(name)), get(url_history(name))), "err": ""}
            reached = True
        except urllib.error.HTTPError as e:
            out[name] = {"d": keep, "err": "UNKNOWN STATION" if e.code == 404 else "HTTP %d" % e.code}
            reached = True
        except NoLevel:
            out[name] = {"d": keep, "err": "NO WATER LEVEL"}
            reached = True
        except (ValueError, TypeError, AttributeError):   # not the documented JSON (or a login page in between)
            out[name] = {"d": keep, "err": "BAD ANSWER"}
            reached = True
        except Exception as e:
            out[name], fail = {"d": keep, "err": "NO CONNECTION"}, e
    if fail is not None and not reached and not any(v["d"] for v in out.values()):
        raise fail
    return out

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, now=time.time, get=http_json, options=None, persist=True):
        self.now, self.get_url, self.persist, self.fixed = now, get, persist, options
        o = dict(DEFAULTS, **(options or {}))
        self.names, self.every = names_of(o["stations"]), o["every"]
        self.view, self.i, self.read_at, self.kept = 0, 0, -1e9, {}
        self.poller = Poller(self.fetch, self.every * 60)

    def fetch(self):
        self.kept = fetch_all(list(self.names), self.kept, self.get_url)
        return self.kept

    def start(self):
        self.options()
        self.poller.start()

    def stop(self):
        pass

    def options(self):
        if self.fixed is None and self.persist:
            o = load_options(DEFAULTS)
            names = names_of(o["stations"])
            every = o["every"] if o["every"] in (5, 15, 30) else 15
            if names != self.names or every != self.every:
                self.names, self.every, self.poller.every = names, every, every * 60
                self.poller.poke()

    def on_key(self, key):
        if key == "F13":
            self.view = 1 - self.view
        elif key in ("F14", "F15"):
            self.i = (self.i + (1 if key == "F14" else -1)) % len(self.names)

    def snapshot(self):
        now = self.now()
        if not 0 <= now - self.read_at < 5:
            self.read_at = now
            self.options()
        data, _, err, _ = self.poller.get()
        self.i %= len(self.names)
        name = self.names[self.i]
        entry = (data or {}).get(name)
        s = {"t": int(now), "view": self.view, "i": self.i, "n": len(self.names), "ask": latin(name)}
        if entry is None or entry["d"] is None:
            s.update(d=None, msg=entry["err"] if entry else "NO CONNECTION" if err else "READING...")
        else:
            d = entry["d"]
            s.update(d=d, old=now - d["at"] > OLD_S, msg=entry["err"])
        return s

# ---------------------------------------------------------------- drawing
TOP, BOT = 6, 80                                      # screen rows of the staff's highest and lowest mark
INK, BOARD, WATER_TOP, WATER_DEEP = (10, 14, 20), (232, 236, 228), (28, 118, 190), (6, 30, 70)

def nice_step(span):
    for step in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000):
        if span / step <= 8:
            return step
    return 10000

def scale(d):
    """(lowest, highest, labelled step) of the staff for this station: room above the level and above mean high water."""
    v = d["value"]
    if d["unit"] == "cm":                              # from the gauge zero up, with room above the level and MHW
        top = max(v * 1.2 if v > 0 else v, (d["mhw"] or 0) * 1.08, v + 60, 300)
        low = min(0.0, v - 40)
    else:                                              # heights above sea level: only the few metres around it
        top = max(v + 3, d["mhw"] + 1 if d["mhw"] is not None and d["mhw"] < v + 20 else v)
        low = v - 3
    step = nice_step(top - low)
    return math.floor(low / step) * step, math.ceil(top / step) * step, step

def y_of(v, lo, hi):
    return BOT - (max(lo, min(hi, v)) - lo) / float(hi - lo) * (BOT - TOP)

def draw_water(cv, level_y, t):
    for x in range(X0, X1 + 1):
        top = level_y + 1.5 * math.sin((x + t * 7) / 8.0) + 0.8 * math.sin((x - t * 11) / 5.0)
        y0 = int(math.floor(top))
        cv.blend(x, y0, (150, 220, 255), 1 - (top - y0))
        for y in range(max(0, y0 + 1), H):
            depth = (y - top) / 46.0
            cv.pset(x, y, viz_mix(WATER_TOP, WATER_DEEP, depth))
        if y0 + 1 < H:
            cv.pset(x, y0 + 1, (110, 200, 250))
    for i in range(5):                                # glints drifting on the water
        x = X0 + (i * 29 + t * (3 + i % 3)) % 112
        y = int(level_y) + 7 + (i * 13) % 34
        if y < H - 1:
            cv.rect(int(x), y, 5, 1, (90, 170, 230))

def draw_staff(cv, lo, hi, step, cm=True):
    """A white gauge board with the E-shaped marks of a real one, numbered in metres when the unit is cm."""
    cv.rrect(24, 1, 12, H - 2, 2, BOARD)
    quarter = step / 10.0
    for k in range(int(round((hi - lo) / quarter)) + 1):
        y = int(round(y_of(lo + k * quarter, lo, hi)))
        if k % 10 == 0:
            cv.rect(24, y, 12, 1, (190, 30, 30))
        elif k % 10 == 5:
            cv.rect(24, y, 8, 1, INK)
        elif k % 2 == 0:
            cv.rect(24, y, 4, 1, INK)
    v = lo
    while v <= hi + 0.001:
        y = int(round(y_of(v, lo, hi)))
        label = "%g" % (v / 100.0 if cm else v)
        # short numbers only (whole metres): longer ones would run into the figures beside the staff
        if (not cm or v % 100 == 0) and len(label.lstrip("-")) <= 2:
            if len(label) == 1:
                draw_text(cv, label, 38, max(0, min(H - 7, y - 3)), 1, (255, 120, 110))
            else:                                      # two characters: narrow digits, the value card starts at 46
                draw_big(cv, label, 38, max(0, min(H - 5, y - 2)), 1, (255, 120, 110))
        v += step

def arrow(cv, x, y, trend, c):
    if trend > 0:
        viz_poly(cv, [(x, y + 8), (x + 5, y), (x + 10, y + 8)], c)
    elif trend < 0:
        viz_poly(cv, [(x, y), (x + 5, y + 8), (x + 10, y)], c)
    else:
        cv.rrect(x, y + 3, 10, 3, 1, c)

def fmt(v, unit):
    return "%d" % round(v) if unit == "cm" else "%.2f" % v

def signed(v, unit):
    v = round(v, 0 if unit == "cm" else 2) + 0.0        # a tiny fall in metres is 0.00, not -0.00
    return ("+" if v > 0 else "") + fmt(v or 0.0, unit)

def cut(s, max_w, size, weight=0.17):
    while s and smooth_width(s, size, weight) > max_w:
        s = s[:-1]
    return s

def render_staff(cv, s):
    d, t = s["d"], s["t"]
    lo, hi, step = scale(d)
    level = y_of(d["value"], lo, hi)
    draw_water(cv, level, t)
    draw_staff(cv, lo, hi, step, d["unit"] == "cm")
    if d["mhw"] is not None and lo < d["mhw"] < hi:     # mean high water: red band on the staff, dashed line across
        y = int(y_of(d["mhw"], lo, hi))
        cv.rect(21, y - 1, 16, 3, SYS_RED)
        viz_dash(cv, 45, y, X1, y, SYS_RED, 4, 3)
    viz_poly(cv, [(37, level - 4), (37, level + 4), (43, level)], SYS_YELLOW)
    name = d["name"] or s["ask"]
    size = fit_size(name, 88, (9, 8, 7), 0.17)
    x, room, weight = 49, 88, 0.17
    if smooth_width(name, size, weight) > room:          # "HAMBURG ST. PAULI": use the whole card
        x, room, weight = 47, 91, 0.15
    cv.rrect(46, 2, 92, 15, 4, (0, 0, 0), 0.82)          # dark enough that the dashed MHW line does not strike through
    draw_smooth(cv, cut(name, room, size, weight), x, 5, size, LABEL, weight)
    cv.rrect(46, 20, 92, 34, 6, (0, 0, 0), 0.62)
    text = fmt(d["value"], d["unit"])
    unit = latin(d["unit"])[:5]
    big = fit_size(text, min(66, 81 - smooth_width(unit, 7, 0.17)), (26, 22, 18, 14, 11), 0.17)
    draw_smooth(cv, text, 50, 24, big, LABEL, 0.17)
    rsmooth(cv, unit, 134, 26, 7, SYS_CYAN, 0.17)
    arrow(cv, 122, 39, d["trend"], SYS_YELLOW if d["trend"] else LABEL2)
    cv.rrect(46, 57, 92, 14, 4, (0, 0, 0), 0.55)
    if d["change"] is None:
        draw_smooth(cv, d["water"][:12], 50, 60, 8, LABEL2, 0.16)
    else:
        draw_smooth(cv, signed(d["change"], d["unit"]), 50, 60, 8, LABEL, 0.17)
        rsmooth(cv, "IN 24H", 134, 61, 7, LABEL2, 0.16)
    note = s["msg"] or ("OLD " if s["old"] else "AT ") + d["hm"]
    if s["n"] > 1:
        note += "  %d/%d" % (s["i"] + 1, s["n"])
    csmooth(cv, note, 76, 7, SYS_ORANGE if s["msg"] or s["old"] else (190, 225, 255), 0.17, 90)

def range_text(d):
    """Lowest - highest of the three days; only their difference when both do not fit beside the value."""
    lo, hi, unit = d["lo"], d["hi"], d["unit"]
    text = "%s - %s" % (fmt(lo, unit), fmt(hi, unit))
    room = R - L - smooth_width(fmt(d["value"], unit), 11, 0.17) - 4
    return text if smooth_width(text, 7, 0.16) <= room else "RANGE " + fmt(hi - lo, unit)

def render_curve(cv, s):
    d, unit = s["d"], s["d"]["unit"]
    name = d["name"] or s["ask"]
    days = "%d DAYS" % DAYS_BACK
    room = R - L - smooth_width(days, 7) - 3
    size = fit_size(name, room, (8, 7), 0.17)
    if smooth_width(name, size, 0.17) > room:            # a long name takes the whole line
        room, days = R - L + 1, ""
        size = fit_size(name, room, (8, 7), 0.17)
    draw_smooth(cv, cut(name, room, size), L, 2, size, SYS_CYAN, 0.17)
    if days:
        rsmooth(cv, days, R, 3, 7, LABEL2)
    curve = d["curve"]
    if len(curve) < 2:
        csmooth(cv, "NO HISTORY", 38, 9, LABEL2)
        return
    lo, hi = d["lo"], d["hi"]
    pad = max((hi - lo) * 0.15, 5 if unit == "cm" else 0.1)
    viz_area(cv, curve, L, 26, R - L + 1, 46, SYS_CYAN, lo - pad, hi + pad)
    near = d["mhw"] is not None and lo - pad < d["mhw"] < hi + pad
    if near:                                           # the mean high water only when it lies inside the chart
        y = 26 + int(45 * (1 - (d["mhw"] - lo + pad) / (hi - lo + 2 * pad)))
        viz_dash(cv, L, y, R, y, SYS_RED, 4, 3)
    draw_smooth(cv, fmt(d["value"], unit), L, 13, 11, LABEL, 0.17)
    rsmooth(cv, range_text(d), R, 15, 7, LABEL2, 0.16)
    if d["mhw"] is not None:
        csmooth(cv, ("RED LINE: MHW " if near else "MEAN HIGH (MHW) ") + fmt(d["mhw"], unit), 77, 7, (255, 110, 100), 0.16)
    else:
        csmooth(cv, "LOW - HIGH IN " + latin(unit)[:5], 77, 7, GRAY1, 0.15)

def render(s):
    cv = Canvas()
    if s["d"] is None:
        draw_water(cv, 52, s["t"])
        draw_staff(cv, 0, 500, 100)
        name = s["ask"]
        csmooth(cv, cut(name, 84, 9), 12, 9, LABEL, 0.17, 92)
        csmooth(cv, cut(s["msg"], 90, 7), 30, 7, SYS_ORANGE if s["msg"] != "READING..." else LABEL2, 0.17, 92)
    elif s["view"] == 0:
        render_staff(cv, s)
    else:
        render_curve(cv, s)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- previews, demo, checks
T0 = 1_773_500_400                                    # a fixed moment for the invented sample readings

def sample_answers(name, level, now, mhw=690, unit="cm"):
    """Invented answers in the API's shape."""
    def iso(ts):
        d = datetime.datetime.fromtimestamp(ts, datetime.timezone(datetime.timedelta(hours=1)))
        return d.isoformat()
    hist = []
    for k in range(DAYS_BACK * 96, -1, -1):
        h = k / 4.0
        hist.append({"timestamp": iso(now - k * 900), "value": round(level - h * 1.6 + 9 * math.sin(h / 6.0))})
    hist[-1]["value"] = level
    info = {"shortname": name, "water": {"shortname": "BEISPIELFLUSS"}, "timeseries": [{
        "shortname": "W", "unit": unit, "currentMeasurement": {"timestamp": iso(now), "value": level, "trend": 1},
        "characteristicValues": [{"shortname": "MHW", "value": mhw}, {"shortname": "MNW", "value": 120}]}]}
    return info, hist

def sample_app(levels, now):
    """An app with invented stations; `levels` is {name: level} and may be changed afterwards."""
    a = App(now=lambda: now[0], get=None, options={"stations": list(levels)}, persist=False)
    def load():
        got = {n: {"d": parse(*sample_answers(n, v, now[0])), "err": ""} for n, v in levels.items()}
        a.poller.data = got
    load()
    return a, load

def previews():
    now = [T0]
    a, _ = sample_app({"BEISPIELSTADT": 318, "MUSTERAU": 642}, now)
    one = a.snapshot()
    a.on_key("F14")
    two = a.snapshot()
    a.on_key("F14")
    a.on_key("F13")
    return [("1_staff.png", one), ("2_high.png", two), ("3_curve.png", a.snapshot())]

def demo():
    now, levels = [T0], {"BEISPIELSTADT": 190, "MUSTERAU": 642}
    a, load = sample_app(levels, now)
    frames = []
    for i in range(20):
        if i < 12:
            levels["BEISPIELSTADT"] = 190 + i * 30
        if i in (12, 16):
            a.on_key("F13")                            # to the curve and back
        if i == 16:
            a.on_key("F14")                            # the second station
        load()
        frames.append(a.snapshot())
        now[0] += 1
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("pegel sim: %s: got %r, want %r" % (name, got, want))
    info, hist = sample_answers("K\u00d6LN", 318, T0)
    d = parse(info, hist)
    check("parsed", (d["name"], d["value"], d["unit"], d["trend"], d["mhw"], d["mnw"]), ("KOELN", 318.0, "cm", 1, 690.0, 120.0))
    check("24h change", d["change"] is not None and 25 < d["change"] < 60, True)
    check("curve", (len(d["curve"]) <= POINTS, d["curve"][-1]), (True, 318.0))
    check("time of day", len(d["hm"]), 5)
    # what the service sent on 25.12.2026 (numbers invented): no "trend", states and marks of other kinds
    def reading(ts, v):
        return {"timestamp": "2026-12-25T%s:00+01:00" % ts, "value": v}
    real_info = {"uuid": "0", "number": "1", "shortname": "HAMBURG ST. PAULI", "longname": "HAMBURG ST. PAULI",
                 "water": {"shortname": "ELBE", "longname": "ELBE"}, "timeseries": [
                     {"shortname": "Q", "unit": "m\u00b3/s", "currentMeasurement": reading("06:00", 1.0)},
                     {"shortname": "W", "unit": "cm", "equidistance": 1,
                      "currentMeasurement": dict(reading("06:20", 659.0), stateMnwMhw="unknown", stateNswHsw="unknown"),
                      "characteristicValues": [{"shortname": "MThw", "value": 711.0}, {"shortname": "M_I", "value": 620.0}]}]}
    real = parse(real_info, [reading("03:00", 700.0), reading("04:20", 744.0), reading("06:20", 659.0)])
    check("real answer", (real["name"], real["value"], real["hm"], real["mhw"], real["water"]),
          ("HAMBURG ST. PAULI", 659.0, "06:20", None, "ELBE"))
    check("tendency is now, not since yesterday", (real["trend"], tendency([], 0, 5.0, "cm", 30.0),
                                                   tendency([], 0, 5.0, "cm", None)), (-1, 1, 0))
    tide = parse(real_info, [{"timestamp": "2026-12-24T%s:00+01:00" % t, "value": v}
                             for t, v in (("05:50", 700.0), ("06:20", 672.0), ("06:50", 640.0))])
    check("change is over 24 h, not 23.5", tide["change"], -13.0)
    check("no minus zero",(signed(-0.001, "m+NN"), signed(-0.4, "cm"), signed(-0.01, "m+NN")), ("0.00", "0", "-0.01"))
    high = dict(d, unit="m+PNP", value=232.96, lo=232.3, hi=232.96)
    check("range beside a long value", (range_text(high), range_text(d).count(" - ")), ("RANGE 0.66", 1))
    bare = {"shortname": "X", "timeseries": [{"shortname": "W", "unit": "cm"}]}
    check("no current value: newest reading", parse(bare, hist)["value"], 318.0)
    for bad in ({}, {"timeseries": [{"shortname": "Q"}]}, bare):
        try:
            parse(bad, [] if bad is bare else None)
            check("refused", "parsed", "ValueError")
        except ValueError:
            pass
    spike = [dict(m) for m in hist]
    spike[-3]["value"] = 999
    check("range keeps a short peak", parse(info, spike + [None, 7])["hi"], 999.0)
    check("long names are cut", len(parse(dict(info, shortname="A" * 100000), hist)["name"]), 40)
    check("not JSON", fetch_all(["X"], {}, lambda u: json.loads("<html>"))["X"]["err"], "BAD ANSWER")
    check("no level", fetch_all(["X"], {}, lambda u: {})["X"]["err"], "NO WATER LEVEL")
    nn = dict(d, value=394.52, unit="m+NHN", mhw=None)
    check("height above sea level", (scale(nn)[0] >= 390, scale(nn)[1] <= 399, latin("m+NHN")), (True, True, "M+NHN"))
    check("url", url_history("K\u00d6LN").split("stations/")[1], "K%C3%96LN/W/measurements.json?start=P3D")
    check("names", names_of([" bonn ", "Bonn", "", "a/b", 7]), ["BONN", "7"])
    check("names default", names_of([]), ["K\u00d6LN"])
    def get(url):
        if "NOWHERE" in url:
            raise urllib.error.HTTPError(url, 404, "nf", None, None)
        if "DOWN" in url:
            raise OSError("offline")
        i, h = sample_answers("BONN", 250, T0)
        return h if "measurements" in url else i
    got = fetch_all(["BONN", "NOWHERE", "DOWN"], {}, get)
    check("per station", [got[n]["err"] for n in ("BONN", "NOWHERE", "DOWN")], ["", "UNKNOWN STATION", "NO CONNECTION"])
    again = fetch_all(["DOWN"], {"DOWN": {"d": d, "err": ""}}, get)
    check("old data kept", again["DOWN"]["d"]["value"], 318.0)
    try:
        fetch_all(["DOWN"], {}, get)
        check("nothing reachable raises", "returned", "OSError")
    except OSError:
        pass
    check("scale holds level and MHW", scale(d)[1] > 690 and scale(d)[0] <= 0, True)
    low = dict(d, value=-35.0, mhw=None)
    check("below gauge zero", scale(low)[0] <= -75, True)
    check("nn unit scale", scale(dict(d, value=34.5, unit="m+NHN", mhw=None))[1] > 34.5, True)
    now = [T0]
    a, _ = sample_app({"A": 100, "B": 700}, now)
    shots = [a.snapshot()]
    a.on_key("F14"); shots.append(a.snapshot())
    check("next station", (shots[-1]["i"], shots[-1]["d"]["value"]), (1, 700.0))
    a.on_key("F15"); a.on_key("F15")
    check("previous wraps", a.i, 1)
    a.on_key("F13"); shots.append(a.snapshot())
    now[0] += OLD_S + 60
    check("old mark", a.snapshot()["old"], True)
    empty = App(now=lambda: T0, get=None, options={}, persist=False)
    shots.append(empty.snapshot())
    check("waiting", shots[-1]["msg"], "READING...")
    shots.append(dict(shots[0], d=low, old=True, msg="NO CONNECTION"))
    shots.append(dict(shots[0], d=dict(nn, curve=[394.5, 394.52], lo=394.5, hi=394.52, mhw=396.0)))
    shots.append(dict(shots[-1], view=1))
    for view in (0, 1):                                 # long names and two-figure marks stay inside
        shots.append(dict(shots[0], d=dict(real, unit="m+NN", value=58.21, lo=58.17, hi=58.25), view=view))
    for s in shots:
        cv = render(s)
        side = any(cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                   for c in range(3))
        check("inside the safe area", side, False)
    check("chord-only keys", (set(KEYS) <= {0x7C, 0x7D, 0x7E, 0x7F}, QUIT_KEY), (True, False))
    if ok:
        print("pegel sim: ok")
    return ok
