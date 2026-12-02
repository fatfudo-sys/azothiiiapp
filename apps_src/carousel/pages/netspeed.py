"""ROG AZOTH II network speed.

How fast this PC is downloading and uploading right now, in large print, with a one-minute chart of both and the
amount moved since the page started. The byte counters of the real network adapters are read once a second.
Keys (only these are swallowed, normal typing is untouched):
  F9 bytes (KB/S, MB/S) / bits (KBPS, MBPS)   F10 reset the totals   F12 quit
The counters come from Windows (iphlpapi GetIfTable2); nothing is installed and nothing leaves this PC.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: collections
KEYS = {0x78: "F9", 0x79: "F10"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+BACKSPACE": "F10"}
HISTORY = 60                                             # one sample a second
IF_LOOPBACK, IF_TUNNEL, OPER_UP = 24, 131, 1             # MIB_IF_ROW2.Type and .OperStatus values
FLAG_HARDWARE, FLAG_FILTER = 1, 2                        # bits of InterfaceAndOperStatusFlags

# fixed-width types, so the layout is the same wherever this file is checked (wchar_t is 4 bytes away from Windows)
U8, U16, U32, U64 = ctypes.c_uint8, ctypes.c_uint16, ctypes.c_uint32, ctypes.c_uint64
class MIB_IF_ROW2(ctypes.Structure):
    _fields_ = [("InterfaceLuid", U64), ("InterfaceIndex", U32), ("InterfaceGuid", U8 * 16), ("Alias", U16 * 257),
                ("Description", U16 * 257), ("PhysicalAddressLength", U32), ("PhysicalAddress", U8 * 32),
                ("PermanentPhysicalAddress", U8 * 32), ("Mtu", U32), ("Type", U32), ("TunnelType", U32),
                ("MediaType", U32), ("PhysicalMediumType", U32), ("AccessType", U32), ("DirectionType", U32),
                ("Flags", U8), ("OperStatus", U32), ("AdminStatus", U32), ("MediaConnectState", U32),
                ("NetworkGuid", U8 * 16), ("ConnectionType", U32), ("TransmitLinkSpeed", U64),
                ("ReceiveLinkSpeed", U64)] + [(n, U64) for n in (
                    "InOctets", "InUcastPkts", "InNUcastPkts", "InDiscards", "InErrors", "InUnknownProtos",
                    "InUcastOctets", "InMulticastOctets", "InBroadcastOctets", "OutOctets", "OutUcastPkts",
                    "OutNUcastPkts", "OutDiscards", "OutErrors", "OutUcastOctets", "OutMulticastOctets",
                    "OutBroadcastOctets", "OutQLen")]

def pick(rows):
    """Rows of (id, type, oper status, flags, bytes in, bytes out) -> {id: (in, out)} of the adapters that count.
    Windows lists every filter layer of an adapter as its own row with the same counters: only real hardware that
    is up is kept (anything up that is not a filter, loopback or tunnel when no row says it is hardware)."""
    live = [r for r in rows if r[1] not in (IF_LOOPBACK, IF_TUNNEL) and r[2] == OPER_UP and not r[3] & FLAG_FILTER]
    hard = [r for r in live if r[3] & FLAG_HARDWARE]
    return {r[0]: (r[4], r[5]) for r in hard or live}

def parse_proc(text):
    """/proc/net/dev -> {interface: (bytes in, bytes out)} without the loopback."""
    out = {}
    for line in text.splitlines()[2:]:
        name, _, rest = line.partition(":")
        f = rest.split()
        if name.strip() and name.strip() != "lo" and len(f) >= 9:
            out[name.strip()] = (int(f[0]), int(f[8]))
    return out

class Counters:
    """Reads the byte counters. read() gives {adapter: (in, out)}, or None when they cannot be read."""
    def __init__(self):
        self.dll = None
    def _windows(self):
        if self.dll is None:
            d = ctypes.WinDLL("iphlpapi")
            d.GetIfTable2.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
            d.GetIfTable2.restype = U32
            d.FreeMibTable.argtypes = [ctypes.c_void_p]
            d.FreeMibTable.restype = None
            self.dll = d
        p = ctypes.c_void_p()
        if self.dll.GetIfTable2(ctypes.byref(p)) != 0 or not p.value:
            return None
        try:                                             # MIB_IF_TABLE2: ULONG NumEntries, then the rows at offset 8
            n = min(U32.from_address(p.value).value, 4096)
            rows = (MIB_IF_ROW2 * n).from_address(p.value + 8)
            return pick([(r.InterfaceLuid, r.Type, r.OperStatus, r.Flags, r.InOctets, r.OutOctets) for r in rows])
        finally:
            self.dll.FreeMibTable(p)
    def read(self):
        try:
            if os.name == "nt":
                return self._windows()
            with open("/proc/net/dev", encoding="ascii", errors="replace") as f:
                return parse_proc(f.read())
        except Exception:
            return None

def deltas(prev, cur):
    """Bytes (in, out) moved between two readings. Only adapters present in both count, so one that appears with
    days of traffic on its counter is not taken for a burst; a counter that went backwards counts as nothing."""
    rx = tx = 0
    for k, (r, t) in cur.items():
        if k in prev:
            rx += max(0, r - prev[k][0])
            tx += max(0, t - prev[k][1])
    return rx, tx

def fmt_rate(bps, bits):
    """(number, unit) for a rate in bytes per second: KB/S, MB/S, GB/S (1024) or KBPS, MBPS, GBPS (1000)."""
    units = ("KBPS", "MBPS", "GBPS") if bits else ("KB/S", "MB/S", "GB/S")
    if bps is None:
        return "--", units[1]
    v, step, i = (bps * 8 / 1000.0, 1000.0, 0) if bits else (bps / 1024.0, 1024.0, 0)
    while v >= 999.5 and i < 2:
        v, i = v / step, i + 1
    if i == 0:
        return "%d" % int(v + 0.5), units[0]
    return ("%.2f" if v < 9.995 else "%.1f" if v < 99.95 else "%.0f") % v, units[i]

def fmt_total(n):
    """An amount of bytes in a few characters: 0 KB, 512 KB, 12.3 MB, 340 MB, 1.23 GB, 2.1 TB."""
    v, i = n / 1024.0, 0
    while v >= 999.5 and i < 3:
        v, i = v / 1024.0, i + 1
    if i == 0:
        return "%d KB" % int(v + 0.5)
    return ("%.2f" if v < 9.995 else "%.1f" if v < 99.95 else "%.0f") % v + (" MB", " GB", " TB")[i - 1]

class App:
    def __init__(self, persist=True, reader=None, mono=time.monotonic):
        self.persist, self.mono = persist, mono
        d = {"bits": 0}
        self.s = load_settings(d) if persist else d
        self.s["bits"] = 1 if self.s["bits"] else 0
        self.reader = reader or Counters().read
        self.lock, self.quit = threading.Lock(), threading.Event()
        self.prev, self.prev_t = None, 0.0
        self.down = self.up = None
        self.total = [0, 0]
        self.hist = collections.deque(maxlen=HISTORY)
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
            self.quit.wait(1.0)
    def tick(self):
        cur, t = self.reader(), self.mono()
        with self.lock:
            if cur is None:
                self.prev, self.down, self.up = None, None, None
                return
            if self.prev is not None and t > self.prev_t:
                rx, tx = deltas(self.prev, cur)
                dt = t - self.prev_t
                self.down, self.up = rx / dt, tx / dt
                self.total[0] += rx
                self.total[1] += tx
                self.hist.append((int(self.down), int(self.up)))
            self.prev, self.prev_t = cur, t
    def on_key(self, key):
        if key == "F9":
            self.s["bits"] ^= 1
            if self.persist:
                save_settings(self.s)
        elif key == "F10":
            with self.lock:
                self.total = [0, 0]
        self.hint_until = self.mono() + 5
    def snapshot(self):
        with self.lock:
            down, up, hist, total = self.down, self.up, tuple(self.hist), tuple(self.total)
        return dict(bits=self.s["bits"], down=None if down is None else int(down), up=None if up is None else int(up),
                    hist=hist, total=(fmt_total(total[0]), fmt_total(total[1])), hint=self.mono() < self.hint_until)

ACCENT, DOWN_C, UP_C = SYS_CYAN, SYS_CYAN, SYS_ORANGE
CHART_Y, CHART_H, FLOOR = 51, 22, 20 * 1024              # the chart never zooms in further than 20 KB/s full height

def arrow(cv, x, y, down, colour):
    """A round arrow 9 pixels wide and 13 high."""
    tip, tail = (y + 12, y) if down else (y, y + 12)
    k = -4 if down else 4
    cv.polyline([(x, tail + 1 if down else tail), (x, tip)], 2.0, colour)
    cv.polyline([(x - 4, tip + k), (x, tip), (x + 4, tip + k)], 2.0, colour)

def rate_row(cv, y, name, bps, bits, down, colour):
    num, unit = fmt_rate(bps, bits)
    arrow(cv, L + 5, y + 1, down, colour if bps is not None else GRAY3)
    rsmooth(cv, num, 97, y, 15, LABEL if bps is not None else GRAY2, 0.17)
    draw_smooth(cv, name, 102, y, 7, colour, 0.17)
    draw_smooth(cv, unit, 102, y + 9, 7, LABEL2, 0.15)

def chart(cv, hist):
    """Both rates over the last minute as two lines on one scale, the newest on the right."""
    hist = hist[-HISTORY:]
    if len(hist) < 2:
        return
    top = float(max(FLOOR, max(max(d, u) for d, u in hist)))
    step = (R - L) / float(HISTORY - 1)
    for k, colour in ((1, UP_C), (0, DOWN_C)):
        pts = [(R - (len(hist) - 1 - i) * step + 0.5, CHART_Y + CHART_H - 1 - (CHART_H - 2) * v[k] / top)
               for i, v in enumerate(hist)]
        cv.polyline(pts, 1.3, colour)

def render(s):
    cv = Canvas()
    header(cv, "NET SPEED", ACCENT, "" if s["down"] is not None or s["hist"] else "NO DATA")
    rate_row(cv, 14, "DOWN", s["down"], s["bits"], True, DOWN_C)
    rate_row(cv, 32, "UP", s["up"], s["bits"], False, UP_C)
    chart(cv, s["hist"])
    if s["hint"]:
        unit, reset = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS)
        options = ("%s %s  %s RESET" % (unit, "BYTES" if s["bits"] else "BITS", reset), "%s UNIT  %s RESET" % (unit, reset),
                   "%s UNIT %s RESET" % (unit, reset))                # the last may use the whole safe area
        footer(cv, next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1]))
    else:
        csmooth(cv, "▼ " + s["total"][0], 77, 7, GRAY1, 0.15, L + 29)
        csmooth(cv, "▲ " + s["total"][1], 77, 7, GRAY1, 0.15, R - 28)
    return cv

class FakeCounters:
    """Counters that grow by the given (in, out) bytes each time they are read."""
    def __init__(self, steps):
        self.steps, self.i, self.rx, self.tx = list(steps), 0, 10 ** 9, 10 ** 8
    def read(self):
        if self.i:
            d, u = self.steps[min(self.i, len(self.steps)) - 1]
            self.rx, self.tx = self.rx + d, self.tx + u
        self.i += 1
        return {"eth": (self.rx, self.tx)}

def _demo(steps, bits=0):
    clock = [0.0]
    a = App(persist=False, reader=FakeCounters(steps).read, mono=lambda: clock[0])
    a.s["bits"] = bits
    for _ in range(len(steps) + 1):
        a.tick()
        clock[0] += 1.0
    clock[0] += 60                                       # the key hint is over
    return a

def previews():
    stream = [(int(2.6e6 + 9e5 * math.sin(i / 4.0) + (i * 7919) % 400000), 60000 + (i * 104729) % 50000)
              for i in range(60)]
    idle = [((i * 7919) % 9000 + (150000 if i % 23 == 5 else 0), (i * 104729) % 4000) for i in range(60)]
    big = [(int(88e6 + 2e7 * math.sin(i / 6.0)) if i > 14 else 300000, int(4.1e6 if 30 < i < 50 else 2e5))
           for i in range(60)]
    return [("1_download.png", _demo(stream).snapshot()), ("2_idle.png", _demo(idle).snapshot()),
            ("3_bits.png", _demo(big, bits=1).snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("MIB_IF_ROW2 layout", (ctypes.sizeof(MIB_IF_ROW2), MIB_IF_ROW2.Alias.offset, MIB_IF_ROW2.Type.offset,
                                 MIB_IF_ROW2.Flags.offset, MIB_IF_ROW2.OperStatus.offset, MIB_IF_ROW2.InOctets.offset,
                                 MIB_IF_ROW2.OutOctets.offset), (1352, 28, 1128, 1152, 1156, 1208, 1280))
    rows = [(1, 24, 1, 0, 500, 500),                     # loopback
            (2, 6, 1, 1, 1000, 200),                     # Ethernet, hardware, up
            (3, 6, 1, 2, 1000, 200),                     # its filter layer: same counters, must not count twice
            (4, 71, 2, 1, 900, 900),                     # Wi-Fi, down
            (5, 131, 1, 0, 50, 50),                      # tunnel
            (6, 53, 1, 0, 70, 70)]                       # a virtual adapter
    check("hardware only", pick(rows), {2: (1000, 200)})
    check("no hardware flag anywhere", pick([r for r in rows if r[0] != 2]), {6: (70, 70)})
    proc = ("Inter-|   Receive                            |  Transmit\n face |bytes    packets errs drop fifo frame "
            "compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n"
            "    lo:  9000  10 0 0 0 0 0 0   9000  10 0 0 0 0 0 0\n  eth0: 123456 99 0 0 0 0 0 0  7890 55 0 0 0 0 0 0\n")
    check("/proc/net/dev", parse_proc(proc), {"eth0": (123456, 7890)})
    check("deltas", deltas({"a": (100, 10), "b": (5, 5)}, {"a": (400, 30), "b": (9, 5), "new": (10 ** 12, 10 ** 12)}),
          (304, 20))
    check("counter went backwards", deltas({"a": (500, 500)}, {"a": (20, 600)}), (0, 100))
    check("bytes", [fmt_rate(v, 0) for v in (None, 0, 1023, 1024 * 532, 1024 * 999.6, 1024 ** 2 * 2.5, 1024 ** 2 * 87.26,
                                             1024 ** 2 * 640, 1024 ** 3 * 1.2)],
          [("--", "MB/S"), ("0", "KB/S"), ("1", "KB/S"), ("532", "KB/S"), ("0.98", "MB/S"), ("2.50", "MB/S"),
           ("87.3", "MB/S"), ("640", "MB/S"), ("1.20", "GB/S")])
    check("bits", [fmt_rate(v, 1) for v in (125, 125000, 12.5e6, 125e6 * 2.5)],
          [("1", "KBPS"), ("1.00", "MBPS"), ("100", "MBPS"), ("2.50", "GBPS")])
    check("totals", [fmt_total(v) for v in (0, 1024 * 512, 1024 ** 2 * 12.34, 1024 ** 2 * 340, 1024 ** 3 * 1.234,
                                            1024 ** 4 * 2.1)], ["0 KB", "512 KB", "12.3 MB", "340 MB", "1.23 GB", "2.10 TB"])
    clock = [100.0]
    feed = [{"a": (1000, 1000)}, {"a": (1000 + 2048, 1000 + 512)}, {"a": (1000 + 2048 + 4096, 1512)}, None,
            {"a": (50, 50)}, {"a": (1074, 50)}]
    a = App(persist=False, reader=lambda: feed.pop(0), mono=lambda: clock[0])
    a.tick()
    check("first reading: no rate yet", (a.snapshot()["down"], a.snapshot()["hist"]), (None, ()))
    clock[0] += 1.0; a.tick()
    check("rate over one second", (a.snapshot()["down"], a.snapshot()["up"]), (2048, 512))
    clock[0] += 2.0; a.tick()
    s = a.snapshot()
    check("rate over two seconds", (s["down"], s["up"], s["hist"], s["total"]),
          (2048, 0, ((2048, 512), (2048, 0)), ("6 KB", "1 KB")))
    clock[0] += 1.0; a.tick()
    check("reading failed", (a.snapshot()["down"], a.snapshot()["up"]), (None, None))
    render(a.snapshot())
    clock[0] += 1.0; a.tick()
    clock[0] += 1.0; a.tick()
    check("after a failure the old reading is not compared", (a.snapshot()["down"], len(a.snapshot()["hist"])), (1024, 3))
    a.on_key("F10")
    check("F10 resets the totals", a.snapshot()["total"], ("0 KB", "0 KB"))
    a.on_key("F9")
    check("F9 bits", (a.snapshot()["bits"], a.snapshot()["hint"]), (1, True))
    render(a.snapshot())
    a.on_key("F9")
    check("F9 back", a.snapshot()["bits"], 0)
    e = App(persist=False, reader=lambda: None)
    e.tick()
    render(e.snapshot())
    live = Counters().read()                              # the real counters of this machine, whatever it is
    check("live read is a dict or None", live is None or isinstance(live, dict), True)
    for _, sn in previews():
        render(sn)
    print("netspeed sim:", "ok" if ok else "FAILED")
    return ok
