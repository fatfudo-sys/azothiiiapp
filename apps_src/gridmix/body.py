"""ROG AZOTH II German Power Mix.

How Germany's public electricity is being generated: the last 24 hours as coloured layers with a cursor walking through
the day, a donut of the latest mix, and the sources ranked in gigawatts, with the share of renewables.
Keys (only INS chords, no ordinary key is ever taken):
  INS or INS+RIGHT next view   INS+LEFT previous   INS+ENTER stop / start the cursor   INS+ESC quit
  F8-F12 stay with other programs. Ctrl+Alt+Q or the store's stop button also quit.
Data: Energy-Charts (api.energy-charts.info, Fraunhofer ISE), CC BY 4.0. No key, nothing personal sent.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
# uses: net, viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}            # codes no keyboard has: reached through INS chords only
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15"}
OPTIONS = {"rotate": 20, "sweep": True}
API = "https://api.energy-charts.info/public_power?country=de&start=%s&end=%s"
EVERY_S, HOLD_S, HINT_S, OLD_S = 900, 40, 5, 4 * 3600
STEPS, HOLD_STEPS = 12, 5                                  # cursor positions through the day, then a rest at "now"
VIEWS = ("layers", "donut", "rank")
# bottom to top; the first four are the renewables
CATS = (("HYDRO", (64, 92, 235)), ("BIOMASS", (58, 168, 92)), ("WIND", (86, 200, 232)), ("SOLAR", (255, 210, 30)),
        ("GAS", (255, 132, 44)), ("HARD COAL", (136, 134, 146)), ("LIGNITE", (158, 98, 64)), ("OTHER", (172, 106, 196)))
RENEW = 4
NAMES = {"hydro run-of-river": 0, "hydro water reservoir": 0, "biomass": 1, "geothermal": 1, "wind onshore": 2,
         "wind offshore": 2, "solar": 3, "fossil gas": 4, "fossil coal-derived gas": 4, "fossil hard coal": 5,
         "fossil brown coal / lignite": 6, "fossil brown coal/lignite": 6, "fossil oil": 7, "waste": 7, "others": 7,
         "other": 7, "nuclear": 7, "hydro pumped storage": 7}

def is_num(v, most=1e7):
    """A finite number of sensible size (in MW or %): a huge one would break the sums and the drawing."""
    return type(v) in (int, float) and -most < v < most

def parse(doc):
    """{"at": [seconds], "mw": [[eight category sums] per time], "share": [%], "trade": [MW, + = import]} for the
    quarter hours whose generation is complete."""
    try:
        times, types = doc["unix_seconds"], doc["production_types"]
        series = {str(t["name"]).strip().lower(): t["data"] for t in types}
    except (KeyError, TypeError):
        raise ValueError("unexpected answer")
    gen = [(NAMES[n], d) for n, d in series.items() if n in NAMES]
    if not gen:
        raise ValueError("no generation data")
    def at(d, i):
        return d[i] if i < len(d) and is_num(d[i]) else None
    counts = [sum(at(d, i) is not None for _, d in gen) for i in range(len(times))]
    need = max(1, max(counts, default=0) - 1)             # the newest quarter hours are often only half filled in
    out = {"at": [], "mw": [], "share": [], "trade": []}
    share = series.get("renewable share of generation", [])
    trade = series.get("cross border electricity trading", [])
    for i, ts in enumerate(times):
        if counts[i] < need or not is_num(ts, 4e9) or ts < 0:
            continue
        mw = [0.0] * len(CATS)
        for c, d in gen:
            mw[c] += max(0.0, at(d, i) or 0.0)
        total = sum(mw)
        if total <= 0:
            continue
        sh = at(share, i)
        out["at"].append(int(ts))
        out["mw"].append([round(v) for v in mw])
        out["share"].append(round(sh if sh is not None else 100.0 * sum(mw[:RENEW]) / total))
        out["trade"].append(at(trade, i))
    if not out["at"]:
        raise ValueError("no complete data")
    keep = next(i for i, ts in enumerate(out["at"]) if ts > out["at"][-1] - 86400)
    return {k: v[keep:] for k, v in out.items()}

def url_for(now):
    day = lambda t: time.strftime("%Y-%m-%d", time.gmtime(t))
    return API % (day(now - 2 * 86400), day(now + 86400))

def fetch_json(url):
    return http_json(url, timeout=25, limit=2_000_000)

class App:
    def __init__(self, now=time.time, persist=True, options=None, fetch=fetch_json, local=time.localtime):
        self.now, self.fetch, self.local = now, fetch, local
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        self.opts, self.read_at = dict(OPTIONS), -1e9
        self.poller = Poller(self._fetch, EVERY_S, 120)
        t = now()
        self.view, self.since, self.hold_until, self.hint_until, self.paused = 0, t, 0.0, t + HINT_S, False
        self.sample = False                                    # True for invented data: the screen says SAMPLE

    def start(self):
        self.poller.start()

    def stop(self):
        pass

    def _fetch(self):
        return parse(self.fetch(url_for(self.now()))), self.now()

    def on_key(self, key):
        now = self.now()
        self.hint_until, self.hold_until = now + HINT_S, now + HOLD_S
        if key in ("F13", "F14"):
            self.view, self.since = (self.view + (1 if key == "F13" else -1)) % len(VIEWS), now
        elif key == "F15":
            self.paused = not self.paused

    def snapshot(self):
        now = self.now()
        if not 0 <= now - self.read_at < 3:
            self.opts, self.read_at = self.options(), now
        data, _, err, _ = self.poller.get()
        s = {"state": "wait", "view": VIEWS[self.view], "hint": now < self.hint_until, "err": err, "t": 0,
             "sample": self.sample}
        if data is None:
            self.since = now                                   # the first page gets its full time once data is there
            s.update(state="error" if err else "wait", t=0 if err else int(now) % 8)
            return s
        d = data[0]
        rotate = self.opts.get("rotate")
        if rotate in (10, 20, 40) and now >= self.hold_until and now - self.since >= rotate:
            self.view, self.since = (self.view + 1) % len(VIEWS), now
            s["view"] = VIEWS[self.view]
        n = len(d["at"])
        i = n - 1
        if s["view"] == "layers" and self.opts.get("sweep") and not self.paused:
            k = int(now / 2) % (STEPS + HOLD_STEPS)
            if k < STEPS:
                i = (n - 1) * k // STEPS
        stamp = lambda ts: time.strftime("%H:%M", self.local(ts))
        s.update(state="ok", old=now - d["at"][-1] > OLD_S, latest=stamp(d["at"][-1]))
        if s["view"] == "layers":
            s.update(mw=d["mw"], cursor=i, share=d["share"][i], when=stamp(d["at"][i]), now=i == n - 1,
                     paused=self.paused)
        else:
            trade = d["trade"][-1]
            s.update(mix=d["mw"][-1], share=d["share"][-1], grow=min(3, int(now - self.since)),
                     trade=None if trade is None else round(trade / 100.0) / 10.0)
        return s

def layers_page(s):
    cv = Canvas()
    mw, n = s["mw"], len(s["mw"])
    top, base = 31, H
    peak = max(sum(row) for row in mw) or 1
    scale = (base - top) / float(peak)
    cur_x = X0 + (VIZ_W - 1) * s["cursor"] // max(1, n - 1)
    for x in range(X0, X1 + 1):
        p = (x - X0) * (n - 1) / float(VIZ_W - 1)
        a, f = int(p), p - int(p)
        b = min(n - 1, a + 1)
        y, acc, edge = base, 0.0, base
        dim = x > cur_x
        for c, (_, color) in enumerate(CATS):
            acc += mw[a][c] * (1 - f) + mw[b][c] * f
            ny = base - int(acc * scale + 0.5)
            if y > ny:
                cv.rect(x, ny, 1, y - ny, viz_mix(BLACK, color, 0.45) if dim else color)
                y = ny
            if c == RENEW - 1:
                edge = ny
        cv.rect(x, min(base - 1, edge), 1, 1, LABEL2 if dim else LABEL)
    edge = base - int(sum(mw[s["cursor"]][:RENEW]) * scale + 0.5)
    cv.rect(cur_x, top - 3, 1, base - top + 3, LABEL)
    cv.dot(cur_x + 0.5, edge, 3.0, LABEL)
    green = (130, 240, 160)
    draw_smooth(cv, "%d%%" % s["share"], 23, 10, 17, green, 0.18)
    rtext(cv, "RENEWABLE", 137, 11, 1, green)
    rtext(cv, ("LAST " if s["now"] else "AT ") + s["when"], 137, 20, 1, LABEL)    # the newest data is not "now"
    if s["hint"]:
        ctext(cv, "INS > NEXT VIEW", 1, 1, GRAY1)
    else:
        draw_text(cv, "SAMPLE DAY" if s.get("sample") else "DE POWER 24H", 23, 1, 1, LABEL2)
        if s["old"]:
            rtext(cv, "OLD", 137, 1, 1, SYS_ORANGE)
        elif s["paused"]:
            rtext(cv, "HELD", 137, 1, 1, LABEL2)
    viz_clip(cv)
    return cv

def donut_page(s):
    cv = Canvas()
    mix, total = s["mix"], sum(s["mix"]) or 1
    grow = (0.3, 0.6, 0.85, 1.0)[s["grow"]]
    parts = [(v * grow, CATS[c][1]) for c, v in enumerate(mix) if v / float(total) >= 0.004]
    if grow < 1:
        parts.append((total * (1 - grow), GRAY5))
    viz_donut(cv, 52, 45, 30, parts, 11)
    csmooth(cv, "%d%%" % s["share"], 35, 11, LABEL, 0.18, 52)
    ctext(cv, "RE", 50, 1, (130, 240, 160), 53)
    draw_text(cv, ("SAMPLE " if s.get("sample") else "DE ") + s["latest"], 23, 2, 1, LABEL2)
    rtext(cv, "OLD" if s["old"] else "SHARE %", 137, 2, 1, SYS_ORANGE if s["old"] else LABEL2)
    order = sorted(range(len(CATS)), key=lambda c: -mix[c])[:5]
    short = {"HARD COAL": "COAL", "LIGNITE": "LIGN", "BIOMASS": "BIO"}
    for row, c in enumerate(order):
        y = 16 + row * 11
        cv.rrect(86, y, 6, 7, 2, CATS[c][1])
        draw_text(cv, short.get(CATS[c][0], CATS[c][0])[:5], 95, y, 1, LABEL2)
        rtext(cv, "%d" % round(100.0 * mix[c] / total), 138, y, 1, LABEL)
    if s["trade"] is not None:
        word = "IMPORT" if s["trade"] >= 0 else "EXPORT"
        rtext(cv, "%s %.1fGW" % (word, abs(s["trade"])), 137, 78, 1, LABEL)
    return cv

def rank_page(s):
    cv = Canvas()
    mix = s["mix"]
    grow = (0.25, 0.6, 0.85, 1.0)[s["grow"]]
    order = sorted(range(len(CATS)), key=lambda c: -mix[c])
    top = max(mix) or 1
    draw_smooth(cv, "SAMPLE GW" if s.get("sample") else "GIGAWATTS", 23, 1, 7, LABEL, 0.17)
    rsmooth(cv, s["latest"], 137, 1, 7, SYS_ORANGE if s["old"] else LABEL2, 0.15)
    for row, c in enumerate(order):
        y = 11 + row * 9
        name, color = CATS[c]
        draw_text(cv, name, 23, y + 1, 1, color)
        w = int(32 * grow * mix[c] / top + 0.5)
        cv.rrect(80, y + 1, 32, 7, 3, GRAY6)
        if w:
            cv.rrect(80, y + 1, max(3, w), 7, 3, color)
        rtext(cv, "%.1f" % (mix[c] / 1000.0), 137, y + 1, 1, LABEL)
    return cv

def render(s):
    if s["state"] == "ok":
        return layers_page(s) if s["view"] == "layers" else donut_page(s) if s["view"] == "donut" else rank_page(s)
    cv = Canvas()
    for i, (_, color) in enumerate(CATS):
        h = 3 if s["state"] == "error" else 3 + (s["t"] + i) % 4
        cv.rect(X0, H - 4 * (len(CATS) - i), VIZ_W, h, viz_mix(BLACK, color, 0.75))
    if s["state"] == "wait":
        csmooth(cv, "LOADING", 14, 12, LABEL, 0.17)
        csmooth(cv, "POWER MIX", 33, 8, LABEL2)
    else:
        csmooth(cv, "NO DATA", 14, 12, SYS_ORANGE, 0.17)
        ctext(cv, "".join(c for c in s["err"].upper() if c in FONT)[:18], 35, 1, LABEL2)
    return cv

# ---------------------------------------------------------------- sample data (an invented day)
SAMPLE_NOW = 1_798_207_200.0                               # 2026-12-25 14:00 UTC

def sample_doc(end=SAMPLE_NOW - 1800, trailing_nulls=True):
    times = [int(end) - 900 * i for i in range(130)][::-1]
    def wave(ts, base, amp, seed):
        return base + amp * viz_noise(ts / 14400.0, seed)
    sun = [max(0.0, math.sin((time.gmtime(t).tm_hour + time.gmtime(t).tm_min / 60.0 - 6) / 11.0 * math.pi)) for t in times]
    rows = {"Hydro Run-of-River": [1600 + 0 * t for t in times], "Biomass": [4600 for t in times],
            "Wind onshore": [wave(t, 6000, 26000, 3) for t in times],
            "Wind offshore": [wave(t, 2000, 4500, 4) for t in times], "Solar": [26000 * v for v in sun],
            "Fossil gas": [wave(t, 9000, 4000, 5) - 3500 * v for t, v in zip(times, sun)],
            "Fossil hard coal": [wave(t, 3500, 2500, 6) - 1500 * v for t, v in zip(times, sun)],
            "Fossil brown coal / lignite": [wave(t, 8500, 3000, 7) - 3000 * v for t, v in zip(times, sun)],
            "Fossil oil": [400 for t in times], "Waste": [900 for t in times],
            "Cross border electricity trading": [wave(t, -3000, 9000, 8) for t in times]}
    if trailing_nulls:
        times = times + [times[-1] + 900]
        rows = {k: v + [None] for k, v in rows.items()}
    return {"unix_seconds": times, "production_types": [{"name": k, "data": v} for k, v in rows.items()]}

def fed(view="layers", now=SAMPLE_NOW, sweep=True, since=-9, data=True, err=""):
    a = App(now=lambda: now, persist=False, fetch=lambda url: {}, local=time.gmtime,
            options=lambda: dict(OPTIONS, rotate=0, sweep=sweep))
    a.hint_until, a.view, a.since, a.sample = 0.0, VIEWS.index(view), now + since, True
    if data:
        a.poller.data = (parse(sample_doc()), now)
    a.poller.err = err
    return a

def previews():
    return [("1_layers.png", fed(sweep=False).snapshot()), ("2_donut.png", fed("donut").snapshot()),
            ("3_rank.png", fed("rank").snapshot())]

def demo():
    d = parse(sample_doc())
    a = fed(sweep=False)
    frames = []
    n = len(d["at"])
    for k in range(10):
        i = (n - 1) * k // 9
        frames.append(dict(a.snapshot(), cursor=i, share=d["share"][i], now=i == n - 1,
                           when=time.strftime("%H:%M", time.gmtime(d["at"][i]))))
    frames.append(frames[-1])
    for view in ("donut", "rank"):
        frames += [fed(view, since=-v).snapshot() for v in (0, 1, 2, 3, 3)]
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("gridmix sim FAIL:", name, "got", repr(got), "want", repr(want))
    doc = {"unix_seconds": [0, 900, 1800],
           "production_types": [{"name": "Solar", "data": [10, 30, None]}, {"name": "Wind onshore", "data": [20, 30, None]},
                                {"name": "Fossil gas", "data": [70, 40, 50]}, {"name": "Load", "data": [1, 1, 1]},
                                {"name": "Cross border electricity trading", "data": [-5, 2500, 1]},
                                {"name": "Renewable share of generation", "data": [None, 61.4, None]}]}
    d = parse(doc)
    check("half filled quarter hour left out", d["at"], [0, 900])
    check("categories", d["mw"][1], [0, 0, 30, 30, 40, 0, 0, 0])
    check("share: computed, then theirs", d["share"], [30, 61])
    for bad in ({}, {"unix_seconds": [1], "production_types": []}, [1], {"unix_seconds": [1], "production_types": [
            {"name": "Solar", "data": [None]}]}):
        try:
            parse(bad)
            check("rejects junk", bad, "ValueError")
        except ValueError:
            pass
    wild = {"unix_seconds": [10 ** 20, 900], "production_types": [{"name": "Solar", "data": [5, 1e308]},
                                                                  {"name": "Fossil gas", "data": [5, 7]}]}
    check("absurd numbers are not used", (parse(wild)["at"], parse(wild)["mw"][0][3:5]), ([900], [0, 7]))
    s = parse(sample_doc())
    check("24 hours", (len(s["at"]), s["at"][-1] - s["at"][0]), (96, 95 * 900))
    check("url", url_for(SAMPLE_NOW).split("&", 1)[1], "start=2026-12-23&end=2026-12-26")
    a = fed()
    a.on_key("F13"); check("next view", a.snapshot()["view"], "donut")
    a.on_key("F14"); a.on_key("F14"); check("wraps", a.snapshot()["view"], "rank")
    a.on_key("F13"); a.on_key("F15"); check("held cursor is now", (a.snapshot()["now"], a.snapshot()["paused"]), (True, True))
    cursors = {fed(now=SAMPLE_NOW + 2 * k).snapshot()["cursor"] for k in range(STEPS + HOLD_STEPS)}
    check("cursor walks", (len(cursors), max(cursors)), (STEPS + 1, 95))
    check("states", (fed(data=False).snapshot()["state"], fed(data=False, err="URLError").snapshot()["state"]),
          ("wait", "error"))
    check("old", fed(now=SAMPLE_NOW + 6 * 3600).snapshot()["old"], True)
    every = [fed(v).snapshot() for v in VIEWS] + demo() + [fed(data=False).snapshot(),
             fed(data=False, err="URLError").snapshot(), dict(fed().snapshot(), hint=True, old=True)]
    for i, f in enumerate(every):
        cv = render(f)
        lit = [x for x in range(W) for y in range(H) if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
        check("safe area %d" % i, (min(lit) >= X0, max(lit) <= X1), (True, True))
    check("keys are chords only", (sorted(KEYS) == [0x7C, 0x7D, 0x7E], QUIT_KEY), (True, False))
    if ok:
        print("gridmix sim: ok")
    return ok
