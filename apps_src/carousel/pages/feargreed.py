"""ROG AZOTH II fear & greed -- the mood of the crypto market as one number.

The Crypto Fear & Greed Index (0 = extreme fear, 100 = extreme greed) on a half-circle gauge that runs from red
to green, with its word, the values of yesterday, a week and a month ago, and a small line of the last 30 days.
A second view shows the 30 days as a larger chart with their low, average and high.
Keys (only these are swallowed, normal typing is untouched):
  F9 gauge / 30-day chart   F12 quit
Data: alternative.me Crypto Fear & Greed Index (free, no key, nothing personal is sent), one new value a day;
asked once an hour. Not investment advice.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: net
KEYS = {0x78: "F9"}
REPEAT = ()
URL = "https://api.alternative.me/fng/?limit=30"
POLL_S, OLD_S = 3600, 6 * 3600
BANDS = ((24, "EXTREME FEAR"), (46, "FEAR"), (54, "NEUTRAL"), (75, "GREED"), (100, "EXTREME GREED"))
STOPS = ((0, SYS_RED), (30, SYS_ORANGE), (52, SYS_YELLOW), (100, SYS_GREEN))

def band(v):
    """The word for a value, by the index's own bands."""
    return next(name for top, name in BANDS if v <= top)

def _value(e):
    """One entry's value as an int 0..100, None when it is missing or not a number (values arrive as strings)."""
    try:
        v = float(e.get("value"))
    except (TypeError, ValueError, AttributeError):
        return None
    return int(round(v)) if 0 <= v <= 100 else None

def parse(j):
    """API answer -> dict(vals=[today, yesterday, ...], word). Raises when today's value is unusable."""
    rows = j.get("data") if isinstance(j, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("no data")
    first = _value(rows[0])
    if first is None:
        raise ValueError("no value")
    vals = [first]
    for e in rows[1:60]:
        v = _value(e)
        vals.append(vals[-1] if v is None else v)             # a broken day repeats its neighbour: positions stay days
    word = rows[0].get("value_classification")
    word = "".join(c for c in word.upper() if c.isalpha() or c == " ").strip() if isinstance(word, str) else ""
    return dict(vals=vals, word=word[:16] or band(first))

def fetch():
    return parse(http_json(URL))

def ago(vals, days):
    """The value `days` days back, None when the history is shorter."""
    return vals[days] if len(vals) > days else None

class App:
    def __init__(self, persist=True):
        self.persist = persist
        d = {"chart": False}
        self.s = load_settings(d) if persist else d
        self.poller = Poller(fetch, POLL_S)
        self.hint_until = time.monotonic() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def on_key(self, key):
        if key == "F9":
            self.s["chart"] = not self.s["chart"]
            if self.persist:
                save_settings(self.s)
        self.hint_until = time.monotonic() + 5
    def view(self, data, at, err, now):
        base = dict(chart=self.s["chart"], err=err, hint=time.monotonic() < self.hint_until)
        if not data:
            return dict(base, wait=True)
        vals = data["vals"]
        hist = vals[:30][::-1]                                 # oldest first, for drawing
        return dict(base, wait=False, value=vals[0], word=data["word"], d1=ago(vals, 1), d7=ago(vals, 7),
                    d30=ago(vals, 29) if len(vals) >= 30 else None, hist=hist, lo=min(hist), hi=max(hist),
                    avg=int(round(sum(hist) / float(len(hist)))), old=now - at > OLD_S)
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err, time.time())

ACCENT = SYS_ORANGE

def colour(v):
    """Red at 0 through orange and yellow to green at 100."""
    v = max(0.0, min(100.0, float(v)))
    for (a, ca), (b, cb) in zip(STOPS, STOPS[1:]):
        if v <= b:
            k = (v - a) / float(b - a)
            return tuple(int(ca[i] + (cb[i] - ca[i]) * k) for i in range(3))
    return STOPS[-1][1]

