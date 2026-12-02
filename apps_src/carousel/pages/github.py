"""ROG AZOTH II GitHub stars -- the numbers of a few public repositories.

One repository per screen: its stars in large print, how many it gained since this page first saw it, forks,
open issues, watchers and how long ago somebody pushed to it. The list of repositories is the `repos` setting
("owner/name" entries in the save file); it starts with three famous ones.
Keys (only these are swallowed, normal typing is untouched):
  F9 next repository   F10 previous   F12 quit
Data: the public GitHub REST API (api.github.com/repos/OWNER/NAME) without a key. GitHub allows 60 such
requests an hour per address, so each repository is read at most every 30 minutes and the page waits when
GitHub answers "rate limited".
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, urllib.error
# uses: net
KEYS = {0x78: "F9", 0x79: "F10"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10"}
API = "https://api.github.com/repos/%s"
DEFAULT = ["python/cpython", "microsoft/vscode", "torvalds/linux"]
MAX_REPOS = 8                                  # 8 repositories every 30 minutes = 16 of the 60 requests an hour
POLL_S, RETRY_S, TICK_S = 1800, 300, 20        # age at which a repository is read again; after an error; thread tick
LIMIT_S, GONE_S = 900, 6 * 3600                # pause after "rate limited" without a reset time; after "not found"

def valid_repos(v):
    """The usable "owner/name" entries of a setting, without repeats; the default list when none is usable."""
    out = []
    for r in v if isinstance(v, list) else []:
        p = r.strip().strip("/").split("/") if isinstance(r, str) else []
        if len(p) == 2 and all(x and all(c.isascii() and (c.isalnum() or c in "-_.") for c in x) for x in p):
            if "/".join(p) not in out:
                out.append("/".join(p))
    return out[:MAX_REPOS] or list(DEFAULT)

def iso_time(s):
    """'2026-12-01T10:00:00Z' -> seconds since 1970, None when it is not such a text."""
    try:
        d = datetime.datetime.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    return d.replace(tzinfo=datetime.timezone.utc).timestamp()

def _count(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v < 1e12 else None

def parse(j):
    """The repository answer -> dict(stars, forks, issues, watch, pushed); numbers that are missing are None.
    An answer without a star count is not a repository: ValueError."""
    if not isinstance(j, dict) or _count(j.get("stargazers_count")) is None:
        raise ValueError("not a repository")
    return dict(stars=_count(j.get("stargazers_count")), forks=_count(j.get("forks_count")),
                issues=_count(j.get("open_issues_count")), watch=_count(j.get("subscribers_count")),
                pushed=iso_time(j.get("pushed_at")))

def compact(n):
    """12345 -> 12.3K, 1234567 -> 1.2M; small numbers as they are, -- for unknown."""
    if n is None: return "--"
    if n < 1000: return str(n)
    if n < 999950: return "%.1fK" % (n / 1e3)
    if n < 99950000: return "%.1fM" % (n / 1e6)
    return "%dM" % round(n / 1e6)

def ago(secs):
    secs = max(0, int(secs))
    if secs < 3600: return "%dM" % (secs // 60)
    if secs < 2 * 86400: return "%dH" % (secs // 3600)
    if secs < 730 * 86400: return "%dD" % (secs // 86400)
    return "%dY" % (secs // (365 * 86400))

def limit_wait(e, now):
    """Seconds to stay quiet after a 403/429: what GitHub asks for, between one minute and one hour."""
    try:
        h = e.headers or {}
        wait = float(h.get("Retry-After") or 0) or float(h.get("X-RateLimit-Reset") or 0) - now
    except (TypeError, ValueError, AttributeError):
        wait = 0
    return min(3600.0, max(60.0, wait)) if wait > 0 else float(LIMIT_S)

class Feed:
    """One entry per repository, read one at a time and never more often than POLL_S each."""
    def __init__(self, repos, fetch=None):
        self.repos, self.fetch = repos, fetch or (lambda name: http_json(API % name))
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.data, self.tried, self.gone = {}, {}, {}
        self.err, self.limited_until, self.sel = "", 0.0, 0
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def select(self, i):
        with self.lock:
            self.sel = i
        self.wake.set()
    def target(self, now):
        """The repository to read now: the one on screen if it has nothing yet, else the stalest one that is due."""
        def due(name):
            if now - self.tried.get(name, -1e9) < RETRY_S or now - self.gone.get(name, -1e9) < GONE_S:
                return False
            return name not in self.data or now - self.data[name]["at"] >= POLL_S
        if now < self.limited_until:
            return None
        names = [n for n in self.repos if due(n)]
        if not names:
            return None
        shown = self.repos[self.sel % len(self.repos)]
        if shown in names and shown not in self.data:
            return shown
        return min(names, key=lambda n: self.data[n]["at"] if n in self.data else 0.0)
    def step(self, now):
        """At most one request. Returns the repository asked for, or None."""
        with self.lock:
            name = self.target(now)
        if name is None:
            return None
        try:
            d = dict(parse(self.fetch(name)), at=now)
            with self.lock:
                self.data[name] = d; self.err = ""
                self.gone.pop(name, None)
        except urllib.error.HTTPError as e:
            with self.lock:
                if e.code in (403, 429):
                    self.limited_until, self.err = now + limit_wait(e, now), "RATE"
                elif e.code == 404:
                    self.gone[name] = now
                else:
                    self.tried[name], self.err = now, "HTTP %d" % e.code
        except Exception as e:
            with self.lock:
                self.tried[name], self.err = now, type(e).__name__
        return name
    def _run(self):
        while True:
            self.wake.clear()
            self.step(time.time())
            self.wake.wait(TICK_S)
    def get(self):
        with self.lock:
            return dict(data=dict(self.data), err=self.err, limited_until=self.limited_until, gone=set(self.gone))

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None):
        self.persist, self.now, self.mono = persist, now, mono
        d = {"repos": list(DEFAULT), "sel": 0, "base": {}}
        self.s = load_settings(d) if persist else d
        self.set_repos(self.s["repos"])
        self.feed = Feed(self.repos, fetch)
        self.feed.sel = self.s["sel"]
        self.hint_until = mono() + 8
    def set_repos(self, v):
        self.repos = valid_repos(v)
        self.s["sel"] = self.s["sel"] % len(self.repos) if 0 <= self.s["sel"] < 10 ** 6 else 0
        self.s["base"] = {k: n for k, n in self.s["base"].items() if k in self.repos and _count(n) is not None}
    def start(self):
        self.feed.start()
    def stop(self): pass
    def on_key(self, key):
        if key in ("F9", "F10"):
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(self.repos)
            self.feed.select(self.s["sel"])
            if self.persist:
                save_settings(self.s)
        self.hint_until = self.mono() + 5
    def view(self, st, now, mono=0.0):
        """The snapshot for the given feed state (kept separate so previews and checks can call it)."""
        name = self.repos[self.s["sel"]]
        d = st["data"].get(name)
        left = st["limited_until"] - now
        base = dict(name=name.upper(), pos=self.s["sel"] + 1, n=len(self.repos), hint=mono < self.hint_until,
                    limited=int(-(-left // 60)) if left > 0 else 0)
        if not d:
            return dict(base, wait=True, err=st["err"], gone=name in st["gone"])
        if name not in self.s["base"]:             # the first sight of this repository: gains count from here
            self.s["base"][name] = d["stars"]
            if self.persist:
                save_settings(self.s)
        return dict(base, wait=False, stars=compact(d["stars"]), gain=d["stars"] - self.s["base"][name],
                    forks=compact(d["forks"]), issues=compact(d["issues"]), watch=compact(d["watch"]),
                    pushed="" if d["pushed"] is None else "PUSHED %s AGO" % ago(now - d["pushed"]),
                    old=now - d["at"] > 3 * POLL_S)
    def snapshot(self):
        return self.view(self.feed.get(), self.now(), self.mono())

ACCENT = SYS_PURPLE
def hint_text():
    return "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

def clip(s, width, size, weight=0.15):
    """The text cut at the right until it fits the width."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
    """Left-aligned text at the largest of the sizes that fits (cut when even the smallest is too wide); y is its top
    at the largest size, smaller sizes sit on the same base line."""
    size = fit_size(s, width, sizes, weight)
    draw_smooth(cv, clip(s, width, size, weight), x, y + sizes[0] - size, size, color, weight)

