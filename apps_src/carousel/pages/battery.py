"""ROG AZOTH II battery.

The charge of this PC's battery in large print beside a battery that fills with it, a bolt while it charges, the
time left as Windows estimates it, and whether the PC runs on mains or on the battery. A desktop PC without a
battery says so. Inside the carousel the page comes to the front for a minute when the charge falls to 20 % and
again at 10 % while running on the battery; any of its keys, or plugging in, ends that.
Keys (only these are swallowed, normal typing is untouched):
  F9 / F10 / F11 dismiss the low-battery warning   F12 quit
The numbers come from Windows (kernel32 GetSystemPowerStatus), read every 5 seconds; nothing leaves this PC.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
LEVELS = (20, 10)                                            # warn when the charge falls to these
ALERT_S, EVERY_S = 60, 5.0
NONE = dict(present=False, pct=None, ac=True, charging=False, secs=None)

U8, U32 = ctypes.c_uint8, ctypes.c_uint32
class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [("ACLineStatus", U8), ("BatteryFlag", U8), ("BatteryLifePercent", U8), ("SystemStatusFlag", U8),
                ("BatteryLifeTime", U32), ("BatteryFullLifeTime", U32)]

def decode(ac, flag, pct, secs):
    """The fields of a SYSTEM_POWER_STATUS as plain data. BatteryFlag: 8 = charging, 128 = no battery, 255 = unknown;
    a percentage of 255 is unknown; the time left is 0xFFFFFFFF when unknown and means nothing on mains."""
    if (flag != 255 and flag & 128) or pct > 100:
        return dict(NONE, ac=ac != 0)
    return dict(present=True, pct=int(pct), ac=ac == 1, charging=flag != 255 and bool(flag & 8),
                secs=None if ac == 1 or secs >= 0xFFFFFFFF or secs <= 0 else int(secs))

def win_power():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetSystemPowerStatus.argtypes = [ctypes.POINTER(SYSTEM_POWER_STATUS)]
    k.GetSystemPowerStatus.restype = ctypes.c_int
    st = SYSTEM_POWER_STATUS()
    if not k.GetSystemPowerStatus(ctypes.byref(st)):
        return None
    return decode(st.ACLineStatus, st.BatteryFlag, st.BatteryLifePercent, st.BatteryLifeTime)

def sys_power(root="/sys/class/power_supply"):
    """The same reading from Linux's power-supply files (checks away from Windows)."""
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        try:
            with open(os.path.join(root, name, "type")) as f:
                if f.read().strip() != "Battery":
                    continue
            with open(os.path.join(root, name, "capacity")) as f:
                pct = max(0, min(100, int(f.read().strip())))
            with open(os.path.join(root, name, "status")) as f:
                status = f.read().strip()
            return dict(present=True, pct=pct, ac=status != "Discharging", charging=status == "Charging", secs=None)
        except (OSError, ValueError):
            pass
    return dict(NONE)

def read_power():
    """dict(present, pct, ac, charging, secs), or None when the reading fails."""
    try:
        return win_power() if os.name == "nt" else sys_power()
    except Exception:
        return None

def crossed(prev, cur):
    """The lowest warning level the charge has just fallen to (it was above, now it is at or below); 0 for none."""
    hit = [lv for lv in LEVELS if prev > lv >= cur]
    return min(hit) if hit else 0

def fmt_left(secs):
    m = int(secs) // 60
    return "%dH %02dM LEFT" % (m // 60, m % 60) if m >= 60 else "%d MIN LEFT" % max(1, m)

class App:
    def __init__(self, persist=True, reader=read_power, mono=time.monotonic):
        self.persist, self.reader, self.mono = persist, reader, mono
        self.lock, self.quit = threading.Lock(), threading.Event()
        self.last, self.read_once = None, False
        self.alert_until, self.alert_level = 0.0, 0
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self):
        self.quit.set()
    def _run(self):
        while not self.quit.is_set():
            self.tick()
            self.quit.wait(EVERY_S)
    def tick(self):
        try:
            r = self.reader()
        except Exception:
            r = None
        with self.lock:
            prev, self.read_once = self.last, True
            if r and r["present"]:
                if r["ac"]:
                    self.alert_until = 0.0                   # plugged in: nothing left to warn about
                elif prev and prev["present"]:
                    hit = crossed(prev["pct"], r["pct"])
                    if hit:
                        self.alert_until, self.alert_level = self.mono() + ALERT_S, hit
            if r is not None or prev is None:
                self.last = r                                # one failed reading keeps the last good one
    def on_key(self, key):
        with self.lock:
            self.alert_until = 0.0                           # any key answers the warning
    def snapshot(self):
        with self.lock:
            r, done, until, level = self.last, self.read_once, self.alert_until, self.alert_level
        r = r or dict(NONE, ac=None)
        left = "" if r["secs"] is None else fmt_left(r["secs"])
        return dict(wait=not done, failed=done and self.last is None, present=r["present"], pct=r["pct"], ac=r["ac"],
                    charging=r["charging"], left=left, alert=level if self.mono() < until and r["present"] else 0)

