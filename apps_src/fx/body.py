"""ROG AZOTH II exchange rates.

A board of what one unit of your base currency buys in five others, with the change since the previous
working day; three pages cover fifteen currencies. Any pair can be opened as a chart of the last weeks.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS or INS+RIGHT next page   INS+UP next base currency
  INS+ENTER chart of the next pair on the page, then back to the board   INS+ESC quit   (INS+1/2/3 work too)
  Spare keys: F9 next base currency   F10 next page   F11 chart of the next pair   F12 quit
Rates: European Central Bank reference rates via frankfurter.dev (free, no key), published once per working
day around 16:00 CET, so this is not a live trading feed. If that source cannot be reached, the latest rates
come from open.er-api.com (Rates By Exchange Rate API) without history.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F10", "INS+RIGHT": "F10", "INS+UP": "F9", "INS+ENTER": "F11", "INS+BACKSPACE": None}
BASES = ("USD", "EUR", "GBP", "JPY", "CNY", "AUD", "CAD", "CHF")
QUOTES = ("EUR", "USD", "GBP", "JPY", "CNY", "AUD", "CAD", "CHF", "HKD", "SGD", "KRW", "INR", "MXN", "BRL", "SEK", "NZD")
ROWS, POLL_S, DAYS_BACK = 5, 3600, 40
MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

def parse_series(j):
    """Frankfurter time series -> (last date, {quote: rate}, {quote: change in % or None}, {quote: [rates by day]})."""
    rates = j["rates"]
    dates = sorted(rates)
    if not dates:
        raise ValueError("no rates")
    last, prev = rates[dates[-1]], rates[dates[-2]] if len(dates) > 1 else {}
    latest = {q: float(v) for q, v in last.items()}
    chg = {q: ((latest[q] - prev[q]) / prev[q] * 100 if prev.get(q) else None) for q in latest}
    hist = {q: [float(rates[d][q]) for d in dates if q in rates[d]] for q in latest}
    return dates[-1], latest, chg, hist

def parse_latest(j):
    """open.er-api.com latest rates -> the same shape, without change or history."""
    if j.get("result") != "success":
        raise ValueError("no rates")
    date = datetime.datetime.fromtimestamp(j["time_last_update_unix"], datetime.timezone.utc).strftime("%Y-%m-%d")
    latest = {q: float(v) for q, v in j["rates"].items()}
    return date, latest, {q: None for q in latest}, {q: [] for q in latest}

def fmt_rate(v):
    if v >= 1000: return "{:,.0f}".format(v)
    if v >= 100: return "%.2f" % v
    if v >= 10: return "%.3f" % v
    if v >= 0.1: return "%.4f" % v
    return "%.6f" % v                                         # e.g. one yen in euros

SP_H = 28
def chart_ys(vals):
    if len(vals) < 2:
        return []
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    return [int(round((SP_H - 1) * (1 - (v - lo) / span))) for v in vals]

class App:
    def __init__(self, persist=True, today=datetime.date.today):
        self.persist, self.today = persist, today
        d = {"base": "USD", "page": 0, "chart": -1}
        self.s = load_settings(d) if persist else d
        if self.s["base"] not in BASES: self.s["base"] = "USD"
        self.s["page"] %= self.pages()
        self.s["chart"] = max(-1, min(ROWS - 1, self.s["chart"]))
        self.poller = Poller(self._fetch, POLL_S)
        self.hint_until = time.monotonic() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def quotes(self):
        return [q for q in QUOTES if q != self.s["base"]]
    def pages(self):
        return -(-len(self.quotes()) // ROWS)
    def _fetch(self):
        base = self.s["base"]
        try:
            start = (self.today() - datetime.timedelta(days=DAYS_BACK)).isoformat()
            out, src = parse_series(http_json("https://api.frankfurter.dev/v1/%s..?base=%s" % (start, base))), "ECB"
        except Exception:
            out, src = parse_latest(http_json("https://open.er-api.com/v6/latest/" + base)), "ER-API"
        return dict(base=base, date=out[0], latest=out[1], chg=out[2], hist=out[3], src=src)
    def on_key(self, key):
        if key == "F9":
            self.s["base"] = BASES[(BASES.index(self.s["base"]) + 1) % len(BASES)]
            self.poller.poke()
        elif key == "F10":
            self.s["page"], self.s["chart"] = (self.s["page"] + 1) % self.pages(), -1
        elif key == "F11":
            self.s["chart"] = self.s["chart"] + 1 if self.s["chart"] < ROWS - 1 else -1
        self.hint_until = time.monotonic() + 5
        if self.persist:
            save_settings(self.s)
    def view(self, data, at, err, now):
        base = dict(base=self.s["base"], err=err, hint=time.monotonic() < self.hint_until)
        if not data or data["base"] != self.s["base"]:
            return dict(base, wait=True)
        qs = self.quotes()[self.s["page"] * ROWS:(self.s["page"] + 1) * ROWS]
        y, m, d = data["date"].split("-")
        common = dict(base, wait=False, date="%s %s" % (d, MON[int(m) - 1]), src=data["src"], old=now - at > 3 * POLL_S)
        c = self.s["chart"]
        if 0 <= c < len(qs) and qs[c] in data["latest"]:
            q, ch = qs[c], data["chg"].get(qs[c])
            return dict(common, chart=True, pair="%s/%s" % (self.s["base"], q), rate=fmt_rate(data["latest"][q]),
                        chg=None if ch is None else round(ch, 2), ys=chart_ys(data["hist"].get(q, [])),
                        days=len(data["hist"].get(q, [])))
        rows = []
        for q in qs:
            v, ch = data["latest"].get(q), data["chg"].get(q)
            rows.append((q, "--" if v is None else fmt_rate(v), None if ch is None else round(ch, 2)))
        return dict(common, chart=False, rows=rows, page=self.s["page"] + 1, pages=self.pages())
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err, time.time())

ACCENT = SYS_PURPLE

def trend(chg, unknown):
    """Green for up, red for down, the given gray when the change is not known."""
    return unknown if chg is None else SYS_GREEN if chg >= 0 else SYS_RED

def pct(chg, unit="%"):
    """The change with its sign, -- when it is not known."""
    return "--" if chg is None else "%+.2f" % (chg + 0.0) + unit           # + 0.0 turns a rounded -0.0 into 0.0

def waiting(cv, err, source, hint):
    """Until the first rates arrive: LOADING, or NO DATA with the name of the error ("URLError" -> URL ERROR)."""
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
    """The last weeks as a smooth line with a dot at its end; a dotted line marks the row `level` (None: no such line)."""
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
    if s["wait"]:
        header(cv, "1 %s =" % s["base"], ACCENT)
        waiting(cv, s["err"], "ECB RATES", "INS+\u25b2 BASE  INS PAGE")
        return cv
    # while the key hint shows, its first part takes the place of the date
    right, right_col = ("INS+\u25b2 BASE", LABEL2) if s["hint"] else ("OLD", SYS_ORANGE) if s["old"] else (s["date"], LABEL2)
    if s["chart"]:                                             # one pair: rate, change since the day before, chart
        header(cv, s["pair"], ACCENT, right, right_col)
        big_number(cv, s["rate"])
        change_pill(cv, s["chg"], "" if s["chg"] is None else "1 DAY")
        if s["days"] >= 2:                                     # dotted: where the chart starts; green when it ends higher
            draw_chart(cv, s["ys"], s["ys"][0], SYS_GREEN if s["ys"][-1] <= s["ys"][0] else SYS_RED)
        else:
            csmooth(cv, "NO HISTORY", 59, 7, GRAY2)
        if s["hint"]:
            footer(cv, "INS PAGE  INS+3 NEXT")
        else:
            draw_smooth(cv, s["src"], L, 77, 7, GRAY2)
            if s["days"] >= 2:
                rsmooth(cv, "%d DAYS" % s["days"], R, 77, 7, GRAY2)
        return cv
    header(cv, "1 %s =" % s["base"], ACCENT, right, right_col)
    for i, (q, rate, chg) in enumerate(s["rows"]):             # each currency on its own rounded card
        y, t = 14 + i * 12, pct(chg, "")
        cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY6)
        draw_smooth(cv, q, L + 3, y + 2, 8, LABEL2, 0.16)
        size = fit_size(t, 30, (8, 7), 0.16)
        rsmooth(cv, t, R - 3, y + 10 - size, size, trend(chg, GRAY2), 0.16)
        xr = min(100, R - 7 - smooth_width(t, size, 0.16))     # the rates end here, clear of the change
        size = fit_size(rate, xr - L - 6 - smooth_width(q, 8, 0.16), (8, 7), 0.16)
        rsmooth(cv, rate, xr, y + 10 - size, size, LABEL, 0.16)
    if s["hint"]:
        footer(cv, "INS PAGE  INS+3 CHART")
    else:
        draw_smooth(cv, s["src"] + " %CHG" if s["src"] == "ECB" else s["src"], L, 77, 7, GRAY2)
        page_dots(cv, s["page"], s["pages"], R - 1.5 - 6 * (s["pages"] - 1), 80.5)
    return cv

# the shape of real answers (trimmed), used by the previews and the checks
def _series(base="USD"):
    days = ["2026-11-%02d" % d for d in (3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 23, 24, 25, 26, 27, 30)]
    days.append("2026-12-01")
    seed = {"EUR": 0.9168, "GBP": 0.76596, "JPY": 159.87, "CNY": 6.6646, "AUD": 1.5039, "CAD": 1.4257, "CHF": 0.84285,
            "HKD": 7.8377, "SGD": 1.2914, "KRW": 1327.45, "INR": 92.5, "MXN": 19.5819, "BRL": 5.5566, "SEK": 10.265,
            "NZD": 1.8371}
    rates = {}
    for i, d in enumerate(days):
        k = len(days) - 1 - i
        rates[d] = {q: round(v * (1 + 0.0011 * k * (1 if j % 2 else -1) + 0.002 * ((k * (j + 3)) % 5 - 2) * (k > 0)), 5)
                    for j, (q, v) in enumerate(seed.items())}
    return {"amount": 1.0, "base": base, "start_date": days[0], "end_date": days[-1], "rates": rates}

def _data(j):
    d = parse_series(j)
    return dict(base=j["base"], date=d[0], latest=d[1], chg=d[2], hist=d[3], src="ECB")

def _app(**kw):
    a = App(persist=False, today=lambda: datetime.date(2026, 12, 2))
    a.s.update(kw)
    a.hint_until = 0
    return a

def previews():
    data = _data(_series())
    one = _app().view(data, 1000.0, "", 1000.0)
    two = _app(chart=2).view(data, 1000.0, "", 1000.0)
    three = _app(page=1).view(data, 1000.0, "", 1000.0)
    return [("1_board.png", one), ("2_pair.png", two), ("3_page2.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    j = {"base": "USD", "rates": {"2026-11-30": {"EUR": 0.92, "JPY": 160.0},
                                  "2026-12-01": {"EUR": 0.9292, "JPY": 158.4, "ISK": 125.79},
                                  "2026-11-27": {"EUR": 0.90, "JPY": 161.0}}}
    date, latest, chg, hist = parse_series(j)
    check("latest day wins whatever the order", (date, latest["EUR"], latest["JPY"]), ("2026-12-01", 0.9292, 158.4))
    check("change against the previous day", (round(chg["EUR"], 2), round(chg["JPY"], 2), chg["ISK"]), (1.0, -1.0, None))
    check("history is oldest first", (hist["EUR"], hist["ISK"]), ([0.90, 0.92, 0.9292], [125.79]))
    d2 = parse_latest({"result": "success", "time_last_update_unix": 1796169752, "rates": {"EUR": 0.919351, "TWD": 32.903759}})
    check("fallback source", (d2[0], d2[1]["TWD"], d2[2]["EUR"], d2[3]["EUR"]), ("2026-12-02", 32.903759, None, []))
    try:
        parse_latest({"result": "error"}); check("a failed answer raises", False, True)
    except ValueError:
        pass
    check("rate formats", [fmt_rate(v) for v in (0.9168, 7.8377, 92.5, 159.87, 1327.45, 18361, 0.0057348)],
          ["0.9168", "7.8377", "92.500", "159.87", "1,327", "18,361", "0.005735"])
    a = _app()
    data = _data(_series())
    v = a.view(data, 1000.0, "", 1000.0)
    check("board", (v["chart"], [r[0] for r in v["rows"]], v["rows"][0][1], v["date"], v["pages"]),
          (False, ["EUR", "GBP", "JPY", "CNY", "AUD"], "0.9168", "01 DEC", 3))
    a.on_key("F10")
    check("second page", [r[0] for r in a.view(data, 1000.0, "", 1000.0)["rows"]], ["CAD", "CHF", "HKD", "SGD", "KRW"])
    a.on_key("F11"); a.on_key("F11")
    c = a.view(data, 1000.0, "", 1000.0)
    check("chart of the second pair on the page", (c["chart"], c["pair"], c["rate"], c["days"]),
          (True, "USD/CHF", "0.8428", 21))
    for _ in range(4): a.on_key("F11")
    check("after the last pair comes the board", (a.s["chart"], a.view(data, 1000.0, "", 1000.0)["chart"]), (-1, False))
    a.on_key("F9")
    w = a.view(data, 1000.0, "", 1000.0)
    check("another base waits for its own rates and never lists itself", (a.s["base"], w["wait"], "EUR" in a.quotes()),
          ("EUR", True, False))
    check("old rates are flagged", _app().view(data, 1000.0, "", 1000.0 + 4 * POLL_S)["old"], True)
    nohist = dict(data, hist={q: [] for q in data["hist"]}, chg={q: None for q in data["chg"]}, src="ER-API")
    for _, sn in previews() + [("", v), ("", c), ("", w), ("", _app(chart=0).view(nohist, 1.0, "", 1.0)),
                               ("", _app().view(nohist, 1.0, "", 1.0)), ("", _app().view(None, 0.0, "URLError", 0.0)),
                               ("", dict(v, hint=True, old=True)), ("", dict(c, hint=True, old=True))]:
        render(sn)
    print("fx sim:", "ok" if ok else "FAILED")
    return ok
