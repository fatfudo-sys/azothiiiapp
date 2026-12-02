"""ROG AZOTH II uptime.

How long this PC has been running since it started, in large print (days, hours, minutes), with the day and time
it started, how long this page has been running, and the longest uptime the page has ever seen (kept in its
save file).
Keys (only these are swallowed, normal typing is untouched):
  F10 forget the record   F12 quit
The time comes from Windows (kernel32 GetTickCount64). It counts sleep as running, and with Windows' "fast
startup" a shut-down does not restart the count: only Restart does. Nothing leaves this PC.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x79: "F10"}
REPEAT = ()
INS_KEYS = {"INS+2": "F10", "INS+BACKSPACE": "F10", "INS+ENTER": None}   # on its own; INS+2 first: the hint fits
SAVE_EVERY_S = 600                                           # a growing record is written this often at most
WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

def win_uptime():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetTickCount64.argtypes = []
    k.GetTickCount64.restype = ctypes.c_uint64               # the default (a 32-bit int) would cut the value off
    return int(k.GetTickCount64() // 1000)

def read_uptime():
    """Seconds since this machine started, or None when that cannot be read."""
    try:
        if os.name == "nt":
            return win_uptime()
        with open("/proc/uptime") as f:
            return int(float(f.read().split()[0]))
    except Exception:
        return None

def parts(secs):
    """Seconds -> the pieces shown: [(number, unit), ...] -- days only when there are any, never seconds."""
    m = max(0, int(secs)) // 60
    d, h, m = m // 1440, m % 1440 // 60, m % 60
    if d:
        return [(str(d), "D"), ("%02d" % h, "H"), ("%02d" % m, "M")]
    if h:
        return [(str(h), "H"), ("%02d" % m, "M")]
    return [(str(m), "M")]

def brief(secs):
    """A duration in two units at most: 45M, 2H 05M, 12D 03H."""
    return " ".join(n + u for n, u in parts(secs)[:2])

def stamp(t, local):
    """A moment as MON 30 NOV 08:14."""
    lt = local(t)
    return "%s %d %s %02d:%02d" % (WDAYS[lt.tm_wday], lt.tm_mday, MONTHS[lt.tm_mon - 1], lt.tm_hour, lt.tm_min)

class App:
    def __init__(self, persist=True, reader=read_uptime, now=time.time, mono=time.monotonic, local=time.localtime):
        self.persist, self.reader, self.now, self.mono, self.local = persist, reader, now, mono, local
        d = {"longest": 0}
        self.s = load_settings(d) if persist else d
        self.s["longest"] = max(0, self.s["longest"])
        self.started = mono()
        self.boot = None                                     # when the PC started, as a clock time
        self.saved_at = None
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self):
        if self.persist:
            save_settings(self.s)
    def on_key(self, key):
        if key == "F10":
            self.s["longest"] = 0
            self.saved_at = None                             # snapshot() stores the fresh record
        self.hint_until = self.mono() + 5
    def snapshot(self):
        try:
            up = self.reader()
        except Exception:
            up = None
        mono = self.mono()
        base = dict(session=brief(mono - self.started), hint=mono < self.hint_until)
        if up is None:
            return dict(base, up=None, since="", record=brief(self.s["longest"]) if self.s["longest"] else "--", best=False)
        boot = self.now() - up
        if self.boot is None or abs(boot - self.boot) > 90:  # kept steady: recomputed only when the clock was set
            self.boot = boot
        best = up >= self.s["longest"]
        if best:
            self.s["longest"] = up
            if self.persist and (self.saved_at is None or mono - self.saved_at >= SAVE_EVERY_S):
                self.saved_at = mono
                save_settings(self.s)
        return dict(base, up=parts(up), since=stamp(self.boot, self.local), record=brief(self.s["longest"]), best=best)

ACCENT = SYS_MINT

def draw_parts(cv, pieces, y, size, cx=CX):
    """Numbers in white with their unit letters in the accent colour, centred as one line."""
    gap, space = max(1, int(size * 0.12 + 0.5)), int(size * 0.34)
    widths = [(smooth_width(n, size, 0.17), smooth_width(u, size, 0.17)) for n, u in pieces]
    total = sum(a + gap + b for a, b in widths) + space * (len(pieces) - 1)
    x = cx - total / 2.0
    for (n, u), (a, b) in zip(pieces, widths):
        draw_smooth(cv, n, x, y, size, LABEL, 0.17)
        draw_smooth(cv, u, x + a + gap, y, size, ACCENT, 0.17)
        x += a + gap + b + space
    return total

def fit_parts(pieces, room, sizes):
    for size in sizes:
        gap, space = max(1, int(size * 0.12 + 0.5)), int(size * 0.34)
        if sum(smooth_width(n, size, 0.17) + gap + smooth_width(u, size, 0.17) for n, u in pieces) \
                + space * (len(pieces) - 1) <= room:
            return size
    return sizes[-1]

def render(s):
    cv = Canvas()
    header(cv, "UPTIME", ACCENT, ins_label("F10", INS_KEYS) + " CLEAR" if s["hint"] else "")
    if s["up"] is None:
        csmooth(cv, "--", 18, 20, GRAY2, 0.17)
        csmooth(cv, "CANNOT READ UPTIME", 44, 7, LABEL2, 0.15)
    else:
        pieces = [tuple(p) for p in s["up"]]
        size = fit_parts(pieces, R - L + 1, (24, 22, 20, 18, 16, 14))
        draw_parts(cv, pieces, 15 + (24 - size) // 2, size)
        csmooth(cv, "SINCE " + s["since"], 44, 7, LABEL2, 0.15)
    for cx, name, value, col in ((L + 28, "THIS PAGE", s["session"], LABEL),
                                 (R - 28, "RECORD", s["record"], ACCENT if s["best"] else LABEL)):
        cv.rrect(cx - 28, 55, 56, 28, 5, GRAY6)
        csmooth(cv, name, 59, 7, GRAY1, 0.15, cx)
        csmooth(cv, value, 70, 9, col, 0.16, cx)
    return cv

def _demo(up, longest, session, now=1_796_200_000.0):
    clock = [0.0]
    a = App(persist=False, reader=lambda: up, now=lambda: now, mono=lambda: clock[0], local=time.gmtime)
    a.s["longest"] = longest
    clock[0] = session
    return a

def previews():
    return [("1_days.png", _demo(3 * 86400 + 4 * 3600 + 12 * 60, 12 * 86400 + 3 * 3600, 2 * 3600 + 300).snapshot()),
            ("2_hours.png", _demo(5 * 3600 + 47 * 60, 9 * 86400 + 20 * 3600, 5 * 3600 + 41 * 60).snapshot()),
            ("3_record.png", _demo(21 * 86400 + 16 * 3600 + 5 * 60, 21 * 86400 + 16 * 3600, 6 * 86400 + 7200).snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("parts", [parts(v) for v in (0, 59, 60, 3599, 3600, 86399, 86400, 86400 * 12 + 3 * 3600 + 7 * 60 + 59)],
          [[("0", "M")], [("0", "M")], [("1", "M")], [("59", "M")], [("1", "H"), ("00", "M")], [("23", "H"), ("59", "M")],
           [("1", "D"), ("00", "H"), ("00", "M")], [("12", "D"), ("03", "H"), ("07", "M")]])
    check("brief", [brief(v) for v in (0, 45 * 60, 2 * 3600 + 300, 12 * 86400 + 3 * 3600 + 420)],
          ["0M", "45M", "2H 05M", "12D 03H"])
    check("stamp", stamp(1_796_200_000 - 274_320, time.gmtime), "SUN 29 NOV 04:14")
    clock, up, now = [0.0], [1000], [1_796_200_000.0]
    a = App(persist=False, reader=lambda: up[0], now=lambda: now[0], mono=lambda: clock[0], local=time.gmtime)
    s = a.snapshot()
    check("first", (s["up"], s["record"], s["best"], s["session"], s["since"]),
          ([("16", "M")], "16M", True, "0M", stamp(now[0] - 1000, time.gmtime)))
    clock[0], up[0], now[0] = 30.0, 1030, now[0] + 31.0      # the two clocks drift by a second: same start time
    check("start time stays put", a.snapshot()["since"], s["since"])
    now[0] += 7200.0                                         # the clock was set forward two hours
    check("start time follows a set clock", a.snapshot()["since"], stamp(now[0] - 1030, time.gmtime))
    a.s["longest"] = 5000
    s = a.snapshot()
    check("record not reached", (s["record"], s["best"], a.s["longest"]), ("1H 23M", False, 5000))
    up[0] = 5001
    check("record beaten", (a.snapshot()["best"], a.s["longest"]), (True, 5001))
    a.on_key("F10")
    check("F10 forgets the record: it starts again from now", (a.snapshot()["record"], a.s["longest"]), ("1H 23M", 5001))
    up[0] = 100                                              # after a restart the record stays
    s = a.snapshot()
    check("after a restart", (s["up"], s["record"], s["best"]), ([("1", "M")], "1H 23M", False))
    render(s)
    up[0] = None
    s = a.snapshot()
    check("reading failed", (s["up"], s["record"]), (None, "1H 23M"))
    render(s)
    def boom():
        raise OSError("no")
    b = App(persist=False, reader=boom)
    check("a reader that raises", (b.snapshot()["up"], b.snapshot()["record"]), (None, "--"))
    render(b.snapshot())
    render(_demo(999 * 86400 + 23 * 3600 + 59 * 60, 0, 0).snapshot())
    live = read_uptime()
    check("live uptime", live is not None and live >= 0, True)
    for _, sn in previews():
        render(sn)
    print("uptime sim:", "ok" if ok else "FAILED")
    return ok