def attention(s):
    """Inside the carousel: come to the front for a minute when the battery falls to 20 % and to 10 %."""
    return bool(s.get("alert"))

ACCENT = SYS_GREEN
BX, BY, BW, BH = L + 1, 19, 48, 26                           # the battery drawing

def level_colour(pct, ac):
    return SYS_GREEN if ac or pct > 20 else SYS_ORANGE if pct > 10 else SYS_RED

def bolt(cv, cx, cy, colour, edge):
    pts = [(cx + 2.5, cy - 7), (cx - 3.5, cy + 1), (cx + 3.5, cy - 1), (cx - 2.5, cy + 7)]
    cv.polyline(pts, 5.0, edge)
    cv.polyline(pts, 2.2, colour)

def cell(cv, pct, colour, shell=GRAY1):
    """A battery lying down, filled from the left by the charge."""
    cv.rframe(BX, BY, BW, BH, 7, shell, 2.0)
    cv.rrect(BX + BW + 1, BY + 8, 3, BH - 16, 1.5, shell)
    if pct:
        cv.rrect(BX + 4, BY + 4, max(6, int((BW - 8) * pct / 100.0 + 0.5)), BH - 8, 3.5, colour)

def plug(cv, cx, cy, colour):
    """A mains plug: two pins, a round body and its cord."""
    cv.rrect(cx - 6, cy - 13, 3, 8, 1.5, colour)
    cv.rrect(cx + 3, cy - 13, 3, 8, 1.5, colour)
    cv.rrect(cx - 10, cy - 6, 20, 13, 6, colour)
    cv.polyline([(cx, cy + 7), (cx, cy + 14)], 3.0, colour)

