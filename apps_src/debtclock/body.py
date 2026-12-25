"""ROG AZOTH II US Debt Clock.

The total public debt of the United States "to the penny", as the Treasury last published it, on odometer wheels: the
wheels roll from the previous record to the latest one. Also the last thirty records as a chart, and the split into
debt held by the public and intragovernmental holdings. It shows published figures only, nothing is projected.
Keys (only INS chords, no ordinary key is ever taken):
  INS or INS+RIGHT next view   INS+LEFT previous   INS+ENTER roll the wheels again   INS+ESC quit
  F8-F12 stay with other programs. Ctrl+Alt+Q or the store's stop button also quit.
Data: U.S. Treasury Fiscal Data, "Debt to the Penny" (api.fiscaldata.treasury.gov, public, no key).
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: re
# uses: net, viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}            # codes no keyboard has: reached through INS chords only
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15"}
OPTIONS = {"rotate": 30, "roll": 20}
URL = ("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/debt_to_penny"
       "?fields=record_date,tot_pub_debt_out_amt,debt_held_public_amt,intragov_hold_amt"
       "&sort=-record_date&page%5Bsize%5D=30")
EVERY_S, HOLD_S, HINT_S, OLD_S, ROLL_S = 6 * 3600, 40, 5, 2 * 86400, 4.0
VIEWS = ("wheels", "history", "split")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
BOARD, BRASS, BRASS_DIM, CREAM, SAGE = (10, 34, 30), (214, 174, 92), (112, 92, 52), (236, 228, 204), (126, 176, 150)

def dollars(v):
    """"38512345678901.23" -> 38512345678901 (whole dollars), or None."""
    whole = str(v).split(".")[0]
    return int(whole) if re.fullmatch("[0-9]{1,16}", whole) else None      # longer is not a debt, and cannot be drawn

def parse(doc):
    """Records oldest first: [[date "2026-12-23", total, held by public or None, intragovernmental or None], ...]."""
    data = doc.get("data") if isinstance(doc, dict) else None
    if not isinstance(data, list):
        raise ValueError("unexpected answer")
    out = {}
    for r in data:
        if not isinstance(r, dict):
            continue
        day, total = str(r.get("record_date", "")), dollars(r.get("tot_pub_debt_out_amt"))
        if total is None or not re.fullmatch("[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])", day):
            continue
        out[day] = [day, total, dollars(r.get("debt_held_public_amt")), dollars(r.get("intragov_hold_amt"))]
    if not out:
        raise ValueError("no records")
    return [out[d] for d in sorted(out)]

def day_words(day):
    y, m, d = day.split("-")
    return "%d %s" % (int(d), MONTHS[int(m) - 1])

def short_money(v):
    """4_210_000_000 -> "4.2B"; the unit follows the size."""
    a = abs(v)
    for size, unit in ((10 ** 12, "T"), (10 ** 9, "B"), (10 ** 6, "M")):
        if a >= size:
            return ("%.2f%s" if unit == "T" else "%.1f%s") % (a / size, unit)
    return str(int(a))

def change_words(new, old):
    d = new - old
    return ("+" if d > 0 else "-" if d < 0 else "") + "$" + short_money(d)

def fetch_json(url):
    return http_json(url, timeout=25, limit=1_000_000)

class App:
    def __init__(self, now=time.time, persist=True, options=None, fetch=fetch_json):
        self.now, self.fetch = now, fetch
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        self.opts, self.read_at = dict(OPTIONS), -1e9
        self.poller = Poller(self._fetch, EVERY_S, 300)
        t = now()
        self.view, self.since, self.hold_until, self.hint_until = 0, t, 0.0, t + HINT_S
        self.rolled, self.seen = t, None
        self.sample = False                                    # True for invented data: the screen says SAMPLE

    def start(self):
        self.poller.start()

    def stop(self):
        pass

    def _fetch(self):
        return parse(self.fetch(URL)), self.now()

    def on_key(self, key):
        now = self.now()
        self.hint_until, self.hold_until = now + HINT_S, now + HOLD_S
        if key in ("F13", "F14"):
            self.view = (self.view + (1 if key == "F13" else -1)) % len(VIEWS)
            self.since = self.rolled = now
        elif key == "F15":
            self.view, self.since, self.rolled = 0, now, now

    def snapshot(self):
        now = self.now()
        if not 0 <= now - self.read_at < 3:
            self.opts, self.read_at = self.options(), now
        data, _, err, _ = self.poller.get()
        s = {"state": "wait", "view": VIEWS[self.view], "hint": now < self.hint_until, "err": err, "t": 0,
             "sample": self.sample}
        if data is None:
            self.since = now                                   # the first page gets its full time once data is there
            s.update(state="error" if err else "wait", t=0 if err else int(now) % 10)
            return s
        rows, at = data
        last, prev = rows[-1], rows[-2] if len(rows) > 1 else rows[-1]
        if last[0] != self.seen:
            self.seen, self.rolled = last[0], now
        rotate = self.opts.get("rotate")
        if rotate in (15, 30, 60) and now >= self.hold_until and now - self.since >= rotate:
            self.view, self.since, self.rolled = (self.view + 1) % len(VIEWS), now, now
        s.update(state="ok", view=VIEWS[self.view], old=now - at > OLD_S, date=day_words(last[0]), year=last[0][:4])
        if s["view"] == "wheels":
            every = self.opts.get("roll")
            if every in (20, 60) and now - self.rolled >= every:
                self.rolled = now
            p = min(1.0, int((now - self.rolled) / ROLL_S * 7 + 1e-6) / 7.0)
            s.update(new=str(last[1]), prev=str(prev[1]), p=p, change=change_words(last[1], prev[1]),
                     since=day_words(prev[0]))
        elif s["view"] == "history":
            n = len(rows)
            i = min(n - 1, int(now - self.since) % (n + 8))
            s.update(values=[r[1] for r in rows], at=i, day=day_words(rows[i][0]), first=day_words(rows[0][0]),
                     value="%.3f" % (rows[i][1] / 1e12), change=change_words(last[1], rows[0][1]))
        else:
            s.update(total=last[1], public=last[2], intra=last[3], grow=min(4, int(now - self.since)))
        return s

# ---------------------------------------------------------------- drawing
def panel(cv):
    """Dark green board with a brass rim."""
    cv.rect(X0, 0, VIZ_W, H, BOARD)
    for y in range(1, H, 3):
        cv.rect(X0, y, VIZ_W, 1, (12, 38, 34))

def wheel(cv, x, y, w, h, pos, size, face, ink):
    """One odometer wheel showing digit position `pos` (3.5 = half way from 3 to 4), shaded like a drum."""
    for i in range(h):
        k = 1.0 - 0.72 * abs((i + 0.5) / h * 2 - 1) ** 2
        cv.rect(x, y + i, w, 1, viz_mix(BLACK, face, k))
    base = int(pos)
    off = pos - base
    step = max(size + 3, int(h * 0.72))
    ty = y + (h - size) // 2
    for k in (0, 1, -1):
        adv, dots = _glyph(str((base + k) % 10), size, 0.17)
        gx = x + (w - smooth_width(str((base + k) % 10), size, 0.17)) // 2
        gy = ty + int((k - off) * step + 0.5)
        for dx, dy, a in dots:
            yy = gy + dy
            if y <= yy < y + h:
                fade = 1.0 - 0.75 * abs((yy - y + 0.5) / h * 2 - 1) ** 3
                cv.blend(gx + dx, yy, ink, a * fade)

def positions(prev, new, p):
    """Where each wheel stands while rolling from the digits of `prev` to those of `new`, the left wheels first."""
    prev, out = prev.rjust(len(new), "0")[-len(new):], []
    for i, (a, b) in enumerate(zip(prev, new)):
        q = max(0.0, min(1.0, p * 1.5 - 0.5 * i / max(1, len(new) - 1)))
        q = q * q * (3 - 2 * q)
        turn = (int(b) - int(a)) % 10
        out.append((int(a) + turn * q) % 10 if q < 1 else float(int(b)))
    return out

def wheels_page(s):
    cv = Canvas()
    panel(cv)
    new = s["new"].rjust(13, "0")
    pos = positions(s["prev"], new, s["p"])
    lead = len(new) - 12                                   # digits of the trillions
    draw_smooth(cv, "US PUBLIC DEBT", 23, 2, 7, BRASS, 0.18)
    if s["old"]:
        rsmooth(cv, "OLD", 137, 2, 7, SYS_ORANGE, 0.18)
    bw = 17
    total = lead * (bw + 1) + 1
    cv.rrect(33, 11, total + 4, 31, 4, BRASS)
    cv.rect(35, 13, total, 27, BLACK)
    for i in range(lead):
        wheel(cv, 36 + i * (bw + 1), 13, bw, 27, pos[i], 17, CREAM, (20, 18, 14))
    draw_smooth(cv, "$", 22, 18, 16, BRASS, 0.17)
    wx = 33 + total + 4
    draw_smooth(cv, "TRILLION", wx + 4, 22, fit_size("TRILLION", 134 - wx, (10, 9, 8, 7), 0.18), CREAM, 0.18)
    cv.rrect(21, 45, 119, 21, 3, BRASS_DIM)
    x = 22
    for i in range(12):
        wheel(cv, x, 47, 8, 17, pos[lead + i], 9, (58, 58, 62), LABEL)
        x += 9
        if i % 3 == 2 and i < 11:
            cv.dot(x + 1.5, 62, 1.4, BLACK)
            x += 3
    if s["p"] < 1:
        csmooth(cv, "%s > %s" % (s["since"], s["date"]), 69, 7, BRASS, 0.17)
    else:
        ctext(cv, "%s VS %s" % (s["change"], s["since"]), 69, 1, CREAM)
    if s["hint"]:
        ctext(cv, "INS > NEXT", 78, 1, SAGE)
    else:
        ctext(cv, ("SAMPLE DATA  " if s.get("sample") else "TREASURY  ") + s["date"], 78, 1, SAGE)
    return cv

def history_page(s):
    cv = Canvas()
    panel(cv)
    values, i = s["values"], s["at"]
    draw_smooth(cv, "$" + s["value"] + "T", 23, 3, 13, CREAM, 0.18)
    rtext(cv, s["day"], 137, 18, 1, BRASS)
    lo, hi = min(values), max(values)
    span = float(hi - lo) or 1.0
    x0, w, top, base = 23, 115, 26, 68
    pts = [(x0 + k * (w - 1.0) / max(1, len(values) - 1), base - 4 - (base - top - 6) * (v - lo) / span)
           for k, v in enumerate(values)]
    for k in range(3):
        viz_dash(cv, x0, top + k * 18, x0 + w - 1, top + k * 18, (34, 70, 62), 2, 3)
    shown = pts[:i + 1]
    if len(shown) > 1:
        viz_poly(cv, shown + [(shown[-1][0], base), (shown[0][0], base)], BRASS_DIM, 0.55)
    cv.polyline(shown if len(shown) > 1 else shown * 2, 1.8, BRASS)
    cv.dot(shown[-1][0], shown[-1][1], 2.8, CREAM)
    cv.rect(x0, base, w, 1, BRASS_DIM)
    ctext(cv, "%d %s" % (len(values), "SAMPLES" if s.get("sample") else "RECORDS"), 70, 1, SAGE)
    words = "%s SINCE %s" % (s["change"], s["first"])
    if text_width(words) <= 117:
        ctext(cv, words, 78, 1, CREAM)
    else:                                                     # a two-digit day: the narrower typeface
        csmooth(cv, words, 78, fit_size(words, 117, (7, 6), 0.17), CREAM, 0.17)
    return cv

def split_page(s):
    """The two parts of the total as two ledger entries with a share bar each."""
    cv = Canvas()
    panel(cv)
    draw_smooth(cv, "WHO HOLDS IT", 23, 2, 7, BRASS, 0.18)
    rsmooth(cv, s["date"], 137, 2, 7, SAGE, 0.16)
    public, intra = s["public"], s["intra"]
    if public is None or intra is None or public + intra <= 0:
        csmooth(cv, "NOT GIVEN", 36, 10, CREAM, 0.17)
        ctext(cv, "FOR THIS RECORD", 54, 1, SAGE)
        return cv
    total = float(public + intra)
    grow = (0.2, 0.55, 0.8, 0.94, 1.0)[s["grow"]]
    for i, (name, v, color) in enumerate((("HELD BY PUBLIC", public, BRASS), ("INTRAGOVERNMENTAL", intra, SAGE))):
        y = 14 + i * 33
        cv.rrect(22, y, 117, 30, 4, (6, 22, 20))
        draw_text(cv, name, 26, y + 3, 1, color)
        draw_smooth(cv, "$%.2fT" % (v / 1e12), 26, y + 13, 10, CREAM, 0.18)
        rsmooth(cv, "%d%%" % round(100 * v / total), 135, y + 13, 10, color, 0.18)
        cv.rect(26, y + 26, 109, 2, (30, 56, 50))
        cv.rect(26, y + 26, max(1, int(109 * grow * v / total)), 2, color)
    ctext(cv, "TOTAL $%.2fT" % (s["total"] / 1e12), 78, 1, CREAM)
    return cv

def render(s):
    if s["state"] == "ok":
        cv = wheels_page(s) if s["view"] == "wheels" else history_page(s) if s["view"] == "history" else split_page(s)
    else:
        cv = Canvas()
        panel(cv)
        draw_smooth(cv, "US PUBLIC DEBT", 23, 2, 7, BRASS, 0.18)
        cv.rrect(33, 17, 95, 31, 4, BRASS)
        for i in range(5):
            pos = float(s["t"] + i * 3) % 10 if s["state"] == "wait" else 0.0
            wheel(cv, 36 + i * 18, 19, 17, 27, pos, 17, CREAM, (20, 18, 14))
        if s["state"] == "wait":
            ctext(cv, "LOADING", 60, 1, CREAM)
        else:
            csmooth(cv, "NO DATA", 55, 10, SYS_ORANGE, 0.17)
            ctext(cv, "".join(c for c in s["err"].upper() if c in FONT)[:18], 70, 1, SAGE)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample data (invented figures)
SAMPLE_NOW = 1_798_221_600.0                               # 2026-12-25 18:00 UTC

def sample_doc():
    days = ["2026-11-%02d" % d for d in (9, 10, 12, 13, 16, 17, 18, 19, 20, 23, 24, 25, 27, 30)]
    days += ["2026-12-%02d" % d for d in (1, 2, 3, 4, 7, 8, 9, 10, 11, 14, 15, 16, 17, 18, 22, 23)]
    total, out = 38_100_000_000_000, []
    for i, day in enumerate(days):
        total += int((viz_rand(i, 5) - 0.3) * 41_000_000_000) + 87_654_321
        public = int(total * 0.803)
        out.append({"record_date": day, "tot_pub_debt_out_amt": "%d.37" % total,
                    "debt_held_public_amt": "%d.11" % public, "intragov_hold_amt": "%d.26" % (total - public)})
    return {"data": out[::-1]}

def fed(view="wheels", since=-9, data=True, err="", rows=None, now=SAMPLE_NOW):
    a = App(now=lambda: now, persist=False, fetch=lambda url: {}, options=lambda: dict(OPTIONS, rotate=0, roll=0))
    a.hint_until, a.view, a.since, a.rolled = 0.0, VIEWS.index(view), now + since, now + since
    a.sample = True
    if data:
        a.poller.data = (rows or parse(sample_doc()), SAMPLE_NOW)
        a.seen = a.poller.data[0][-1][0]
    a.poller.err = err
    return a

def previews():
    return [("1_wheels.png", fed().snapshot()), ("2_history.png", fed("history", since=-29).snapshot()),
            ("3_split.png", fed("split").snapshot())]

def demo():
    frames = [fed(since=-ROLL_S * k / 7.0).snapshot() for k in range(8)]
    frames += [frames[-1]] * 3
    frames += [fed("history", since=-k).snapshot() for k in (2, 6, 10, 14, 18, 22, 26, 29, 29)]
    frames += [fed("split", since=-k).snapshot() for k in (0, 1, 2, 4, 4)]
    return frames

def live_shape():
    """The answer as the service sends it (checked 2026-12-25), trimmed, with invented figures: newest first, amounts as
    strings with cents, plus "meta" and "links"."""
    fields = ("record_date", "tot_pub_debt_out_amt", "debt_held_public_amt", "intragov_hold_amt")
    records = (("2026-12-23", "40100000000000.87", "32600000000000.55", "7500000000000.32"),
               ("2026-12-22", "40131000000000.99", "32605000000000.14", "7526000000000.85"))
    page = "&page%%5Bnumber%%5D=%d&page%%5Bsize%%5D=30"          # only the newest page is asked for: there are many more
    return {"data": [dict(zip(fields, r)) for r in records],
            "meta": {"count": 2, "dataTypes": dict(zip(fields, ("DATE",) + ("CURRENCY",) * 3)), "total-count": 8461,
                     "total-pages": 283},
            "links": {"self": page % 1, "prev": None, "next": page % 2}}

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("debtclock sim FAIL:", name, "got", repr(got), "want", repr(want))
    check("dollars", [dollars(v) for v in ("38512345678901.23", "7", "null", None)], [38512345678901, 7, None, None])
    rows = parse({"data": [{"record_date": "2026-12-23", "tot_pub_debt_out_amt": "200.5",
                            "debt_held_public_amt": "null"},
                           {"record_date": "2026-12-22", "tot_pub_debt_out_amt": "100"}, {"record_date": "x"}, 5]})
    check("oldest first", rows, [["2026-12-22", 100, None, None], ["2026-12-23", 200, None, None]])
    for junk in ({}, {"data": []}, [], {"data": [{"record_date": "2026-13-01", "tot_pub_debt_out_amt": "1"}]}):
        try:
            parse(junk)
            check("rejects", junk, "ValueError")
        except ValueError:
            pass
    odd = {"data": [{"record_date": "2026-12-\u00b2", "tot_pub_debt_out_amt": "5"},
                    {"record_date": "2026-12-01", "tot_pub_debt_out_amt": "1" + "0" * 400},
                    {"record_date": "2026-12-02", "tot_pub_debt_out_amt": "7"}]}
    check("odd records left out", parse(odd), [["2026-12-02", 7, None, None]])
    live = fed(rows=parse(live_shape())).snapshot()
    check("the service's answer", (live["new"], live["prev"], live["change"], live["date"], live["since"]),
          ("40100000000000", "40131000000000", "-$31.0B", "23 DEC", "22 DEC"))
    split = fed("split", rows=parse(live_shape())).snapshot()
    check("its split", (split["public"], split["intra"]), (32600000000000, 7500000000000))
    check("money", [change_words(*v) for v in ((5_210_000_000, 1_000_000_000), (0, 25_500_000), (7, 7))],
          ["+$4.2B", "-$25.5M", "$0"])
    check("date", day_words("2026-12-03"), "3 DEC")
    check("wheels start and end", (positions("190", "205", 0.0), positions("190", "205", 1.0)),
          ([1.0, 9.0, 0.0], [2.0, 0.0, 5.0]))
    a = fed()
    s = a.snapshot()
    check("rest shows the record", (s["p"], s["new"], s["date"]), (1.0, str(parse(sample_doc())[-1][1]), "23 DEC"))
    a.on_key("F15")
    check("roll again", a.snapshot()["p"], 0.0)
    a.on_key("F13"); check("next", a.snapshot()["view"], "history")
    a.on_key("F14"); a.on_key("F14"); check("wraps", a.snapshot()["view"], "split")
    check("history rests at the latest", fed("history", since=-33).snapshot()["at"], 29)
    check("states", (fed(data=False).snapshot()["state"], fed(data=False, err="URLError").snapshot()["state"]),
          ("wait", "error"))
    check("old", fed(now=SAMPLE_NOW + 3 * 86400).snapshot()["old"], True)
    one = [["2026-12-23", 38_000_000_000_000, None, None]]
    every = demo() + [fed(v, rows=one).snapshot() for v in VIEWS] + [fed(data=False).snapshot(),
             fed(data=False, err="X").snapshot(), dict(fed().snapshot(), hint=True, old=True),
             fed(rows=[["2026-12-23", 101_000_000_000_000, 1, 1]]).snapshot()]
    for i, f in enumerate(every):
        cv = render(f)
        lit = [x for x in range(W) for y in range(H) if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
        check("safe area %d" % i, (min(lit) >= X0, max(lit) <= X1), (True, True))
    check("keys are chords only", (sorted(KEYS) == [0x7C, 0x7D, 0x7E], QUIT_KEY), (True, False))
    if ok:
        print("debtclock sim: ok")
    return ok
