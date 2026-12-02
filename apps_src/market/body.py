"""ROG AZOTH II market watch -- world indices, big stocks, gold, oil and two currency pairs.

One instrument at a time: price, change since the previous close and today's chart, with CLOSED shown when its
market is shut. A second view lists six instruments with their change.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS or INS+RIGHT next   INS+LEFT previous   INS+ENTER single view / list   INS+ESC quit   (INS+1/2/3 work too)
  Spare keys: F9 next   F10 previous   F11 single view / list   F12 quit
Data: Yahoo Finance chart data, an unofficial source without any guarantee: it can be delayed and may stop
working. The instrument on screen refreshes every minute; the others take turns in the background.
Not investment advice.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: urllib.parse
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
SYMBOLS = [("S&P 500", "^GSPC"), ("NASDAQ", "^IXIC"), ("DOW", "^DJI"), ("NIKKEI", "^N225"), ("FTSE 100", "^FTSE"),
           ("DAX", "^GDAXI"), ("HANG SENG", "^HSI"), ("AAPL", "AAPL"), ("MSFT", "MSFT"), ("NVDA", "NVDA"),
           ("GOOGL", "GOOGL"), ("AMZN", "AMZN"), ("META", "META"), ("TSLA", "TSLA"), ("GOLD", "GC=F"),
           ("OIL WTI", "CL=F"), ("EUR/USD", "EURUSD=X"), ("USD/JPY", "JPY=X")]
ROWS = 6                                                     # instruments per list page
SHOWN_S, CLOSED_S, OTHER_S, TICK_S = 60, 600, 900, 15        # refresh ages, and the pause between two requests

def parse_chart(j, now):
    """Yahoo chart JSON -> dict(price, prev, chg, hist, closed, fx)."""
    r = j["chart"]["result"][0]
    m = r["meta"]
    price = float(m["regularMarketPrice"])
    prev = m.get("chartPreviousClose") or m.get("previousClose")
    hist = [float(c) for c in (r.get("indicators", {}).get("quote") or [{}])[0].get("close") or [] if c is not None]
    reg = (m.get("currentTradingPeriod") or {}).get("regular") or {}
    closed = bool(reg) and not (reg.get("start", 0) <= now < reg.get("end", 0))
    return dict(price=price, prev=float(prev) if prev else None, hist=hist, closed=closed,
                chg=(price - float(prev)) / float(prev) * 100 if prev else None,
                fx=m.get("instrumentType") == "CURRENCY")

def fetch(symbol):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=15m&range=1d" % urllib.parse.quote(symbol)
    return parse_chart(http_json(url), time.time())

def next_target(sel, ages, closed):
    """Which instrument to request now: the one on screen when it is due, else the stalest other one, else nothing."""
    if ages[sel] > (CLOSED_S if closed else SHOWN_S):
        return sel
    other = max((i for i in range(len(ages)) if i != sel), key=lambda i: ages[i])
    return other if ages[other] > OTHER_S else None

class Feed:
    """Background thread: keeps one entry per instrument, asking politely (one request per tick, slower after errors)."""
    def __init__(self):
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.data, self.err, self.sel = {}, "", 0
        self.tried = {}                                        # instrument -> time of its last failed request
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def select(self, i):
        with self.lock:
            self.sel = i
        self.wake.set()
    def _run(self):
        fails = 0
        while True:
            self.wake.clear()
            now = time.time()
            with self.lock:
                sel = self.sel
                ages = [0.0 if now - self.tried.get(i, 0) < 120 else             # just failed: leave it for 2 minutes
                        now - self.data[i]["at"] if i in self.data else 1e9 for i in range(len(SYMBOLS))]
                closed = self.data.get(sel, {}).get("closed", False)
            t = next_target(sel, ages, closed)
            if t is not None:
                try:
                    d = fetch(SYMBOLS[t][1])
                    with self.lock:
                        self.data[t] = dict(d, at=time.time()); self.err = ""
                    fails = 0
                except Exception as e:
                    fails += 1
                    with self.lock:
                        self.err = type(e).__name__
                        self.tried[t] = time.time()
            self.wake.wait(min(600, TICK_S * (1 + fails * fails)))
    def get(self):
        with self.lock:
            return {i: dict(d) for i, d in self.data.items()}, self.err

def fmt_price(p, fx=False):
    a = abs(p)
    if fx and a < 20: return "%.4f" % p
    if a >= 1000: return "{:,.0f}".format(p)
    return "%.2f" % p

SP_H = 28
def chart_ys(vals, level):
    """Pixel rows (0 = top) for the prices, and for `level` (the previous close) when it is inside the range."""
    if len(vals) < 2:
        return [], None
    lo, hi = min(vals + [level]) if level else min(vals), max(vals + [level]) if level else max(vals)
    span = (hi - lo) or 1.0
    f = lambda v: int(round((SP_H - 1) * (1 - (v - lo) / span)))
    return [f(v) for v in vals], (f(level) if level else None)

class App:
    def __init__(self, persist=True):
        self.persist = persist
        d = {"sel": 0, "board": False}
        self.s = load_settings(d) if persist else d
        self.s["sel"] %= len(SYMBOLS)
        self.feed = Feed()
        self.feed.sel = self.s["sel"]
        self.hint_until = time.monotonic() + 8
    def start(self):
        self.feed.start()
    def stop(self): pass
    def on_key(self, key):
        if key in ("F9", "F10"):
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(SYMBOLS)
            self.feed.select(self.s["sel"])
        elif key == "F11":
            self.s["board"] = not self.s["board"]
        self.hint_until = time.monotonic() + 5
        if self.persist:
            save_settings(self.s)
    def view(self, data, err, now):
        sel = self.s["sel"]
        hint = time.monotonic() < self.hint_until
        if self.s["board"]:
            first = sel // ROWS * ROWS
            rows = []
            for i in range(first, min(first + ROWS, len(SYMBOLS))):
                d = data.get(i)
                rows.append((SYMBOLS[i][0], None if not d or d["chg"] is None else round(d["chg"], 2), i == sel))
            return dict(board=True, rows=rows, page=sel // ROWS + 1, pages=-(-len(SYMBOLS) // ROWS), hint=hint)
        d = data.get(sel)
        base = dict(board=False, name=SYMBOLS[sel][0], pos=sel + 1, err=err, hint=hint)
        if not d:
            return dict(base, wait=True)
        ys, level = chart_ys(d["hist"], d["prev"])
        return dict(base, wait=False, price=fmt_price(d["price"], d["fx"]), ys=ys, level=level, closed=d["closed"],
                    chg=None if d["chg"] is None else round(d["chg"], 2),
                    old=now - d["at"] > (3 * CLOSED_S if d["closed"] else 10 * SHOWN_S))
    def snapshot(self):
        data, err = self.feed.get()
        return self.view(data, err, time.time())

ACCENT = SYS_BLUE

def trend(chg, unknown):
    """Green for up, red for down, the given gray when the change is not known."""
    return unknown if chg is None else SYS_GREEN if chg >= 0 else SYS_RED

def pct(chg, unit="%"):
    """The change with its sign, -- when it is not known."""
    return "--" if chg is None else "%+.2f" % (chg + 0.0) + unit           # + 0.0 turns a rounded -0.0 into 0.0

def waiting(cv, err, source, hint):
    """Until the first quote arrives: LOADING, or NO DATA with the name of the error ("URLError" -> URL ERROR)."""
    if err:
        words = "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                        for i, c in enumerate(err)).upper()
        lines = wrap_text(words, 19)[:2]
        y = 24 if len(lines) < 2 else 18
        csmooth(cv, "NO DATA", y, 12, SYS_ORANGE, 0.17)
        for i, ln in enumerate(lines):
            size = fit_size(ln, R - L + 1, (8, 7))
            while smooth_width(ln, size) > R - L + 1:          # last resort for one very long word
                ln = ln[:-1]
            csmooth(cv, ln, y + 18 + i * 11, size, LABEL2)
        csmooth(cv, "RETRYING", y + 21 + len(lines) * 11, 7, GRAY2)
    else:
        csmooth(cv, "LOADING", 30, 12, LABEL2, 0.17)
        csmooth(cv, source, 50, 7, GRAY2)
    footer(cv, hint)

def big_number(cv, t):
    """The one big number of the page, at the largest size that fits the width."""
    size = fit_size(t, R - L + 1, range(20, 9, -1), 0.17)
    draw_smooth(cv, t, L, 33 - size, size, LABEL, 0.17)

def change_pill(cv, chg, tag, tag_color=LABEL2):
    """Under the number: the change as a rounded tag (black on green or red), and a word about it on the right."""
    t = pct(chg)
    cv.rrect(L, 37, smooth_width(t, 8, 0.17) + 10, 12, 6, trend(chg, GRAY5))
    draw_smooth(cv, t, L + 5, 39, 8, LABEL2 if chg is None else BLACK, 0.17)
    rsmooth(cv, tag, R, 39, 8, tag_color, 0.14)

def draw_chart(cv, ys, level, col):
    """Today's prices as a smooth line with a dot at its end; a dotted line marks the row `level` (None: no such line)."""
    y0, k = 52, 20.0 / (SP_H - 1)                              # ys are rows 0..SP_H-1: here they share 21 rows
    if level is not None:
        for x in range(L, R, 4):
            cv.rect(x, int(y0 + level * k + 0.5), 2, 1, GRAY3)
    pts = [(L + 1 + (R - L - 3) * i / (len(ys) - 1.0), y0 + 0.5 + y * k) for i, y in enumerate(ys)]
    cv.polyline(pts, 1.5, col)
    cv.dot(pts[-1][0], pts[-1][1], 2.2, col)

