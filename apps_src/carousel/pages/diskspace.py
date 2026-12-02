"""ROG AZOTH II disk space.

Every fixed drive of this PC as a bar: its letter, how full it is and how much is free. A bar turns orange from
75 % and red from 90 %. With one or two drives the rows are large and also show the size; more than four drives
are spread over pages. Read again every 30 seconds.
Keys (only these are swallowed, normal typing is untouched):
  F9 next page (when there are more than four drives)   F12 quit
The numbers come from Windows (kernel32 GetLogicalDrives, GetDriveTypeW, GetDiskFreeSpaceExW); network, removable
and optical drives are left out. Nothing leaves this PC.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: shutil
KEYS = {0x78: "F9"}
REPEAT = ()
PER_PAGE, EVERY_S = 4, 30.0
DRIVE_FIXED = 3
U32, U64 = ctypes.c_uint32, ctypes.c_uint64

def win_drives():
    """[(name, total bytes, free bytes)] of the fixed drives, in letter order."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetLogicalDrives.argtypes = []
    k.GetLogicalDrives.restype = U32
    k.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
    k.GetDriveTypeW.restype = U32
    k.GetDiskFreeSpaceExW.argtypes = [ctypes.c_wchar_p] + [ctypes.POINTER(U64)] * 3
    k.GetDiskFreeSpaceExW.restype = ctypes.c_int
    out, mask = [], k.GetLogicalDrives()
    for i in range(26):
        if mask >> i & 1:
            root = chr(65 + i) + ":\\"
            try:
                if k.GetDriveTypeW(root) != DRIVE_FIXED:
                    continue
                avail, total, free = U64(), U64(), U64()
                if k.GetDiskFreeSpaceExW(root, ctypes.byref(avail), ctypes.byref(total), ctypes.byref(free)) and total.value:
                    out.append((root[:2], int(total.value), int(free.value)))
            except Exception:                                # one drive that cannot be read does not hide the others
                pass
    return out

def read_drives():
    """The drives of this machine, or None when they cannot be read. Away from Windows: the root file system."""
    try:
        if os.name == "nt":
            return win_drives()
        d = shutil.disk_usage("/")
        return [("/", int(d.total), int(d.free))] if d.total else []
    except Exception:
        return None

def fmt_size(n):
    """Bytes in a few characters: 512 MB, 8.4 GB, 128 GB, 1.8 TB."""
    gb = n / 1024.0 ** 3
    if gb < 0.9995:
        return "%d MB" % int(n / 1024.0 ** 2 + 0.5)
    if gb < 999.5:
        return ("%.1f GB" if gb < 9.95 else "%.0f GB") % gb
    return ("%.2f TB" if gb < 10235 else "%.1f TB") % (gb / 1024.0)

def fmt_short(n):
    """Bytes in four characters for the compact rows: 512M, 8.4G, 128G, 2.2T."""
    gb = n / 1024.0 ** 3
    if gb < 0.9995:
        return "%dM" % int(n / 1024.0 ** 2 + 0.5)
    if gb < 999.5:
        return ("%.1fG" if gb < 9.95 else "%.0fG") % gb
    return ("%.1fT" if gb < 10235 else "%.0fT") % (gb / 1024.0)

def used_pct(total, free):
    return max(0, min(100, int(round(100.0 * (total - free) / total)))) if total > 0 else 0

def fill_colour(pct):
    return SYS_RED if pct >= 90 else SYS_ORANGE if pct >= 75 else SYS_TEAL

