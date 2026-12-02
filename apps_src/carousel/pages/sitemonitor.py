"""ROG AZOTH II site monitor -- are my websites up?

Asks each of your sites for its headers every two minutes and shows a list: a green or red dot, the host name
and the response time in milliseconds, or DOWN. The detail view of one site has its uptime since the page started, a strip of
the last 30 checks (bar height = response time, red = failed), the last status and when the state last changed.
When a site that was up fails twice in a row the page asks for attention for a minute.
Keys (only these are swallowed, normal typing is untouched):
  F9 next site   F10 previous site   F11 list / detail   F12 quit   (any key ends an alert)
Settings in the save file: `sites`, a list of http/https addresses (default example.com and wikipedia.org), and
`interval`, the seconds between rounds (default 120, at least 30).
No service in between: this PC sends a HEAD request (GET when the site refuses HEAD) straight to each site, with
an 8 second limit. A site counts as up when it answers with a status below 400, or with 401/403 (alive, wants
a login). Uptime is only what this PC saw while the page was running.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: urllib.parse, urllib.request, urllib.error
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+DOWN": "F9", "INS+UP": "F10", "INS+RIGHT": "F9", "INS+LEFT": "F10",
            "INS+3": "F11", "INS+ENTER": "F11", "INS+BACKSPACE": None}      # used when it runs on its own
DEFAULT_SITES = ["https://example.com", "https://www.wikipedia.org"]
MAX_SITES, ROWS, KEEP = 10, 5, 30                 # sites kept; rows per list page; results kept per site
TIMEOUT, MIN_EVERY, MAX_EVERY = 8, 30, 3600
FAILS_DOWN, ALERT_S = 2, 60                       # failures in a row that mean DOWN; seconds of attention
DRAWABLE = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:-./_"

def clean_sites(raw):
    """The `sites` setting -> [(url, HOST), ...]. Only http and https, no addresses with a password in them;
    an address without a scheme gets https. Bad entries are dropped, the defaults stand in for none."""
    out, seen = [], set()
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, str):
            continue
        e = e.strip()
        if not e or len(e) > 300 or any(c.isspace() or ord(c) < 33 or ord(c) > 126 for c in e):
            continue
        if "://" not in e:
            e = "https://" + e
        try:
            p = urllib.parse.urlsplit(e)
            host, port = p.hostname, p.port
        except ValueError:
            continue
        if p.scheme.lower() not in ("http", "https") or not host or p.username is not None or p.password is not None:
            continue
        name = "".join(c for c in host.upper() if c in DRAWABLE)
        if name.startswith("WWW.") and len(name) > 4:
            name = name[4:]
        if port:
            name += ":%d" % port
        if not name or e in seen:
            continue
        seen.add(e)
        out.append((e, name))
        if len(out) == MAX_SITES:
            break
    return out or clean_sites(DEFAULT_SITES)

def is_up(code):
    """A status that means the site is alive: success, a redirect, or a request for a login."""
    return isinstance(code, int) and (200 <= code < 400 or code in (401, 403))

def error_word(e):
    """A failed request in one short word for the screen."""
    r = getattr(e, "reason", None)
    low = (type(e).__name__ + " " + (r if isinstance(r, str) else type(r).__name__ + " " + str(r))).lower()
    for key, word in (("timeout", "TIMEOUT"), ("timed out", "TIMEOUT"), ("gaierror", "NO DNS"), ("getaddrinfo", "NO DNS"),
                      ("cert", "BAD TLS"), ("ssl", "BAD TLS"), ("refused", "REFUSED"), ("reset", "RESET")):
        if key in low:
            return word
    return "ERROR"

class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects to http and https only (never to a file or another scheme)."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not str(newurl).lower().startswith(("http://", "https://")):
            return None
        return urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, code, msg, headers, newurl)

def probe(url, timeout=TIMEOUT):
    """One check -> (ok, status code or 0, milliseconds, error word). Runs on the checking thread only; never raises."""
    code, err, ms = 0, "ERROR", 0
    try:
        opener = urllib.request.build_opener(_Redirects)
        for method in ("HEAD", "GET"):
            t0 = time.monotonic()
            try:
                req = urllib.request.Request(url, method=method, headers={"User-Agent": "Mozilla/5.0 (azoth-sitemonitor)",
                                                                           "Accept": "*/*"})
                with opener.open(req, timeout=timeout) as r:
                    code, err = int(r.status), ""
                    if method == "GET":
                        r.read(1)
            except urllib.error.HTTPError as e:
                code, err = int(e.code), ""
            ms = int((time.monotonic() - t0) * 1000)
            if is_up(code) or method == "GET":                 # a site that refuses HEAD gets one GET
                break
    except Exception as e:
        code, err = 0, error_word(e)
    return is_up(code), code, max(0, min(ms, 99999)), err

def new_track():
    """What is known about one site. state: None until the first verdict, then True (up) or False (down)."""
    return dict(res=[], total=0, good=0, state=None, fails=0, code=0, err="", ms=0, changed=0.0)

def record(t, ok, code, ms, err, now):
    """Add one check to a site's record. Returns True when a site that was up has just been found down:
    that takes FAILS_DOWN failures in a row, so a single blip changes nothing."""
    t["res"] = (t["res"] + [ms if ok else -1])[-KEEP:]
    t["total"] += 1
    t["code"], t["err"], t["ms"] = code, err, ms
    if ok:
        t["good"] += 1
        t["fails"] = 0
        if t["state"] is not True:
            t["state"], t["changed"] = True, now
        return False
    t["fails"] += 1
    if t["state"] is not False and t["fails"] >= FAILS_DOWN:
        was_up = t["state"] is True
        t["state"], t["changed"] = False, now
        return was_up
    return False

class Monitor:
    """The records of all sites, and the thread that checks them in turn every `every` seconds."""
    def __init__(self, sites, every):
        self.sites, self.every = sites, every
        self.lock, self.halt = threading.Lock(), threading.Event()
        self.tracks = [new_track() for _ in sites]
        self.alert_until, self.alert_site = 0.0, 0
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def note(self, i, result, now, mono):
        ok, code, ms, err = result
        with self.lock:
            if record(self.tracks[i], ok, code, ms, err, now):
                self.alert_until, self.alert_site = mono + ALERT_S, i
            elif ok and self.alert_site == i:
                self.alert_until = 0.0                         # it came back: nothing to look at any more
    def cancel(self):
        with self.lock:
            was = self.alert_until
            self.alert_until = 0.0
        return was
    def _run(self):
        while not self.halt.is_set():
            for i, (url, _) in enumerate(self.sites):
                if self.halt.is_set():
                    return
                try:
                    self.note(i, probe(url), time.time(), time.monotonic())
                except Exception:
                    pass
            self.halt.wait(self.every)
    def get(self):
        with self.lock:
            return [dict(t) for t in self.tracks], self.alert_until, self.alert_site

def uptime(good, total):
    if not total:
        return "--"
    if good == total:
        return "100%"
    return "%.1f%%" % min(99.9, 100.0 * good / total)

def clamp_every(sec):
    """The `interval` setting within its limits (at least 30 seconds, at most an hour)."""
    return max(MIN_EVERY, min(MAX_EVERY, int(sec)))

def every_text(sec):
    return "EVERY %d MIN" % (sec // 60) if sec % 60 == 0 else "EVERY %d S" % sec

def status_of(t):
    """(kind, text) for a list row: up with its time, down, warn after a single failure, wait before the first check."""
    if not t["total"]:
        return "wait", "--"
    if t["res"][-1] >= 0:
        return "up", "%d" % t["ms"]
    return ("down", "DOWN") if t["state"] is False else ("warn", "CHECK")

def why(t):
    return "HTTP %d" % t["code"] if t["code"] else (t["err"] or "ERROR") if t["total"] else "--"

def bars(res):
    """The last results as bar heights 3..12 by response time, -1 for a failure."""
    top = max([r for r in res if r >= 0] + [1])
    return [-1 if r < 0 else 3 + int(round(9.0 * r / top)) for r in res]

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, local=time.localtime):
        self.persist, self.now, self.mono, self.local = persist, now, mono, local
        d = {"sel": 0, "detail": False, "sites": DEFAULT_SITES, "interval": 120}
        self.s = load_settings(d) if persist else dict(d)
        self.sites = clean_sites(self.s["sites"])
        self.every = clamp_every(self.s["interval"])
        self.s["sel"] %= len(self.sites)
        self.mon = Monitor(self.sites, self.every)
        self.hint_until = mono() + 8
    def start(self):
        self.mon.start()
    def stop(self):
        self.mon.halt.set()
    def on_key(self, key):
        self.hint_until = self.mono() + 5
        if self.mon.cancel() > self.mono():                    # the key that ends an alert does nothing else
            return
        if key in ("F9", "F10"):
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % len(self.sites)
        elif key == "F11":
            self.s["detail"] = not self.s["detail"]
        else:
            return
        if self.persist:
            save_settings(self.s)
    def clock(self, t):
        try:
            return time.strftime("%H:%M", self.local(t))
        except (ValueError, OSError, OverflowError):
            return "--:--"
    def view(self, tracks, alert_until, alert_site):
        sel, n, mono = self.s["sel"], len(self.sites), self.mono()
        hint = mono < self.hint_until
        if mono < alert_until and alert_site < n:
            t = tracks[alert_site]
            return dict(alert=True, host=self.sites[alert_site][1], why=why(t), since=self.clock(t["changed"]))
        if self.s["detail"]:
            t = tracks[sel]
            kind, text = status_of(t)
            since = "" if t["state"] is None else ("UP" if t["state"] else "DOWN") + " SINCE " + self.clock(t["changed"])
            return dict(alert=False, detail=True, host=self.sites[sel][1], kind=kind, uptime=uptime(t["good"], t["total"]),
                        total=t["total"], bars=bars(t["res"]), why=why(t), ms=text + " MS" if kind == "up" else "", since=since,
                        pos="%d/%d" % (sel + 1, n), hint=hint)
        first = sel // ROWS * ROWS
        rows = [(self.sites[i][1],) + status_of(tracks[i]) + (i == sel,) for i in range(first, min(first + ROWS, n))]
        checked = [t for t in tracks if t["total"]]
        return dict(alert=False, detail=False, rows=rows, page=sel // ROWS + 1, pages=-(-n // ROWS), n=n,
                    up=sum(1 for t in checked if t["state"] is not False and t["res"][-1] >= 0),
                    down=sum(1 for t in checked if t["state"] is False), every=every_text(self.every), hint=hint)
    def snapshot(self):
        tracks, alert_until, alert_site = self.mon.get()
        return self.view(tracks, alert_until, alert_site)

def attention(s):
    """Inside the carousel: come to the front for a minute when a site that was up has gone down."""
    return bool(s.get("alert"))

ACCENT = SYS_MINT
COLOURS = {"up": SYS_GREEN, "down": SYS_RED, "warn": SYS_ORANGE, "wait": GRAY2}

def short(s, width, size, weight=0.15):
    """The text cut to at most `width` pixels."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
    """Text at the largest of `sizes` that fits `width` (cut when even the smallest does not), bottom at y."""
    size = fit_size(s, width, sizes, weight)
    draw_smooth(cv, short(s, width, size, weight), x, y - size, size, color, weight)

