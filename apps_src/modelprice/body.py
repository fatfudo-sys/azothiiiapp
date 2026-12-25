"""ROG AZOTH II Model Prices.

What AI models cost per million tokens, for the models you choose: each one a dumbbell on a log scale, from its input
price to its output price, or a price tag with both numbers and the context length. A change since last time is marked.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next model   INS+LEFT previous   INS+ENTER chart / price tag   INS+BACKSPACE fetch now   INS+ESC quit
  (F12 is not taken)
Data: OpenRouter's public model list (openrouter.ai/api/v1/models), US dollars, no key or account. These are
OpenRouter's list prices; a provider's own price may differ.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: unicodedata
# uses: net
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}
REPEAT = ("F13", "F14")
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15", "INS+BACKSPACE": "F16"}
API = "https://openrouter.ai/api/v1/models"
# the id prefixes of six providers, alphabetical; Meta publishes under two
VENDORS = (("anthropic",), ("deepseek",), ("google",), ("meta", "meta-llama"), ("mistralai",), ("openai",))
PER_PAGE = 2
STEP_S = 6                      # the highlighted model moves on by itself ...
MANUAL_S = 30                   # ... unless a key was used this recently
MAX_MODELS = 18
BG, GRID = (16, 14, 40), (44, 40, 86)
IN_C, OUT_C = (70, 220, 255), (255, 110, 180)
TAG, TAG_INK, TAG_SOFT = (250, 222, 128), (46, 30, 10), (134, 98, 32)

# ---------------------------------------------------------------- the list
def plain(s, n=60):
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", s).replace("[", "(").replace("]", ")").upper()
    return " ".join("".join(c if c in FONT or c == " " else " " for c in s).split())[:n]

def per_million(v):
    """OpenRouter gives dollars per token as a string. None when unknown or variable (a negative marker)."""
    try:
        x = float(v) * 1e6
    except (TypeError, ValueError, OverflowError):
        return None
    return round(x, 9) if 0 <= x < 1e6 else None            # or 0.10 comes out as 0.09999999999999999

def unpriced(pricing, pin, pout):
    """Why a listed model has no price per token, or "". Routers are marked -1; music generators have zero token prices
    and a fee per request, which must not read as FREE."""
    try:
        if float(pricing.get("prompt")) < 0 or float(pricing.get("completion")) < 0:
            return "PRICE VARIES"
        return "PER REQUEST" if pin == 0 and pout == 0 and float(pricing.get("request") or 0) > 0 else ""
    except (TypeError, ValueError, OverflowError):
        return ""

def parse(j):
    """The model list -> [{"id", "name", "in", "out", "why", "ctx", "created", "text"}]."""
    data = j.get("data") if isinstance(j, dict) else None
    if not isinstance(data, list):
        raise ValueError("unexpected answer")
    out = []
    for m in data[:5000]:
        if not isinstance(m, dict) or not isinstance(m.get("id"), str) or not isinstance(m.get("pricing"), dict):
            continue
        pin, pout = per_million(m["pricing"].get("prompt")), per_million(m["pricing"].get("completion"))
        why = unpriced(m["pricing"], pin, pout)
        if why:
            pin = pout = None
        elif pin is None or pout is None:
            continue
        name = m.get("name") if isinstance(m.get("name"), str) else m["id"]
        arch = m.get("architecture") if isinstance(m.get("architecture"), dict) else {}
        makes = arch.get("output_modalities")
        ctx, created = m.get("context_length"), m.get("created")
        out.append({"id": m["id"].lower(), "name": plain(name.split(": ", 1)[-1]) or plain(m["id"]), "in": pin, "out": pout,
                    "why": why,
                    "ctx": ctx if isinstance(ctx, int) and 0 < ctx < 10 ** 9 else 0,
                    "created": created if isinstance(created, (int, float)) else 0,
                    "text": makes == ["text"] if isinstance(makes, list) else True})
    if not out:
        raise ValueError("no models in the answer")
    return out

def pick(models, wanted):
    """The rows to show. Each line of the settings is a model id, or part of one (the newest match). With no lines:
    the newest paid text model of each of six large providers, in alphabetical order."""
    wanted = [w.strip().lower() for w in wanted if isinstance(w, str) and w.strip()] if isinstance(wanted, list) else []
    rows = []
    for want in wanted[:MAX_MODELS]:
        found = [m for m in models if m["id"] == want]
        if not found:
            found = [m for m in models if want in m["id"] or want.upper() in m["name"]]
            found = [m for m in found if ":" not in m["id"]] or found          # not the ":free" kind unless asked for
        if found:
            rows.append(max(found, key=lambda m: m["created"]))
        else:
            rows.append({"id": want, "name": plain(want), "in": None, "out": None, "ctx": 0})
    if not wanted:
        for vendor in VENDORS:
            found = [m for m in models if m["id"].split("/")[0] in vendor and ":" not in m["id"] and m["text"]
                     and (m["out"] or 0) > 0]
            if found:
                rows.append(max(found, key=lambda m: m["created"]))
    return rows

def money(v):
    """Two decimals, more only when the price has them (0.075, 0.0375, 0.125)."""
    if v is None:
        return "?"
    if v == 0:
        return "FREE"
    if v < 0.001:
        return "<$0.001"
    if v >= 100:
        return "$%.0f" % v
    text = ("%.4f" if v < 0.1 else "%.3f") % v
    return "$" + (text[:-1] if text.endswith("0") else text)

def context_text(n):
    if n >= 1_000_000:
        return ("%.1f" % (n / 1e6)).rstrip("0").rstrip(".") + "M"
    return "%dK" % (n // 1000) if n >= 1000 else str(n)

def span(rows):
    """The ends of the log scale as powers of ten: just outside the cheapest and dearest price, at least 1.5 apart."""
    prices = [r[k] for r in rows for k in ("in", "out") if r[k]]
    if not prices:
        return -1.0, 2.0
    lo, hi = math.log10(min(prices)) - 0.1, math.log10(max(prices)) + 0.1
    lo, hi = max(-4.0, min(lo, 3.0)), max(-3.0, min(hi, 5.0))
    if hi - lo < 1.5:
        mid = (lo + hi) / 2.0
        lo, hi = mid - 0.75, mid + 0.75
    return round(lo, 3), round(hi, 3)

class Memory:
    """The prices seen last time, so that a change can be pointed out."""
    def __init__(self, persist):
        self.persist = persist
        self.d = load_settings({"seen": {}, "was": {}}) if persist else {"seen": {}, "was": {}}

    def note(self, rows):
        changed = False
        for r in rows:
            if r["in"] is None:
                continue
            cur, old = [round(r["in"], 6), round(r["out"], 6)], self.d["seen"].get(r["id"])
            if old != cur:
                if isinstance(old, list) and len(old) == 2:
                    self.d["was"][r["id"]] = old
                self.d["seen"][r["id"]] = cur
                changed = True
        if changed and self.persist:
            save_settings(self.d)

    def was(self, r):
        old = self.d["was"].get(r["id"])
        ok = isinstance(old, list) and len(old) == 2 and all(isinstance(v, (int, float)) for v in old)
        return old if ok and r["in"] is not None and old != [round(r["in"], 6), round(r["out"], 6)] else None

# ---------------------------------------------------------------- the app
OPTION_DEFAULTS = {"models": [], "every": 6}

class App:
    def __init__(self, now=time.time, fetch=None, options=None, persist=True):
        self.now, self.persist = now, persist
        self.opts = dict(OPTION_DEFAULTS, **(options or {}))
        self.fetch = fetch or (lambda: http_json(API, 30, 10_000_000))
        self.memory = Memory(persist)
        self.models = None
        self.poller = Poller(self._fetch, self._every(), retry=300)
        self.view, self.sel, self.touched, self.shown_at, self.page = "chart", 0, -1e9, now(), -1
        self.read_at = 0.0

    def _every(self):
        return 3600 * (self.opts["every"] if self.opts["every"] in (1, 6, 24) else 6)

    def _fetch(self):
        if self.persist:
            self.opts = load_options(OPTION_DEFAULTS)
            self.poller.every = self._every()
        models = parse(self.fetch())
        self.memory.note(pick(models, self.opts["models"]))
        return models

    def start(self):
        if self.persist:
            self.opts = load_options(OPTION_DEFAULTS)
            self.poller.every = self._every()
        self.poller.start()

    def stop(self):
        pass

    def rows(self):
        models = self.poller.get()[0]
        if models is None:
            return None
        if self.persist and self.now() - self.read_at >= 5:
            self.read_at, self.opts = self.now(), load_options(OPTION_DEFAULTS)
        return pick(models, self.opts["models"])

    def chosen(self, n, now):
        return self.sel % n if now - self.touched < MANUAL_S else int(now / STEP_S) % n

    def on_key(self, key):
        now = self.now()
        if key == "F16":
            self.poller.poke()
            return
        rows = self.rows()
        if not rows:
            return
        cur = self.chosen(len(rows), now)
        if key == "F15":
            self.view = "tag" if self.view == "chart" else "chart"
            self.sel = cur
        else:
            self.sel = (cur + (1 if key == "F13" else -1)) % len(rows)
        self.touched = now
        self.shown_at = now

    def snapshot(self):
        now = self.now()
        rows = self.rows()
        at, err = self.poller.get()[1:3]
        if not rows:
            state = "wait" if rows is None and not err else "error" if rows is None else "none"
            return {"state": state, "err": plain(err), "t": int(now) if state == "wait" else 0}
        sel = self.chosen(len(rows), now)
        page = sel // PER_PAGE
        if page != self.page:
            self.page, self.shown_at = page, now
        lo, hi = span(rows)
        show = [{"name": r["name"], "in": r["in"], "out": r["out"], "why": r.get("why") or "NOT LISTED", "ctx": r["ctx"],
                 "was": self.memory.was(r)}
                for r in rows[page * PER_PAGE:(page + 1) * PER_PAGE]]
        return {"state": "ok", "view": self.view, "rows": show, "sel": sel % PER_PAGE, "page": page,
                "pages": (len(rows) + PER_PAGE - 1) // PER_PAGE, "no": sel + 1, "of": len(rows), "lo": lo, "hi": hi,
                "grow": min(3, int((now - self.shown_at) * 2)), "old": bool(err) or now - at > self._every() * 2 + 600,
                "stamp": time.strftime("%H:%M", time.localtime(at)), "t": int(now)}

# ---------------------------------------------------------------- drawing
AX0, AX1 = 27, 133              # the log scale of the chart

def scale_x(v, lo, hi):
    """Where a price sits on the chart; a free model sits at the left end."""
    if not v:
        return AX0
    return AX0 + (AX1 - AX0) * max(0.0, min(1.0, (math.log10(v) - lo) / float(hi - lo)))

def decade_text(e):
    return "%d" % 10 ** e if 0 <= e < 3 else "%dK" % 10 ** (e - 3) if e >= 3 else ".%s1" % ("0" * (-e - 1))

def graph_paper(cv):
    cv.rect(X0, 0, X1 - X0 + 1, H, BG)
    for x in range(X0 + 3, X1, 8):
        cv.rect(x, 0, 1, H, (24, 21, 54))
    for y in range(4, H, 8):
        cv.rect(X0, y, X1 - X0 + 1, 1, (24, 21, 54))

def change_mark(cv, x, y, row):
    """A small triangle beside a name: the price went up or down since it was last seen."""
    if row["was"]:
        up = row["in"] + row["out"] > sum(row["was"])
        draw_smooth(cv, "\u25b2" if up else "\u25bc", x, y, 8, SYS_ORANGE if up else SYS_GREEN, 0.22)

def cut(s, n):
    return s if len(s) <= n else s[:n - 1].rstrip() + "."

def render_chart(cv, s):
    lo, hi, t = s["lo"], s["hi"], s["t"]
    draw_smooth(cv, "$/1M", L, 2, 8, LABEL, 0.19)
    cv.dot(62, 6, 2.6, IN_C)
    draw_smooth(cv, "IN", 67, 3, 6, IN_C, 0.19)
    cv.dot(84, 6, 2.6, OUT_C)
    draw_smooth(cv, "OUT", 89, 3, 6, OUT_C, 0.19)
    rsmooth(cv, "OLD" if s["old"] else "%d/%d" % (s["page"] + 1, s["pages"]), R, 3, 6, SYS_ORANGE if s["old"] else LABEL2, 0.18)
    free_from = X0 + 1                                          # a wide scale has more decades than room for labels
    for e in range(int(math.ceil(lo)), int(math.floor(hi)) + 1):
        x = int(scale_x(10.0 ** e, lo, hi) + 0.5)
        cv.rect(x, 13, 1, 63, GRID)
        label = "$" + decade_text(e)
        wide = smooth_width(label, 6, 0.17)
        left = max(X0 + 1, min(x - wide // 2, X1 - wide))
        if left >= free_from:
            draw_smooth(cv, label, left, 79, 6, LABEL2, 0.17)
            free_from = left + wide + 4
    for i, r in enumerate(s["rows"]):
        y = 13 + i * 32
        if i == s["sel"]:
            cv.rrect(X0 + 1, y - 1, 117, 31, 5, (108, 96, 220), 0.34)
        mid = y + 24
        draw_text(cv, cut(r["name"], 19), L + 1, y + 1, 1, LABEL if i == s["sel"] else (196, 192, 232))
        if r["in"] is None:
            draw_smooth(cv, r["why"], L + 1, y + 13, 8, SYS_ORANGE, 0.19)
            continue
        draw_smooth(cv, money(r["in"]), L + 1, y + 11, 8, IN_C, 0.19)
        rsmooth(cv, money(r["out"]), R - 1, y + 11, 8, OUT_C, 0.19)
        if r["was"]:
            change_mark(cv, CX - 3, y + 11, r)
        a, b = scale_x(r["in"], lo, hi), scale_x(r["out"], lo, hi)
        g = (0.0, 0.45, 0.8, 1.0)[s["grow"]]
        end = a + (b - a) * g
        n = max(1, int(abs(end - a) / 3))
        for k in range(n):                                       # the bar shades from the input to the output colour
            x0, x1 = a + (end - a) * k / n, a + (end - a) * (k + 1) / n
            cv.polyline([(x0, mid + 0.5), (x1, mid + 0.5)], 3.0, mix_colour(IN_C, OUT_C, (k + 0.5) / n * g))
        cv.dot(a, mid + 0.5, 3.3, IN_C)
        cv.dot(end, mid + 0.5, 3.3, mix_colour(IN_C, OUT_C, g))
        if i == s["sel"] and g >= 1 and abs(b - a) > 8:          # a token running from in to out
            f = (t % 4) / 3.0
            cv.dot(a + (b - a) * f, mid + 0.5, 1.6, LABEL)

def mix_colour(a, b, f):
    return tuple(int(x + (y - x) * f) for x, y in zip(a, b))

def tag_shape(cv, dx):
    """A paper price tag hanging on its string, leaning dx pixels."""
    cv.polyline([(80, -1), (80 + dx * 0.4, 8), (37 + dx, 40)], 1.2, (170, 160, 210))
    cv.rrect(44 + dx, 10, 91, 68, 7, TAG)
    cv.rect(44 + dx, 10, 10, 68, TAG)                            # square where the point joins on
    for i in range(16):
        half = 10 + (i + 0.5) * 1.5
        top, edge = int(44 - half), 44 - half - int(44 - half)
        cv.rect(28 + dx + i, top + 1, 1, 2 * (44 - top) - 2, TAG)
        cv.blend(28 + dx + i, top, TAG, 1.0 - edge)              # soft slanted edges
        cv.blend(28 + dx + i, 87 - top, TAG, 1.0 - edge)
    cv.dot(36 + dx, 44, 3.6, BG)
    cv.ring(36 + dx, 44, 3.8, 1.3, TAG_SOFT)

def render_tag(cv, s):
    r = s["rows"][s["sel"]]
    dx = (0, 1, 0, -1)[s["t"] % 4]
    tag_shape(cv, dx)
    left, right = 47 + dx, 131 + dx
    lines = wrap_text(r["name"], 14) or ["?"]
    if len(lines) > 2:
        lines = [lines[0], cut(" ".join(lines[1:]), 14)]
    for i, line in enumerate(lines):
        draw_text(cv, line, left, 14 + i * 9, 1, TAG_INK)
    cv.rect(left, 33, right - left, 1, TAG_SOFT)
    if r["in"] is None:
        csmooth(cv, r["why"], 44, fit_size(r["why"], right - left, (9, 8, 7), 0.2), (176, 66, 20), 0.2, (left + right) // 2)
    else:
        for y, label, value, key in ((37, "IN", r["in"], 0), (52, "OUT", r["out"], 1)):
            draw_smooth(cv, label, left, y + 4, 7, TAG_SOFT, 0.19)
            text = money(value)
            rsmooth(cv, text, right, y, fit_size(text, right - left - 22, (12, 10, 9), 0.19), TAG_INK, 0.19)
            was = r["was"][key] if r["was"] else None
            if was is not None and round(value, 6) != was:
                draw_smooth(cv, "\u25b2" if value > was else "\u25bc", left + 23, y + 4, 8,
                            (200, 70, 20) if value > was else (20, 120, 60), 0.22)
        foot = "WAS %s - %s" % tuple(money(v) for v in r["was"]) if r["was"] and s["t"] % 6 < 3 else \
            context_text(r["ctx"]) + " CONTEXT" if r["ctx"] else "PER 1M TOKENS"
        size = fit_size(foot, right - left, (7, 6), 0.17)
        draw_smooth(cv, foot, left, 68, size, TAG_SOFT, 0.17)
    draw_smooth(cv, "PER 1M TOKENS", L, 80, 6, LABEL2, 0.17)
    rsmooth(cv, "%d/%d" % (s["no"], s["of"]), R, 80, 6, LABEL2, 0.17)

def render(s):
    cv = Canvas()
    graph_paper(cv)
    if s["state"] != "ok":
        title, sub = {"wait": ("LOADING", "FETCHING PRICES"), "error": ("NO DATA", s.get("err") or "NO ANSWER"),
                      "none": ("NO MODELS", "CHECK THE SETTINGS")}[s["state"]]
        cv.rrect(30, 18, 101, 46, 8, TAG)
        cv.dot(39, 41, 3.4, BG)
        csmooth(cv, title, 27, 11 if len(title) < 8 else 9, TAG_INK, 0.2, 86)
        while sub and smooth_width(sub, 6, 0.18) > 82:
            sub = sub[:-1]
        csmooth(cv, sub, 48, 6, TAG_SOFT, 0.18, 86)
        if s["state"] == "wait":
            for i in range(3):
                cv.dot(68 + i * 12, 75, 3, IN_C if s["t"] % 3 == i else GRID)
        return cv
    if s["view"] == "tag":
        render_tag(cv, s)
    else:
        render_chart(cv, s)
    return cv

# ---------------------------------------------------------------- samples, previews, demo, checks
def model(mid, name, pin, pout, ctx=128000, created=1, **more):
    return dict({"id": mid, "name": name, "context_length": ctx, "created": created,
                 "pricing": {"prompt": "%.10f" % (pin / 1e6), "completion": "%.10f" % (pout / 1e6)}}, **more)

def sample_list(change=1.0):
    """Invented models and prices."""
    return {"data": [model("anthropic/sample-large", "Anthropic: Sample Large", 3, 15, 200000),
                     model("deepseek/sample-chat", "DeepSeek: Sample Chat", 0.27, 1.1),
                     model("google/sample-flash", "Google: Sample Flash", 0.075, 0.3, 1048576),
                     model("meta/sample-70b", "Meta: Sample 70B", 0.6 * change, 0.8 * change),
                    model("meta-llama/sample-guard", "Meta: Sample Guard", 0.2, 0.2, created=0),
                     model("mistralai/sample-small", "Mistral: Sample Small", 0.1, 0.3, 32000),
                     model("openai/sample-pro", "OpenAI: Sample Pro", 15, 60, 400000),
                     model("openai/sample-old", "OpenAI: Sample Old", 1, 2, created=0),
                     model("lab/open-mini:free", "Lab: Open Mini (free)", 0, 0, 8000)]}

def sample_app(t=1_800_000_000.0, **options):
    clock, price = [t - t % (STEP_S * 6)], [1.0]
    a = App(now=lambda: clock[0], fetch=lambda: sample_list(price[0]), options=options, persist=False)

    def refresh():
        with a.poller.lock:
            try:
                a.poller.data, a.poller.at, a.poller.err = a._fetch(), clock[0], ""
            except Exception as e:
                a.poller.err = type(e).__name__
    return a, clock, refresh, price

def previews():
    a, clock, refresh, price = sample_app()
    refresh()
    a.snapshot()
    clock[0] += 3
    one = a.snapshot()
    clock[0] += STEP_S * 2                                       # the second page
    a.snapshot()
    clock[0] += 2
    price[0] = 0.8
    refresh()
    two = a.snapshot()
    a.sel, a.touched, a.view = 0, clock[0], "tag"
    tag = a.snapshot()
    return [("1_chart.png", one), ("2_more.png", two), ("3_tag.png", tag)]

def demo():
    a, clock, refresh, price = sample_app()
    frames = [a.snapshot()]
    clock[0] += 1
    frames.append(a.snapshot())
    refresh()
    for i in range(26):
        clock[0] += 0.5 if i < 4 else 1.0
        if i == 10:
            price[0] = 0.8
            refresh()
        if i in (12, 22):                                        # the price tag, then back to the chart
            a.on_key("F15")
        if i in (15, 18, 20):
            a.on_key("F13")
        frames.append(a.snapshot())
    return frames

def sim():
    ok = [True]
    def check(name, got, want):
        if got != want:
            ok[0] = False
            print("modelprice sim FAIL %s: got %r want %r" % (name, got, want))
    check("per million", [per_million(v) for v in ("0.000003", "0", "-1", "x", None)], [3.0, 0.0, None, None, None])
    check("money", [money(v) for v in (0, 0.075, 0.27, 15, 600, None)],
          ["FREE", "$0.075", "$0.27", "$15.00", "$600", "?"])
    check("money from per-token text", [money(per_million(v)) for v in
          ("0.0000001", "0.000000125", "0.0000000375", "0.0000000002", "0.0000011")],
          ["$0.10", "$0.125", "$0.0375", "<$0.001", "$1.10"])
    check("absurd price", per_million(10 ** 400), None)
    check("context", [context_text(v) for v in (8000, 200000, 1048576, 2000000)], ["8K", "200K", "1M", "2M"])
    models = parse(sample_list())
    check("vendor prefix dropped", models[0]["name"], "SAMPLE LARGE")
    check("defaults", [r["id"].split("/")[0] for r in pick(models, [])],
          ["anthropic", "deepseek", "google", "meta", "mistralai", "openai"])
    old_only = [m for m in models if not m["id"].startswith("meta/")]
    check("either Meta prefix", pick(old_only, [])[3]["id"], "meta-llama/sample-guard")
    check("newest wins", pick(models, [])[-1]["id"], "openai/sample-pro")
    got = pick(models, ["openai/sample-old", "sample", "nothing-here", "open-mini"])
    check("own list", [(r["id"], r["in"]) for r in got],
          [("openai/sample-old", 1.0), ("anthropic/sample-large", 3.0), ("nothing-here", None), ("lab/open-mini:free", 0.0)])
    for bad in ({}, {"data": []}, [1], {"data": [{"id": "x"}]}):
        try:
            parse(bad)
            check("rejects %r" % (bad,), "accepted", "ValueError")
        except ValueError:
            pass
    # the shape of the live answer (checked 2026-12-25), trimmed, with invented models
    tiers = [{"min_prompt_tokens": 272000, "prompt": "0.000008", "completion": "0.00003"}]
    live = {"data": [{"id": "lab/sample-pro", "name": "Lab: Sample Pro", "created": 1797000000, "context_length": 1050000,
                      "architecture": {"modality": "text->text", "output_modalities": ["text"]},
                      "pricing": {"prompt": "0.000004", "completion": "0.00002", "web_search": "0.01",
                                  "input_cache_read": "0.0000002", "overrides": tiers}, "expiration_date": None},
                     {"id": "~lab/sample-latest", "name": "Lab: Sample Latest", "created": 1777000000,
                      "pricing": {"prompt": "0.000004", "completion": "0.00002"}},
                     {"id": "openrouter/auto", "name": "Auto Router", "created": 1,
                      "pricing": {"prompt": "-1", "completion": "-1"}}], "total_count": 3, "links": {"next": None}}
    got = parse(live)
    check("base price of a tiered model", [(m["id"], m["in"], m["out"]) for m in got],
          [("lab/sample-pro", 4.0, 20.0), ("~lab/sample-latest", 4.0, 20.0), ("openrouter/auto", None, None)])
    check("an older moving alias loses to the newer model", pick(got, ["sample"])[0]["id"], "lab/sample-pro")
    odd = parse({"data": [{"id": "lab/song", "pricing": {"prompt": "0", "completion": "0", "request": "0.1"}},
                          {"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}},
                          {"id": "lab/gift:free", "pricing": {"prompt": "0", "completion": "0"}}]})
    check("no price per token is not free", [(r["in"], r.get("why")) for r in pick(odd, ["song", "auto", "gift"])],
          [(None, "PER REQUEST"), (None, "PRICE VARIES"), (0.0, "")])
    check("and is no default", pick(odd, []), [])
    check("scale", [span(pick(models, [])), span([{"in": 1.0, "out": 1.0}]), span([])],
          [(-1.225, 1.878), (-0.75, 0.75), (-1.0, 2.0)])
    check("positions", (scale_x(0, -1, 2), scale_x(100, -1, 2), decade_text(-2), decade_text(1), decade_text(3)),
          (AX0, AX1, ".01", "10", "1K"))

    a, clock, refresh, price = sample_app()
    check("waiting", a.snapshot()["state"], "wait")
    refresh()
    s = a.snapshot()
    check("first page", (s["state"], s["pages"], s["sel"], s["rows"][0]["was"]), ("ok", 3, 0, None))
    a.on_key("F14")
    s = a.snapshot()
    check("wraps to the end", (s["page"], s["sel"]), (2, 1))
    a.on_key("F13")
    a.on_key("F15")
    check("tag view", (a.snapshot()["view"], a.snapshot()["no"]), ("tag", 1))
    price[0] = 0.5
    refresh()
    a.sel = 3
    s = a.snapshot()
    check("change noticed", s["rows"][s["sel"]]["was"], [0.6, 0.8])
    refresh()
    s = a.snapshot()
    check("still noticed", s["rows"][s["sel"]]["was"], [0.6, 0.8])
    clock[0] += MANUAL_S + STEP_S
    check("moves by itself", a.snapshot()["no"], int(clock[0] / STEP_S) % 6 + 1)
    a.fetch = lambda: {"oops": 1}
    refresh()
    check("keeps the old list", (a.snapshot()["state"], a.snapshot()["old"]), ("ok", True))
    b, _, again, _ = sample_app()
    b.fetch = lambda: {"oops": 1}
    again()
    check("error", b.snapshot()["state"], "error")
    check("keys are chords only", (all(0x7C <= k <= 0x7F for k in KEYS), QUIT_KEY), (True, False))
    w, _, again, _ = sample_app(models=["open-mini", "missing-model-with-a-very-long-name", "sample-pro"])
    again()
    y, _, again, _ = sample_app(models=["song", "auto"])
    y.fetch = lambda: {"data": [{"id": "lab/song", "pricing": {"prompt": "0", "completion": "0", "request": "0.1"}},
                                {"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}}]}
    again()
    snaps = [b.snapshot(), w.snapshot(), y.snapshot()] + [p[1] for p in previews()] + demo()
    y.view = "tag"
    snaps.append(y.snapshot())
    w.view = "tag"
    for i in range(3):
        w.sel, w.touched = i, w.now()
        snaps.append(w.snapshot())
    for snap in snaps:
        cv = render(snap)
        for x in (0, X0 - 1, X1 + 1, W - 1):
            if any(cv.px[(y * W + x) * 3 + k] for y in range(H) for k in range(3)):
                check("safe area column %d" % x, "drawn", "black")
                break
    print("modelprice sim: %s" % ("ok" if ok[0] else "FAIL"))
    return ok[0]
