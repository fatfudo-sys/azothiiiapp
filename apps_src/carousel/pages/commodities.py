"""ROG AZOTH II commodities -- gold, silver, crude oil (WTI and Brent), natural gas and copper.

A board of the six front-month futures with price and change since the previous close; one of them can be
opened as a card with the big price, the change and today's chart.
Keys (only these are swallowed, normal typing is untouched):
  F9 open the selected one as a card (on the card: previous)   F10 next   F11 board / card   F12 quit
Data: Yahoo Finance chart data (symbols GC=F, SI=F, CL=F, BZ=F, NG=F, HG=F), an unofficial source without any
guarantee: it can be delayed and may stop working. Each price is refreshed every five minutes, one request at
a time. Not investment advice.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: urllib.parse
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F10", "INS+RIGHT": "F10", "INS+DOWN": "F11", "INS+ENTER": "F11"}
# name, Yahoo symbol, what one price is for, short name for the board
ITEMS = [("GOLD", "GC=F", "$/OZ", "GOLD"), ("SILVER", "SI=F", "$/OZ", "SILVER"), ("WTI OIL", "CL=F", "$/BBL", "WTI"),
         ("BRENT", "BZ=F", "$/BBL", "BRENT"), ("NAT GAS", "NG=F", "$/MMBTU", "GAS"), ("COPPER", "HG=F", "$/LB", "COPPER")]
POLL_S, RETRY_S, TICK_S, OLD_S = 300, 120, 4, 1800       # per item; after a failure; between requests; marked OLD
SP_H = 28

def parse_chart(j, now):
    """Yahoo chart JSON -> dict(price, prev, chg, hist, closed). Raises on an answer without a usable price."""
    r = j["chart"]["result"][0]
    m = r["meta"]
    price = float(m["regularMarketPrice"])
    if not (price == price and abs(price) < 1e12):
        raise ValueError("bad price")
    try:
        prev = float(m.get("chartPreviousClose") or m.get("previousClose") or 0)
    except (TypeError, ValueError):
        prev = 0.0
    quote = (r.get("indicators") or {}).get("quote") or [{}]
    hist = [float(c) for c in (quote[0] or {}).get("close") or [] if isinstance(c, (int, float)) and c == c]
    reg = (m.get("currentTradingPeriod") or {}).get("regular") or {}
    try:
        closed = bool(reg) and not (reg.get("start", 0) <= now < reg.get("end", 0))
    except TypeError:
        closed = False
    return dict(price=price, prev=prev if prev > 0 else None, hist=hist, closed=closed,
                chg=(price - prev) / prev * 100 if prev > 0 else None)

def fetch(symbol):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=15m&range=1d" % urllib.parse.quote(symbol)
    return parse_chart(http_json(url), time.time())

def pick(now, ats, tried, sel):
    """Which item to request now: one that is due (never loaded or older than POLL_S) and did not just fail;
    the stalest first, the one on screen before others of the same age. None when nothing is due."""
    due = [i for i in range(len(ats)) if now - ats[i] >= POLL_S and now - tried[i] >= RETRY_S]
    return min(due, key=lambda i: (ats[i], i != sel, i)) if due else None

class Feed:
    """Background thread: one entry per item, one request per tick, slower after errors."""
    def __init__(self):
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.data, self.err, self.sel = {}, "", 0
        self.tried = [0.0] * len(ITEMS)
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def select(self, i):
        with self.lock:
            self.sel = i
    def _run(self):
        fails = 0
        while True:
            self.wake.clear()
            now = time.time()
            with self.lock:
                ats = [self.data[i]["at"] if i in self.data else 0.0 for i in range(len(ITEMS))]
                t = pick(now, ats, self.tried, self.sel)
            if t is not None:
                try:
                    d = fetch(ITEMS[t][1])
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

def fmt_price(p, short=False):
    a = abs(p)
    if a >= (1000 if short else 10000): return "{:,.0f}".format(p)
    if a >= 1000: return "{:,.1f}".format(p)
    if a >= 10: return "%.2f" % p
    return "%.3f" % p

def chart_ys(vals, level):
    """Pixel rows (0 = top) for the prices, and for `level` (the previous close) when there is one."""
    if len(vals) < 2:
        return [], None
    lo, hi = (min(vals + [level]), max(vals + [level])) if level else (min(vals), max(vals))
    span = (hi - lo) or 1.0
    f = lambda v: int(round((SP_H - 1) * (1 - (v - lo) / span)))
    return [f(v) for v in vals], (f(level) if level else None)

class App:
    def __init__(self, persist=True):
        self.persist = persist
        d = {"sel": 0, "board": True}
        self.s = load_settings(d) if persist else d
        self.s["sel"] %= len(ITEMS)
        self.feed = Feed()
        self.feed.sel = self.s["sel"]
        self.hint_until = time.monotonic() + 8
    def start(self):
        self.feed.start()
    def stop(self): pass
    def on_key(self, key):
        step = 0
        if key == "F9":
            if self.s["board"]:
                self.s["board"] = False
            else:
                step = -1
        elif key == "F10":
            step = 1
        elif key == "F11":
            self.s["board"] = not self.s["board"]
        if step:
            self.s["sel"] = (self.s["sel"] + step) % len(ITEMS)
            self.feed.select(self.s["sel"])
        self.hint_until = time.monotonic() + 5
        if self.persist:
            save_settings(self.s)
    def view(self, data, err, now):
        sel = self.s["sel"]
        hint = time.monotonic() < self.hint_until
        if self.s["board"]:
            rows = []
            for i in range(len(ITEMS)):
                d = data.get(i)
                rows.append((ITEMS[i][3], fmt_price(d["price"], True) if d else "--",
                             None if not d or d["chg"] is None else round(d["chg"], 2), i == sel))
            state = ("" if data and all(now - d["at"] <= OLD_S for d in data.values()) else "OLD" if data
                     else "NO DATA" if err else "LOADING")
            return dict(board=True, rows=rows, state=state, hint=hint)
        d = data.get(sel)
        base = dict(board=False, name=ITEMS[sel][0], unit=ITEMS[sel][2], pos=sel + 1, err=err, hint=hint)
        if not d:
            return dict(base, wait=True)
        ys, level = chart_ys(d["hist"], d["prev"])
        return dict(base, wait=False, price=fmt_price(d["price"]), ys=ys, level=level, closed=d["closed"],
                    chg=None if d["chg"] is None else round(d["chg"], 2), old=now - d["at"] > OLD_S)
    def snapshot(self):
        data, err = self.feed.get()
        return self.view(data, err, time.time())

ACCENT = SYS_YELLOW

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

def render(s):
    cv = Canvas()
    if s["board"]:                                             # six rows, each on its own rounded card
        for i, (name, price, chg, sel) in enumerate(s["rows"]):
            y, weight = 2 + i * 12, 0.17 if sel else 0.15
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY4 if sel else GRAY6)
            draw_smooth(cv, name, L + 3, y + 2, 8, LABEL if sel else LABEL2, weight)
            rsmooth(cv, price, R - 39, y + 2, 8, LABEL if sel else LABEL2, 0.15)
            rsmooth(cv, pct(chg), R - 3, y + 3, 7, trend(chg, GRAY2), 0.16)
        if s["hint"]:
            footer(cv, "%s NEXT  %s OPEN" % (ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS)))
        elif s["state"]:
            footer(cv, s["state"] + (" - YAHOO FINANCE" if s["state"] != "OLD" else " DATA"),
                   GRAY2 if s["state"] == "LOADING" else SYS_ORANGE)
        else:
            footer(cv, "YAHOO FINANCE", GRAY2)
        return cv
    hint = "%s NEXT  %s LIST" % (ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS))
    header(cv, s["name"], ACCENT, s["unit"])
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
        rsmooth(cv, "%d/%d" % (s["pos"], len(ITEMS)), R, 77, 7, GRAY2)
    return cv

# the shape of a real answer (trimmed), used by the previews and the checks
def _sample(symbol, price, prev, closes, start=100, end=200):
    return {"chart": {"result": [{"meta": {
        "currency": "USD", "symbol": symbol, "instrumentType": "FUTURE", "regularMarketPrice": price,
        "chartPreviousClose": prev, "previousClose": prev, "regularMarketTime": 150,
        "currentTradingPeriod": {"regular": {"timezone": "EST", "start": start, "end": end, "gmtoffset": -18000}}},
        "timestamp": list(range(len(closes))), "indicators": {"quote": [{"close": closes}]}}], "error": None}}

def _app(**kw):
    a = App(persist=False)
    a.s.update(kw)
    a.hint_until = 0
    return a

def _canned():
    gold = [3628 + 0.9 * i + 5 * ((i * 5) % 7 - 3) for i in range(40)]
    oil = [59.4 - 0.022 * i + 0.12 * ((i * 3) % 5 - 2) for i in range(44)]
    data = {0: parse_chart(_sample("GC=F", 3652.0, 3627.7, gold), 150),
            1: parse_chart(_sample("SI=F", 41.385, 41.02, [41.0, 41.2, 41.385]), 150),
            2: parse_chart(_sample("CL=F", 58.41, 59.32, oil + [None]), 250),
            3: parse_chart(_sample("BZ=F", 62.07, 62.95, [62.9, 62.4, 62.07]), 150),
            4: parse_chart(_sample("NG=F", 4.612, 4.495, [4.5, 4.58, 4.612]), 150),
            5: parse_chart(_sample("HG=F", 5.1235, 5.127, [5.12, 5.13, 5.1235]), 150)}
    return {i: dict(d, at=1000.0) for i, d in data.items()}

def previews():
    data = _canned()
    return [("1_board.png", _app().view(data, "", 1000.0)),
            ("2_gold.png", _app(board=False).view(data, "", 1000.0)),
            ("3_oil_closed.png", _app(board=False, sel=2).view(data, "", 1000.0))]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    d = parse_chart(_sample("GC=F", 3652.0, 3627.7, [3630.5, None, 3641.0, 3652.0]), 150)
    check("quote", (d["price"], d["prev"], round(d["chg"], 3), d["hist"], d["closed"]),
          (3652.0, 3627.7, 0.67, [3630.5, 3641.0, 3652.0], False))
    check("market closed outside the session", parse_chart(_sample("CL=F", 1, 1, [1, 1]), 250)["closed"], True)
    odd = _sample("NG=F", "4.5", None, ["x", 4.4, None])
    del odd["chart"]["result"][0]["meta"]["currentTradingPeriod"]
    d2 = parse_chart(odd, 150)
    check("odd fields", (d2["price"], d2["prev"], d2["chg"], d2["hist"], d2["closed"]), (4.5, None, None, [4.4], False))
    bare = {"chart": {"result": [{"meta": {"regularMarketPrice": 9}}]}}
    check("only a price", parse_chart(bare, 0)["hist"], [])
    for name, bad in (("no result", {"chart": {"result": None, "error": {"code": "Not Found"}}}), ("empty", {}),
                      ("no price", {"chart": {"result": [{"meta": {}}]}}),
                      ("nan", _sample("GC=F", float("nan"), 1, []))):
        try:
            parse_chart(bad, 0); check(name + " raises", False, True)
        except (TypeError, KeyError, IndexError, ValueError):
            pass
    check("price formats", [fmt_price(3652.0), fmt_price(41.385), fmt_price(4.612), fmt_price(12345.6), fmt_price(58.41)],
          ["3,652.0", "41.38", "4.612", "12,346", "58.41"])
    check("change text", [pct(0.674), pct(-1.5), pct(-0.0), pct(None)], ["+0.67%", "-1.50%", "+0.00%", "--"])
    n = len(ITEMS)
    check("on-screen item first", pick(1e6, [0.0] * n, [0.0] * n, 3), 3)
    ats = [1e6 - 10] * n; ats[5] = 1e6 - 400; ats[2] = 1e6 - 900
    check("then the stalest due one", pick(1e6, ats, [0.0] * n, 3), 2)
    tried = [0.0] * n; tried[2] = 1e6 - 30
    check("one that just failed waits", pick(1e6, ats, tried, 3), 5)
    check("nothing due within five minutes", pick(1e6, [1e6 - 299] * n, [0.0] * n, 0), None)
    check("chart rows with the previous close", chart_ys([2.0, 3.0], 1.0), ([14, 0], 27))
    check("chart needs two points", chart_ys([2.0], 1.0), ([], None))
    data = _canned()
    a = _app()
    b = a.view(data, "", 1000.0)
    check("board", (b["board"], len(b["rows"]), b["rows"][0], b["rows"][2], b["state"]),
          (True, 6, ("GOLD", "3,652", 0.67, True), ("WTI", "58.41", -1.53, False), ""))
    a.on_key("F10")
    check("F10 next on the board", (a.s["sel"], a.s["board"], a.feed.sel), (1, True, 1))
    a.on_key("F9")
    v = a.view(data, "", 1000.0)
    check("F9 opens the card", (v["board"], v["name"], v["unit"], v["price"], v["chg"], v["wait"], v["old"]),
          (False, "SILVER", "$/OZ", "41.38", 0.89, False, False))
    a.on_key("F9"); a.on_key("F9")
    check("F9 on the card goes back and wraps", a.s["sel"], n - 1)
    a.on_key("F10")
    check("F10 wraps forward", a.s["sel"], 0)
    a.on_key("F11")
    check("F11 back to the board", a.s["board"], True)
    a.on_key("F8")
    check("other keys change nothing", (a.s["sel"], a.s["board"]), (0, True))
    check("old quote is flagged", _app(board=False).view(data, "", 1000.0 + OLD_S + 1)["old"], True)
    check("board states", [_app().view({}, "", 0.0)["state"], _app().view({}, "URLError", 0.0)["state"],
                           _app().view(data, "URLError", 1000.0 + OLD_S + 1)["state"]], ["LOADING", "NO DATA", "OLD"])
    part = _app().view({4: data[4]}, "", 1000.0)
    check("rows without data", (part["rows"][0][1:3], part["rows"][4][1]), (("--", None), "4.612"))
    w = _app(board=False, sel=3).view({4: data[4]}, "HTTPError", 0.0)
    check("card waits for its own quote", (w["wait"], w["err"]), (True, "HTTPError"))
    for _, sn in previews() + [("", b), ("", v), ("", dict(v, hint=True, old=True, chg=None, ys=[])), ("", dict(b, hint=True)),
                               ("", part), ("", w), ("", dict(w, err="")), ("", _app().view({}, "URLError", 0.0)),
                               ("", _app().view(data, "", 9e9))]:
        render(sn)
    print("commodities sim:", "ok" if ok else "FAILED")
    return ok