def page_dots(cv, page, pages, x, y):
    for i in range(pages):
        cv.dot(x + 6 * i, y, 1.6, LABEL if i == page - 1 else GRAY3)

def render(s):
    cv = Canvas()
    if s["alert"]:                                             # the minute of attention: red fills the page
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, SYS_RED)
        csmooth(cv, "SITE DOWN", 8, 12, BLACK, 0.19)
        size = fit_size(s["host"], R - L - 6, (14, 12, 10, 9, 8, 7), 0.18)
        csmooth(cv, short(s["host"], R - L - 6, size, 0.18), 40 - size // 2 - 4, size, BLACK, 0.18)
        csmooth(cv, s["why"], 51, 9, BLACK, 0.18)
        csmooth(cv, "SINCE " + s["since"] + "  ANY KEY", 69, 7, BLACK, 0.17)
        return cv
    if s["detail"]:
        label = {"up": "UP", "down": "DOWN", "warn": "CHECK", "wait": "WAIT"}[s["kind"]]
        wl = smooth_width(label, 8, 0.17)
        fitted(cv, s["host"], L, 10, R - L - wl - 5, (8, 7), ACCENT, 0.17)
        rsmooth(cv, label, R, 2, 8, COLOURS[s["kind"]], 0.17)
        draw_smooth(cv, s["uptime"], L, 14, 16, LABEL if s["total"] else GRAY2, 0.17)
        rsmooth(cv, "UPTIME", R, 15, 7, GRAY1)
        rsmooth(cv, "%d CHECK%s" % (s["total"], "" if s["total"] == 1 else "S"), R, 24, 7, LABEL2)
        blank = KEEP - len(s["bars"])                          # the newest check is the bar at the right end
        for i in range(KEEP):
            h = 2 if i < blank else s["bars"][i - blank]
            col = GRAY5 if i < blank else SYS_RED if h < 0 else SYS_GREEN
            h = 12 if h < 0 else h
            cv.rect(X0 + 4 * i, 48 - h, 3, h, col)
        draw_smooth(cv, s["why"], L, 53, 8, LABEL2 if s["kind"] in ("up", "wait") else COLOURS[s["kind"]], 0.16)
        rsmooth(cv, s["ms"], R, 53, 8, LABEL, 0.16)
        draw_smooth(cv, s["since"] or "FIRST CHECK COMING", L, 65, 7, GRAY1)
        if s["hint"]:
            footer(cv, "%s SITE  %s LIST" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)))
        else:
            footer(cv, "LAST %d CHECKS   %s" % (KEEP, s["pos"]), GRAY2)
        return cv
    right = "%d DOWN" % s["down"] if s["down"] else "%d/%d UP" % (s["up"], s["n"])
    header(cv, "SITES", ACCENT, right, SYS_RED if s["down"] else SYS_GREEN if s["up"] == s["n"] else LABEL2)
    for i, (host, kind, text, sel) in enumerate(s["rows"]):
        y, weight = 13 + i * 12, 0.17 if sel else 0.15
        cv.rrect(X0 + 1, y, X1 - X0 - 1, 11, 4, GRAY4 if sel else GRAY6)
        cv.dot(L + 6, y + 5.5, 2.6, COLOURS[kind])
        wt = smooth_width(text, 7, 0.16)
        fitted(cv, host, L + 12, y + 10, R - L - 19 - wt, (8, 7), LABEL if sel else LABEL2, weight)
        rsmooth(cv, text, R - 3, y + 3, 7, COLOURS[kind] if kind != "up" else LABEL if sel else LABEL2, 0.16)
    if s["hint"]:
        footer(cv, "%s SITE %s DETAIL" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)))
    elif s["pages"] > 1:
        page_dots(cv, s["page"], s["pages"], CX + 0.5 - 3 * (s["pages"] - 1), 80.5)
    else:
        footer(cv, "MS  -  " + s["every"], GRAY2)
    return cv