def err_words(err):
    """'URLError' -> 'URL ERROR'."""
    return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                   for i, c in enumerate(err)).upper()

def message(cv, title, color, lines):
    """A state without data: a word in the middle and up to two small lines under it."""
    size = fit_size(title, R - L + 1, (12, 11, 10, 9), 0.17)
    csmooth(cv, title, 29, size, color, 0.17)
    for i, (text, col) in enumerate(lines):
        csmooth(cv, clip(text, R - L + 1, 7), 48 + i * 11, 7, col)

def render(s):
    cv = Canvas()
    header(cv, "GITHUB", ACCENT, "%d/%d" % (s["pos"], s["n"]))
    if s["wait"]:
        fitted(cv, s["name"], L, 14, R - L + 1, (9, 8, 7), LABEL2)
        if s["limited"]:
            message(cv, "RATE LIMITED", SYS_ORANGE, [("60 REQUESTS AN HOUR", LABEL2),
                                                     ("NEXT TRY IN %dM" % s["limited"], GRAY2)])
        elif s["gone"]:
            message(cv, "NOT FOUND", SYS_ORANGE, [("CHECK THE REPOS SETTING", LABEL2)])
        elif s["err"]:
            message(cv, "NO DATA", SYS_ORANGE, [(err_words(s["err"]), LABEL2), ("RETRYING", GRAY2)])
        else:
            message(cv, "LOADING", LABEL2, [("API.GITHUB.COM", GRAY2)])
        if s["hint"]:
            footer(cv, hint_text())
        return cv
    if s["old"]:
        cv.rect(R - 40, 0, 41, 12, BLACK)
        rsmooth(cv, "LIMITED" if s["limited"] else "OLD", R, 2, 8, SYS_ORANGE, 0.14)
    fitted(cv, s["name"], L, 14, R - L + 1, (10, 9, 8, 7), LABEL, 0.16)
    gain = ("%+d" % s["gain"]) if abs(s["gain"]) < 10000 else ("+" if s["gain"] > 0 else "-") + compact(abs(s["gain"]))
    side = max(smooth_width("STARS", 7), smooth_width(gain, 9, 0.16)) + 8
    size = fit_size(s["stars"], R - L + 1 - side, range(19, 11, -1), 0.17)
    draw_smooth(cv, s["stars"], L, 29 + 19 - size, size, LABEL, 0.17)
    rsmooth(cv, "STARS", R, 29, 7, ACCENT)
    if s["gain"]:
        rsmooth(cv, gain, R, 39, 9, SYS_GREEN if s["gain"] > 0 else SYS_RED, 0.16)
    else:
        rsmooth(cv, "+0", R, 39, 9, GRAY2, 0.16)
    for i, (cap, val) in enumerate((("FORKS", s["forks"]), ("ISSUES", s["issues"]), ("WATCH", s["watch"]))):
        x = L + i * 40
        draw_smooth(cv, cap, x, 53, 7, GRAY1)
        fitted(cv, val, x, 63, 37, (9, 8, 7), LABEL, 0.16)
    footer(cv, hint_text() if s["hint"] else s["pushed"] or "API.GITHUB.COM", GRAY1 if s["hint"] else LABEL2)
    return cv

