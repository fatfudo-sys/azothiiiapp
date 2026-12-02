"""ROG AZOTH II package downloads -- how often your npm and PyPI packages are downloaded.

One package at a time: its name, a tag for the registry, the downloads of the last week as the big number and
those of the last day and month beside it.
Keys (only these are swallowed, normal typing is untouched):
  F9 next package   F10 previous package   F12 quit
The packages are the `packages` setting in the save file: a list like ["npm:react", "pypi:requests"]
(npm scopes such as "npm:@types/node" work too). Default: a few popular ones.
Data: api.npmjs.org download counts and pypistats.org (both free, no key; only the package name is sent).
The numbers change once a day, so each package is asked every six hours, one request at a time, and the last
answer is remembered between starts. pypistats.org limits requests: when it says so the page waits.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: re, urllib.parse
# uses: net
KEYS = {0x78: "F9", 0x79: "F10"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10"}
NPM_URL = "https://api.npmjs.org/downloads/point/last-%s/%s"
PYPI_URL = "https://pypistats.org/api/packages/%s/recent"
DEFAULT = ["npm:react", "npm:typescript", "npm:vue", "pypi:requests", "pypi:numpy", "pypi:django"]
MAX_PACKAGES = 12
POLL_S, RETRY_S, TICK_S, OLD_S = 6 * 3600, 900, 10, 36 * 3600   # per package; after a failure; between requests; OLD
LIMIT_S = 1800                                                  # a registry that answered 429 is left alone this long
NAME_RE = re.compile(r"^(@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~-]*$")
TAGS = {"npm": ("NPM", SYS_RED, "API.NPMJS.ORG"), "pypi": ("PYPI", SYS_BLUE, "PYPISTATS.ORG")}

def clean_packages(raw):
    """The `packages` setting -> [(registry, name), ...]: bad entries are dropped, the defaults stand in for none."""
    out = []
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, str) or ":" not in e:
            continue
        reg, name = e.strip().split(":", 1)
        reg, name = reg.strip().lower(), name.strip().lower()
        if reg not in TAGS or len(name) > 80 or not NAME_RE.match(name) or (reg == "pypi" and "/" in name):
            continue
        if (reg, name) not in out:
            out.append((reg, name))
        if len(out) == MAX_PACKAGES:
            break
    return out or clean_packages(DEFAULT)

def _count(v):
    """A download count as an int, None when it is missing or not a sensible number."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < 1e15:
        return None
    return int(v)

def parse_npm(j):
    """npm point answer -> downloads. Raises on an error answer."""
    n = _count(j.get("downloads")) if isinstance(j, dict) else None
    if n is None:
        raise ValueError("no downloads")
    return n

def parse_pypi(j):
    """pypistats recent answer -> (week, day, month); day and month may be None. Raises without the week."""
    d = j.get("data") if isinstance(j, dict) else None
    if not isinstance(d, dict) or _count(d.get("last_week")) is None:
        raise ValueError("no downloads")
    return _count(d["last_week"]), _count(d.get("last_day")), _count(d.get("last_month"))

def fetch(reg, name):
    """(week, day, month) for one package. Network."""
    if reg == "pypi":
        return parse_pypi(http_json(PYPI_URL % urllib.parse.quote(name, safe="")))
    q = urllib.parse.quote(name, safe="@/")
    week = parse_npm(http_json(NPM_URL % ("week", q)))
    extra = []
    for span in ("day", "month"):                              # nice to have: the week alone is enough
        try:
            extra.append(parse_npm(http_json(NPM_URL % (span, q))))
        except Exception:
            extra.append(None)
    return week, extra[0], extra[1]

def pick(now, ats, tried, held, sel):
    """Which package to ask now: one that is due (never loaded or older than POLL_S), did not just fail and whose
    registry is not resting (`held[i]` is the time until which it rests). The stalest first, the one on screen
    before others of the same age. None when nothing is due."""
    due = [i for i in range(len(ats)) if now - ats[i] >= POLL_S and now - tried[i] >= RETRY_S and now >= held[i]]
    return min(due, key=lambda i: (ats[i], i != sel, i)) if due else None