def draw_gauge(cv, cx, cy, r, t, value):
    """The upper half of a ring, coloured red to green from left to right: bright up to the value, dim after it,
    with round ends and a white marker at the value."""
    h = t / 2.0
    for yy in range(int(cy - r - h - 1), int(cy + h + 2)):
        for xx in range(int(cx - r - h - 1), int(cx + r + h + 2)):
            dx, dy = xx + 0.5 - cx, yy + 0.5 - cy
            if dy <= 0:
                cov = h - abs((dx * dx + dy * dy) ** 0.5 - r) + 0.5
                pos = math.atan2(-dy, -dx) / math.pi * 100
            else:                                              # below the diameter only the round ends remain
                ex = cx - r if dx < 0 else cx + r
                cov = h - ((xx + 0.5 - ex) ** 2 + dy * dy) ** 0.5 + 0.5
                pos = 0 if dx < 0 else 100
            if cov > 0:
                c = colour(pos)
                cv.blend(xx, yy, c if pos <= value else tuple(v // 5 for v in c), min(1.0, cov))
    a = math.pi * (1 - max(0, min(100, value)) / 100.0)
    mx, my = cx + r * math.cos(a), cy - r * math.sin(a)
    cv.dot(mx, my, h + 1.5, BLACK)
    cv.dot(mx, my, h, LABEL)

def spark(cv, vals, x0, x1, y0, y1, col, t=1.5, lo=0, hi=100):
    """Values as a line between rows y0 (hi) and y1 (lo), with a dot on the newest."""
    if len(vals) < 2:
        return
    span = float(hi - lo) or 1.0
    pts = [(x0 + (x1 - x0) * i / (len(vals) - 1.0), y1 - (y1 - y0) * (v - lo) / span) for i, v in enumerate(vals)]
    cv.polyline(pts, t, col)
    cv.dot(pts[-1][0], pts[-1][1], 2.2, col)

def waiting(cv, err):
    if err:
        words = "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                        for i, c in enumerate(err)).upper()
        csmooth(cv, "NO DATA", 24, 12, SYS_ORANGE, 0.17)
        ln = wrap_text(words, 19)[0] if words else ""
        csmooth(cv, ln, 42, fit_size(ln, R - L + 1, (8, 7)), LABEL2)
        csmooth(cv, "RETRYING", 56, 7, GRAY2)
    else:
        csmooth(cv, "LOADING", 30, 12, LABEL2, 0.17)
        csmooth(cv, "ALTERNATIVE.ME", 50, 7, GRAY2)

def _past(cv, label, v, y):
    draw_smooth(cv, label, 90, y + 2, 7, GRAY1)
    rsmooth(cv, "--" if v is None else str(v), R, y, 9, GRAY2 if v is None else colour(v), 0.17)

def render(s):
    cv = Canvas()
    if s["wait"]:
        header(cv, "FEAR & GREED", ACCENT)
        waiting(cv, s["err"])
        footer(cv, ins_label("F9") + " GAUGE / CHART" if s["hint"] else "")
        return cv
    col = colour(s["value"])
    tag = "OLD" if s["old"] else ""
    if s["chart"]:
        header(cv, "LAST 30 DAYS", ACCENT, tag, SYS_ORANGE)
        cv.rrect(X0 + 1, 13, X1 - X0 - 1, 40, 5, GRAY6)
        for v in (25, 50, 75):                                 # faint guide lines at a quarter, half, three quarters
            for x in range(L + 2, R - 1, 4):
                cv.rect(x, int(49 - 32 * v / 100.0), 2, 1, GRAY4)
        spark(cv, s["hist"], L + 3, R - 5, 17, 49, col)
        for i, (label, v) in enumerate((("LOW", s["lo"]), ("AVG", s["avg"]), ("HIGH", s["hi"]))):
            cx = L + 19 + i * 38
            csmooth(cv, label, 56, 7, GRAY1, 0.15, cx)
            csmooth(cv, str(v), 65, 9, colour(v), 0.17, cx)
    else:
        header(cv, "FEAR & GREED", ACCENT, tag, SYS_ORANGE)
        draw_gauge(cv, 54, 46, 27, 6, s["value"])
        csmooth(cv, str(s["value"]), 29, 17, LABEL, 0.17, 54)
        _past(cv, "1D", s["d1"], 15)
        _past(cv, "7D", s["d7"], 27)
        _past(cv, "30D", s["d30"], 39)
        size = fit_size(s["word"], R - L + 1, (10, 9, 8, 7), 0.17)
        draw_smooth(cv, s["word"], L, 72 - size, size, col, 0.17)
        spark(cv, s["hist"], 92, R - 3, 51, 58, GRAY1, 1.3, s["lo"], s["hi"])
    if s["hint"]:
        footer(cv, ins_label("F9") + " GAUGE / CHART")
    else:
        footer(cv, "ALTERNATIVE.ME", GRAY2)
    return cv

# the shape of a real answer (trimmed), used by the previews and the checks
def _sample(values, word="Extreme Fear"):
    rows = [{"value": str(v), "value_classification": word if i == 0 else "Fear", "timestamp": str(1796169600 - 86400 * i)}
            for i, v in enumerate(values)]
    rows[0]["time_until_update"] = "63793"
    return {"name": "Fear and Greed Index", "data": rows, "metadata": {"error": None}}

FEAR = [12, 12, 19, 11, 10, 12, 11, 13, 15, 14, 16, 20, 22, 21, 24, 23, 26, 29, 27, 25, 28, 31, 30, 33, 32, 29, 27, 26, 25, 25]
GREED = [72, 69, 71, 66, 64, 67, 61, 58, 60, 55, 57, 52, 54, 49, 51, 47, 44, 46, 48, 43, 41, 44, 40, 38, 41, 37, 39, 36, 34, 35]

def _app(**kw):
    a = App(persist=False)
    a.s.update(kw)
    a.hint_until = 0
    return a

def previews():
    return [("1_extreme_fear.png", _app().view(parse(_sample(FEAR)), 1000.0, "", 1000.0)),
            ("2_greed.png", _app().view(parse(_sample(GREED, "Greed")), 1000.0, "", 1000.0)),
            ("3_month.png", _app(chart=True).view(parse(_sample(GREED, "Greed")), 1000.0, "", 1000.0))]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    d = parse(_sample(FEAR))
    check("values are strings in the answer", (d["vals"][:4], len(d["vals"]), d["word"]),
          ([12, 12, 19, 11], 30, "EXTREME FEAR"))
    odd = _sample([55, 40, 30])
    odd["data"][1]["value"] = "n/a"; del odd["data"][2]["value"]; odd["data"][0]["value_classification"] = None
    odd["data"].append("junk")
    check("odd entries repeat their neighbour, word from the bands", parse(odd), dict(vals=[55, 55, 55, 55], word="GREED"))
    check("numbers and odd words", parse({"data": [{"value": 46.4, "value_classification": "Fear!? 2"}]}),
          dict(vals=[46], word="FEAR"))
    for name, bad in (("empty", {}), ("no rows", {"data": []}), ("not a list", {"data": "x"}), ("a list", []),
                      ("bad today", {"data": [{"value": "?"}]}), ("out of range", {"data": [{"value": "250"}]}),
                      ("row not a dict", {"data": [7]})):
        try:
            parse(bad); check(name + " raises", False, True)
        except ValueError:
            pass
    check("bands", [band(v) for v in (0, 24, 25, 46, 47, 54, 55, 75, 76, 100)],
          ["EXTREME FEAR", "EXTREME FEAR", "FEAR", "FEAR", "NEUTRAL", "NEUTRAL", "GREED", "GREED", "EXTREME GREED",
           "EXTREME GREED"])
    check("colours run red to green", (colour(0), colour(100), colour(-5), colour(400), colour(30)),
          (SYS_RED, SYS_GREEN, SYS_RED, SYS_GREEN, SYS_ORANGE))
    a = _app()
    v = a.view(d, 1000.0, "", 1000.0)
    check("gauge view", (v["value"], v["word"], v["d1"], v["d7"], v["d30"], v["hist"][-1], v["hist"][0], v["old"], v["wait"]),
          (12, "EXTREME FEAR", 12, 13, 25, 12, 25, False, False))
    check("month numbers", (v["lo"], v["hi"], v["avg"]), (10, 33, 22))
    short = a.view(parse(_sample([50, 60])), 1000.0, "", 1000.0)
    check("short history", (short["d1"], short["d7"], short["d30"], short["hist"]), (60, None, None, [60, 50]))
    one = a.view(parse(_sample([50])), 1000.0, "", 1000.0)
    check("a single day", (one["d1"], one["hist"], one["avg"]), (None, [50], 50))
    check("old after six hours", a.view(d, 1000.0, "URLError", 1000.0 + OLD_S + 1)["old"], True)
    w = a.view(None, 0.0, "URLError", 1000.0)
    check("nothing yet", (w["wait"], w["err"]), (True, "URLError"))
    a.on_key("F9")
    c = a.view(d, 1000.0, "", 1000.0)
    check("F9 shows the chart", c["chart"], True)
    a.on_key("F10")
    check("other keys change nothing", a.s["chart"], True)
    a.on_key("F9")
    check("F9 again goes back", a.s["chart"], False)
    edge = dict(v, value=100, word="EXTREME GREED", d1=None, d7=0, d30=100)
    for _, sn in previews() + [("", v), ("", c), ("", short), ("", dict(short, chart=True)), ("", one),
                               ("", dict(one, chart=True)), ("", w), ("", dict(w, err="", hint=True)), ("", edge),
                               ("", dict(edge, value=0, old=True, hint=True)), ("", dict(c, old=True, hint=True))]:
        render(sn)
    print("feargreed sim:", "ok" if ok else "FAILED")
    return ok
