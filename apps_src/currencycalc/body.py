"""ROG AZOTH II Currency Calculator -- convert an amount between two currencies.

Shows the amount in one currency, what it is worth in another (big), and the rate with its date. Type the amount
on the keyboard after a tap of INS. The rates are kept in the app's data folder, so it still works offline; rates older
than three days are marked OLD.
Keys: outside typing only INS chords and F8-F12 are swallowed (normal typing is untouched):
  INS type an amount   INS+LEFT next "from" currency   INS+RIGHT next "to" currency   INS+UP / INS+DOWN swap the two
  INS+ESC quit   Spare keys: F8 type an amount   F9 "from"   F10 "to"   F11 swap   F12 quit
  While typing (after INS): 0-9 and . on the number row and the number pad, Backspace; Enter keeps the amount,
  Esc keeps the old one. Typing also ends by itself after a minute without a key.
Rates: European Central Bank reference rates via frankfurter.dev (free, no key), published once per working day
around 16:00 CET -- not a live trading feed. If that cannot be reached, open.er-api.com (Rates By Exchange Rate API).
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
# uses: net
KEYS = {0x30 + i: str(i) for i in range(10)}
KEYS.update({0x60 + i: str(i) for i in range(10)})                  # number pad
KEYS.update({0xBE: ".", 0x6E: ".", 0x08: "BACK", 0x0D: "ENTER", 0x1B: "ESC",
             0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"})
REPEAT = (0x08,)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F8", "INS+LEFT": "F9", "INS+RIGHT": "F10", "INS+UP": "F11", "INS+DOWN": "F11",
            "INS+ENTER": "ENTER", "INS+BACKSPACE": "BACK", "INS+1": None, "INS+2": None, "INS+3": None}
CURRENCIES = ("USD", "EUR", "JPY", "GBP", "CNY", "HKD", "KRW", "SGD", "AUD", "CAD", "CHF", "NZD", "SEK", "INR",
              "THB", "MXN", "BRL")
POLL_S, OLD_DAYS, IDLE_S, MAX_LEN = 3 * 3600, 3, 60, 12
MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

def parse_ecb(j):
    """frankfurter.dev latest with base EUR -> (date, {currency: units per euro}) including EUR itself."""
    if j.get("base") != "EUR" or not j.get("rates"):
        raise ValueError("no rates")
    rates = {q: float(v) for q, v in j["rates"].items() if float(v) > 0}
    rates["EUR"] = 1.0
    datetime.date.fromisoformat(j["date"])                  # a bad date raises
    return j["date"], rates

def parse_er(j):
    """open.er-api.com latest with base EUR -> the same shape."""
    if j.get("result") != "success":
        raise ValueError("no rates")
    date = datetime.datetime.fromtimestamp(j["time_last_update_unix"], datetime.timezone.utc).strftime("%Y-%m-%d")
    rates = {q: float(v) for q, v in j["rates"].items() if float(v) > 0}
    rates["EUR"] = 1.0
    return date, rates

def convert(amount, rates, frm, to):
    """Cross rate through the euro; None when a currency is not in the data."""
    if frm not in rates or to not in rates:
        return None
    return amount / rates[frm] * rates[to]

def age_days(date, today):
    try:
        return (today - datetime.date.fromisoformat(date)).days
    except (TypeError, ValueError):
        return 999

def fmt_money(v):
    if v is None:
        return "--"
    a = abs(v)
    if a >= 1e15:
        return "%.3E" % v
    if a >= 1e6:
        return "{:,.0f}".format(v)
    if a >= 0.995 or a == 0:
        return "{:,.2f}".format(v)
    if a >= 0.01:
        return "%.4f" % v
    return "%.6f" % v

def fmt_rate(v):
    if v >= 1000: return "{:,.0f}".format(v)
    if v >= 100: return "%.2f" % v
    if v >= 10: return "%.3f" % v
    if v >= 0.1: return "%.4f" % v
    return "%.6f" % v

def group(t):
    """An amount as typed, with thousands commas: '12345.' -> '12,345.'"""
    whole, dot, frac = t.partition(".")
    return "{:,}".format(int(whole or "0")) + dot + frac

class App:
    def __init__(self, persist=True, today=datetime.date.today, clock=time.monotonic, cache=None):
        self.persist, self.today, self.clock = persist, today, clock
        self.cache = cache or os.path.join(os.path.dirname(SAVE), "azoth_%s_rates.json" % APP)
        d = {"from": "USD", "to": "JPY", "amount": "100"}
        self.s = load_settings(d) if persist else d
        if self.s["from"] not in CURRENCIES: self.s["from"] = "USD"
        if self.s["to"] not in CURRENCIES or self.s["to"] == self.s["from"]:
            self.s["to"] = next(c for c in CURRENCIES if c != self.s["from"])
        if not self._valid(self.s["amount"]): self.s["amount"] = "100"
        self.data = self._read_cache() if persist else None      # {"date", "rates", "src"}
        self.typing, self.buf, self.last_key, self.seen = False, "", 0.0, 0
        self.poller = Poller(self._fetch, POLL_S)
        self.hint_until = self.clock() + 8
    @staticmethod
    def _valid(t):
        try:
            return 0 < len(t) <= MAX_LEN and t.count(".") <= 1 and float(t) >= 0 and t.replace(".", "").isdigit()
        except ValueError:
            return False
    def start(self):
        self._sync()
        self.poller.start()
    def stop(self):
        typing_paused.clear()
    def _sync(self):
        (typing_paused.clear if self.typing else typing_paused.set)()
    def _fetch(self):
        try:
            date, rates = parse_ecb(http_json("https://api.frankfurter.dev/v1/latest?base=EUR"))
            src = "ECB"
        except Exception:
            date, rates = parse_er(http_json("https://open.er-api.com/v6/latest/EUR"))
            src = "ER-API"
        return dict(date=date, rates=rates, src=src)
    def _read_cache(self):
        try:
            with open(self.cache, encoding="utf-8") as f:
                d = json.load(f)
            rates = {k: float(v) for k, v in d["rates"].items() if float(v) > 0}
            datetime.date.fromisoformat(d["date"])
            return dict(date=d["date"], rates=rates, src=str(d.get("src", "ECB"))[:8])
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None
    def _write_cache(self):
        if not self.persist:
            return
        try:
            with open(self.cache + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.data, f)
            os.replace(self.cache + ".tmp", self.cache)
        except OSError:
            pass
    def take(self, data):
        """New rates from the network: use them unless the cache already holds newer ones."""
        if data and (not self.data or data["date"] >= self.data["date"]):
            self.data = data
            self._write_cache()
    def _cycle(self, key, skip):
        i = CURRENCIES.index(self.s[key])
        for n in range(1, len(CURRENCIES) + 1):
            c = CURRENCIES[(i + n) % len(CURRENCIES)]
            if c != skip:
                self.s[key] = c
                return
    def on_key(self, key):
        now = self.clock()
        self.last_key, self.hint_until = now, now + 4
        if key == "F8":
            if self.typing:
                key = "ENTER"                                # F8 again works like Enter
            else:
                self.typing, self.buf = True, ""
                self._sync()
                return
        if key == "F9":
            self._cycle("from", self.s["to"])
        elif key == "F10":
            self._cycle("to", self.s["from"])
        elif key == "F11":
            self.s["from"], self.s["to"] = self.s["to"], self.s["from"]
        elif not self.typing:
            return
        elif key == "ENTER":
            if self._valid(self.buf):
                self.s["amount"] = self.buf.rstrip(".") or "0"
            self.typing, self.buf = False, ""
            self._sync()
        elif key == "ESC":
            self.typing, self.buf = False, ""
            self._sync()
        elif key == "BACK":
            self.buf = self.buf[:-1]
        elif key == "." and "." not in self.buf and len(self.buf) < MAX_LEN:
            self.buf = (self.buf or "0") + "."
        elif key.isdigit() and len(self.buf) < MAX_LEN and len(self.buf.partition(".")[2]) < 4:
            self.buf = key if self.buf == "0" else self.buf + key
        if self.persist and key in ("F9", "F10", "F11", "ENTER"):
            save_settings(self.s)
    def view(self, err=""):
        now = self.clock()
        if self.typing and now - self.last_key > IDLE_S:    # forgotten: give the keyboard back
            self.typing, self.buf = False, ""
            self._sync()
        frm, to = self.s["from"], self.s["to"]
        amount = float(self.s["amount"])
        base = dict(frm=frm, to=to, typing=self.typing, buf=group(self.buf) if self.buf else "",
                    amount=group(self.s["amount"]), hint=now < self.hint_until, err=err)
        if not self.data:
            return dict(base, wait=True)
        d = self.data
        one = convert(1.0, d["rates"], frm, to)
        y, m, dd = d["date"].split("-")
        return dict(base, wait=False, value=fmt_money(convert(amount, d["rates"], frm, to)),
                    rate="--" if one is None else "1 %s = %s %s" % (frm, fmt_rate(one), to),
                    date="%s %s" % (dd, MON[int(m) - 1]), old=age_days(d["date"], self.today()) > OLD_DAYS, src=d["src"])
    def snapshot(self):
        data, _, err, ver = self.poller.get()
        if ver != self.seen:
            self.seen = ver
            self.take(data)
        return self.view(err)

ACCENT = SYS_MINT

def waiting(cv, err):
    if err:
        csmooth(cv, "NO RATES", 40, 10, SYS_ORANGE, 0.17)
        t = "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                    for i, c in enumerate(err)).upper()[:18]          # "URLError" -> "URL ERROR"
        csmooth(cv, t, 55, fit_size(t, R - L, (7,)), LABEL2)
    else:
        csmooth(cv, "LOADING", 42, 10, LABEL2, 0.17)

def render(s):
    cv = Canvas()
    if s["typing"]:
        right, rc = "TYPING", ACCENT
    elif s["hint"] or s["wait"]:
        right, rc = "", LABEL2
    else:
        right, rc = ("OLD", SYS_ORANGE) if s["old"] else (s["date"], LABEL2)
    header(cv, s["frm"] + " > " + s["to"], ACCENT, right, rc)
    cv.rrect(X0 + 1, 14, X1 - X0 - 1, 16, 5, GRAY6)          # the amount, on its own card
    if s["typing"]:
        cv.rframe(X0 + 1, 14, X1 - X0 - 1, 16, 5, ACCENT, 1.2)
    room = R - L - 10 - smooth_width(s["frm"], 8, 0.16)
    shown = (s["buf"] or "0") if s["typing"] else s["amount"]
    if smooth_width(shown, 7, 0.16) <= room - 3:            # a very long amount takes the code's place
        draw_smooth(cv, s["frm"], L + 3, 18, 8, LABEL2, 0.16)
    else:
        room = R - L - 6
    if s["typing"]:
        t = s["buf"]
        size = fit_size(t or "0", room - 3, (10, 9, 8, 7), 0.16)
        x = R - 7
        if t:
            rsmooth(cv, t, x, 27 - size, size, LABEL, 0.16)
        else:
            rsmooth(cv, "0", x, 17, 10, GRAY3, 0.16)
        cv.rect(x + 3, 17, 1, 11, ACCENT)                   # the text cursor
    else:
        size = fit_size(s["amount"], room, (10, 9, 8, 7), 0.16)
        rsmooth(cv, s["amount"], R - 3, 27 - size, size, LABEL, 0.16)
    if s["wait"]:
        waiting(cv, s["err"])
    else:
        code_w = smooth_width(s["to"], 8, 0.16)
        room = R - L - code_w - 8
        if smooth_width(s["value"], 9, 0.17) <= room:
            draw_smooth(cv, s["to"], L + 3, 56 - 8, 8, LABEL2, 0.16)
        else:                                               # very long: the code is still on the rate line
            room = R - L - 4
        size = fit_size(s["value"], room, range(22, 6, -1), 0.17)
        rsmooth(cv, s["value"], R - 3, 56 - size, size, LABEL, 0.17)
        t = s["rate"]
        csmooth(cv, t, 63, fit_size(t, R - L, (8, 7)), LABEL2)
    if s["typing"]:
        footer(cv, "ENTER OK  ESC CANCEL")
    elif s["hint"]:
        footer(cv, "INS+< > CUR  INS+\u25b2 SWAP")
    else:
        if s["wait"]:
            draw_smooth(cv, "ECB RATES", L, 77, 7, GRAY2)
        else:                                               # where the rates come from, and their date
            draw_smooth(cv, s["src"] + " " + s["date"], L, 77, 7, SYS_ORANGE if s["old"] else GRAY2)
        rsmooth(cv, "INS AMOUNT", R, 77, 7, GRAY2)
    return cv

SAMPLE = {"amount": 1.0, "base": "EUR", "date": "2026-12-01",
          "rates": {"AUD": 1.6403, "BRL": 6.0612, "CAD": 1.5551, "CHF": 0.9193, "CNY": 7.2693, "GBP": 0.83547,
                    "HKD": 8.5487, "INR": 100.89, "JPY": 174.38, "KRW": 1447.9, "MXN": 21.359, "NZD": 2.0038,
                    "SEK": 11.196, "SGD": 1.4086, "THB": 35.72, "USD": 1.0907}}

def _app(day=2, **kw):
    t = [0.0]
    a = App(persist=False, today=lambda: datetime.date(2026, 12, day), clock=lambda: t[0])
    date, rates = parse_ecb(SAMPLE)
    a.data = dict(date=date, rates=rates, src="ECB")
    a.s.update(kw)
    a.hint_until = -1
    return a, t

def previews():
    one, _ = _app(amount="250")
    two, _ = _app(**{"from": "EUR", "to": "KRW", "amount": "1200"})
    two.on_key("F8")
    for k in "35.5":
        two.on_key(k)
    two.hint_until = -1
    three, _ = _app(day=9, **{"from": "GBP", "to": "USD", "amount": "49.99"})
    return [("1_convert.png", one.view()), ("2_typing.png", two.view()), ("3_old.png", three.view())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    date, rates = parse_ecb(SAMPLE)
    check("ECB answer", (date, rates["EUR"], rates["JPY"]), ("2026-12-01", 1.0, 174.38))
    d2 = parse_er({"result": "success", "time_last_update_unix": 1796169752,
                   "rates": {"EUR": 1, "USD": 1.09, "TWD": 35.1}})
    check("fallback answer", (d2[0], d2[1]["TWD"]), ("2026-12-02", 35.1))
    for bad in ({"base": "USD", "rates": {"EUR": 1}}, {"base": "EUR", "rates": {}},
                {"base": "EUR", "date": "x", "rates": {"A": 1}}):
        try:
            parse_ecb(bad); check("bad answer raises", bad, "an error")
        except (ValueError, KeyError):
            pass
    check("USD to JPY through the euro", round(convert(100, rates, "USD", "JPY"), 2), round(100 / 1.0907 * 174.38, 2))
    check("EUR to USD", convert(2, rates, "EUR", "USD"), 2 * 1.0907)
    check("same currency", convert(5, rates, "GBP", "GBP"), 5.0)
    check("round trip", round(convert(convert(80, rates, "CHF", "KRW"), rates, "KRW", "CHF"), 9), 80.0)
    check("missing currency", convert(1, rates, "USD", "TWD"), None)
    check("money formats", [fmt_money(v) for v in (15987.23, 0.5, 2e7, 0.004567, 0, None, 3e15)],
          ["15,987.23", "0.5000", "20,000,000", "0.004567", "0.00", "--", "3.000E+15"])
    check("group", [group("12345."), group("1234567.25"), group(".5"), group("0")], ["12,345.", "1,234,567.25", "0.5", "0"])
    today = datetime.date(2026, 12, 7)
    check("staleness", [age_days("2026-12-04", today) > OLD_DAYS, age_days("2026-12-03", today) > OLD_DAYS,
                        age_days("junk", today) > OLD_DAYS], [False, True, True])
    a, t = _app()
    v = a.view()
    check("view", (v["value"], v["rate"], v["date"], v["old"], v["amount"]),
          (fmt_money(100 / 1.0907 * 174.38), "1 USD = 159.88 JPY", "01 DEC", False, "100"))
    a.on_key("1")
    check("digits ignored outside typing", a.s["amount"], "100")
    a.on_key("F8")
    check("F8 starts typing and takes the keys", (a.typing, typing_paused.is_set()), (True, False))
    for k in ["0", "0", "1", "2", "5", "0", ".", ".", "7", "5", "9", "9", "9"]:
        a.on_key(k)
    check("typing rules: no leading zeros, one dot, 4 decimals", a.buf, "1250.7599")
    a.on_key("BACK"); a.on_key("ENTER")
    check("Enter keeps the amount and frees the keys", (a.s["amount"], a.typing, typing_paused.is_set()),
          ("1250.759", False, True))
    a.on_key("F8"); a.on_key("5"); a.on_key("ESC")
    check("Esc keeps the old amount", a.s["amount"], "1250.759")
    a.on_key("F8"); a.on_key("."); a.on_key("5"); a.on_key("F8")
    check("F8 again works like Enter; '.5' is 0.5", (a.s["amount"], a.typing), ("0.5", False))
    a.on_key("F8"); a.on_key("ENTER")
    check("an empty entry keeps the amount", a.s["amount"], "0.5")
    a.s.update({"from": "BRL", "to": "USD"})
    a.on_key("F9")
    check("from wraps and skips the 'to' currency", a.s["from"], "EUR")
    a.on_key("F10")
    check("to skips the 'from' currency", a.s["to"], "JPY")
    a.on_key("F11")
    check("swap", (a.s["from"], a.s["to"]), ("JPY", "EUR"))
    a.on_key("F8"); t[0] = IDLE_S + 1
    check("typing ends by itself", (a.view()["typing"], typing_paused.is_set()), (False, True))
    old, _ = _app(day=9)
    check("old rates flagged", old.view()["old"], True)
    old.take(dict(date="2026-11-20", rates={"EUR": 1.0}, src="ECB"))
    check("older network data does not replace newer cached data", old.data["date"], "2026-12-01")
    old.take(dict(date="2026-12-08", rates=dict(rates), src="ER-API"))
    check("newer data is taken", (old.data["date"], old.view()["old"], old.view()["src"]), ("2026-12-08", False, "ER-API"))
    folder = tempfile.mkdtemp(prefix="azoth_cc_sim_")
    path = os.path.join(folder, "rates.json")
    c = App(persist=False, cache=path, today=lambda: datetime.date(2026, 12, 2))
    c.persist = True                                        # only for the cache: settings are not touched here
    c.take(dict(date=date, rates=rates, src="ECB"))
    c2 = App(persist=False, cache=path)
    check("cache round trip", (c2._read_cache() or {}).get("rates", {}).get("JPY"), 174.38)
    with open(path, "w") as f:
        f.write("{broken")
    check("a broken cache is ignored", c2._read_cache(), None)
    try:
        os.remove(path); os.rmdir(folder)
    except OSError:
        pass
    w = App(persist=False)
    check("no data yet: waiting", (w.view()["wait"], w.view("URLError")["err"]), (True, "URLError"))
    nd, _ = _app(**{"from": "USD", "to": "THB"})
    nd.data["rates"].pop("THB")
    check("currency missing from the data", (nd.view()["value"], nd.view()["rate"]), ("--", "--"))
    for _, sn in previews():
        render(sn)
    for sn in (w.view(), w.view("URLError"), nd.view(), dict(v, hint=True), dict(v, value="1,234,567,890,123"),
               dict(v, typing=True, buf=""), dict(v, typing=True, buf="999,999,999.9999")):
        render(sn)
    a.stop()
    print("currencycalc sim:", "ok" if ok else "FAILED")
    return ok
