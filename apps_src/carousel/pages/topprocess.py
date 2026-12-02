"""ROG AZOTH II top processes.

The four programs using the most processor time, or the most memory, right now: name, value and a small bar.
Processes of the same program (a browser's many) are added together. Processor use is measured over 2 seconds
as a share of all logical processors, so 100 % means the whole PC.
Keys (only these are swallowed, normal typing is untouched):
  F9 CPU / memory   F12 quit
The numbers come from Windows (kernel32 process list, GetProcessTimes, K32GetProcessMemoryInfo); system processes
that Windows does not let an ordinary program look at are left out. Nothing leaves this PC.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x78: "F9"}
REPEAT = ()
ROWS, EVERY_S = 4, 2.0
TH32CS_SNAPPROCESS, QUERY_LIMITED = 0x2, 0x1000              # PROCESS_QUERY_LIMITED_INFORMATION

# fixed-width types, so the layouts are the same wherever this file is checked (wchar_t is 4 bytes away from Windows)
U16, U32, I32, SIZE_T = ctypes.c_uint16, ctypes.c_uint32, ctypes.c_int32, ctypes.c_size_t
class FILETIME(ctypes.Structure):
    _fields_ = [("lo", U32), ("hi", U32)]
class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", U32), ("cntUsage", U32), ("th32ProcessID", U32), ("th32DefaultHeapID", SIZE_T),
                ("th32ModuleID", U32), ("cntThreads", U32), ("th32ParentProcessID", U32), ("pcPriClassBase", I32),
                ("dwFlags", U32), ("szExeFile", U16 * 260)]
class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb", U32), ("PageFaultCount", U32)] + [(n, SIZE_T) for n in (
        "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
        "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

def wstr(arr):
    """The text in a zero-ended array of UTF-16 units."""
    return bytes(arr).decode("utf-16-le", "replace").split("\0", 1)[0]

def _ft(f):
    return (f.hi << 32) | f.lo

class WinProcs:
    """The process list from Windows. read() gives {(pid, start time): (name, cpu time in 100 ns, memory bytes)}."""
    def __init__(self):
        self.k = self.meminfo = None
    def _load(self):
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        P, H = ctypes.POINTER, ctypes.c_void_p              # handles are pointer-sized: never leave them as int
        k.CreateToolhelp32Snapshot.argtypes = [U32, U32]
        k.CreateToolhelp32Snapshot.restype = H
        for f in (k.Process32FirstW, k.Process32NextW):
            f.argtypes = [H, P(PROCESSENTRY32W)]
            f.restype = ctypes.c_int
        k.OpenProcess.argtypes = [U32, ctypes.c_int, U32]
        k.OpenProcess.restype = H
        k.GetProcessTimes.argtypes = [H] + [P(FILETIME)] * 4
        k.GetProcessTimes.restype = ctypes.c_int
        k.CloseHandle.argtypes = [H]
        k.CloseHandle.restype = ctypes.c_int
        try:
            mem = k.K32GetProcessMemoryInfo                  # Windows 7 and later
        except AttributeError:
            mem = ctypes.WinDLL("psapi").GetProcessMemoryInfo
        mem.argtypes = [H, P(PROCESS_MEMORY_COUNTERS), U32]
        mem.restype = ctypes.c_int
        self.k, self.meminfo = k, mem
    def _one(self, pid):
        """(start time, cpu time, memory) of one process, or None when Windows does not let us look."""
        k = self.k
        h = k.OpenProcess(QUERY_LIMITED, 0, pid)
        if not h:
            return None
        try:
            made, gone, kern, user = FILETIME(), FILETIME(), FILETIME(), FILETIME()
            if not k.GetProcessTimes(h, ctypes.byref(made), ctypes.byref(gone), ctypes.byref(kern), ctypes.byref(user)):
                return None
            pm = PROCESS_MEMORY_COUNTERS()
            pm.cb = ctypes.sizeof(pm)
            mem = int(pm.WorkingSetSize) if self.meminfo(h, ctypes.byref(pm), pm.cb) else 0
            return _ft(made), _ft(kern) + _ft(user), mem
        finally:
            k.CloseHandle(h)
    def read(self):
        if self.k is None:
            self._load()
        k = self.k
        snap = k.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == ctypes.c_void_p(-1).value:    # INVALID_HANDLE_VALUE
            return None
        out = {}
        try:
            e = PROCESSENTRY32W()
            e.dwSize = ctypes.sizeof(e)                      # the call fails unless the size is filled in first
            more = k.Process32FirstW(snap, ctypes.byref(e))
            while more:
                pid = int(e.th32ProcessID)
                if pid:                                      # 0 is the idle "process"
                    try:
                        one = self._one(pid)
                    except Exception:
                        one = None
                    if one:
                        out[(pid, one[0])] = (wstr(e.szExeFile), one[1], one[2])
                more = k.Process32NextW(snap, ctypes.byref(e))
        finally:
            k.CloseHandle(snap)
        return out

def parse_stat(text, tick=100, page=4096):
    """One /proc/<pid>/stat -> (name, start time, cpu time in 100 ns, memory bytes). The name may hold spaces and
    brackets, so the numbers are taken from behind the last ')'."""
    a, b = text.index("("), text.rindex(")")
    f = text[b + 1:].split()                                 # f[0] is field 3 (state)
    cpu = (int(f[11]) + int(f[12])) * 10_000_000 // tick     # utime + stime, fields 14 and 15
    return text[a + 1:b], int(f[19]), cpu, int(f[21]) * page  # start time is field 22, resident pages field 24

def proc_read(root="/proc"):
    """The process list from /proc (checks away from Windows)."""
    try:
        tick, page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, ValueError, OSError):
        tick, page = 100, 4096
    out = {}
    for d in os.listdir(root):
        if d.isdigit():
            try:
                with open(os.path.join(root, d, "stat"), encoding="utf-8", errors="replace") as f:
                    name, made, cpu, mem = parse_stat(f.read(), tick, page)
                out[(int(d), made)] = (name, cpu, mem)
            except (OSError, ValueError, IndexError):        # the process ended while we were reading
                pass
    return out

class Reader:
    def __init__(self):
        self.win = None
    def read(self):
        try:
            if os.name == "nt":
                if self.win is None:
                    self.win = WinProcs()
                return self.win.read()
            return proc_read()
        except Exception:
            return None

def clean_name(exe):
    """A process name as this screen can draw it: without .EXE, upper case, unknown letters dropped."""
    s = str(exe or "").upper()
    if s.endswith(".EXE"):
        s = s[:-4]
    s = "".join(ch for ch in s if ch in GLYPHS).strip()
    return s or "?"

def usage(prev, cur, dt, ncpu):
    """Two process lists dt seconds apart -> [dict(name, cpu, mem, n)], one per program name.
    cpu is the share of all `ncpu` processors in per cent; a process that was not in the first list (or whose
    number was reused: the start time differs, so the key does) has no measured share yet."""
    span = dt * 10_000_000.0 * max(1, ncpu)
    out = {}
    for key, (name, cpu, mem) in cur.items():
        name = clean_name(name)
        row = out.setdefault(name, dict(name=name, cpu=0.0, mem=0, n=0))
        if prev is not None and key in prev and span > 0:
            row["cpu"] += max(0.0, 100.0 * (cpu - prev[key][1]) / span)
        row["mem"] += mem
        row["n"] += 1
    for row in out.values():
        row["cpu"] = min(100.0, row["cpu"])
    return list(out.values())

def top(rows, by, n=ROWS):
    """The n rows with the most `by` ("cpu" or "mem"); equal values in name order so the list does not jump."""
    return sorted(rows, key=lambda r: (-r[by], r["name"]))[:n]

def fmt_cpu(tenths):
    return "%d.%d%%" % (tenths // 10, tenths % 10) if tenths < 100 else "%d%%" % int(tenths / 10.0 + 0.5)

def fmt_mem(n):
    mb = n / 1024.0 ** 2
    if mb < 999.5:
        return "%d MB" % int(mb + 0.5)
    return ("%.2f GB" if mb < 10235 else "%.1f GB") % (mb / 1024.0)

class App:
    def __init__(self, persist=True, reader=None, mono=time.monotonic, ncpu=None):
        self.persist, self.mono = persist, mono
        d = {"mem": 0}
        self.s = load_settings(d) if persist else d
        self.s["mem"] = 1 if self.s["mem"] else 0
        self.reader = reader or Reader().read
        self.ncpu = ncpu or os.cpu_count() or 1
        self.lock, self.quit = threading.Lock(), threading.Event()
        self.prev, self.prev_t = None, 0.0
        self.rows, self.state = [], "wait"                   # wait -> ok / failed
        self.cpu_known = False                               # shares need two readings
        self.hint_until = mono() + 8
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self):
        self.quit.set()
    def _run(self):
        while not self.quit.is_set():
            try:
                self.tick()
            except Exception:
                pass
            self.quit.wait(EVERY_S)
    def tick(self):
        cur, t = self.reader(), self.mono()
        with self.lock:
            if cur is None:
                self.prev, self.rows, self.state = None, [], "failed"
                return
            self.rows = usage(self.prev, cur, t - self.prev_t, self.ncpu)
            self.cpu_known = self.prev is not None
            self.prev, self.prev_t, self.state = cur, t, "ok"
    def on_key(self, key):
        if key == "F9":
            self.s["mem"] ^= 1
            if self.persist:
                save_settings(self.s)
        self.hint_until = self.mono() + 5
    def snapshot(self):
        with self.lock:
            rows, state = list(self.rows), self.state
            known = state == "ok" and self.cpu_known
        mem = self.s["mem"]
        if mem:
            best = top(rows, "mem")
            out = [(r["name"], fmt_mem(r["mem"]), r["mem"] >> 20) for r in best]
        else:
            best = top(rows, "cpu") if known else []
            out = [(r["name"], fmt_cpu(int(r["cpu"] * 10 + 0.5)), int(r["cpu"] * 10 + 0.5)) for r in best]
        return dict(mem=mem, state=state if mem or known or state != "ok" else "wait", rows=out,
                    total=min(100, int(sum(r["cpu"] for r in rows) + 0.5)) if known else None,
                    procs=sum(r["n"] for r in rows), hint=self.mono() < self.hint_until)

CPU_C, MEM_C = SYS_PINK, SYS_GREEN

def short(text, room, size, weight):
    while text and smooth_width(text, size, weight) > room:
        text = text[:-1]
    return text

def render(s):
    cv = Canvas()
    col = MEM_C if s["mem"] else CPU_C
    right = "%d PROCS" % s["procs"] if s["mem"] else "" if s["total"] is None else "ALL %d%%" % s["total"]
    header(cv, "TOP RAM" if s["mem"] else "TOP CPU", col, right if s["state"] == "ok" else "")
    if s["state"] != "ok" or not s["rows"]:
        csmooth(cv, "--", 30, 18, GRAY2, 0.17)
        footer(cv, "MEASURING" if s["state"] == "wait" else "CANNOT READ PROCESSES" if s["state"] == "failed" else "NOTHING")
        return cv
    scale = float(max([1 if s["mem"] else 50] + [r[2] for r in s["rows"]]))   # CPU: a full bar is 5 % at least
    for i, (name, value, amount) in enumerate(s["rows"]):
        y = 14 + i * 15
        w = smooth_width(value, 8, 0.16)
        draw_smooth(cv, short(name, R - L - w - 6, 8, 0.15), L, y, 8, LABEL, 0.15)
        rsmooth(cv, value, R, y, 8, col, 0.16)
        bar(cv, L, y + 10, R - L + 1, 3, amount / scale, col)
    if s["hint"]:
        footer(cv, ins_label("F9") + (" CPU" if s["mem"] else " MEMORY"))
    return cv

MB = 1024 ** 2
SAMPLE = (("chrome.exe", 61, 2890), ("Code.exe", 143, 1630), ("MsMpEng.exe", 12, 412), ("explorer.exe", 4, 268),
          ("Discord.exe", 21, 540), ("steamwebhelper.exe", 9, 730), ("python.exe", 2, 96), ("dwm.exe", 31, 180))

def _demo(procs, mem=0, ncpu=8, dt=2.0):
    """An app that has read `procs` (name, cpu use in per mille of the whole PC, memory in MB) twice, dt apart."""
    clock = [50.0]
    first = {(i + 100, 5): (name, 0, m * MB) for i, (name, c, m) in enumerate(procs)}
    second = {(i + 100, 5): (name, int(c / 1000.0 * dt * ncpu * 10_000_000), m * MB) for i, (name, c, m) in enumerate(procs)}
    feed = [first, second]
    a = App(persist=False, reader=lambda: feed.pop(0), mono=lambda: clock[0], ncpu=ncpu)
    a.tick()
    clock[0] += dt
    a.tick()
    a.s["mem"] = mem
    a.hint_until = 0
    return a

def previews():
    busy = (("ffmpeg.exe", 612, 890), ("chrome.exe", 148, 3410), ("obs64.exe", 97, 1210), ("System Idle", 0, 0),
            ("RuntimeBroker.exe", 14, 77), ("AudioDG.exe", 31, 44))
    return [("1_cpu.png", _demo(SAMPLE).snapshot()), ("2_memory.png", _demo(SAMPLE, mem=1).snapshot()),
            ("3_busy.png", _demo(busy).snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        check("64-bit layouts", (ctypes.sizeof(PROCESSENTRY32W), PROCESSENTRY32W.th32DefaultHeapID.offset,
                                 PROCESSENTRY32W.szExeFile.offset, ctypes.sizeof(PROCESS_MEMORY_COUNTERS),
                                 PROCESS_MEMORY_COUNTERS.WorkingSetSize.offset), (568, 16, 44, 72, 16))
    else:
        check("32-bit layouts", (ctypes.sizeof(PROCESSENTRY32W), PROCESSENTRY32W.szExeFile.offset,
                                 ctypes.sizeof(PROCESS_MEMORY_COUNTERS)), (556, 36, 40))
    e = PROCESSENTRY32W()
    for i, ch in enumerate("Code.exe"):
        e.szExeFile[i] = ord(ch)
    check("name from the entry", wstr(e.szExeFile), "Code.exe")
    check("names", [clean_name(v) for v in ("chrome.exe", "Code.EXE", "my app.exe", "記事本.exe", "", "a_b-1")],
          ["CHROME", "CODE", "MY APP", "?", "?", "A_B-1"])
    # 8 processors, 2 seconds: 16 s of processor time in all. 4 s used -> 25 %.
    prev = {(1, 9): ("a.exe", 1000, 50 * MB), (2, 9): ("b.exe", 0, 10 * MB), (3, 9): ("b.exe", 500, 20 * MB),
            (7, 1): ("old.exe", 99 * 10 ** 9, MB)}
    cur = {(1, 9): ("a.exe", 1000 + 40_000_000, 60 * MB), (2, 9): ("b.exe", 8_000_000, 10 * MB),
           (3, 9): ("b.exe", 500 + 8_000_000, 20 * MB), (7, 2): ("new.exe", 5, 3 * MB), (8, 3): ("idle.exe", 0, 900 * MB)}
    rows = {r["name"]: r for r in usage(prev, cur, 2.0, 8)}
    check("cpu share", (rows["A"]["cpu"], rows["B"]["cpu"], rows["B"]["mem"], rows["B"]["n"]), (25.0, 10.0, 30 * MB, 2))
    check("reused process number is a new process", rows["NEW"]["cpu"], 0.0)
    check("first reading: no shares", [r["cpu"] for r in usage(None, cur, 0.0, 8)], [0.0] * 4)
    check("time going backwards counts as nothing",
          usage({(1, 9): ("a", 500, 0)}, {(1, 9): ("a", 100, 0)}, 2.0, 1)[0]["cpu"], 0.0)
    check("never above 100", usage({(1, 9): ("a", 0, 0)}, {(1, 9): ("a", 10 ** 9, 0)}, 1.0, 1)[0]["cpu"], 100.0)
    check("top by cpu", [r["name"] for r in top(list(rows.values()), "cpu", 3)], ["A", "B", "IDLE"])
    check("top by memory", [r["name"] for r in top(list(rows.values()), "mem", 2)], ["IDLE", "A"])
    check("cpu text", [fmt_cpu(v) for v in (0, 4, 99, 100, 254, 255, 1000)],
          ["0.0%", "0.4%", "9.9%", "10%", "25%", "26%", "100%"])
    check("memory text", [fmt_mem(v) for v in (0, 412 * MB, 999 * MB, 1024 * MB, 2890 * MB, 20000 * MB)],
          ["0 MB", "412 MB", "999 MB", "1.00 GB", "2.82 GB", "19.5 GB"])
    stat = "4242 (Web Content (x) 1) S 1 4242 4242 0 -1 4194560 100 0 0 0 250 50 0 0 20 0 9 0 777 1000000 2048 184467 1 1 0"
    check("/proc stat", parse_stat(stat, 100, 4096), ("Web Content (x) 1", 777, 300 * 100_000, 2048 * 4096))
    a = App(persist=False, reader=lambda: None, mono=lambda: 0.0, ncpu=8)
    check("before the first reading", a.snapshot()["state"], "wait")
    render(a.snapshot())
    a.tick()
    check("reading failed", (a.snapshot()["state"], a.snapshot()["rows"]), ("failed", []))
    render(a.snapshot())
    a = _demo(SAMPLE)
    s = a.snapshot()
    check("cpu page", (s["state"], s["rows"], s["total"], s["procs"]),
          ("ok", [("CODE", "14%", 143), ("CHROME", "6.1%", 61), ("DWM", "3.1%", 31), ("DISCORD", "2.1%", 21)], 28, 8))
    render(s)
    a.on_key("F9")
    s = a.snapshot()
    check("F9: memory page", (s["mem"], [r[:2] for r in s["rows"]], s["hint"]),
          (1, [("CHROME", "2.82 GB"), ("CODE", "1.59 GB"), ("STEAMWEBHELPER", "730 MB"), ("DISCORD", "540 MB")], True))
    render(s)
    a.on_key("F9")
    check("F9 back", a.snapshot()["mem"], 0)
    one = [{(1, 1): ("only.exe", 0, MB)}]
    b = App(persist=False, reader=lambda: one[0], mono=lambda: 0.0, ncpu=4)
    b.tick()
    check("one reading: cpu still being measured, memory known", (b.snapshot()["state"], b.snapshot()["rows"]), ("wait", []))
    b.s["mem"] = 1
    check("memory after one reading", b.snapshot()["rows"], [("ONLY", "1 MB", 1)])
    render(b.snapshot())
    live = Reader().read()                                    # the real list of this machine, whatever it is
    check("live read", live is None or (isinstance(live, dict) and all(len(v) == 3 for v in live.values())), True)
    if os.name != "nt":
        check("/proc gives this process", any(k[0] == os.getpid() for k in live or {}), True)
    for _, sn in previews():
        render(sn)
    print("topprocess sim:", "ok" if ok else "FAILED")
    return ok
