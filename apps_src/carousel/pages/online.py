"""ROG AZOTH II internet monitor.

Is the internet reachable? ONLINE in green or OFFLINE in red, for how long, how many outages there were today
and how long they lasted together, when the last one began, and a strip of the last 30 minutes. Every 10 seconds
the page tries to open a connection to 1.1.1.1 and, if that fails, to 8.8.8.8 (port 443, 2 seconds each); two
failed rounds in a row count as offline. Inside the carousel the page comes to the front for a minute when the
connection drops and when it comes back; any of its keys ends that.
Keys (only these are swallowed, normal typing is untouched):
  F9 / F10 / F11 dismiss the notice   F12 quit
Only the connection is opened and closed: nothing is sent. Outages are counted while this page runs.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: collections, socket
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
TARGETS = (("1.1.1.1", 443), ("8.8.8.8", 443))
EVERY_S, TIMEOUT_S, FAILS, ALERT_S = 10.0, 2.0, 2, 60
WINDOW, COLS = 180, 57                                       # 30 minutes of checks, drawn as 57 columns
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

def reachable(targets=TARGETS, timeout=TIMEOUT_S, connect=socket.create_connection):
    """True when one of the targets accepts (or refuses) a TCP connection: either way the internet answered."""
    for target in targets:
        try:
            connect(target, timeout=timeout).close()
            return True
        except ConnectionRefusedError:
            return True
        except OSError:
            pass
    return False

def strip(samples, cols=COLS, window=WINDOW):
    """The checks of the last half hour as one letter per column, oldest first: u = up, d = a failure in it,
    - = no check yet."""
    pad = [None] * (window - len(samples)) + list(samples)[-window:]
    out = ""
    for i in range(cols):
        part = pad[i * window // cols:(i + 1) * window // cols]
        out += "d" if False in part else "u" if True in part else "-"
    return out

def fmt_for(secs):
    """How long a state has lasted: <1M, 12M, 3H 12M, 2D 05H."""
    m = max(0, int(secs)) // 60
    if m < 1:
        return "<1M"
    if m < 60:
        return "%dM" % m
    return "%dH %02dM" % (m // 60, m % 60) if m < 1440 else "%dD %02dH" % (m // 1440, m % 1440 // 60)

def fmt_down(secs):
    """Downtime, to ten seconds: 20S, 4M 10S, 1H 05M."""
    s = max(0, int(secs)) // 10 * 10
    if s < 60:
        return "%dS" % s
    return "%dM %02dS" % (s // 60, s % 60) if s < 3600 else "%dH %02dM" % (s // 3600, s % 3600 // 60)

def day_of(t, local):
    lt = local(t)
    return "%04d-%02d-%02d" % (lt.tm_year, lt.tm_mon, lt.tm_mday)

class App:
    def __init__(self, persist=True, probe=reachable, now=time.time, mono=time.monotonic, local=time.localtime):
        self.persist, self.probe, self.now, self.mono, self.local = persist, probe, now, mono, local
        d = {"day": "", "count": 0, "down": 0, "last": 0}    # today's outages, their seconds, when the last one began
        self.s = load_settings(d) if persist else d
        self.s["count"], self.s["down"] = max(0, self.s["count"]), max(0, self.s["down"])
        self.lock, self.quit = threading.Lock(), threading.Event()
        self.state, self.since = None, mono()                # None = not known yet, True = online, False = offline
        self.fails, self.fail_wall, self.fail_mono = 0, 0.0, 0.0
        self.down_from = 0.0                                 # clock time from which the running outage is counted
        self.samples = collections.deque(maxlen=WINDOW)
        self.alert_until = 0.0
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self):
        self.quit.set()
    def _run(self):
        while not self.quit.is_set():
            try:
                ok = bool(self.probe())
            except Exception:
                ok = False
            self.feed(ok)
            self.quit.wait(EVERY_S)
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def _roll(self, wall):
        """A new day starts its count afresh; an outage running over midnight counts for the new day from midnight."""
        day = day_of(wall, self.local)
        if day != self.s["day"]:
            self.s["day"], self.s["count"], self.s["down"] = day, 1 if self.state is False else 0, 0
            self.down_from = wall
            self._save()
    def feed(self, ok):
        """Take the result of one check."""
        wall, mono = self.now(), self.mono()
        with self.lock:
            self._roll(wall)
            self.samples.append(bool(ok))
            if ok:
                self.fails = 0
                if self.state is False:                      # back
                    self.s["down"] += int(max(0, wall - self.down_from))
                    self.state, self.since, self.alert_until = True, mono, mono + ALERT_S
                    self._save()
                elif self.state is None:
                    self.state = True
                return
            self.fails += 1
            if self.fails == 1:
                self.fail_wall, self.fail_mono = wall, mono  # an outage is counted from its first failed check
            if self.fails >= FAILS and self.state is not False:
                if self.state is True:                       # no notice for being offline when the page starts
                    self.alert_until = mono + ALERT_S
                self.state, self.since, self.down_from = False, self.fail_mono, self.fail_wall
                self.s["count"] += 1
                self.s["last"] = int(self.fail_wall)
                self._save()
    def on_key(self, key):
        with self.lock:
            self.alert_until = 0.0                           # any key answers the notice
    def snapshot(self):
        wall, mono = self.now(), self.mono()
        with self.lock:
            state, since, alert = self.state, self.since, mono < self.alert_until
            down = self.s["down"] + (int(max(0, wall - self.down_from)) if state is False else 0)
            count, last, row = self.s["count"], self.s["last"], strip(self.samples)
        if not last:
            when = ""
        else:
            lt = self.local(last)
            when = "%02d:%02d" % (lt.tm_hour, lt.tm_min)
            if day_of(last, self.local) != day_of(wall, self.local):
                when = "%d %s %s" % (lt.tm_mday, MONTHS[lt.tm_mon - 1], when)
        return dict(state="wait" if state is None else "on" if state else "off", span=fmt_for(mono - since), count=count,
                    down=fmt_down(down) if count else "", last=when, strip=row, alert=alert and state is not None)

def attention(s):
    """Inside the carousel: come to the front for a minute when the internet drops and when it is back."""
    return bool(s.get("alert"))

STRIP_Y, STRIP_H = 64, 8

def draw_strip(cv, row):
    x0 = CX - len(row)                                       # two pixels a column
    for i, ch in enumerate(row):
        col = SYS_RED if ch == "d" else (24, 104, 44) if ch == "u" else GRAY6
        cv.rect(x0 + i * 2, STRIP_Y + (2 if ch == "-" else 0), 2, STRIP_H - (4 if ch == "-" else 0), col)

def render(s):
    cv = Canvas()
    on, wait = s["state"] == "on", s["state"] == "wait"
    col = GRAY1 if wait else SYS_GREEN if on else SYS_RED
    word = "CHECKING" if wait else "ONLINE" if on else "OFFLINE"
    if s["alert"]:                                           # the notice: the whole safe area in the state's colour
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, col)
        csmooth(cv, "INTERNET", 10, 9, BLACK, 0.19)
        csmooth(cv, "IS BACK" if on else "IS DOWN", 28, 20, BLACK, 0.19)
        csmooth(cv, "ONLINE AGAIN" if on else "SINCE " + s["last"], 57, 8, BLACK, 0.18)
        csmooth(cv, ins_label("F9") + ": OK", 73, 7, BLACK, 0.17)      # F10 and F11 do it too
        return cv
    header(cv, "INTERNET", col if not wait else SYS_GREEN, "")
    size = fit_size(word, R - L - 16, (20, 18, 16), 0.18)
    w = smooth_width(word, size, 0.18)
    x = CX - (w + 14) / 2.0
    cv.dot(x + 5, 15 + 11, 5, col)
    if not wait and not on:
        cv.dot(x + 5, 15 + 11, 2.2, BLACK)
    draw_smooth(cv, word, x + 14, 16 + (20 - size) // 2, size, col, 0.18)
    if wait:
        csmooth(cv, "FIRST CHECK RUNNING", 44, 7, LABEL2, 0.15)
    else:
        csmooth(cv, "FOR " + s["span"], 41, 8, LABEL, 0.16)
        today = "NO OUTAGE TODAY" if not s["count"] else "%d %s  DOWN %s" % (
            s["count"], "OUTAGE" if s["count"] == 1 else "OUTAGES", s["down"])
        if smooth_width(today, 7, 0.15) > R - L:             # many outages and a long time: drop the word
            today = today.replace("DOWN ", "")
        csmooth(cv, today, 53, 7, SYS_RED if not on else LABEL2, 0.15)
    draw_strip(cv, s["strip"])
    if s["last"]:
        draw_smooth(cv, "LAST " + s["last"], L, 77, 7, GRAY1, 0.15)
        rsmooth(cv, "30 MIN", R, 77, 7, GRAY1, 0.15)
    else:
        footer(cv, "LAST 30 MINUTES")
    return cv

BASE = 1_796_212_800.0                                       # a fixed noon (UTC) for previews and checks

def _demo(results, step=10.0, start=BASE):
    """An app fed the given check results, one every `step` seconds; .clock moves both of its clocks."""
    clock = [0.0]
    a = App(persist=False, probe=lambda: True, now=lambda: start + clock[0], mono=lambda: clock[0], local=time.gmtime)
    a.clock = clock
    for i, r in enumerate(results):
        if i:
            clock[0] += step
        a.feed(r)
    return a

def previews():
    calm = _demo([True] * 180)
    calm.since = calm.clock[0] - (3 * 3600 + 12 * 60)        # as if it had been watching all morning
    day = [True] * 40 + [False] * 14 + [True] * 70 + [False] * 5 + [True] * 51
    two = _demo(day)
    two.alert_until = 0.0
    off = _demo([True] * 150 + [False] * 21)
    off.alert_until = 0.0
    return [("1_online.png", calm.snapshot()), ("2_outages.png", two.snapshot()), ("3_offline.png", off.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    class Sock:
        def close(self): pass
    def conn(answers):
        calls = []
        def connect(target, timeout=0):
            calls.append((target[0], timeout))
            r = answers[target[0]]
            if r is not True:
                raise r
            return Sock()
        return connect, calls
    c, calls = conn({"1.1.1.1": True})
    check("first target answers", (reachable(connect=c), calls), (True, [("1.1.1.1", 2.0)]))
    c, calls = conn({"1.1.1.1": socket.timeout(), "8.8.8.8": True})
    check("second target answers", (reachable(connect=c), [x[0] for x in calls]), (True, ["1.1.1.1", "8.8.8.8"]))
    c, calls = conn({"1.1.1.1": OSError("unreachable"), "8.8.8.8": socket.timeout()})
    check("nothing answers", (reachable(connect=c), len(calls)), (False, 2))
    c, calls = conn({"1.1.1.1": ConnectionRefusedError()})
    check("refused is an answer", reachable(connect=c), True)
    check("strip", (strip([], 4, 8), strip([True, False, True], 4, 8), strip([False] + [True] * 8, 4, 8),
                    strip([True] * 180).count("u"), len(strip([True] * 500))), ("----", "--ud", "uuuu", 57, 57))
    check("for", [fmt_for(v) for v in (0, 59, 60, 3599, 3 * 3600 + 12 * 60, 2 * 86400 + 5 * 3600)],
          ["<1M", "<1M", "1M", "59M", "3H 12M", "2D 05H"])
    check("down", [fmt_down(v) for v in (0, 29, 250, 3599, 3900)], ["0S", "20S", "4M 10S", "59M 50S", "1H 05M"])
    a = _demo([])
    s = a.snapshot()
    check("before the first check", (s["state"], s["alert"], s["count"], s["last"]), ("wait", False, 0, ""))
    render(s)
    a = _demo([True, True, False])
    s = a.snapshot()
    check("one failure is not an outage", (s["state"], s["count"], attention(s)), ("on", 0, False))
    a.clock[0] += 10; a.feed(True); a.clock[0] += 10; a.feed(False)
    check("failures must be in a row", a.snapshot()["state"], "on")
    a.clock[0] += 10; a.feed(False)                          # the outage began at the first of the two: 10 s ago
    s = a.snapshot()
    check("two failures: offline, with a notice", (s["state"], s["count"], attention(s), s["span"], s["down"], s["last"]),
          ("off", 1, True, "<1M", "10S", "12:00"))
    render(s)
    a.clock[0] += ALERT_S
    check("the notice ends after a minute", attention(a.snapshot()), False)
    for _ in range(20):
        a.clock[0] += 10; a.feed(False)
    s = a.snapshot()
    check("still one outage", (s["count"], s["down"], s["span"]), (1, "4M 30S", "4M"))
    render(s)
    a.clock[0] += 10; a.feed(True)
    s = a.snapshot()
    check("back: online, with a notice", (s["state"], attention(s), s["down"], s["count"], s["span"]),
          ("on", True, "4M 40S", 1, "<1M"))
    render(s)
    a.on_key("F9")
    check("a key cancels", attention(a.snapshot()), False)
    a.clock[0] += 10; a.feed(False); a.clock[0] += 10; a.feed(False)
    a.on_key("F11")
    a.clock[0] += 10; a.feed(True)
    s = a.snapshot()
    check("second outage adds up", (s["count"], s["down"]), (2, "5M 00S"))
    b = _demo([False, False, False])
    s = b.snapshot()
    check("offline from the start: counted, but no notice", (s["state"], s["count"], attention(s)), ("off", 1, False))
    b.clock[0] += 10; b.feed(True)
    check("and a notice when it comes", attention(b.snapshot()), True)
    # an outage that runs over midnight: yesterday's numbers go, today starts with it
    m = _demo([True, False, False], start=BASE + 12 * 3600 - 25)     # 23:59:35, failing from 23:59:45
    m.clock[0] += 30; m.feed(False)                          # 00:00:25
    s = m.snapshot()
    check("over midnight", (m.s["day"], s["count"], s["down"]), (day_of(BASE + 86400, time.gmtime), 1, "0S"))
    check("yesterday's outage is dated", s["last"][-5:] == "23:59" and len(s["last"]) > 5, True)
    m.clock[0] += 60; m.feed(True)
    check("only the part after midnight counts for today", m.snapshot()["down"], "1M 00S")
    def boom():
        raise RuntimeError("probe broke")
    e = App(persist=False, probe=boom)
    render(e.snapshot())
    for _, sn in previews():
        render(sn)
        check("previews carry no notice", attention(sn), False)
    print("online sim:", "ok" if ok else "FAILED")
    return ok