def rest_seconds(err):
    """How long to leave a registry alone after this error: 0 unless it is HTTP 429 (then Retry-After, within limits)."""
    if getattr(err, "code", None) != 429:
        return 0
    try:
        wait = int((getattr(err, "headers", None) or {}).get("Retry-After") or 0)
    except (TypeError, ValueError, AttributeError):
        wait = 0
    return max(LIMIT_S, min(wait, POLL_S))

def load_cache(raw, pkgs, now):
    """The remembered answers from the save file -> {index: entry}; anything odd is ignored."""
    out = {}
    for i, (reg, name) in enumerate(pkgs):
        e = raw.get("%s:%s" % (reg, name)) if isinstance(raw, dict) else None
        if isinstance(e, list) and len(e) == 4 and _count(e[0]) is not None and isinstance(e[3], (int, float)) \
                and not isinstance(e[3], bool) and 0 < e[3] <= now:
            out[i] = dict(week=_count(e[0]), day=_count(e[1]), month=_count(e[2]), at=float(e[3]))
    return out

class Feed:
    """Background thread: one entry per package, one request per tick, slower after errors, quiet after a 429."""
    def __init__(self, pkgs, data):
        self.pkgs = pkgs
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.data, self.err, self.sel, self.ver = dict(data), "", 0, 0
        self.tried = [0.0] * len(pkgs)
        self.rest = {}                                         # registry -> time until which it is left alone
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
                ats = [self.data[i]["at"] if i in self.data else 0.0 for i in range(len(self.pkgs))]
                t = pick(now, ats, self.tried, [self.rest.get(p[0], 0.0) for p in self.pkgs], self.sel)
            if t is not None:
                try:
                    week, day, month = fetch(*self.pkgs[t])
                    with self.lock:
                        self.data[t] = dict(week=week, day=day, month=month, at=time.time())
                        self.err = ""; self.ver += 1
                    fails = 0
                except Exception as e:
                    fails += 1
                    with self.lock:
                        self.err = "RateLimited" if getattr(e, "code", None) == 429 else type(e).__name__
                        self.tried[t] = time.time()
                        if rest_seconds(e):
                            self.rest[self.pkgs[t][0]] = time.time() + rest_seconds(e)
            self.wake.wait(min(900, TICK_S * (1 + fails * fails)))
    def get(self):
        with self.lock:
            return {i: dict(d) for i, d in self.data.items()}, self.err, self.ver

def compact(n):
    """252477519 -> 252M, 1489038863 -> 1.49B: three digits and a unit. None -> --"""
    if n is None:
        return "--"
    n = float(n)
    if n < 1000:
        return str(int(n))
    for div, unit in ((1e3, "K"), (1e6, "M"), (1e9, "B"), (1e12, "T")):
        v = n / div
        if v < 999.5 or unit == "T":
            return ("%.2f" if v < 9.995 else "%.1f" if v < 99.95 else "%.0f") % v + unit

