"""ROG AZOTH II stock ticker -- TAIEX, 0050 and ASUS (2357): live price, best bid / ask and a K-line chart.

Price, change since the previous close, best ASK (sell price) and BID (buy price), volume in lots, and a chart of
15-minute candles (K-line) whose newest candle follows the live price. Taiwan colours: red = up, green = down.
Keys (only these are swallowed, normal typing is untouched):
  INS next symbol   INS+RIGHT / INS+LEFT next / previous symbol   INS+BACKSPACE back to 0050
  spare keys: F9 next   F10 previous   F11 0050   F12 quit
Data: the TWSE public real-time feed (mis.twse.com.tw) for price, bid / ask and volume, every 5 s while the market
is open (every minute when it is shut); Yahoo Finance chart data (unofficial, no guarantee) for the candles, every
60 s (10 minutes when shut), and for the price when TWSE does not answer. Only the ticker symbol is sent.
Informational only -- not investment advice.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: ssl, urllib.parse
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): tap = next symbol, INS+RIGHT / LEFT = next / previous, INS+BACKSPACE = 0050
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+BACKSPACE": "F11", "INS+ENTER": None}
# label, TWSE code, market, Yahoo symbol, is_index
SYMS = [("TAIEX", "t00", "tse", "^TWII", True), ("0050", "0050", "tse", "0050.TW", False),
        ("ASUS 2357", "2357", "tse", "2357.TW", False)]
HOME = 1                                       # 0050, where the first version started
N_CANDLES = 29                                 # 4 px each
QUOTE_S, QUOTE_SHUT_S, CANDLE_S, CANDLE_SHUT_S = 5, 60, 60, 600
UP, DOWN = SYS_RED, SYS_GREEN                  # Taiwan: red up, green down
ACCENT = SYS_BLUE
TOP, BOT = 50, 73                              # chart rows

def market_open(t):
    """Is the Taiwan stock market in its regular session (Mon-Fri 9:00-13:30 Taipei time, holidays not known)?"""
    g = time.gmtime(t + 8 * 3600)
    return g.tm_wday < 5 and 9 * 60 <= g.tm_hour * 60 + g.tm_min < 13 * 60 + 30

def _num(s):
    try:
        v = float(s)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None

def get_json(url, timeout=15):
    # TWSE's certificate lacks a Subject Key Identifier, which Python 3.13+ rejects under VERIFY_X509_STRICT.
    # Keep full chain + hostname verification, just drop that one strictness flag.
    ctx = ssl.create_default_context()
    ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        data = r.read(1_000_001)
    if len(data) > 1_000_000:
        raise ValueError("response too large")
    return json.loads(data.decode("utf-8"))

def parse_quote(j, last_trade, code):
    """TWSE getStockInfo JSON -> dict(price, prev, bid, ask, vol, time). `last_trade` keeps the last traded price per
    code, because z is '-' in a tick without a trade."""
    m = j["msgArray"][0]
    z = _num(m.get("z"))
    if z is not None:
        last_trade[code] = z
    price = last_trade.get(code) or _num(m.get("o")) or _num(m.get("y"))
    if not price:
        raise ValueError("no price")
    first = lambda k: _num((m.get(k) or "").split("_")[0])
    return dict(price=price, prev=_num(m.get("y")) or price, bid=first("b"), ask=first("a"),
                vol=int(_num(m.get("v")) or 0), time=str(m.get("t", ""))[:5])

def parse_candles(j):
    """Yahoo chart JSON -> (last N_CANDLES candles (open, high, low, close), the price from its header or None)."""
    r = j["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    cs = [(o, h, l, c) for o, h, l, c in zip(q["open"], q["high"], q["low"], q["close"]) if None not in (o, h, l, c)]
    m = r.get("meta") or {}
    price, prev = _num(m.get("regularMarketPrice")), _num(m.get("previousClose") or m.get("chartPreviousClose"))
    t = m.get("regularMarketTime")
    head = None
    if price:
        head = dict(price=price, prev=prev or price, bid=None, ask=None, vol=int(m.get("regularMarketVolume") or 0) // 1000,
                    time=time.strftime("%H:%M", time.gmtime(t + 8 * 3600)) if isinstance(t, int) else "")
    return cs[-N_CANDLES:], head

def fetch_quote(i, last_trade):
    _, code, market, _, _ = SYMS[i]
    url = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=%s_%s.tw&json=1&delay=0" % (market, code)
    return parse_quote(get_json(url, 10), last_trade, code)

def fetch_candles(i):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?interval=15m&range=5d" % urllib.parse.quote(SYMS[i][3])
    return parse_candles(get_json(url))

def due(now, next_at, is_open):
    """Which requests are due for the symbol on screen: ['quote', 'candles'] in that order."""
    return [k for k in ("quote", "candles") if now >= next_at.get(k, 0.0)]

class Feed:
    """Background thread for the symbol on screen: TWSE quote and Yahoo candles, each at its own pace, slower after
    errors and while the market is shut. Data of the other symbols is kept, so switching back is instant."""
    def __init__(self, sel, clock=time.time, quote=fetch_quote, candles=fetch_candles):
        self.clock, self.quote, self.candles = clock, quote, candles
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.sel, self.err = sel, ""                           # err: the last failure while any source is failing
        self.q, self.c, self.head = {}, {}, {}                 # symbol -> (data, fetched at)
        self.next_at, self.fails, self.last_trade = {}, {}, {}
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def select(self, i):
        with self.lock:
            self.sel = i
            self.next_at, self.fails, self.err = {}, {}, ""   # the new symbol: ask at once
        self.wake.set()
    def step(self):
        """One round: make the requests that are due. Returns how long to wait before the next round."""
        now = self.clock()
        with self.lock:
            sel, plan = self.sel, due(now, self.next_at, market_open(now))
        shut = not market_open(now)
        for job in plan:
            try:
                if job == "quote":
                    d = self.quote(sel, self.last_trade)
                else:
                    cs, head = self.candles(sel)
                with self.lock:
                    if sel != self.sel:
                        return 0.1                             # switched meanwhile: drop it, start over
                    if job == "quote":
                        self.q[sel] = (d, now)
                    else:
                        self.c[sel] = (cs, now)
                        if head:
                            self.head[sel] = (head, now)
                    self.fails[job] = 0
                    if not any(self.fails.values()):
                        self.err = ""
                    self.next_at[job] = now + ((QUOTE_SHUT_S if shut else QUOTE_S) if job == "quote" else
                                               (CANDLE_SHUT_S if shut else CANDLE_S))
            except Exception as e:
                with self.lock:
                    self.err = type(e).__name__
                    n = self.fails[job] = self.fails.get(job, 0) + 1
                    self.next_at[job] = now + min(600, 30 * n)
        return 1.0
    def _run(self):
        while True:
            self.wake.clear()
            try:
                pause = self.step()
            except Exception:
                pause = 30
            self.wake.wait(pause)
    def get(self):
        with self.lock:
            return dict(q=dict(self.q), c=dict(self.c), head=dict(self.head), err=self.err)

def fmt_price(p, is_index):
    if is_index:
        return "{:,.2f}".format(p)
    return "%.2f" % p if p < 100 else "%.1f" % p

def candle_rows(cs, price, prev):
    """Candles -> pixel rows [(high, low, open, close, up)] between TOP and BOT, and the row of the previous close
    (None when it is outside the range). The newest candle follows the live price."""
    cs = list(cs)
    if not cs:
        return [], None
    o, h, l, c = cs[-1]
    cs[-1] = (o, max(h, price), min(l, price), price)
    hi, lo = max(x[1] for x in cs), min(x[2] for x in cs)
    span = (hi - lo) or 1.0
    y = lambda v: BOT - int(round((v - lo) / span * (BOT - TOP)))
    rows = [(y(h), y(l), y(o), y(c), c >= o) for o, h, l, c in cs]
    return rows, (y(prev) if lo <= prev <= hi else None)

class App:
    def __init__(self, persist=True, saved=None, mono=time.monotonic, clock=time.time):
        self.persist, self.mono, self.clock = persist, mono, clock
        d = {"sel": HOME}
        s = saved if saved is not None else load_settings(d) if persist else d
        self.s = {"sel": s["sel"] % len(SYMS) if type(s.get("sel")) is int else HOME}
        self.feed = Feed(self.s["sel"], clock)
        self.hint_until = mono() + 8
    def start(self):
        self.feed.start()
    def stop(self): pass
    def on_key(self, key):
        i = self.s["sel"]
        if key in ("F9", "F10"):
            self.s["sel"] = (i + (1 if key == "F9" else -1)) % len(SYMS)
        elif key == "F11":
            self.s["sel"] = HOME
        if self.s["sel"] != i:
            self.feed.select(self.s["sel"])
            if self.persist:
                save_settings(self.s)
        self.hint_until = self.mono() + 5
    def view(self, data, now):
        sel = self.s["sel"]
        label, _, _, _, is_index = SYMS[sel]
        base = dict(name=label, pos=sel, index=is_index, hint=self.mono() < self.hint_until, err=data["err"])
        q, head = data["q"].get(sel), data["head"].get(sel)
        is_open = market_open(now)
        if q and head and now - q[1] > 300 and head[1] > q[1]:  # TWSE has gone quiet: Yahoo's newer price
            q = None
        got, src = (q, "TWSE") if q else (head, "YAHOO") if head else (None, "")
        if not got:
            return dict(base, wait=True)
        d, at = got
        chg = d["price"] - d["prev"]
        pct = chg / d["prev"] * 100 if d["prev"] else 0.0
        cs = data["c"].get(sel)
        rows, level = candle_rows(cs[0], d["price"], d["prev"]) if cs else ([], None)
        return dict(base, wait=False, src=src, price=fmt_price(d["price"], is_index), dir=(chg > 0) - (chg < 0),
                    chg=("%+.2f" if d["price"] < 1000 else "%+.1f") % chg, pct="%+.2f%%" % (pct + 0.0),
                    bid=None if is_index or not d["bid"] else fmt_price(d["bid"], False),
                    ask=None if is_index or not d["ask"] else fmt_price(d["ask"], False),
                    vol=None if is_index else d["vol"], time=d["time"], shut=not is_open,
                    old=now - at > (180 if is_open else 1800), rows=rows, level=level)
    def snapshot(self):
        return self.view(self.feed.get(), self.clock())

def dir_color(d, flat=LABEL2):
    return UP if d > 0 else DOWN if d < 0 else flat

def render(s):
    cv = Canvas()
    hint = "INS NEXT  INS+< BACK"
    if s["wait"]:
        header(cv, s["name"], ACCENT)
        if s["err"]:
            csmooth(cv, "NO DATA", 24, 12, SYS_ORANGE, 0.17)
            csmooth(cv, s["err"].upper()[:18], 42, 8, LABEL2)
            csmooth(cv, "RETRYING", 56, 7, GRAY2)
        else:
            csmooth(cv, "LOADING", 30, 12, LABEL2, 0.17)
            csmooth(cv, "TWSE / YAHOO", 50, 7, GRAY2)
        footer(cv, hint)
        return cv
    warn = s["old"] or s["err"]
    header(cv, s["name"], ACCENT, "OLD" if s["old"] else s["time"], SYS_ORANGE if warn else LABEL2)
    col = dir_color(s["dir"])
    width = R - L + 1 if s["index"] else 60
    size = fit_size(s["price"], width, range(20, 9, -1), 0.17)
    draw_smooth(cv, s["price"], L, 31 - size, size, LABEL, 0.17)
    pill = smooth_width(s["pct"], 8, 0.17) + 10
    cv.rrect(L, 35, pill, 12, 6, GRAY5 if not s["dir"] else col)
    draw_smooth(cv, s["pct"], L + 5, 37, 8, LABEL2 if not s["dir"] else BLACK, 0.17)
    draw_smooth(cv, s["chg"], L + pill + 4, 37, 8, col, 0.16)
    if not s["index"]:                                         # best ask (sell price) above best bid (buy price)
        for row, (name, v, c) in enumerate((("ASK", s["ask"], DOWN), ("BID", s["bid"], UP))):
            y = 12 + row * 11
            draw_smooth(cv, name, 86, y + 1, 7, GRAY1, 0.15)
            size = fit_size(v or "--", R - 104, (8, 7), 0.16)
            rsmooth(cv, v or "--", R, y + 8 - size, size, c if v else GRAY2, 0.16)
    if s["rows"]:
        if s["level"] is not None:
            for x in range(X0, X1 + 1, 4):
                cv.rect(x, s["level"], 2, 1, GRAY3)            # previous-close reference line
        x = X1 - len(s["rows"]) * 4 + 1
        for yh, yl, yo, yc, up in s["rows"]:
            c = UP if up else DOWN
            cv.rect(x + 1, yh, 1, max(1, yl - yh + 1), c)      # wick
            b0, b1 = sorted((yo, yc))
            cv.rect(x, b0, 3, max(1, b1 - b0 + 1), c)          # body
            x += 4
    else:
        csmooth(cv, "NO CHART", 59, 7, GRAY2)
    if s["hint"]:
        footer(cv, hint)
    else:
        draw_smooth(cv, s["src"], L, 77, 7, GRAY2)
        for k in range(len(SYMS)):
            cv.dot(CX - 6 + 6 * k, 80.5, 1.6, LABEL if k == s["pos"] else GRAY3)
        if s["vol"] is not None:
            rsmooth(cv, "V {:,}".format(s["vol"]), R, 77, 7, GRAY1)
        elif s["shut"]:
            rsmooth(cv, "CLOSED", R, 77, 7, GRAY1)
    return cv

# trimmed real answers: a TWSE getStockInfo line and a Yahoo chart (0050.TW, 2 Dec 2026)
TWSE_0050 = {"msgArray": [{"a": "97.35_97.40_97.45_97.50_97.55_", "b": "97.30_97.25_97.20_97.15_97.10_", "c": "0050",
                           "d": "20261202", "ex": "tse", "h": "100.20", "l": "96.75", "n": "元大台灣50",
                           "o": "99.00", "t": "13:30:00", "v": "131764", "y": "97.90", "z": "97.30"}],
             "rtcode": "0000", "rtmessage": "OK"}
TWSE_NO_TRADE = {"msgArray": [dict(TWSE_0050["msgArray"][0], z="-", a="-", b="-", t="13:31:05")]}
TWSE_INDEX = {"msgArray": [{"c": "t00", "ex": "tse", "n": "發行量加權股價指數",
                            "o": "41150.20", "h": "41330.41", "l": "41055.88", "t": "13:30:00", "v": "512345",
                            "y": "41119.60", "z": "41252.01"}]}

def _yahoo(price, prev, closes, vol=131764389, t=1796189401):
    opens = [closes[0]] + closes[:-1]
    return {"chart": {"result": [{"meta": {"currency": "TWD", "symbol": "0050.TW", "regularMarketPrice": price,
                                           "previousClose": prev, "chartPreviousClose": 92.85,
                                           "regularMarketVolume": vol, "regularMarketTime": t},
                                  "timestamp": list(range(len(closes))),
                                  "indicators": {"quote": [{"open": opens, "close": closes,
                                                            "high": [None if None in (a, b) else max(a, b) + 0.15
                                                                     for a, b in zip(opens, closes)],
                                                            "low": [None if None in (a, b) else min(a, b) - 0.15
                                                                    for a, b in zip(opens, closes)],
                                                            "volume": [1] * len(closes)}]}}], "error": None}}

WAVE = [97.9 + 1.6 * math.sin(i / 4.0) - 0.04 * i + 0.3 * ((i * 7) % 5 - 2) / 2 for i in range(40)]
OPEN_T = 1796173200.0 + 2.5 * 3600                          # Wed 2 Dec 2026, 11:30 in Taipei
SHUT_T = 1796173200.0 + 7.5 * 3600                          # the same day, 16:30

class FakeMono:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def _app(sel=HOME, now=OPEN_T):
    a = App(persist=False, saved={"sel": sel}, mono=FakeMono(), clock=lambda: now)
    a.hint_until = 0
    return a

def _data(sel, quote=None, candles=None, at=OPEN_T, err=""):
    lt = {}
    d = dict(q={}, c={}, head={}, err=err)
    if quote:
        d["q"][sel] = (parse_quote(quote, lt, SYMS[sel][1]), at)
    if candles:
        cs, head = parse_candles(candles)
        d["c"][sel] = (cs, at)
        if head:
            d["head"][sel] = (head, at)
    return d

def previews():
    one = _app().view(_data(1, TWSE_0050, _yahoo(97.3, 97.9, WAVE)), OPEN_T)
    idx = [41119 + 60 * math.sin(i / 5.0) + 3.1 * i + 25 * ((i * 7) % 5 - 2) for i in range(40)]
    two = _app(0, SHUT_T).view(_data(0, TWSE_INDEX, _yahoo(41252.01, 41119.6, idx), at=SHUT_T - 60), SHUT_T)
    up = [790 + 6 * math.sin(i / 3.0) + 0.5 * i for i in range(40)]
    three = _app(2).view(_data(2, None, _yahoo(813.0, 807.0, up, 4821000), at=OPEN_T - 40, err="URLError"), OPEN_T)
    return [("1_0050.png", one), ("2_taiex_closed.png", two), ("3_asus_yahoo.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    lt = {}
    q = parse_quote(TWSE_0050, lt, "0050")
    check("quote", q, dict(price=97.3, prev=97.9, bid=97.3, ask=97.35, vol=131764, time="13:30"))
    q = parse_quote(TWSE_NO_TRADE, lt, "0050")
    check("a tick without a trade keeps the last price", (q["price"], q["bid"], q["ask"], q["time"]),
          (97.3, None, None, "13:31"))
    check("no trade yet today: the open", parse_quote(TWSE_NO_TRADE, {}, "0050")["price"], 99.0)
    try:
        parse_quote({"msgArray": []}, {}, "x"); check("empty answer is refused", "accepted", "error")
    except (IndexError, KeyError, ValueError):
        pass
    cs, head = parse_candles(_yahoo(97.3, 97.9, WAVE + [None]))
    check("candles: last 29, gaps dropped", (len(cs), cs[-1][3], head["price"], head["prev"], head["vol"], head["time"]),
          (29, WAVE[-1], 97.3, 97.9, 131764, "13:30"))
    rows, level = candle_rows([(1.0, 3.0, 1.0, 2.0), (2.0, 2.5, 1.5, 2.0)], 2.4, 2.0)
    check("chart rows, newest follows the price", (rows[0][:2], rows[1][3], level), ((TOP, BOT), 57, 61))
    check("previous close outside the range", candle_rows([(1, 2, 1, 2)], 2, 5)[1], None)
    check("prices", [fmt_price(97.35, False), fmt_price(621.0, False), fmt_price(41252.01, True)],
          ["97.35", "621.0", "41,252.01"])
    check("market hours", [market_open(t) for t in (OPEN_T, SHUT_T, OPEN_T - 3 * 3600, OPEN_T + 3 * 86400)],
          [True, False, False, False])
    v = _app().view(_data(1, TWSE_0050, _yahoo(97.3, 97.9, WAVE)), OPEN_T)
    check("card", (v["name"], v["price"], v["chg"], v["pct"], v["dir"], v["ask"], v["bid"], v["vol"], v["src"], v["old"]),
          ("0050", "97.30", "-0.60", "-0.61%", -1, "97.35", "97.30", 131764, "TWSE", False))
    v2 = _app(0).view(_data(0, TWSE_INDEX), OPEN_T)
    check("index: no bid / ask / volume, no chart yet", (v2["bid"], v2["vol"], v2["dir"], v2["rows"]), (None, None, 1, []))
    v3 = _app(2).view(_data(2, None, _yahoo(621.0, 605.0, WAVE)), OPEN_T)
    check("TWSE silent: Yahoo's price", (v3["src"], v3["price"], v3["vol"]), ("YAHOO", "621.0", 131764))
    check("old quote flagged", _app().view(_data(1, TWSE_0050, at=OPEN_T - 200), OPEN_T)["old"], True)
    check("nothing yet", _app().view(_data(1, err="URLError"), OPEN_T)["wait"], True)
    # the feed: a fake clock and fake sources
    t = [OPEN_T]
    calls = []
    def quote(i, lt):
        calls.append(("q", i))
        if i == 2:
            raise OSError("down")
        return parse_quote(TWSE_0050, lt, "0050")
    def candles(i):
        calls.append(("c", i))
        return parse_candles(_yahoo(97.3, 97.9, WAVE))
    f = Feed(1, lambda: t[0], quote, candles)
    f.step()
    check("first round asks for both", calls, [("q", 1), ("c", 1)])
    t[0] += 3; f.step(); t[0] += 2; f.step()
    check("quote every 5 s, candles every 60 s", calls[2:], [("q", 1)])
    f.select(2); f.step()
    check("a new symbol at once; errors recorded", (calls[3:], f.get()["err"], f.next_at["quote"] - t[0]),
          ([("q", 2), ("c", 2)], "OSError", 30))
    check("the other symbol's data is kept", sorted(f.get()["q"]), [1])
    t[0] = SHUT_T; f.select(1); f.step(); n = len(calls)
    t[0] += 30; f.step()
    check("slower while the market is shut", len(calls), n)
    a = _app()
    a.on_key("F9")
    check("next symbol", (a.s["sel"], a.feed.sel), (2, 2))
    a.on_key("F9"); a.on_key("F9")
    check("wraps", a.s["sel"], 1)
    a.on_key("F10"); a.on_key("F11")
    check("previous, then home", a.s["sel"], HOME)
    check("saved symbol", (App(persist=False, saved={"sel": 2}).s["sel"], App(persist=False, saved={"sel": 5}).s["sel"],
                           App(persist=False, saved={"sel": "x"}).s["sel"]), (2, 2, HOME))
    check("INS chords", ins_table(KEYS, INS_KEYS),
          {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+BACKSPACE": "F11", "INS+1": "F9", "INS+2": "F10",
           "INS+3": "F11", "INS+ESC": "QUIT"})
    for _, sn in previews() + [("", v), ("", v2), ("", v3), ("", dict(v, hint=True, old=True, err="X")),
                               ("", _app().view(_data(1, err="URLError"), OPEN_T)), ("", _app().view(_data(1), OPEN_T)),
                               ("", dict(v, price="1,234,567.00", chg="+12345.6", pct="+10.00%"))]:
        render(sn)
    print("stock sim:", "ok" if ok else "FAILED")
    return ok