def render(s):
    cv = Canvas()
    if s["alert"]:                                           # the warning: the whole safe area in red
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, SYS_RED)
        csmooth(cv, "LOW BATTERY", 9, 10, BLACK, 0.19)
        csmooth(cv, "%d%%" % s["pct"], 27, 28, BLACK, 0.18)
        csmooth(cv, s["left"] or "PLUG IN SOON", 63, 8, BLACK, 0.18)
        csmooth(cv, ins_label("F9") + ": OK", 75, 7, BLACK, 0.17)
        return cv
    if s["wait"] or s["failed"]:
        header(cv, "BATTERY", ACCENT)
        cell(cv, 0, GRAY4, GRAY3)
        rsmooth(cv, "--", R, 21, 22, GRAY2, 0.17)
        footer(cv, "READING" if s["wait"] else "CANNOT READ POWER STATUS")
        return cv
    if not s["present"]:
        header(cv, "POWER", ACCENT, "AC" if s["ac"] else "")
        plug(cv, CX, 30, SYS_GREEN if s["ac"] else GRAY2)
        csmooth(cv, "NO BATTERY", 50, 10, LABEL, 0.17)
        csmooth(cv, "ON AC POWER" if s["ac"] else "POWER SOURCE UNKNOWN", 65, 8, LABEL2, 0.15)
        return cv
    col = level_colour(s["pct"], s["ac"])
    header(cv, "BATTERY", ACCENT, "AC" if s["ac"] else "")
    cell(cv, s["pct"], col)
    if s["charging"]:
        bolt(cv, BX + BW / 2.0, BY + BH / 2.0, LABEL, BLACK)
    t = "%d%%" % s["pct"]
    size = fit_size(t, R - (BX + BW + 9), (22, 20, 18, 16), 0.17)
    rsmooth(cv, t, R, BY + (BH - size) // 2, size, LABEL, 0.17)
    line = "CHARGING" if s["charging"] else "FULLY CHARGED" if s["ac"] and s["pct"] >= 99 else \
        "PLUGGED IN" if s["ac"] else s["left"] or "ON BATTERY"
    csmooth(cv, line, 54, 10, col if not s["ac"] and s["pct"] <= 20 else LABEL, 0.16)
    if not s["ac"] and s["pct"] <= 20:
        footer(cv, "LOW BATTERY: PLUG IN", col)
    elif s["charging"]:
        footer(cv, "%d%% TO GO" % (100 - s["pct"]))
    elif not s["ac"]:
        footer(cv, "ON BATTERY POWER" if s["left"] else "NO TIME ESTIMATE YET")
    return cv

def _demo(*readings):
    clock = [0.0]
    feed = list(readings)
    a = App(persist=False, reader=lambda: feed.pop(0) if len(feed) > 1 else feed[0], mono=lambda: clock[0])
    for _ in readings:
        a.tick()
    a.clock = clock
    return a

def _bat(pct, ac=False, charging=False, secs=None):
    return dict(present=True, pct=pct, ac=ac, charging=charging, secs=secs)

def previews():
    return [("1_battery.png", _demo(_bat(76, secs=3 * 3600 + 40 * 60)).snapshot()),
            ("2_charging.png", _demo(_bat(43, True, True)).snapshot()),
            ("3_desktop.png", _demo(dict(NONE)).snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("structure matches Windows", (ctypes.sizeof(SYSTEM_POWER_STATUS), SYSTEM_POWER_STATUS.BatteryLifePercent.offset,
                                        SYSTEM_POWER_STATUS.BatteryLifeTime.offset), (12, 2, 4))
    check("on battery", decode(0, 1, 76, 13200), _bat(76, secs=13200))
    check("charging", decode(1, 8 | 1, 43, 0xFFFFFFFF), _bat(43, True, True))
    check("full on mains", decode(1, 1, 100, 0xFFFFFFFF), _bat(100, True))
    check("no estimate yet", decode(0, 2, 18, 0xFFFFFFFF), _bat(18))
    check("desktop: no battery", decode(1, 128, 255, 0xFFFFFFFF), NONE)
    check("unknown percentage", decode(1, 0, 255, 0)["present"], False)
    check("unknown flag, known percentage", decode(0, 255, 50, 600), _bat(50, secs=600))
    check("unknown line status is not mains", decode(255, 1, 50, 0xFFFFFFFF)["ac"], False)
    check("crossing", [crossed(p, c) for p, c in ((21, 20), (20, 19), (25, 15), (11, 10), (25, 9), (10, 9), (15, 16),
                                                  (50, 49))],
          [20, 0, 20, 10, 10, 0, 0, 0])
    check("time left", [fmt_left(v) for v in (20, 59 * 60, 3600, 3 * 3600 + 40 * 60 + 59)],
          ["1 MIN LEFT", "59 MIN LEFT", "1H 00M LEFT", "3H 40M LEFT"])
    a = App(persist=False, reader=lambda: None, mono=lambda: 0.0)
    check("before the first reading", (a.snapshot()["wait"], attention(a.snapshot())), (True, False))
    render(a.snapshot())
    a.tick()
    check("reading failed", (a.snapshot()["failed"], a.snapshot()["present"]), (True, False))
    render(a.snapshot())
    # running down: starting at a low level is not news, falling to 20 % is, and so is 10 %
    a = _demo(_bat(15))
    check("already low at the start: no warning", attention(a.snapshot()), False)
    a = _demo(_bat(22), _bat(21))
    check("21 %: nothing yet", a.snapshot()["alert"], 0)
    a.reader = lambda: _bat(20, secs=1500)
    a.tick()
    s = a.snapshot()
    check("20 %: warning", (s["alert"], attention(s), s["left"]), (20, True, "25 MIN LEFT"))
    render(s)
    a.clock[0] += ALERT_S - 1
    check("still on after 59 s", attention(a.snapshot()), True)
    a.clock[0] += 1
    check("over after a minute", attention(a.snapshot()), False)
    a.reader = lambda: _bat(19)
    a.tick()
    check("19 %: no second warning for the same level", attention(a.snapshot()), False)
    a.reader = lambda: _bat(10)
    a.tick()
    check("10 %: warning again", a.snapshot()["alert"], 10)
    a.on_key("F10")
    check("a key cancels", attention(a.snapshot()), False)
    render(a.snapshot())
    b = _demo(_bat(21), _bat(20))
    b.reader = lambda: _bat(20, True, True)
    b.tick()
    check("plugging in cancels", attention(b.snapshot()), False)
    c = _demo(_bat(30, True, True), _bat(18, True, True))
    check("no warning while on mains", attention(c.snapshot()), False)
    d = _demo(_bat(21))
    d.reader = lambda: None
    d.tick()
    check("a failed reading keeps the last one", (d.snapshot()["pct"], d.snapshot()["failed"]), (21, False))
    d.reader = lambda: _bat(20)
    d.tick()
    check("and the fall is still noticed", d.snapshot()["alert"], 20)
    for r in (_bat(100, True), _bat(55, True), _bat(8), _bat(15, secs=600), _bat(100), dict(NONE), dict(NONE, ac=False)):
        render(_demo(r).snapshot())
    live = read_power()                                      # the real reading of this machine, whatever it is
    check("live reading", live is None or set(live) == set(NONE), True)
    for _, sn in previews():
        render(sn)
    print("battery sim:", "ok" if ok else "FAILED")
    return ok
