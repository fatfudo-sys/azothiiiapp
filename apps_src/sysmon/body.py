"""ROG AZOTH II PC monitor.

Overview: CPU load, memory in use and how full the system drive is as bars with percentages, uptime, battery
(laptops) and a one-minute CPU history. A second page shows the CPU load in big digits with a larger history.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS overview / big CPU page   INS+ESC quit   (INS+1 works too)
  Spare keys: F9 overview / big CPU page   F12 quit
The numbers come straight from Windows (kernel32); nothing is installed and nothing leaves this PC.
There are no temperatures or fan speeds: Windows does not offer those without extra drivers.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: collections, shutil
KEYS = {0x78: "F9"}
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9"}
HISTORY = 58                                                 # CPU samples kept: one per second, drawn 2 px wide

# fixed-width types, so the layouts are the same wherever this file is checked
U8, U32, U64 = ctypes.c_uint8, ctypes.c_uint32, ctypes.c_uint64
class FILETIME(ctypes.Structure):
    _fields_ = [("lo", U32), ("hi", U32)]
class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", U32), ("dwMemoryLoad", U32)] + [(n, U64) for n in (
        "ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual",
        "ullAvailExtendedVirtual")]
class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [("ACLineStatus", U8), ("BatteryFlag", U8), ("BatteryLifePercent", U8), ("SystemStatusFlag", U8),
                ("BatteryLifeTime", U32), ("BatteryFullLifeTime", U32)]

def cpu_percent(prev, cur):
    """Busy share between two (idle, kernel, user) readings of GetSystemTimes; kernel time includes idle time."""
    di, dk, du = (c - p for c, p in zip(cur, prev))
    total = dk + du
    if total <= 0:
        return None
    return max(0.0, min(100.0, 100.0 * (1 - di / total)))

def battery(st):
    """(percent or None, plugged in) from a SYSTEM_POWER_STATUS; (None, True) on a PC without a battery."""
    if st.BatteryFlag & 128 or st.BatteryLifePercent > 100:
        return None, True
    return int(st.BatteryLifePercent), st.ACLineStatus == 1

class Reader:
    """Reads the numbers from Windows. On any other system every value is None (previews and checks do not need it)."""
    def __init__(self):
        self.k, self.prev = None, None
        self.drive = (os.environ.get("SystemDrive") or "C:") + "\\"
        try:
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            P = ctypes.POINTER
            k.GetSystemTimes.argtypes = [P(FILETIME), P(FILETIME), P(FILETIME)]
            k.GetSystemTimes.restype = ctypes.c_int
            k.GlobalMemoryStatusEx.argtypes = [P(MEMORYSTATUSEX)]
            k.GlobalMemoryStatusEx.restype = ctypes.c_int
            k.GetTickCount64.argtypes = []
            k.GetTickCount64.restype = U64                     # the default (a 32-bit int) would cut the value off
            k.GetSystemPowerStatus.argtypes = [P(SYSTEM_POWER_STATUS)]
            k.GetSystemPowerStatus.restype = ctypes.c_int
            self.k = k
        except (AttributeError, OSError):
            pass
    def _times(self):
        i, k, u = FILETIME(), FILETIME(), FILETIME()
        if not self.k.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u)):
            return None
        return tuple((f.hi << 32) | f.lo for f in (i, k, u))
    def sample(self):
        out = dict(cpu=None, mem=None, disk=None, up=None, bat=None, plugged=True)
        if not self.k:
            return out
        try:
            cur = self._times()
            if cur and self.prev:
                out["cpu"] = cpu_percent(self.prev, cur)
            self.prev = cur or self.prev
            m = MEMORYSTATUSEX()
            m.dwLength = ctypes.sizeof(m)                      # the call fails unless the size is filled in first
            if self.k.GlobalMemoryStatusEx(ctypes.byref(m)):
                out["mem"] = float(m.dwMemoryLoad)
            out["up"] = int(self.k.GetTickCount64() // 1000)
            st = SYSTEM_POWER_STATUS()
            if self.k.GetSystemPowerStatus(ctypes.byref(st)):
                out["bat"], out["plugged"] = battery(st)
        except Exception:
            pass
        try:
            d = shutil.disk_usage(self.drive)
            out["disk"] = 100.0 * d.used / d.total if d.total else None
        except OSError:
            pass
        return out

def fmt_up(secs):
    d, r = divmod(int(secs), 86400)
    return "%dD %02dH" % (d, r // 3600) if d else "%02dH %02dM" % (r // 3600, r % 3600 // 60)

class App:
    def __init__(self, persist=True, reader=None):
        self.persist = persist
        d = {"page": 0}
        self.s = load_settings(d) if persist else d
        self.s["page"] = 1 if self.s["page"] else 0
        self.reader = reader or Reader()
        self.lock = threading.Lock()
        self.last = dict(cpu=None, mem=None, disk=None, up=None, bat=None, plugged=True)
        self.hist = collections.deque(maxlen=HISTORY)
        self.hint_until = time.monotonic() + 8
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self): pass
    def tick(self):
        s = self.reader.sample()
        with self.lock:
            self.last = s
            if s["cpu"] is not None:
                self.hist.append(int(round(s["cpu"])))
    def _run(self):
        while True:
            self.tick()
            time.sleep(1.0)
    def on_key(self, key):
        if key == "F9":
            self.s["page"] ^= 1
            if self.persist:
                save_settings(self.s)
        self.hint_until = time.monotonic() + 5
    def snapshot(self):
        with self.lock:
            s, hist = dict(self.last), tuple(self.hist)
        pct = lambda v: None if v is None else int(round(v))
        return dict(page=self.s["page"], cpu=pct(s["cpu"]), mem=pct(s["mem"]), disk=pct(s["disk"]),
                    up="" if s["up"] is None else fmt_up(s["up"]), bat=s["bat"], plugged=s["plugged"], hist=hist,
                    drive=self.reader.drive[:2].upper(), hint=time.monotonic() < self.hint_until)

def attention(s):
    """Inside the carousel: come to the front when the CPU has been at 90 % or more for ten seconds."""
    h = s["hist"]
    return len(h) >= 10 and min(h[-10:]) >= 90

CPU_C, RAM_C, DISK_C = SYS_PINK, SYS_GREEN, SYS_CYAN

def load_col(v):
    return SYS_GREEN if v < 60 else SYS_ORANGE if v < 85 else SYS_RED

def dim(c):
    return tuple(v // 5 for v in c)

def history(cv, hist, y0, h):
    """The last minute of CPU load: one thin rounded bar per sample, newest on the right."""
    hist = hist[-HISTORY:]
    for i, v in enumerate(hist):
        x = R - 2 * (len(hist) - i) + 1
        ph = max(1, int(h * v / 100 + 0.5))
        cv.rect(x, y0 + h - ph, 1, ph, load_col(v))

def render(s):
    cv = Canvas()
    if s["page"] == 0:                                         # three rings and their numbers
        cx, cy = L + 28, 34
        rows = (("CPU", s["cpu"], CPU_C, 27), ("RAM", s["mem"], RAM_C, 20), (s["drive"], s["disk"], DISK_C, 13))
        for i, (name, v, col, r) in enumerate(rows):
            cv.ring(cx, cy, r, 5.5, dim(col))
            if v:
                cv.ring(cx, cy, r, 5.5, col, v / 100.0)
            y = 4 + i * 21
            draw_smooth(cv, name, L + 64, y, 7, col, 0.17)
            draw_smooth(cv, "--" if v is None else "%d%%" % v, L + 64, y + 9, 10, LABEL if v is not None else GRAY2, 0.16)
        if s["hint"]:
            draw_smooth(cv, "INS BIG CPU", L, 67, 7, LABEL2, 0.15)
        else:
            draw_smooth(cv, "UP " + (s["up"] or "--"), L, 67, 7, LABEL2, 0.15)
            if s["bat"] is not None:
                low = not s["plugged"] and s["bat"] <= 20
                rsmooth(cv, "%s %d%%" % ("AC" if s["plugged"] else "BAT", s["bat"]), R, 67, 7,
                        SYS_RED if low else LABEL2, 0.15)
        history(cv, s["hist"], 77, 9)
    else:                                                      # one big ring for the CPU
        header(cv, "CPU", CPU_C, "INS OVERVIEW" if s["hint"] else ("RAM --" if s["mem"] is None else "RAM %d%%" % s["mem"]))
        col = GRAY2 if s["cpu"] is None else load_col(s["cpu"])
        cv.ring(CX, 43, 27, 6, dim(col) if s["cpu"] is not None else GRAY5)
        if s["cpu"]:
            cv.ring(CX, 43, 27, 6, col, s["cpu"] / 100.0)
        t = "--" if s["cpu"] is None else str(s["cpu"])
        size = 20 if len(t) < 3 else 16
        csmooth(cv, t, 43 - size // 2, size, LABEL, 0.16)
        csmooth(cv, "%", 43 + size // 2 + 3, 7, LABEL2, 0.16)
        history(cv, s["hist"], 77, 9)
    return cv

class FakeReader:
    drive = "C:\\"
    def __init__(self, rows): self.rows = list(rows)
    def sample(self): return self.rows.pop(0) if len(self.rows) > 1 else self.rows[0]

def _demo(cpu, mem, disk, up, bat, plugged, wave):
    a = App(persist=False, reader=FakeReader([dict(cpu=float(c), mem=mem, disk=disk, up=up, bat=bat, plugged=plugged)
                                              for c in wave + [cpu]]))
    for _ in range(len(wave) + 1):
        a.tick()
    a.hint_until = 0
    return a

def previews():
    calm = [8 + (i * 7) % 13 + (22 if i % 17 == 9 else 0) for i in range(57)]
    busy = [min(100, 35 + (i * 11) % 40 + (30 if 20 < i < 44 else 0)) for i in range(57)]
    one = _demo(12, 43.0, 61.0, 277_400, None, True, calm).snapshot()
    b = _demo(93, 78.0, 61.0, 277_460, None, True, busy)
    b.s["page"] = 1
    two = b.snapshot()
    three = _demo(37, 58.0, 82.0, 15_300, 18, False, calm[20:] + busy[:20]).snapshot()
    return [("1_overview.png", one), ("2_cpu.png", two), ("3_laptop.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("structure sizes match Windows", (ctypes.sizeof(FILETIME), ctypes.sizeof(MEMORYSTATUSEX),
                                            ctypes.sizeof(SYSTEM_POWER_STATUS)), (8, 64, 12))
    check("field offsets", (MEMORYSTATUSEX.ullTotalPhys.offset, MEMORYSTATUSEX.ullAvailPhys.offset,
                            SYSTEM_POWER_STATUS.BatteryLifePercent.offset, SYSTEM_POWER_STATUS.BatteryLifeTime.offset),
          (8, 16, 2, 4))
    # 4 cores for 1 s = 40,000,000 ticks of 100 ns; 30,000,000 of them idle -> 25 % busy
    check("cpu share", cpu_percent((100, 500, 300), (100 + 30_000_000, 500 + 32_000_000, 300 + 8_000_000)), 25.0)
    check("no time passed", cpu_percent((1, 2, 3), (1, 2, 3)), None)
    check("never outside 0..100", cpu_percent((0, 0, 0), (50, 40, 0)), 0.0)
    st = SYSTEM_POWER_STATUS(1, 8, 87, 0, 0xFFFFFFFF, 0xFFFFFFFF)
    check("charging laptop", battery(st), (87, True))
    check("on battery", battery(SYSTEM_POWER_STATUS(0, 1, 42, 0, 5400, 0)), (42, False))
    check("desktop: no battery", battery(SYSTEM_POWER_STATUS(1, 128, 255, 0, 0, 0)), (None, True))
    check("unknown charge", battery(SYSTEM_POWER_STATUS(1, 0, 255, 0, 0, 0)), (None, True))
    check("uptime text", [fmt_up(s) for s in (59, 3 * 3600 + 5 * 60, 86400 * 3 + 4 * 3600 + 59)], ["00H 00M", "03H 05M", "3D 04H"])
    a = _demo(12, 43.0, 61.0, 277_400, None, True, [5.0, 99.6])
    s = a.snapshot()
    check("snapshot", (s["cpu"], s["mem"], s["disk"], s["up"], s["bat"], s["hist"], s["drive"]),
          (12, 43, 61, "3D 05H", None, (5, 100, 12), "C:"))
    a.on_key("F9")
    check("page", a.snapshot()["page"], 1)
    if os.name != "nt":                                       # away from Windows nothing is read and nothing breaks
        r = Reader()
        e = App(persist=False, reader=r)
        e.tick()
        es = e.snapshot()
        check("no readings away from Windows", (r.k, es["cpu"], es["mem"], es["up"], es["hist"]), (None, None, None, "", ()))
        render(es); render(dict(es, page=1))
    else:                                                     # on Windows: two real readings a moment apart
        r = Reader(); r.sample(); time.sleep(0.3); live = r.sample()
        check("live readings are in range", all(live[k] is not None and 0 <= live[k] <= 100 for k in ("cpu", "mem", "disk"))
              and live["up"] > 0, True)
    for _, sn in previews():
        render(sn)
    print("sysmon sim:", "ok" if ok else "FAILED")
    return ok