# the documented shape of an answer (trimmed); api.github.com fields that the page does not read are left out
def _repo(stars, forks=0, issues=0, watch=0, pushed="2026-12-02T05:00:00Z", **more):
    return dict({"id": 1, "full_name": "x/y", "stargazers_count": stars, "forks_count": forks,
                 "open_issues_count": issues, "subscribers_count": watch, "pushed_at": pushed}, **more)

T0 = 1796198400.0                              # 2026-12-02 08:00 UTC
SAMPLE = {"python/cpython": _repo(72345, 34122, 9012, 1571, "2026-12-02T07:48:10Z"),
          "microsoft/vscode": _repo(189402, 40117, 12893, 3402, "2026-12-02T04:40:00Z"),
          "torvalds/linux": _repo(231870, 63204, 3, 8410, "2026-12-01T22:10:00Z")}

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(answers=None, **kw):
    """An app whose requests are answered from `answers` (name -> JSON, or an exception to raise)."""
    f = FakeTime()
    asked = []
    def fetch(name):
        asked.append(name)
        v = (SAMPLE if answers is None else answers).get(name)
        if isinstance(v, Exception):
            raise v
        return v
    a = App(persist=False, now=f.now, mono=f.mono, fetch=fetch)
    a.s.update(kw)
    a.set_repos(a.s["repos"])
    a.feed.repos, a.feed.sel = a.repos, a.s["sel"]
    a.hint_until = 0
    return a, f, asked