T0 = 1796169600.0                                              # a fixed moment for the previews and the checks

class _Fake:
    """A clock the checks can move."""
    def __init__(self):
        self.t = 0.0
    def now(self): return T0 + self.t
    def mono(self): return 1000.0 + self.t

def _app(sites=None, **kw):
    f = _Fake()
    a = App(persist=False, now=f.now, mono=f.mono, local=time.gmtime)
    if sites is not None:
        a.sites = clean_sites(sites)
        a.mon = Monitor(a.sites, a.every)
    a.s.update(kw)
    a.hint_until = 0
    return a, f

def _feed(a, f, i, results, step=120):
    """Feed check results to site i, one per interval. A number is a response time, a tuple (code, error) a failure."""
    for r in results:
        f.t += step
        a.mon.note(i, (True, 200, r, "") if isinstance(r, int) else (False, r[0], 0, r[1]), f.now(), f.mono())

def _canned(**kw):
    a, f = _app(["https://example.com", "https://www.wikipedia.org", "https://shop.test", "blog.test",
                 "http://nas.local"], **kw)
    for i, base in enumerate((88, 142, 310, 61)):
        f.t = 0.0
        _feed(a, f, i, [base + (k * 37 + i * 11) % 60 for k in range(34)])
    f.t = 0.0
    _feed(a, f, 2, [(503, "")] * 2 + [301, 296, 344])
    f.t = 34 * 120
    _feed(a, f, 4, [(0, "NO DNS")] * 2, 0)
    return a, f