class App:
    def __init__(self, persist=True, now=time.time):
        self.persist, self.now = persist, now
        d = {"sel": 0, "packages": DEFAULT, "cache": {}}
        self.s = load_settings(d) if persist else dict(d)
        self.pkgs = clean_packages(self.s["packages"])
        self.s["sel"] %= len(self.pkgs)
        self.feed = Feed(self.pkgs, load_cache(self.s["cache"], self.pkgs, now()))
        self.feed.sel = self.s["sel"]
        self.saved_ver = 0
        self.hint_until = time.monotonic() + 8
    def start(self):
        self.feed.start()
    def stop(self): pass
    def on_key(self, key):
        if key in ("F9", "F10"):
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(self.pkgs)
            self.feed.select(self.s["sel"])
            if self.persist:
                save_settings(self.s)
        self.hint_until = time.monotonic() + 5
    def remember(self, data):
        """Put the answers into the settings so that the next start does not have to ask again at once."""
        self.s["cache"] = {"%s:%s" % self.pkgs[i]: [d["week"], d["day"], d["month"], d["at"]] for i, d in data.items()}
    def view(self, data, err, now):
        sel = self.s["sel"]
        reg, name = self.pkgs[sel]
        base = dict(name=name.upper(), reg=reg, pos="%d/%d" % (sel + 1, len(self.pkgs)), err=err,
                    hint=time.monotonic() < self.hint_until)
        d = data.get(sel)
        if not d:
            return dict(base, wait=True)
        return dict(base, wait=False, week=compact(d["week"]), day=compact(d["day"]), month=compact(d["month"]),
                    old=now - d["at"] > OLD_S)
    def snapshot(self):
        data, err, ver = self.feed.get()
        if ver != self.saved_ver:                              # new numbers arrived: keep them (main loop only)
            self.saved_ver = ver
            self.remember(data)
            if self.persist:
                save_settings(self.s)
        return self.view(data, err, self.now())

ACCENT = SYS_PURPLE

def hint_text():
    """The key hint, with the chords as they are pressed here (worked out when drawn: the kit's INS table comes later)."""
    return "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