def _http(code, headers=None):
    return urllib.error.HTTPError("https://api.github.com/", code, "x", headers or {}, None)

def previews():
    a, f, _ = _app(base={"python/cpython": 72307})
    for _ in range(3):
        a.feed.step(f.now())
    one = a.snapshot()
    b, f, _ = _app(sel=2, base={"torvalds/linux": 219450})
    b.feed.step(f.now())
    f.go(4 * POLL_S)
    two = b.snapshot()
    c, f, _ = _app({"microsoft/vscode": _http(403)}, sel=1)
    c.feed.step(f.now())
    three = c.snapshot()
    return [("1_repo.png", one), ("2_old.png", two), ("3_rate_limited.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("repos setting", valid_repos(["a/b", " a/b ", "bad", "x/y/z", 5, "A-1/b_c.d", "sp ace/x", "/x", ""]),
          ["a/b", "A-1/b_c.d"])
    check("no usable entry: the default list", (valid_repos([]), valid_repos("a/b"), len(valid_repos(["a/b%d" % i for i in
          range(20)]))), (DEFAULT, DEFAULT, MAX_REPOS))
    d = parse(SAMPLE["python/cpython"])
    check("parse", (d["stars"], d["forks"], d["issues"], d["watch"], d["pushed"]), (72345, 34122, 9012, 1571, T0 - 710))
    d = parse({"stargazers_count": 5, "forks_count": "many", "open_issues_count": None, "pushed_at": "yesterday"})
    check("missing and odd fields", (d["stars"], d["forks"], d["issues"], d["watch"], d["pushed"]), (5, None, None, None, None))
    for bad in ({}, [], None, {"message": "Not Found"}, {"stargazers_count": "9"}, {"stargazers_count": -1},
                {"stargazers_count": True}):
        try:
            parse(bad); check("not a repository raises", bad, "ValueError")
        except ValueError:
            pass
    check("compact", [compact(n) for n in (None, 0, 999, 1000, 12345, 999949, 999950, 1234567, 123456789)],
          ["--", "0", "999", "1.0K", "12.3K", "999.9K", "1.0M", "1.2M", "123M"])
    check("ago", [ago(x) for x in (-5, 59, 3599, 3600, 3 * 3600, 47 * 3600, 48 * 3600, 400 * 86400, 800 * 86400)],
          ["0M", "0M", "59M", "1H", "3H", "47H", "2D", "400D", "2Y"])
    check("iso time", (iso_time("1970-01-01T00:01:00Z"), iso_time(None), iso_time("2026-13-40T00:00:00Z")), (60.0, None, None))
    # the feed: one request per step, the repository on screen first, then nothing for 30 minutes
    a, f, asked = _app(sel=1)
    w = a.snapshot()
    check("nothing yet", (w["wait"], w["err"], w["limited"], w["name"], w["pos"], w["n"]),
          (True, "", 0, "MICROSOFT/VSCODE", 2, 3))
    for _ in range(5):
        a.feed.step(f.now()); f.go(TICK_S)
    check("on-screen first, each one once", asked, ["microsoft/vscode", "python/cpython", "torvalds/linux"])
    f.go(POLL_S - 6 * TICK_S); a.feed.step(f.now())
    check("not before 30 minutes", len(asked), 3)
    f.go(2 * TICK_S); a.feed.step(f.now())
    check("then the stalest", asked[3:], ["microsoft/vscode"])
    for _ in range(170):                                   # nearly an hour of ticks
        a.feed.step(f.now()); f.go(TICK_S)
    check("far below 60 requests an hour", len(asked) <= 4 + 2 * 3, True)
    v = a.snapshot()
    check("card", (v["wait"], v["stars"], v["gain"], v["forks"], v["issues"], v["watch"], v["old"]),
          (False, "189.4K", 0, "40.1K", "12.9K", "3.4K", False))
    check("pushed", v["pushed"][:7], "PUSHED ")
    # star gain since the first sight
    b, f, asked = _app(repos=["python/cpython"])
    b.feed.step(f.now()); v0 = b.snapshot()
    b.feed.fetch = lambda name: _repo(72345 + 61, 1, 1, 1, "2026-12-02T08:20:00Z")
    f.go(POLL_S); b.feed.step(f.now()); v1 = b.snapshot()
    check("gain", (v0["gain"], v1["gain"], v1["stars"], v1["pushed"], b.s["base"]),
          (0, 61, "72.4K", "PUSHED 10M AGO", {"python/cpython": 72345}))
    b, f, asked = _app()
    b.on_key("F9"); check("next", (b.s["sel"], b.feed.sel, b.snapshot()["wait"], b.snapshot()["hint"]), (1, 1, True, True))
    b.on_key("F10"); b.on_key("F10"); check("previous wraps", (b.s["sel"], b.snapshot()["name"]), (2, "TORVALDS/LINUX"))
    b.on_key("F11"); check("other keys change nothing", b.s["sel"], 2)
    f.go(6); check("the hint goes away", b.snapshot()["hint"], False)
    # rate limit: 403/429 stops every request until the time GitHub names
    c, f, asked = _app(dict(SAMPLE, **{"python/cpython": _http(403, {"X-RateLimit-Reset": str(int(T0 + 1200))})}))
    c.feed.step(f.now()); w = c.snapshot()
    check("rate limited", (w["wait"], w["err"], w["limited"], asked), (True, "RATE", 20, ["python/cpython"]))
    f.go(600); c.feed.step(f.now()); c.on_key("F9"); c.feed.step(f.now())
    check("no request while limited", (len(asked), c.snapshot()["limited"]), (1, 10))
    f.go(601); c.feed.step(f.now())
    check("asks again afterwards", (asked[1:], c.snapshot()["limited"], c.snapshot()["wait"]), (["microsoft/vscode"], 0, False))
    check("waits", (limit_wait(_http(429, {"Retry-After": "30"}), T0), limit_wait(_http(429, {"Retry-After": "120"}), T0),
                    limit_wait(_http(403, {"X-RateLimit-Reset": "junk"}), T0), limit_wait(_http(403), T0),
                    limit_wait(_http(403, {"X-RateLimit-Reset": str(T0 + 99999)}), T0)), (60.0, 120.0, 900.0, 900.0, 3600.0))
    # limited later on: the numbers stay, marked when they get old
    c, f, asked = _app()
    c.feed.step(f.now()); c.feed.fetch = lambda name: (_ for _ in ()).throw(_http(429))
    f.go(POLL_S); c.feed.step(f.now()); v = c.snapshot()
    check("old numbers stay while limited", (v["wait"], v["stars"], v["old"], v["limited"]), (False, "72.3K", False, 15))
    f.go(3 * POLL_S); check("and are marked old", c.snapshot()["old"], True)
    # other failures
    e, f, asked = _app({"python/cpython": _http(404), "microsoft/vscode": OSError("down"), "torvalds/linux": {"x": 1}})
    e.feed.step(f.now()); w = e.snapshot()
    check("not found", (w["wait"], w["gone"], w["err"]), (True, True, ""))
    e.on_key("F9"); e.feed.step(f.now()); w2 = e.snapshot()
    check("offline", (w2["wait"], w2["gone"], w2["err"]), (True, False, "OSError"))
    e.on_key("F9"); e.feed.step(f.now()); w3 = e.snapshot()
    check("bad answer", (w3["wait"], w3["err"]), (True, "ValueError"))
    f.go(RETRY_S - 1); n = len(asked); e.feed.step(f.now())
    check("a failed one rests five minutes", len(asked), n)
    g, f, asked = _app({"python/cpython": _http(500)})
    g.feed.step(f.now()); check("server error", g.snapshot()["err"], "HTTP 500")
    long, f, _ = _app({"some-very-long-owner/a-very-long-repository-name": _repo(1234567890, 123456, 0, None, None)},
                      repos=["some-very-long-owner/a-very-long-repository-name"], sel=7)
    long.feed.step(f.now()); lv = long.snapshot()
    check("one long repository", (lv["pos"], lv["n"], lv["stars"], lv["watch"], lv["pushed"]), (1, 1, "1235M", "--", ""))
    for sn in [x[1] for x in previews()] + [v, v0, v1, w, w2, w3, lv, dict(lv, hint=True), dict(v1, hint=True, old=True),
                                           dict(v1, gain=-123456), dict(v1, gain=7654321), dict(w, hint=True),
                                           dict(v, old=True), g.snapshot(), dict(lv, wait=True, err="", gone=False)]:
        render(sn)
    print("github sim:", "ok" if ok else "FAILED")
    return ok
