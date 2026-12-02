"""ROG AZOTH II CI status -- did the latest GitHub Actions run of a few public repositories pass?

One repository per screen: PASSING, FAILING, RUNNING or NO RUNS in large print with a coloured dot, the workflow,
its branch, the run number and how long ago it was updated. A second view lists all repositories with their dots.
The repositories are the `repos` setting ("owner/name" entries in the save file, at most five). Inside the
carousel the page comes to the front for a minute when a repository that passed now fails.
Keys (only these are swallowed, normal typing is untouched):
  F9 next repository   F10 previous   F11 one / list   F12 quit
Data: the public GitHub REST API (api.github.com/repos/OWNER/NAME/actions/runs) without a key. GitHub allows 60
such requests an hour per address, so each repository is read at most every 10 minutes and the page waits when
GitHub answers "rate limited".
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, unicodedata, urllib.error
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+DOWN": "F11"}
API = "https://api.github.com/repos/%s/actions/runs?per_page=1"
DEFAULT = ["python/cpython", "microsoft/vscode", "rust-lang/rust"]
MAX_REPOS = 5                                  # 5 repositories every 10 minutes = 30 of the 60 requests an hour
POLL_S, RETRY_S, TICK_S = 600, 300, 20         # age at which a repository is read again; after an error; thread tick
LIMIT_S, GONE_S, ALERT_S = 900, 6 * 3600, 60
FAILED = ("failure", "timed_out", "startup_failure")
WORDS = {"pass": "PASSING", "fail": "FAILING", "run": "RUNNING", "none": "NO RUNS"}
SHORT = {"pass": "PASS", "fail": "FAIL", "run": "RUN", "none": "NONE"}

def valid_repos(v):
    """The usable "owner/name" entries of a setting, without repeats; the default list when none is usable."""
    out = []
    for r in v if isinstance(v, list) else []:
        p = r.strip().strip("/").split("/") if isinstance(r, str) else []
        if len(p) == 2 and all(x and all(c.isascii() and (c.isalnum() or c in "-_.") for c in x) for x in p):
            if "/".join(p) not in out:
                out.append("/".join(p))
    return out[:MAX_REPOS] or list(DEFAULT)

def clean(s):
    """Text in the letters this screen can draw: accents folded away, upper case, other signs dropped."""
    s = unicodedata.normalize("NFKD", s if isinstance(s, str) else "")
    s = "".join(ch if ch.isascii() and (ch.isalnum() or ch in " :-+./%,'!?$=<>()#&_") else " " for ch in s
                if not unicodedata.combining(ch)).upper()
    return " ".join(s.split())

def iso_time(s):
    """'2026-12-01T10:00:00Z' -> seconds since 1970, None when it is not such a text."""
    try:
        d = datetime.datetime.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    return d.replace(tzinfo=datetime.timezone.utc).timestamp()

def parse(j):
    """The answer of /actions/runs?per_page=1 -> dict(state, word, wf, branch, num, at, event).
    state: pass, fail, run (queued or in progress), other (cancelled, skipped, ...: `word` says which) or none."""
    runs = j.get("workflow_runs") if isinstance(j, dict) else None
    if not isinstance(runs, list):
        raise ValueError("not a list of runs")
    r = runs[0] if runs and isinstance(runs[0], dict) else None
    if r is None:
        return dict(state="none", word=WORDS["none"], wf="", branch="", num=None, at=None, event="")
    status, concl = r.get("status"), r.get("conclusion")
    if status == "completed" or (status is None and concl):
        state = "pass" if concl == "success" else "fail" if concl in FAILED else "other"
    else:
        state = "run"
    num = r.get("run_number")
    return dict(state=state, word=WORDS.get(state) or clean(str(concl or "unknown").replace("_", " ")) or "UNKNOWN",
                wf=clean(r.get("name")), branch=clean(r.get("head_branch")), at=iso_time(r.get("updated_at")),
                num=num if isinstance(num, int) and not isinstance(num, bool) and num >= 0 else None,
                event=clean(str(r.get("event") or "").replace("_", " ")))

def ago(secs):
    secs = max(0, int(secs))
    if secs < 3600: return "%dM" % (secs // 60)
    if secs < 2 * 86400: return "%dH" % (secs // 3600)
    return "%dD" % (secs // 86400)

def limit_wait(e, now):
    """Seconds to stay quiet after a 403/429: what GitHub asks for, between one minute and one hour."""
    try:
        h = e.headers or {}
        wait = float(h.get("Retry-After") or 0) or float(h.get("X-RateLimit-Reset") or 0) - now
    except (TypeError, ValueError, AttributeError):
        wait = 0
    return min(3600.0, max(60.0, wait)) if wait > 0 else float(LIMIT_S)

class Feed:
    """One entry per repository, read one at a time and never more often than POLL_S each. It also remembers
    how each repository's last finished run ended, to notice the step from passing to failing."""
    def __init__(self, repos, fetch=None):
        self.repos, self.fetch = repos, fetch or (lambda name: http_json(API % name))
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.data, self.tried, self.gone, self.done = {}, {}, {}, {}
        self.err, self.limited_until, self.sel = "", 0.0, 0
        self.broke, self.serial = "", 0            # the repository that went from passing to failing, and a count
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
            return name not in self.data or now - self.data[name]["got"] >= POLL_S
        if now < self.limited_until:
            return None
        names = [n for n in self.repos if due(n)]
        if not names:
            return None
        shown = self.repos[self.sel % len(self.repos)]
        if shown in names and shown not in self.data:
            return shown
        return min(names, key=lambda n: self.data[n]["got"] if n in self.data else 0.0)
    def step(self, now):
        """At most one request. Returns the repository asked for, or None."""
        with self.lock:
            name = self.target(now)
        if name is None:
            return None
        try:
            d = dict(parse(self.fetch(name)), got=now)
            with self.lock:
                self.data[name] = d; self.err = ""
                self.gone.pop(name, None)
                if d["state"] in ("pass", "fail"):     # a run in progress or a cancelled one says nothing new
                    if self.done.get(name) == "pass" and d["state"] == "fail":
                        self.broke = name; self.serial += 1
                    self.done[name] = d["state"]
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
            return dict(data=dict(self.data), err=self.err, limited_until=self.limited_until, gone=set(self.gone),
                        broke=self.broke, serial=self.serial)

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None):
        self.persist, self.now, self.mono = persist, now, mono
        d = {"repos": list(DEFAULT), "sel": 0, "board": False}
        self.s = load_settings(d) if persist else d
        self.set_repos(self.s["repos"])
        self.feed = Feed(self.repos, fetch)
        self.feed.sel = self.s["sel"]
        self.serial, self.alert_until, self.alert_repo = 0, 0.0, ""
        self.hint_until = mono() + 8
    def set_repos(self, v):
        self.repos = valid_repos(v)
        self.s["sel"] = self.s["sel"] % len(self.repos) if 0 <= self.s["sel"] < 10 ** 6 else 0
    def start(self):
        self.feed.start()
    def stop(self): pass
    def on_key(self, key):
        if key in ("F9", "F10"):
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(self.repos)
            self.feed.select(self.s["sel"])
        elif key == "F11":
            self.s["board"] = not self.s["board"]
        self.alert_until = 0.0                     # any key answers the alert
        self.hint_until = self.mono() + 5
        if self.persist and key in KEYS.values():
            save_settings(self.s)
    def view(self, st, now, mono=0.0):
        """The snapshot for the given feed state (kept separate so previews and checks can call it)."""
        if st["serial"] != self.serial:            # a repository broke: show it, in red, for a minute
            self.serial = st["serial"]
            if st["broke"] in self.repos:
                self.alert_until, self.alert_repo = mono + ALERT_S, st["broke"]
                self.s["sel"] = self.repos.index(st["broke"])
                self.feed.select(self.s["sel"])
        name = self.repos[self.s["sel"]]
        d = st["data"].get(name)
        left = st["limited_until"] - now
        hint = mono < self.hint_until
        alert = (mono < self.alert_until and name == self.alert_repo and bool(d) and d["state"] == "fail")
        if self.s["board"] and not alert:
            rows = [(r.split("/")[1].upper(), st["data"][r]["state"] if r in st["data"] else "",
                     SHORT.get(st["data"][r]["state"], st["data"][r]["word"][:6]) if r in st["data"] else "--",
                     r == name) for r in self.repos]
            return dict(board=True, rows=rows, hint=hint, alert=False)
        base = dict(board=False, name=name.upper(), pos=self.s["sel"] + 1, n=len(self.repos), hint=hint, alert=alert,
                    limited=int(-(-left // 60)) if left > 0 else 0)
        if not d:
            return dict(base, wait=True, err=st["err"], gone=name in st["gone"])
        return dict(base, wait=False, state=d["state"], word=d["word"], wf=d["wf"], branch=d["branch"],
                    num="" if d["num"] is None else "#%d" % d["num"], event=d["event"],
                    when="" if d["at"] is None else "%s AGO" % ago(now - d["at"]), old=now - d["got"] > 3 * POLL_S)
    def snapshot(self):
        return self.view(self.feed.get(), self.now(), self.mono())

def attention(s):
    """Inside the carousel: come to the front for a minute when a repository that passed now fails."""
    return bool(s.get("alert"))

ACCENT = SYS_TEAL
COLOURS = {"pass": SYS_GREEN, "fail": SYS_RED, "run": SYS_YELLOW, "none": GRAY1, "other": GRAY1, "": GRAY3}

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

def move_hint(what):
    """The keys that move between repositories: INS+1/2 PICK inside the carousel, else the next key alone (INS NEXT)."""
    nxt, back = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)
    return nxt + "/" + back[4:] + " PICK" if nxt[:4] == back[:4] == "INS+" else nxt + " " + what

def render(s):
    cv = Canvas()
    if s["board"]:                                 # every repository on its own rounded card, with its dot
        header(cv, "CI STATUS", ACCENT)
        for i, (name, state, word, sel) in enumerate(s["rows"]):
            y, col = 13 + i * 12, COLOURS.get(state, GRAY1)
            cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY4 if sel else GRAY6)
            cv.dot(L + 6.5, y + 5.5, 2.6, col)
            word = clip(word, 50, 7, 0.16)
            rsmooth(cv, word, R - 3, y + 2, 7, col if state else GRAY2, 0.16)
            fitted(cv, name, L + 13, y + 2, R - L - 21 - smooth_width(word, 7, 0.16), (8, 7), LABEL if sel else LABEL2,
                   0.17 if sel else 0.15)
        if s["hint"]:
            footer(cv, "%s  %s ONE" % (move_hint("NEXT"), ins_label("F11", INS_KEYS)))
        return cv
    hint = "%s  %s LIST" % (move_hint("NEXT"), ins_label("F11", INS_KEYS))
    if s["alert"]:                                 # the minute of attention: red fills the page
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, SYS_RED)
        csmooth(cv, "CI FAILED", 8, 15, BLACK, 0.18)
        size = fit_size(s["name"], R - L - 7, (10, 9, 8, 7), 0.17)
        csmooth(cv, clip(s["name"], R - L - 7, size, 0.17), 32, size, BLACK, 0.17)
        csmooth(cv, clip(s["wf"] or "WORKFLOW", R - L - 7, 8, 0.16), 48, 8, BLACK, 0.16)
        csmooth(cv, clip(" ".join(x for x in (s["branch"], s["num"]) if x), R - L - 7, 8, 0.16), 61, 8, BLACK, 0.16)
        return cv
    header(cv, "CI STATUS", ACCENT, "%d/%d" % (s["pos"], s["n"]))
    fitted(cv, s["name"], L, 14, R - L + 1, (9, 8, 7), LABEL2)
    if s["wait"]:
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
            footer(cv, hint)
        return cv
    if s["old"]:
        cv.rect(R - 44, 0, 45, 12, BLACK)
        rsmooth(cv, "LIMITED" if s["limited"] else "OLD", R, 2, 8, SYS_ORANGE, 0.14)
    col = COLOURS.get(s["state"], GRAY1)
    size = fit_size(s["word"], R - L - 14, range(16, 8, -1), 0.17)
    word = clip(s["word"], R - L - 14, size, 0.17)
    cv.dot(L + 5.5, 37, 4.5, col)
    draw_smooth(cv, word, L + 15, 37 - size // 2, size, col, 0.17)
    if s["state"] == "none":
        draw_smooth(cv, "NO WORKFLOW HAS RUN", L, 52, 7, GRAY1)
    else:
        fitted(cv, s["wf"] or "WORKFLOW", L, 50, R - L + 1, (8, 7), LABEL, 0.16)
        w = smooth_width(s["num"], 8)
        rsmooth(cv, s["num"], R, 63, 8, LABEL2)
        fitted(cv, s["branch"], L, 63, R - L - 4 - w, (8, 7), LABEL2)
    footer(cv, hint if s["hint"] else clip(" ".join(x for x in (s["when"], s["event"]) if x), R - L + 1, 7),
           GRAY1 if s["hint"] else LABEL2)
    return cv

# the documented shape of an answer (trimmed to the fields the page reads, plus a few it must ignore)
def _run(concl="success", status="completed", name="Tests", branch="main", num=48211, at="2026-12-02T07:46:00Z",
         event="push", **more):
    return dict({"id": 99, "name": name, "head_branch": branch, "run_number": num, "event": event, "status": status,
                 "conclusion": concl, "updated_at": at, "html_url": "https://github.com/x/y/actions/runs/99"}, **more)

def _runs(*runs):
    return {"total_count": len(runs), "workflow_runs": list(runs)}

T0 = 1796198400.0                              # 2026-12-02 08:00 UTC
SAMPLE = {"python/cpython": _runs(_run()),
          "microsoft/vscode": _runs(_run(None, "in_progress", "Code OSS CI", "release/1.108", 91530,
                                         "2026-12-02T07:58:30Z", "pull_request")),
          "rust-lang/rust": _runs(_run("failure", name="CI", branch="auto", num=160233, at="2026-12-02T05:10:00Z"))}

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
    answers = dict(SAMPLE) if answers is None else answers
    def fetch(name):
        asked.append(name)
        v = answers.get(name)
        if isinstance(v, Exception):
            raise v
        return v
    a = App(persist=False, now=f.now, mono=f.mono, fetch=fetch)
    a.s.update(kw)
    a.set_repos(a.s["repos"])
    a.feed.repos, a.feed.sel = a.repos, a.s["sel"]
    a.hint_until = 0
    return a, f, answers

def _http(code, headers=None):
    return urllib.error.HTTPError("https://api.github.com/", code, "x", headers or {}, None)

def _load(a, f, n=3):
    for _ in range(n):
        a.feed.step(f.now())

def previews():
    a, f, _ = _app()
    _load(a, f)
    one = a.snapshot()
    b, f, _ = _app(board=True, sel=1, repos=DEFAULT + ["torvalds/linux", "golang/go"])
    b.feed.fetch = lambda name: SAMPLE.get(name) or (_runs() if name == "torvalds/linux" else _runs(_run("cancelled")))
    _load(b, f, 5)
    two = b.snapshot()
    c, f, answers = _app()
    _load(c, f)
    c.snapshot()
    answers["python/cpython"] = _runs(_run("failure", num=48212, at="2026-12-02T08:09:00Z"))
    f.go(POLL_S); _load(c, f)
    three = c.snapshot()
    return [("1_passing.png", one), ("2_list.png", two), ("3_alert.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("repos setting", valid_repos(["a/b", " a/b ", "bad", "x/y/z", 5, "A-1/b_c.d", "sp ace/x", "/x", ""]),
          ["a/b", "A-1/b_c.d"])
    check("no usable entry: the default list", (valid_repos(None), len(valid_repos(["a/b%d" % i for i in range(20)]))),
          (DEFAULT, MAX_REPOS))
    d = parse(SAMPLE["python/cpython"])
    check("parse", (d["state"], d["word"], d["wf"], d["branch"], d["num"], d["at"], d["event"]),
          ("pass", "PASSING", "TESTS", "MAIN", 48211, T0 - 840, "PUSH"))
    states = [parse(_runs(_run(c, st)))["state"] for c, st in (
        ("success", "completed"), ("failure", "completed"), ("timed_out", "completed"), ("startup_failure", "completed"),
        ("cancelled", "completed"), ("skipped", "completed"), (None, "queued"), (None, "in_progress"), (None, "waiting"),
        (None, "completed"), ("success", None), (None, None))]
    check("states", states, ["pass", "fail", "fail", "fail", "other", "other", "run", "run", "run", "other", "pass", "run"])
    check("words", [parse(_runs(_run(c)))["word"] for c in ("cancelled", "action_required", None, 7)],
          ["CANCELLED", "ACTION REQUIRED", "UNKNOWN", "7"])
    check("no runs", (parse(_runs())["state"], parse({"workflow_runs": [None]})["state"], parse(_runs())["word"]),
          ("none", "none", "NO RUNS"))
    d = parse(_runs({"name": "D\u00e9ploiement \u2714 [prod]", "head_branch": None, "run_number": "12", "updated_at": 5}))
    check("odd and missing fields", (d["state"], d["wf"], d["branch"], d["num"], d["at"], d["event"]),
          ("run", "DEPLOIEMENT PROD", "", None, None, ""))
    for bad in ({}, [], None, {"message": "Not Found"}, {"workflow_runs": {}}, "x"):
        try:
            parse(bad); check("not a run list raises", bad, "ValueError")
        except ValueError:
            pass
    check("ago", [ago(x) for x in (-5, 59, 3599, 3600, 47 * 3600, 48 * 3600)], ["0M", "0M", "59M", "1H", "47H", "2D"])
    # the feed: one request per step, the repository on screen first, then nothing for ten minutes
    a, f, answers = _app(sel=2)
    asked = []
    inner = a.feed.fetch
    a.feed.fetch = lambda name: (asked.append(name), inner(name))[1]
    w = a.snapshot()
    check("nothing yet", (w["wait"], w["err"], w["name"], w["pos"], w["n"], attention(w)),
          (True, "", "RUST-LANG/RUST", 3, 3, False))
    for _ in range(5):
        a.feed.step(f.now()); f.go(TICK_S)
    check("on-screen first, each one once", asked, ["rust-lang/rust", "python/cpython", "microsoft/vscode"])
    v = a.snapshot()
    check("card", (v["state"], v["word"], v["wf"], v["branch"], v["num"], v["when"], v["event"], v["old"], v["alert"]),
          ("fail", "FAILING", "CI", "AUTO", "#160233", "2H AGO", "PUSH", False, False))
    check("failing at the first load is no alert", attention(v), False)
    for _ in range(175):                                   # nearly an hour of ticks
        a.feed.step(f.now()); f.go(TICK_S)
    check("at most six requests an hour per repository", len(asked) <= 3 + 6 * 3, True)
    # attention: only the step from passing to failing, for a minute, and a key answers it
    a, f, answers = _app()
    _load(a, f); a.snapshot()
    answers["python/cpython"] = _runs(_run(None, "in_progress", num=48212))
    f.go(POLL_S); _load(a, f)
    v = a.snapshot()
    check("a run in progress", (v["state"], v["word"], attention(v)), ("run", "RUNNING", False))
    answers["python/cpython"] = _runs(_run("failure", num=48212))
    answers["microsoft/vscode"] = _runs(_run("failure", num=91530))
    a.on_key("F9"); a.on_key("F11"); a.hint_until = 0
    f.go(POLL_S); _load(a, f)
    v = a.snapshot()
    check("passing, running, failing: attention, and it is the one shown, even from the list",
          (v["board"], v["name"], v["state"], attention(v)), (False, "PYTHON/CPYTHON", "fail", True))
    check("the one that only ran before does not count", a.feed.serial, 1)
    f.go(ALERT_S - 1); check("for a minute", attention(a.snapshot()), True)
    f.go(1); v = a.snapshot(); check("then no longer, back in the list", (attention(v), v["board"]), (False, True))
    f.go(POLL_S); _load(a, f); check("not again while it keeps failing", attention(a.snapshot()), False)
    answers["python/cpython"] = _runs(_run("cancelled", num=48213))
    f.go(POLL_S); _load(a, f)
    answers["python/cpython"] = _runs(_run("success", num=48214))
    f.go(POLL_S); _load(a, f); check("fixed: no alert", attention(a.snapshot()), False)
    answers["python/cpython"] = _runs(_run("timed_out", num=48215))
    f.go(POLL_S); _load(a, f); check("broken again: alert", attention(a.snapshot()), True)
    a.on_key("F10"); check("a key answers the alert", attention(a.snapshot()), False)
    # keys
    k, f, _ = _app()
    _load(k, f)
    k.on_key("F9"); check("next", (k.s["sel"], k.feed.sel, k.snapshot()["name"], k.snapshot()["hint"]),
                          (1, 1, "MICROSOFT/VSCODE", True))
    k.on_key("F10"); k.on_key("F10"); check("previous wraps", k.s["sel"], 2)
    k.on_key("F11"); b = k.snapshot()
    check("list", (b["board"], b["rows"]), (True, [("CPYTHON", "pass", "PASS", False), ("VSCODE", "run", "RUN", False),
                                                  ("RUST", "fail", "FAIL", True)]))
    f.go(6); check("the hint goes away", k.snapshot()["hint"], False)
    k.on_key("F11"); check("and back", k.snapshot()["board"], False)
    # rate limit and other failures
    c, f, _ = _app({"python/cpython": _http(403, {"X-RateLimit-Reset": str(int(T0 + 1200))})})
    c.feed.step(f.now()); w1 = c.snapshot()
    check("rate limited", (w1["wait"], w1["err"], w1["limited"]), (True, "RATE", 20))
    f.go(600); check("no request while limited", (c.feed.step(f.now()), c.snapshot()["limited"]), (None, 10))
    check("waits", (limit_wait(_http(429, {"Retry-After": "30"}), T0), limit_wait(_http(403), T0),
                    limit_wait(_http(403, {"X-RateLimit-Reset": str(T0 + 99999)}), T0)), (60.0, 900.0, 3600.0))
    c, f, answers = _app()
    _load(c, f)
    for r in DEFAULT:
        answers[r] = _http(429)
    f.go(POLL_S); _load(c, f); v2 = c.snapshot()
    check("old status stays while limited", (v2["wait"], v2["word"], v2["old"], v2["limited"]), (False, "PASSING", False, 15))
    f.go(3 * POLL_S); v2 = c.snapshot(); check("and is marked old", (v2["old"], attention(v2)), (True, False))
    e, f, _ = _app({"python/cpython": _http(404), "microsoft/vscode": OSError("down"), "rust-lang/rust": {"x": 1}})
    e.feed.step(f.now()); w2 = e.snapshot()
    check("not found", (w2["wait"], w2["gone"], w2["err"]), (True, True, ""))
    e.on_key("F9"); e.feed.step(f.now()); w3 = e.snapshot()
    check("offline", (w3["wait"], w3["gone"], w3["err"]), (True, False, "OSError"))
    e.on_key("F9"); e.feed.step(f.now()); w4 = e.snapshot()
    check("bad answer", (w4["wait"], w4["err"]), (True, "ValueError"))
    e.on_key("F11"); eb = e.snapshot()
    check("list without data", [r[1:3] for r in eb["rows"]], [("", "--")] * 3)
    long, f, _ = _app({"some-very-long-owner/a-very-long-repository-name": _runs(_run(
        "action_required", name="Build, test and publish the nightly packages", branch="dependabot/npm/very-long-branch",
        num=1234567, event="workflow_dispatch"))}, repos=["some-very-long-owner/a-very-long-repository-name"])
    long.feed.step(f.now()); lv = long.snapshot()
    long.on_key("F11"); lb = long.snapshot()
    n = parse(_runs())
    nv = dict(v2, state="none", word=n["word"], wf="", branch="", num="", when="", event="")
    for sn in [x[1] for x in previews()] + [v, v2, w, w1, w2, w3, w4, b, eb, lv, lb, nv, dict(lv, hint=True, old=True),
                                           dict(lv, alert=True), dict(lv, alert=True, wf="", branch="", num=""),
                                           dict(b, hint=True), dict(w1, hint=True), dict(v2, limited=3)]:
        render(sn)
        check("attention answers yes or no", attention(sn) in (True, False), True)
    print("cistatus sim:", "ok" if ok else "FAILED")
    return ok