def page_dots(cv, page, pages, x, y):
    """One dot per page from x to the right, the current page bright."""
    for i in range(pages):
        cv.dot(x + 6 * i, y, 1.6, LABEL if i == page - 1 else GRAY3)

def render(s):
    cv = Canvas()
    if s["board"]:                                             # six instruments, each on its own rounded card
        for i, (name, chg, sel) in enumerate(s["rows"]):
            y, weight = 2 + i * 12, 0.17 if sel else 0.15
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY4 if sel else GRAY6)
            draw_smooth(cv, name, L + 3, y + 2, 8, LABEL if sel else LABEL2, weight)
            size = fit_size(pct(chg), R - L - 9 - smooth_width(name, 8, weight), (8, 7), 0.16)
            rsmooth(cv, pct(chg), R - 3, y + 10 - size, size, trend(chg, GRAY2), 0.16)
        if s["hint"]:
            footer(cv, "INS+< > MOVE  INS+3 ONE")
        else:
            page_dots(cv, s["page"], s["pages"], CX + 0.5 - 3 * (s["pages"] - 1), 80.5)
        return cv
    hint = "INS+< > NEXT  INS+3 LIST"
    header(cv, s["name"], ACCENT)
    if s["wait"]:
        waiting(cv, s["err"], "YAHOO FINANCE", hint)
        return cv
    big_number(cv, s["price"])
    change_pill(cv, s["chg"], "OLD" if s["old"] else "CLOSED" if s["closed"] else "TODAY", SYS_ORANGE if s["old"] else LABEL2)
    if len(s["ys"]) >= 2:                                      # the dotted line is the previous close
        draw_chart(cv, s["ys"], s["level"], trend(s["chg"], GRAY1))
    else:
        csmooth(cv, "NO CHART", 59, 7, GRAY2)
    if s["hint"]:
        footer(cv, hint)
    else:
        draw_smooth(cv, "YAHOO FINANCE", L, 77, 7, GRAY2)
        rsmooth(cv, "%d/%d" % (s["pos"], len(SYMBOLS)), R, 77, 7, GRAY2)
    return cv