def short(s, width, size, weight=0.15):
    """The text cut to at most `width` pixels."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def capsule(cv, reg):
    """The registry tag at the right end of the top line; returns its width."""
    text, col, _ = TAGS[reg]
    w = smooth_width(text, 7, 0.19) + 9
    cv.rrect(R - w + 1, 0, w, 11, 5.5, col)
    draw_smooth(cv, text, R - w + 6, 2, 7, LABEL, 0.19)
    return w

def waiting(cv, err):
    if err:
        words = "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                        for i, c in enumerate(err)).upper()
        csmooth(cv, "NO DATA", 24, 12, SYS_ORANGE, 0.17)
        ln = wrap_text(words, 19)[0] if words else ""
        csmooth(cv, short(ln, R - L + 1, 7), 42, fit_size(ln, R - L + 1, (8, 7)), LABEL2)
        csmooth(cv, "RETRYING LATER", 56, 7, GRAY2)
    else:
        csmooth(cv, "LOADING", 30, 12, LABEL2, 0.17)
        csmooth(cv, "DOWNLOAD COUNTS", 50, 7, GRAY2)

def _cell(cv, x, w, label, value):
    cv.rrect(x, 40, w, 30, 5, GRAY6)
    draw_smooth(cv, label, x + 5, 44, 7, GRAY1)
    size = fit_size(value, w - 10, (11, 10, 9, 8), 0.17)
    draw_smooth(cv, value, x + 5, 66 - size, size, LABEL if value != "--" else GRAY2, 0.17)

def render(s):
    cv = Canvas()
    room = R - L - capsule(cv, s["reg"]) - 4
    size = fit_size(s["name"], room, (8, 7), 0.17)
    draw_smooth(cv, short(s["name"], room, size, 0.17), L, 10 - size, size, ACCENT, 0.17)
    if s["wait"]:
        waiting(cv, s["err"])
        footer(cv, hint_text() if s["hint"] else s["pos"])
        return cv
    size = fit_size(s["week"], R - L - smooth_width("DOWNLOADS", 7) - 5, range(20, 11, -1), 0.17)
    draw_smooth(cv, s["week"], L, 35 - size, size, LABEL, 0.17)
    rsmooth(cv, "OLD" if s["old"] else "DOWNLOADS", R, 18, 7, SYS_ORANGE if s["old"] else LABEL2)
    rsmooth(cv, "A WEEK", R, 28, 7, LABEL2)
    half = (X1 - X0 - 3) // 2
    _cell(cv, X0 + 1, half, "DAY", s["day"])
    _cell(cv, X1 - half, half, "MONTH", s["month"])
    if s["hint"]:
        footer(cv, hint_text())
    else:
        draw_smooth(cv, TAGS[s["reg"]][2], L, 77, 7, GRAY2)
        rsmooth(cv, s["pos"], R, 77, 7, GRAY2)
    return cv

# real answers (the npm one for each of last-day / last-week / last-month), used by the previews and the checks
NPM_SAMPLE = {"downloads": 252477519, "start": "2026-11-24", "end": "2026-11-30", "package": "react"}
PYPI_SAMPLE = {"data": {"last_day": 56777693, "last_month": 1489038863, "last_week": 328568139}, "package": "requests",
               "type": "recent_downloads"}

def _app(**kw):
    a = App(persist=False, now=lambda: 1000.0)
    a.s.update(kw)
    a.hint_until = 0
    return a

def _canned():
    week, day, month = parse_pypi(PYPI_SAMPLE)
    return {0: dict(week=parse_npm(NPM_SAMPLE), day=41236480, month=1061383920, at=1000.0),
            1: dict(week=131240977, day=None, month=None, at=1000.0),
            3: dict(week=week, day=day, month=month, at=1000.0)}

def previews():
    data = _canned()
    return [("1_npm.png", _app().view(data, "", 1000.0)),
            ("2_pypi.png", _app(sel=3).view(data, "", 1000.0)),
            ("3_rate_limited.png", _app(sel=4).view(data, "RateLimited", 1000.0))]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("npm answer", parse_npm(NPM_SAMPLE), 252477519)
    check("pypi answer", parse_pypi(PYPI_SAMPLE), (328568139, 56777693, 1489038863))
    check("pypi without day and month", parse_pypi({"data": {"last_week": 5.0, "last_day": "7", "last_month": None}}),
          (5, None, None))
    for name, fn, bad in (("npm error", parse_npm, {"error": "package x not found"}),
                          ("npm text", parse_npm, {"downloads": "9"}),
                          ("npm negative", parse_npm, {"downloads": -1}), ("npm list", parse_npm, [1]),
                          ("npm true", parse_npm, {"downloads": True}), ("pypi empty", parse_pypi, {}),
                          ("pypi no week", parse_pypi, {"data": {"last_day": 3}}), ("pypi list", parse_pypi, {"data": [1]}),
                          ("pypi none", parse_pypi, None)):
        try:
            fn(bad); check(name + " raises", False, True)
        except ValueError:
            pass
    check("compact", [compact(v) for v in (None, 0, 7, 999, 1000, 45210, 252477519, 328568139, 999500, 999500000,
                                           1489038863, 2.5e13)],
          ["--", "0", "7", "999", "1.00K", "45.2K", "252M", "329M", "1.00M", "1.00B", "1.49B", "25.0T"])
    check("packages setting", clean_packages(["npm:React", " pypi: requests ", "npm:@types/node", "npm:react", "gem:rails",
                                              "pypi:a/b", "npm:../../etc", "npm:", "npm:a b", "nocolon", 5, None,
                                              "npm:x?y=1", "pypi:scikit-learn", "npm:@/x"]),
          [("npm", "react"), ("pypi", "requests"), ("npm", "@types/node"), ("pypi", "scikit-learn")])
    check("bad setting falls back to the defaults", (clean_packages("npm:react") == clean_packages(DEFAULT),
                                                     len(clean_packages([])), clean_packages(None)[3]),
          (True, 6, ("pypi", "requests")))
    check("at most 12 packages", len(clean_packages(["npm:p%d" % i for i in range(40)])), MAX_PACKAGES)
    n, far = 6, 1e9
    check("on-screen package first", pick(far, [0.0] * n, [0.0] * n, [0.0] * n, 4), 4)
    ats = [far - 10] * n; ats[1] = far - POLL_S - 5; ats[5] = far - POLL_S - 900
    check("then the stalest due one", pick(far, ats, [0.0] * n, [0.0] * n, 0), 5)
    tried = [0.0] * n; tried[5] = far - 60
    check("one that just failed waits", pick(far, ats, tried, [0.0] * n, 0), 1)
    held = [0.0] * n; held[1] = held[5] = far + 100
    check("a rate-limited registry rests", pick(far, ats, [0.0] * n, held, 0), None)
    check("nothing due within six hours", pick(far, [far - POLL_S + 1] * n, [0.0] * n, [0.0] * n, 0), None)
    class Err(Exception):
        def __init__(self, code, headers=None):
            self.code, self.headers = code, headers
    check("429 rests the registry", [rest_seconds(Err(429)), rest_seconds(Err(429, {"Retry-After": "7200"})),
                                     rest_seconds(Err(429, {"Retry-After": "soon"})),
                                     rest_seconds(Err(429, {"Retry-After": "9"})),
                                     rest_seconds(Err(429, {"Retry-After": "999999"})), rest_seconds(Err(500)),
                                     rest_seconds(ValueError("x"))], [1800, 7200, 1800, 1800, POLL_S, 0, 0])
    a = _app()
    data = _canned()
    v = a.view(data, "", 1000.0)
    check("npm card", (v["name"], v["reg"], v["pos"], v["week"], v["day"], v["month"], v["old"], v["wait"]),
          ("REACT", "npm", "1/6", "252M", "41.2M", "1.06B", False, False))
    a.on_key("F9")
    v2 = a.view(data, "", 1000.0)
    check("F9 next, week only", (v2["name"], v2["week"], v2["day"], v2["month"], a.feed.sel),
          ("TYPESCRIPT", "131M", "--", "--", 1))
    a.on_key("F10"); a.on_key("F10")
    w = a.view(data, "RateLimited", 1000.0)
    check("F10 wraps to the last, which waits", (a.s["sel"], w["name"], w["reg"], w["wait"], w["err"]),
          (5, "DJANGO", "pypi", True, "RateLimited"))
    a.on_key("F11")
    check("other keys change nothing", a.s["sel"], 5)
    check("old after a day and a half", _app().view(data, "", 1000.0 + OLD_S + 1)["old"], True)
    a.remember(data)
    check("answers are remembered by name", (sorted(a.s["cache"]), a.s["cache"]["pypi:requests"]),
          (["npm:react", "npm:typescript", "pypi:requests"], [328568139, 56777693, 1489038863, 1000.0]))
    back = load_cache(a.s["cache"], a.pkgs, 2000.0)
    check("and read back", (sorted(back), back[1]), ([0, 1, 3], dict(week=131240977, day=None, month=None, at=1000.0)))
    odd = {"npm:react": [1, 2, 3], "npm:typescript": ["9", 1, 1, 5.0], "npm:vue": [5, "x", None, 5.0],
           "pypi:requests": [5, 1, 1, 9e12], "pypi:numpy": "junk", "pypi:django": [5, 1, 1, True]}
    check("odd remembered answers are ignored", load_cache(odd, a.pkgs, 2000.0),
          {2: dict(week=5, day=None, month=None, at=5.0)})
    check("no remembered answers", (load_cache(None, a.pkgs, 1.0), load_cache([], a.pkgs, 1.0)), ({}, {}))
    a.snapshot()
    long = _app()
    long.pkgs = clean_packages(["npm:@babel/plugin-transform-runtime-and-more", "pypi:a"])
    for _, sn in previews() + [("", v), ("", v2), ("", w), ("", dict(w, err="", hint=True)), ("", dict(v, hint=True, old=True)),
                               ("", dict(w, err="HTTPError")), ("", long.view({0: data[0]}, "", 1000.0)),
                               ("", long.view({}, "", 1000.0)), ("", dict(v, week="999M", day="1.00T", month="1.00T"))]:
        render(sn)
    print("packages sim:", "ok" if ok else "FAILED")
    return ok