def pages_of(n):
    return max(1, (n + PER_PAGE - 1) // PER_PAGE)

class App:
    def __init__(self, persist=True, reader=read_drives, mono=time.monotonic):
        self.persist, self.reader, self.mono = persist, reader, mono
        self.lock, self.quit = threading.Lock(), threading.Event()
        self.drives, self.read_once = None, False
        self.page = 0
        self.hint_until = mono() + 8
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
            d = self.reader()
        except Exception:
            d = None
        with self.lock:
            self.drives, self.read_once = d, True
    def on_key(self, key):
        with self.lock:
            n = pages_of(len(self.drives or []))
            if key == "F9":
                self.page = (self.page + 1) % n
        self.hint_until = self.mono() + 5
    def snapshot(self):
        with self.lock:
            drives, done = self.drives, self.read_once
            n = pages_of(len(drives or []))
            self.page = page = min(self.page, n - 1)         # a drive may have gone away
        rows = [dict(name=name.upper(), pct=used_pct(total, free), free=fmt_size(free), size=fmt_size(total),
                     short=fmt_short(free))
                for name, total, free in drives or []]
        return dict(wait=not done, failed=done and drives is None, count=len(rows), page=page, pages=n,
                    rows=rows[page * PER_PAGE:(page + 1) * PER_PAGE],
                    free=fmt_size(sum(d[2] for d in drives or [])), size=fmt_size(sum(d[1] for d in drives or [])),
                    hint=self.mono() < self.hint_until)

ACCENT = SYS_TEAL

def render(s):
    cv = Canvas()
    header(cv, "DISKS", ACCENT, "%d/%d" % (s["page"] + 1, s["pages"]) if s["pages"] > 1 else "")
    if s["wait"] or not s["rows"]:
        csmooth(cv, "--", 30, 18, GRAY2, 0.17)
        footer(cv, "READING" if s["wait"] else "NO DRIVES FOUND" if not s["failed"] else "CANNOT READ DRIVES")
        return cv
    if s["count"] == 1:                                      # one drive: the whole page
        d = s["rows"][0]
        col = fill_colour(d["pct"])
        draw_smooth(cv, d["name"], L, 20, 14, LABEL, 0.17)
        rsmooth(cv, "%d%%" % d["pct"], R, 14, 22, col, 0.17)
        bar(cv, L, 42, R - L + 1, 8, d["pct"] / 100.0, col)
        csmooth(cv, d["free"] + " FREE", 55, 9, LABEL, 0.16)
        csmooth(cv, "OF " + d["size"], 68, 7, LABEL2, 0.15)
    elif s["count"] == 2:                                    # large rows: name and percentage, bar, free of size
        for i, d in enumerate(s["rows"]):
            y = 14 + i * 32
            col = fill_colour(d["pct"])
            draw_smooth(cv, d["name"], L, y, 11, LABEL, 0.17)
            rsmooth(cv, "%d%%" % d["pct"], R, y, 11, col, 0.17)
            bar(cv, L, y + 13, R - L + 1, 6, d["pct"] / 100.0, col)
            csmooth(cv, "%s FREE OF %s" % (d["free"], d["size"]), y + 21, 7, LABEL2, 0.15)
    else:                                                    # compact rows: name, bar, percentage, free space
        for i, d in enumerate(s["rows"]):
            y = 14 + i * 15
            col = fill_colour(d["pct"])
            draw_smooth(cv, d["name"], L, y, 9, LABEL, 0.17)
            bar(cv, L + 17, y + 2, 34, 6, d["pct"] / 100.0, col)
            rsmooth(cv, "%d%%" % d["pct"], 101, y + 1, 8, col, 0.16)
            rsmooth(cv, d["short"], R, y + 1, 8, LABEL2, 0.14)
    if s["hint"] and s["pages"] > 1:
        footer(cv, ins_label("F9") + " NEXT PAGE")
    elif s["count"] > 2:
        footer(cv, "%s FREE OF %s" % (s["free"], s["size"]))
    return cv

GB = 1024 ** 3

def _demo(drives, page=0):
    a = App(persist=False, reader=lambda: drives, mono=lambda: 100.0)
    a.tick()
    a.page = page
    return a

def previews():
    one = [("C:", 476 * GB, 163 * GB)]
    four = [("C:", 476 * GB, 41 * GB), ("D:", 1863 * GB, 912 * GB), ("E:", 3726 * GB, 2210 * GB), ("F:", 931 * GB, 122 * GB)]
    two = [("C:", 237 * GB, 14 * GB), ("D:", 931 * GB, 208 * GB)]
    return [("1_one.png", _demo(one).snapshot()), ("2_four.png", _demo(four).snapshot()), ("3_two.png", _demo(two).snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("sizes", [fmt_size(v) for v in (0, 512 * 1024 ** 2, int(0.9999 * GB), GB, int(8.44 * GB), 128 * GB, 999 * GB,
                                          1000 * GB, 1863 * GB, 12000 * GB)],
          ["0 MB", "512 MB", "1.0 GB", "1.0 GB", "8.4 GB", "128 GB", "999 GB", "0.98 TB", "1.82 TB", "11.7 TB"])
    check("short sizes", [fmt_short(v) for v in (300 * 1024 ** 2, int(8.44 * GB), 128 * GB, 2210 * GB, 12000 * GB)],
          ["300M", "8.4G", "128G", "2.2T", "12T"])
    check("used", [used_pct(t, f) for t, f in ((100, 25), (100, 0), (100, 100), (0, 0), (100, 150), (1000, 4))],
          [75, 100, 0, 0, 0, 100])
    check("colours", [fill_colour(v) for v in (0, 74, 75, 89, 90, 100)],
          [SYS_TEAL, SYS_TEAL, SYS_ORANGE, SYS_ORANGE, SYS_RED, SYS_RED])
    check("pages", [pages_of(n) for n in (0, 1, 4, 5, 8, 9)], [1, 1, 1, 2, 2, 3])
    a = App(persist=False, reader=lambda: None, mono=lambda: 0.0)
    s = a.snapshot()
    check("before the first reading", (s["wait"], s["rows"]), (True, []))
    render(s)
    a.tick()
    s = a.snapshot()
    check("reading failed", (s["wait"], s["failed"], s["count"]), (False, True, 0))
    render(s)
    six = [(chr(67 + i) + ":", 100 * GB, (10 + 15 * i) * GB) for i in range(6)]
    a = _demo(six)
    s = a.snapshot()
    check("six drives: first page", (s["count"], s["pages"], s["page"], [d["name"] for d in s["rows"]], s["rows"][0]["pct"],
                                     s["rows"][0]["free"], s["free"], s["size"]),
          (6, 2, 0, ["C:", "D:", "E:", "F:"], 90, "10 GB", "285 GB", "600 GB"))
    render(s)
    a.on_key("F9")
    s = a.snapshot()
    check("F9: second page", (s["page"], [d["name"] for d in s["rows"]]), (1, ["G:", "H:"]))
    render(s)
    a.reader = lambda: six[:3]                               # two drives unplugged while page 2 is shown
    a.tick()
    check("page follows the drives", (a.snapshot()["page"], len(a.snapshot()["rows"])), (0, 3))
    a.on_key("F9")
    check("F9 with one page stays", a.snapshot()["page"], 0)
    def boom():
        raise OSError("gone")
    a.reader = boom
    a.tick()
    check("a reader that raises is a failed reading", a.snapshot()["failed"], True)
    e = App(persist=False, reader=lambda: [], mono=lambda: 0.0)
    e.tick()
    render(e.snapshot())
    live = read_drives()
    if os.name != "nt":
        check("root file system away from Windows", live is not None and len(live) == 1 and live[0][0] == "/"
              and live[0][1] >= live[0][2] >= 0, True)
    else:
        check("fixed drives on Windows", bool(live) and all(t >= f >= 0 and len(n) == 2 for n, t, f in live), True)
    for _, sn in previews():
        render(sn)
    print("diskspace sim:", "ok" if ok else "FAILED")
    return ok