def previews():
    a, f = _canned()
    one = a.snapshot()
    b, g = _canned(detail=True, sel=2)
    two = b.snapshot()
    c, h = _canned()
    h.t = 34 * 120
    _feed(c, h, 1, [(503, ""), (503, "")])
    three = c.snapshot()
    return [("1_list.png", one), ("2_detail.png", two), ("3_alert.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("sites setting", clean_sites(["https://example.com", " http://www.Example.org/path?q=1 ", "example.net:8080",
                                        "ftp://example.com", "file:///etc/passwd", "javascript:alert(1)", "https://",
                                        "https://user:pw" + "@example.com", "http://[::1", "https://a b.com", 7, None, "",
                                        "https://example.com", "http://exa\tmple.com", "https://ex.com:99999",
                                        "https://b\u00fccher.example", "HTTPS://UPPER.EXAMPLE", "www.", "x" * 400]),
          [("https://example.com", "EXAMPLE.COM"), ("http://www.Example.org/path?q=1", "EXAMPLE.ORG"),
           ("https://example.net:8080", "EXAMPLE.NET:8080"), ("HTTPS://UPPER.EXAMPLE", "UPPER.EXAMPLE"),
           ("https://www.", "WWW.")])
    check("bad setting falls back to the defaults", (clean_sites("https://x.com"), clean_sites([]) == clean_sites(None),
                                                     len(clean_sites(["https://s%d.example" % i for i in range(40)]))),
          ([("https://example.com", "EXAMPLE.COM"), ("https://www.wikipedia.org", "WIKIPEDIA.ORG")], True, MAX_SITES))
    check("what counts as up", [is_up(c) for c in (200, 204, 301, 399, 400, 401, 403, 404, 500, 503, 0, None, "200")],
          [True, True, True, True, False, True, True, False, False, False, False, False, False])
    class Fail(Exception):
        def __init__(self, reason=None):
            self.reason = reason
    check("error words", [error_word(TimeoutError()), error_word(Fail(TimeoutError("timed out"))),
                          error_word(Fail("[Errno 11001] getaddrinfo failed")), error_word(ConnectionRefusedError()),
                          error_word(Fail("CERTIFICATE_VERIFY_FAILED")), error_word(ConnectionResetError()),
                          error_word(ValueError("odd")), error_word(Fail())],
          ["TIMEOUT", "TIMEOUT", "NO DNS", "REFUSED", "BAD TLS", "RESET", "ERROR", "ERROR"])
    for bad in ("", "nonsense", "http://", "file:///etc/hosts", "http://[::1", "https://exa mple.com", "mailto:a" + "@b.c"):
        r = probe(bad, 0.01)
        check("probe never raises: %r" % bad, (r[0], r[1], isinstance(r[3], str) and r[3] != ""), (False, 0, True))
    check("uptime text", [uptime(0, 0), uptime(5, 5), uptime(199, 200), uptime(9999, 10000), uptime(1, 3), uptime(0, 4)],
          ["--", "100%", "99.5%", "99.9%", "33.3%", "0.0%"])
    check("interval text", [every_text(120), every_text(30), every_text(90), every_text(3600)],
          ["EVERY 2 MIN", "EVERY 30 S", "EVERY 90 S", "EVERY 60 MIN"])
    check("bar heights", bars([100, 50, -1, 0]), [12, 7, -1, 3])
    check("no bars yet", (bars([]), bars([-1, -1])), ([], [-1, -1]))
    # the rule for going down
    t = new_track()
    check("first failure: no verdict", (record(t, False, 0, 0, "TIMEOUT", 1.0), t["state"], status_of(t)),
          (False, None, ("warn", "CHECK")))
    check("second failure: down, but it was never up, so no alert", (record(t, False, 0, 0, "TIMEOUT", 2.0), t["state"],
                                                                      t["changed"], status_of(t)),
          (False, False, 2.0, ("down", "DOWN")))
    check("it comes up", (record(t, True, 200, 87, "", 3.0), t["state"], t["changed"], status_of(t)),
          (False, True, 3.0, ("up", "87")))
    check("a single blip does not alert", (record(t, False, 502, 0, "", 4.0), t["state"], t["changed"], status_of(t), why(t)),
          (False, True, 3.0, ("warn", "CHECK"), "HTTP 502"))
    check("and is forgotten", (record(t, True, 200, 90, "", 5.0), t["fails"], t["changed"]), (False, 0, 3.0))
    record(t, False, 0, 0, "NO DNS", 6.0)
    check("two failures in a row alert", (record(t, False, 0, 0, "NO DNS", 7.0), t["state"], t["changed"], why(t)),
          (True, False, 7.0, "NO DNS"))
    check("staying down does not alert again", (record(t, False, 0, 0, "NO DNS", 8.0), t["changed"]), (False, 7.0))
    check("counts", (t["total"], t["good"], t["res"], uptime(t["good"], t["total"])),
          (8, 2, [-1, -1, 87, -1, 90, -1, -1, -1], "25.0%"))
    for i in range(50):
        record(t, True, 200, i, "", 9.0 + i)
    check("only the last 30 results are kept", (len(t["res"]), t["res"][-1], t["total"]), (KEEP, 49, 58))
    check("nothing checked yet", (status_of(new_track()), why(new_track())), (("wait", "--"), "--"))
    # the app: list, selection, detail
    a, f = _canned()
    v = a.snapshot()
    check("list", (v["detail"], v["alert"], len(v["rows"]), v["rows"][0], v["rows"][4], v["up"], v["down"], v["n"], v["every"],
                   v["pages"]),
          (False, False, 5, ("EXAMPLE.COM", "up", "109", True), ("NAS.LOCAL", "down", "DOWN", False), 4, 1, 5,
           "EVERY 2 MIN", 1))
    check("never up, so no attention", attention(v), False)
    a.on_key("F10")
    check("F10 wraps to the last site", a.s["sel"], 4)
    a.on_key("F9"); a.on_key("F9"); a.on_key("F9"); a.on_key("F11")
    d = a.snapshot()
    check("F11 detail", (d["detail"], d["host"], d["kind"], d["uptime"], d["total"], len(d["bars"]), d["bars"][-5:-3],
                         d["why"], d["ms"], d["since"], d["pos"]),
          (True, "SHOP.TEST", "up", "94.9%", 39, 30, [-1, -1], "HTTP 200", "344 MS", "UP SINCE 00:06", "3/5"))
    a.on_key("F8")
    check("other keys change nothing", (a.s["sel"], a.s["detail"]), (2, True))
    # attention
    f.t = 5000
    _feed(a, f, 1, [(503, "")])
    check("one failure: no attention", (attention(a.snapshot()), a.snapshot()["detail"]), (False, True))
    _feed(a, f, 1, [(503, "")])
    al = a.snapshot()
    check("second failure: attention", (attention(al), al["host"], al["why"], al["since"]),
          (True, "WIKIPEDIA.ORG", "HTTP 503", "01:27"))
    f.t += ALERT_S - 1
    check("still there just under a minute later", attention(a.snapshot()), True)
    f.t += 2
    check("gone after a minute", attention(a.snapshot()), False)
    _feed(a, f, 1, [(503, "")])
    check("no second alert while it stays down", attention(a.snapshot()), False)
    _feed(a, f, 1, [150, (0, "TIMEOUT"), (0, "TIMEOUT")])
    check("up and down again alerts again", (attention(a.snapshot()), a.snapshot()["why"]), (True, "TIMEOUT"))
    a.on_key("F9")
    check("any key cancels and does nothing else", (attention(a.snapshot()), a.s["sel"], a.s["detail"]), (False, 2, True))
    a.on_key("F9")
    check("the next key works again", a.s["sel"], 3)
    _feed(a, f, 0, [(500, ""), (500, "")])
    check("another site alerts", (attention(a.snapshot()), a.snapshot()["host"]), (True, "EXAMPLE.COM"))
    _feed(a, f, 0, [95])
    check("recovery ends the alert", attention(a.snapshot()), False)
    b, g = _app(["https://s%d.example" % i for i in range(7)], sel=6)
    m = b.snapshot()
    check("second list page, nothing checked", (m["page"], m["pages"], m["rows"], m["up"], m["down"]),
          (2, 2, [("S5.EXAMPLE", "wait", "--", False), ("S6.EXAMPLE", "wait", "--", True)], 0, 0))
    check("interval limits", (App(persist=False).every, clamp_every(5), clamp_every(10 ** 6), clamp_every(300)),
          (120, 30, 3600, 300))
    b.s["detail"] = True
    w = b.snapshot()
    check("detail before the first check", (w["kind"], w["uptime"], w["bars"], w["since"], w["why"]),
          ("wait", "--", [], "", "--"))
    check("odd times do not crash the clock", a.clock(1e30), "--:--")
    long, _ = _app(["https://a-very-long-subdomain.of-a-very-long-domain-name.example.com:8443"])
    for _, sn in previews() + [("", v), ("", d), ("", al), ("", m), ("", w), ("", dict(v, hint=True)), ("", dict(d, hint=True)),
                               ("", dict(m, hint=True)), ("", dict(d, kind="down", why="BAD TLS", ms="")),
                               ("", dict(d, kind="warn")), ("", long.snapshot()), ("", dict(al, host=long.sites[0][1])),
                               ("", dict(long.snapshot(), up=1))]:
        render(sn)
    long.s["detail"] = True
    render(long.snapshot())
    print("sitemonitor sim:", "ok" if ok else "FAILED")
    return ok