# the shape of a real answer (trimmed), used by the previews and the checks
def _sample(symbol, price, prev, closes, kind="EQUITY", start=100, end=200):
    return {"chart": {"result": [{"meta": {
        "currency": "USD", "symbol": symbol, "instrumentType": kind, "regularMarketPrice": price,
        "chartPreviousClose": prev, "previousClose": prev, "regularMarketTime": 150,
        "currentTradingPeriod": {"regular": {"timezone": "EST", "start": start, "end": end, "gmtoffset": -18000}}},
        "timestamp": list(range(len(closes))), "indicators": {"quote": [{"close": closes}]}}], "error": None}}

def _app(**kw):
    a = App(persist=False)
    a.s.update(kw)
    a.hint_until = 0
    return a

def previews():
    up = [7340 + 2.6 * i + 9 * ((i * 5) % 7 - 3) for i in range(26)]
    down = [354 - 0.11 * i + 0.5 * ((i * 3) % 5 - 2) for i in range(27)]
    data = {0: dict(parse_chart(_sample("^GSPC", 7404.2, 7344.73, up, "INDEX"), 150), at=1000.0),
            7: dict(parse_chart(_sample("AAPL", 351.19, 354.0, down + [None]), 250), at=1000.0)}
    for i, chg in ((1, 1.12), (2, 0.35), (3, -0.64), (4, 0.08), (5, -1.31)):
        data[i] = dict(price=1.0, prev=1.0, chg=chg, hist=[], closed=False, fx=False, at=1000.0)
    one = _app().view(data, "", 1000.0)
    two = _app(sel=7).view(data, "", 1000.0)
    three = _app(sel=2, board=True).view(data, "", 1000.0)
    return [("1_index.png", one), ("2_stock_closed.png", two), ("3_list.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    d = parse_chart(_sample("AAPL", 351.19, 354.0, [350.7, None, 350.4, 351.19]), 150)
    check("quote", (d["price"], d["prev"], round(d["chg"], 3), d["hist"], d["closed"], d["fx"]),
          (351.19, 354.0, -0.794, [350.7, 350.4, 351.19], False, False))
    check("market closed outside the session", parse_chart(_sample("AAPL", 1, 1, [1, 1]), 250)["closed"], True)
    fxd = parse_chart(_sample("EURUSD=X", 1.0862, 1.086, [1.0861, 1.0862], "CURRENCY"), 150)
    check("currency pair", (fxd["fx"], fmt_price(fxd["price"], fxd["fx"])), (True, "1.0862"))
    check("price formats", [fmt_price(7404.2), fmt_price(351.19), fmt_price(159.87, True), fmt_price(52871.4)],
          ["7,404", "351.19", "159.87", "52,871"])
    try:
        parse_chart({"chart": {"result": None, "error": {"code": "Not Found"}}}, 0); check("bad answer raises", False, True)
    except (TypeError, KeyError, IndexError):
        pass
    n = len(SYMBOLS)
    check("on-screen instrument first", next_target(3, [1e9] * n, False), 3)
    ages = [10.0] * n; ages[5] = 1e9
    check("then the stalest other one", next_target(3, ages, False), 5)
    check("nothing to do when all are fresh", next_target(3, [10.0] * n, False), None)
    ages = [10.0] * n; ages[3] = 61.0
    check("on-screen one after a minute", next_target(3, ages, False), 3)
    check("closed market waits ten minutes", next_target(3, ages, True), None)
    check("chart rows with the previous close", chart_ys([2.0, 3.0], 1.0), ([14, 0], 27))
    a = _app()
    data = {0: dict(d, at=1000.0)}
    v = a.view(data, "", 1000.0)
    check("card", (v["name"], v["price"], v["chg"], v["closed"], v["old"], v["wait"]),
          ("S&P 500", "351.19", -0.79, False, False, False))
    a.on_key("F10")
    check("previous wraps and waits", (a.s["sel"], a.view(data, "", 1000.0)["wait"], a.feed.sel), (n - 1, True, n - 1))
    a.on_key("F9"); a.on_key("F11")
    b = a.view(data, "", 1000.0)
    check("list", (b["board"], len(b["rows"]), b["rows"][0], b["rows"][1][1], b["pages"]),
          (True, 6, ("S&P 500", -0.79, True), None, 3))
    check("old quote is flagged", _app().view(data, "", 1000.0 + 11 * SHOWN_S)["old"], True)
    for _, sn in previews() + [("", v), ("", b), ("", dict(v, hint=True, old=True)), ("", dict(b, hint=True)),
                               ("", _app(sel=6).view({}, "HTTPError", 0.0))]:
        render(sn)
    print("market sim:", "ok" if ok else "FAILED")
    return ok
