"""ROG AZOTH II crypto ticker.

One coin at a time: price, change over the last 24 hours and a 24-hour chart, for ten major coins
in US dollars, euros, pounds or yen. Prices refresh every two minutes.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS or INS+RIGHT next coin   INS+LEFT previous coin   INS+ENTER next currency (USD / EUR / GBP / JPY)
  INS+ESC quit   (INS+1/2/3 work too)
  Spare keys: F9 next coin   F10 previous coin   F11 next currency   F12 quit
Data provided by CoinGecko (free public API, no key). If CoinGecko cannot be reached, the coin on screen is
read from Coinbase Exchange instead (US dollars only). Not investment advice; prices can be delayed.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
COINS = [("BTC", "bitcoin"), ("ETH", "ethereum"), ("SOL", "solana"), ("XRP", "ripple"), ("BNB", "binancecoin"),
         ("DOGE", "dogecoin"), ("ADA", "cardano"), ("TRX", "tron"), ("LTC", "litecoin"), ("DOT", "polkadot")]
FIATS = ("usd", "eur", "gbp", "jpy")
POLL_S = 120
GECKO = ("https://api.coingecko.com/api/v3/coins/markets?vs_currency=%s&ids=%s&sparkline=true"
         "&price_change_percentage=24h")

def parse_markets(j):
    """CoinGecko /coins/markets -> {coin id: (price, 24 h change in % or None, last 24 hourly prices)}."""
    out = {}
    for x in j:
        if x.get("current_price") is None:
            continue
        hist = [float(p) for p in ((x.get("sparkline_in_7d") or {}).get("price") or []) if p is not None][-24:]
        chg = x.get("price_change_percentage_24h")
        out[x["id"]] = (float(x["current_price"]), None if chg is None else float(chg), hist)
    return out

def parse_coinbase(stats, candles):
    """Coinbase Exchange product stats + hourly candles [time, low, high, open, close, volume] -> the same tuple."""
    last, opened = float(stats["last"]), float(stats["open"])
    hist = [float(c[4]) for c in sorted(candles)[-24:]]
    return last, ((last - opened) / opened * 100 if opened else None), hist

def fmt_price(p):
    a = abs(p)
    if a >= 1000: return "{:,.0f}".format(p)
    if a >= 1: return "%.2f" % p
    if a >= 0.01: return "%.4f" % p
    return "%.6f" % p

SP_H = 28                                                    # chart height in pixels
def chart_ys(vals):
    """Scale a price series to pixel rows (0 = top of the chart)."""
    if len(vals) < 2:
        return []
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    return [int(round((SP_H - 1) * (1 - (v - lo) / span))) for v in vals]

class App:
    def __init__(self, persist=True):
        self.persist = persist
        d = {"coin": 0, "fiat": "usd"}
        self.s = load_settings(d) if persist else d
        self.s["coin"] %= len(COINS)
        if self.s["fiat"] not in FIATS: self.s["fiat"] = "usd"
        self.poller = Poller(self._fetch, POLL_S)
        self.hint_until = time.monotonic() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def _fetch(self):
        fiat, (sym, cid) = self.s["fiat"], COINS[self.s["coin"]]
        try:
            coins = parse_markets(http_json(GECKO % (fiat, ",".join(c[1] for c in COINS))))
            if not coins:
                raise ValueError("empty answer")
            return dict(fiat=fiat, coins=coins, src="COINGECKO")
        except Exception:
            if fiat != "usd":
                raise
            base = "https://api.exchange.coinbase.com/products/%s-USD/" % sym
            return dict(fiat=fiat, coins={cid: parse_coinbase(http_json(base + "stats"),
                                                              http_json(base + "candles?granularity=3600"))},
                        src="COINBASE")
    def on_key(self, key):
        if key in ("F9", "F10"):
            self.s["coin"] = (self.s["coin"] + (1 if key == "F9" else -1)) % len(COINS)
        elif key == "F11":
            self.s["fiat"] = FIATS[(FIATS.index(self.s["fiat"]) + 1) % len(FIATS)]
        self.hint_until = time.monotonic() + 5
        data = self.poller.get()[0]
        if key == "F11" or not data or COINS[self.s["coin"]][1] not in data["coins"]:
            self.poller.poke()                                 # nothing on hand for what is now on screen
        if self.persist:
            save_settings(self.s)
    def view(self, data, at, err, now):
        sym, cid = COINS[self.s["coin"]]
        base = dict(sym=sym, pos=self.s["coin"] + 1, fiat=self.s["fiat"].upper(), err=err,
                    hint=time.monotonic() < self.hint_until)
        if not data or data["fiat"] != self.s["fiat"] or cid not in data["coins"]:
            return dict(base, wait=True)
        price, chg, hist = data["coins"][cid]
        return dict(base, wait=False, price=fmt_price(price), chg=None if chg is None else round(chg, 2),
                    ys=chart_ys(hist), old=now - at > 5 * POLL_S, src=data["src"])
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err, time.time())

ACCENT = SYS_ORANGE
HINT = "INS+< > COIN  INS+3 CUR"

def trend(chg, unknown):
    """Green for up, red for down, the given gray when the change is not known."""
    return unknown if chg is None else SYS_GREEN if chg >= 0 else SYS_RED

def pct(chg, unit="%"):
    """The change with its sign, -- when it is not known."""
    return "--" if chg is None else "%+.2f" % (chg + 0.0) + unit           # + 0.0 turns a rounded -0.0 into 0.0

def waiting(cv, err, source, hint):
    """Until the first prices arrive: LOADING, or NO DATA with the name of the error ("URLError" -> URL ERROR)."""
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
    """The last 24 hours as a smooth line with a dot at its end; a dotted line marks the row `level` (None: no such line)."""
    y0, k = 52, 20.0 / (SP_H - 1)                              # ys are rows 0..SP_H-1: here they share 21 rows
    if level is not None:
        for x in range(L, R, 4):
            cv.rect(x, int(y0 + level * k + 0.5), 2, 1, GRAY3)
    pts = [(L + 1 + (R - L - 3) * i / (len(ys) - 1.0), y0 + 0.5 + y * k) for i, y in enumerate(ys)]
    cv.polyline(pts, 1.5, col)
    cv.dot(pts[-1][0], pts[-1][1], 2.2, col)

def render(s):
    cv = Canvas()
    header(cv, s["sym"], ACCENT, s["fiat"])
    if s["wait"]:
        waiting(cv, s["err"], "COINGECKO", HINT)
        return cv
    big_number(cv, s["price"])
    change_pill(cv, s["chg"], "OLD" if s["old"] else "24H", SYS_ORANGE if s["old"] else LABEL2)
    if len(s["ys"]) >= 2:                                      # the dotted line is the level 24 hours ago
        draw_chart(cv, s["ys"], s["ys"][0], trend(s["chg"], GRAY1))
    else:
        csmooth(cv, "NO CHART", 59, 7, GRAY2)
    if s["hint"]:
        footer(cv, HINT)
    else:
        draw_smooth(cv, s["src"], L, 77, 7, GRAY2)
        rsmooth(cv, "%d/%d" % (s["pos"], len(COINS)), R, 77, 7, GRAY2)
    return cv

# the shape of real answers (trimmed), used by the previews and the checks
SAMPLE = [
    {"id": "bitcoin", "symbol": "btc", "current_price": 60112, "price_change_percentage_24h": -0.48665,
     "sparkline_in_7d": {"price": [60480 - 9 * i + 140 * ((i * 7) % 5 - 2) for i in range(60)]}},
    {"id": "ethereum", "symbol": "eth", "current_price": 1668.6, "price_change_percentage_24h": 2.3149,
     "sparkline_in_7d": {"price": [1630 + 0.9 * i + 6 * ((i * 3) % 7 - 3) for i in range(60)]}},
    {"id": "dogecoin", "symbol": "doge", "current_price": 0.08412, "price_change_percentage_24h": None,
     "sparkline_in_7d": {"price": [0.084, None, 0.0845]}},
    {"id": "tron", "symbol": "trx", "current_price": None},
]

def _app(**kw):
    a = App(persist=False)
    a.s.update(kw)
    a.hint_until = 0
    return a

def previews():
    data = dict(fiat="usd", coins=parse_markets(SAMPLE), src="COINGECKO")
    one = _app().view(data, 1000.0, "", 1000.0)
    two = _app(coin=1).view(data, 1000.0, "", 1000.0)
    yen = dict(fiat="jpy", coins={"bitcoin": (9612455.0, 1.07, [9.50e6 + 2.1e4 * ((i * 5) % 9) + 4500 * i for i in range(24)])},
               src="COINGECKO")
    three = _app(fiat="jpy").view(yen, 1000.0, "", 1000.0)
    return [("1_btc.png", one), ("2_eth.png", two), ("3_yen.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    m = parse_markets(SAMPLE)
    check("coins parsed, the one without a price is skipped", sorted(m), ["bitcoin", "dogecoin", "ethereum"])
    check("btc", (m["bitcoin"][0], round(m["bitcoin"][1], 2), len(m["bitcoin"][2])), (60112.0, -0.49, 24))
    check("gaps in the history are dropped", m["dogecoin"], (0.08412, None, [0.084, 0.0845]))
    cb = parse_coinbase({"open": "60474.36", "high": "61435.11", "low": "59450.45", "last": "59986.53"},
                        [[1796184000, 59751.9, 59909.85, 59787.76, 59902.05, 37.1],
                         [1796176800, 59530.42, 60054.19, 59645.24, 59723.33, 364.5],
                         [1796180400, 59450.45, 59895.28, 59723.58, 59787.76, 305.6]])
    check("coinbase fallback, oldest candle first", (cb[0], round(cb[1], 2), cb[2]),
          (59986.53, -0.81, [59723.33, 59787.76, 59902.05]))
    check("price formats", [fmt_price(p) for p in (60112, 9612455, 1668.6, 72.58, 0.08412, 0.00001234)],
          ["60,112", "9,612,455", "1,669", "72.58", "0.0841", "0.000012"])
    check("chart scaling", chart_ys([1, 2, 3]), [27, 14, 0])
    check("flat chart", chart_ys([5, 5]), [27, 27])
    a = _app()
    data = dict(fiat="usd", coins=m, src="COINGECKO")
    v = a.view(data, 1000.0, "", 1000.0)
    check("card", (v["sym"], v["price"], v["chg"], v["wait"], v["old"]), ("BTC", "60,112", -0.49, False, False))
    a.on_key("F10")
    check("previous wraps to the last coin and waits for its data",
          (a.s["coin"], a.view(data, 1000.0, "", 1000.0)["wait"]), (9, True))
    a.on_key("F9"); a.on_key("F9")
    check("next", COINS[a.s["coin"]][0], "ETH")
    a.on_key("F11")
    check("another currency waits for its own prices", (a.s["fiat"], a.view(data, 1000.0, "", 1000.0)["wait"]), ("eur", True))
    check("old data is flagged", _app().view(data, 1000.0, "", 1000.0 + 6 * POLL_S)["old"], True)
    for _, sn in previews() + [("", v), ("", dict(v, hint=True, old=True)), ("", a.view(None, 0.0, "HTTPError", 0.0)),
                               ("", _app(coin=5).view(data, 1.0, "", 1.0))]:
        render(sn)
    print("crypto sim:", "ok" if ok else "FAILED")
    return ok
