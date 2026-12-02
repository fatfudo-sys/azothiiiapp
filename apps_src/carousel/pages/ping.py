"""ROG AZOTH II ping.

The latency to a host in large print, coloured by how good it is, with the lowest, average and highest of the
last 60 tries, the share that got no answer, and a bar for every try (a lost one is red). One try every 2 seconds.
The hosts are the setting `hosts` in the save file (default 1.1.1.1 and 8.8.8.8, four at most).
Keys (only these are swallowed, normal typing is untouched):
  F9 next host   F12 quit
Measured with a Windows echo request (iphlpapi IcmpSendEcho, 1 s timeout). Where that is not possible, or a host
never answers it, the time to open a TCP connection to its port 443 is measured instead and the page says TCP.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: collections, socket
KEYS = {0x78: "F9"}
REPEAT = ()
HOSTS = ["1.1.1.1", "8.8.8.8"]
HISTORY, EVERY_S, TIMEOUT_S = 60, 2.0, 1.0
PAYLOAD = b"azoth-ping-0123456789abcdefghij!"                # 32 bytes, like the ping command

U8, U16, U32 = ctypes.c_uint8, ctypes.c_uint16, ctypes.c_uint32
class ICMP_ECHO_REPLY(ctypes.Structure):                     # the nested IP_OPTION_INFORMATION is written out flat
    _fields_ = [("Address", U32), ("Status", U32), ("RoundTripTime", U32), ("DataSize", U16), ("Reserved", U16),
                ("Data", ctypes.c_void_p), ("Ttl", U8), ("Tos", U8), ("Flags", U8), ("OptionsSize", U8),
                ("OptionsData", ctypes.c_void_p)]

def ip_to_addr(ip):
    """A dotted IPv4 address as the IPAddr value IcmpSendEcho wants: its four bytes in network order, read as the
    machine reads a 32-bit number."""
    return int.from_bytes(socket.inet_aton(ip), sys.byteorder)

def win_icmp(ip, timeout=TIMEOUT_S):
    """One echo request to an IPv4 address: milliseconds, or None without an answer in time.
    Raises OSError / AttributeError where the Windows ICMP calls do not exist."""
    dll = ctypes.WinDLL("iphlpapi")
    dll.IcmpCreateFile.argtypes = []
    dll.IcmpCreateFile.restype = ctypes.c_void_p             # a handle: the default int would cut it to 32 bits
    dll.IcmpSendEcho.argtypes = [ctypes.c_void_p, U32, ctypes.c_void_p, U16, ctypes.c_void_p, ctypes.c_void_p, U32, U32]
    dll.IcmpSendEcho.restype = U32
    dll.IcmpCloseHandle.argtypes = [ctypes.c_void_p]
    dll.IcmpCloseHandle.restype = ctypes.c_int
    h = dll.IcmpCreateFile()
    if not h or h == ctypes.c_void_p(-1).value:              # INVALID_HANDLE_VALUE
        raise OSError("IcmpCreateFile failed")
    try:
        data = ctypes.create_string_buffer(PAYLOAD, len(PAYLOAD))
        size = ctypes.sizeof(ICMP_ECHO_REPLY) + len(PAYLOAD) + 8
        buf = ctypes.create_string_buffer(size)
        n = dll.IcmpSendEcho(h, ip_to_addr(ip), data, len(PAYLOAD), None, buf, size, int(timeout * 1000))
        if not n:
            return None
        reply = ICMP_ECHO_REPLY.from_buffer(buf)
        return float(reply.RoundTripTime) if reply.Status == 0 else None
    finally:
        dll.IcmpCloseHandle(h)

def tcp_ping(ip, timeout=TIMEOUT_S, port=443):
    """The time to open a TCP connection, in milliseconds; None when nothing answers in time.
    A refused connection is an answer too: the host is there."""
    t0 = time.perf_counter()
    try:
        socket.create_connection((ip, port), timeout=timeout).close()
    except ConnectionRefusedError:
        pass
    except OSError:
        return None
    return (time.perf_counter() - t0) * 1000.0

class Prober:
    """Measures one host: ICMP where it works, otherwise TCP. probe() gives (milliseconds or None, method)."""
    def __init__(self, icmp=None, tcp=tcp_ping, resolve=socket.gethostbyname):
        self.icmp = icmp if icmp is not None else (win_icmp if os.name == "nt" else None)
        self.tcp, self.resolve = tcp, resolve
        self.answered = set()                                # hosts that have answered an echo request
    def probe(self, host):
        try:
            ip = self.resolve(host)
        except (OSError, UnicodeError):
            return None, "DNS"
        if self.icmp:
            try:
                ms = self.icmp(ip)
            except Exception:
                self.icmp, ms = None, None                   # no ICMP on this system: TCP from now on
            else:
                if ms is not None:
                    self.answered.add(host)
                if ms is not None or host in self.answered:
                    return ms, "ICMP"
        try:                                                 # a host that has never answered an echo may just block it
            return self.tcp(ip), "TCP"
        except Exception:
            return None, "TCP"

def clean_hosts(v):
    """The `hosts` setting made safe: up to four names or addresses of sensible length, the defaults when none."""
    out = []
    for h in v if isinstance(v, list) else []:
        if isinstance(h, str) and 0 < len(h.strip()) <= 40 and h.strip() not in out:
            out.append(h.strip())
    return out[:4] or list(HOSTS)

def stats(hist):
    """(min, avg, max, loss %) of a history of milliseconds with None for lost tries; None where nothing answered."""
    got = [v for v in hist if v is not None]
    loss = int(round(100.0 * (len(hist) - len(got)) / len(hist))) if hist else 0
    if not got:
        return None, None, None, loss
    return min(got), sum(got) / len(got), max(got), loss

def quality(ms):
    """The colour of a latency: green below 50 ms, yellow below 100, orange below 200, red above and when lost."""
    if ms is None:
        return SYS_RED
    return SYS_GREEN if ms < 50 else SYS_YELLOW if ms < 100 else SYS_ORANGE if ms < 200 else SYS_RED

def ms_text(ms):
    return "--" if ms is None else "<1" if ms < 0.5 else "%d" % int(ms + 0.5)

class App:
    def __init__(self, persist=True, prober=None, mono=time.monotonic):
        self.persist, self.mono = persist, mono
        d = {"hosts": list(HOSTS), "host": 0}
        self.s = load_settings(d) if persist else d
        self.s["hosts"] = clean_hosts(self.s["hosts"])
        if not 0 <= self.s["host"] < len(self.s["hosts"]):
            self.s["host"] = 0
        self.prober = prober
        self.lock, self.quit = threading.Lock(), threading.Event()
        self.hist = collections.deque(maxlen=HISTORY)
        self.method = ""
        self.hint_until = mono() + 8
    def host(self):
        return self.s["hosts"][self.s["host"]]
    def start(self):
        if self.prober is None:
            self.prober = Prober()
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self):
        self.quit.set()
    def _run(self):
        while not self.quit.is_set():
            host = self.host()
            try:
                ms, method = self.prober.probe(host)
            except Exception:
                ms, method = None, ""
            self.add(host, ms, method)
            self.quit.wait(EVERY_S)
    def add(self, host, ms, method=""):
        """Take one result; one that arrives for a host no longer shown is dropped."""
        with self.lock:
            if host == self.host():
                self.hist.append(ms)
                self.method = method
    def on_key(self, key):
        if key == "F9":
            with self.lock:
                self.s["host"] = (self.s["host"] + 1) % len(self.s["hosts"])
                self.hist.clear()
                self.method = ""
            if self.persist:
                save_settings(self.s)
        self.hint_until = self.mono() + 5
    def snapshot(self):
        with self.lock:
            hist, method, host = tuple(self.hist), self.method, self.host()
        lo, avg, hi, loss = stats(hist)
        return dict(host=host.upper(), n=len(hist), ms=hist[-1] if hist else None, lo=ms_text(lo), avg=ms_text(avg),
                    hi=ms_text(hi), loss=loss, method=method, many=len(self.s["hosts"]) > 1,
                    hist=tuple(-1 if v is None else int(v + 0.5) for v in hist), hint=self.mono() < self.hint_until)

ACCENT = SYS_TEAL
BARS_Y, BARS_H, BARS = 47, 26, 57                            # the history: one bar per try, 2 pixels apart

def short(text, room, size, weight):
    while text and smooth_width(text, size, weight) > room:
        text = text[:-1]
    return text

def bars(cv, hist):
    hist = hist[-BARS:]
    top = float(max([50] + list(hist)))
    for i, v in enumerate(hist):
        x = R - 2 * (len(hist) - i) + 1
        if v < 0:
            cv.rect(x, BARS_Y, 1, BARS_H, SYS_RED)
        else:
            h = max(1, int(BARS_H * v / top + 0.5))
            cv.rect(x, BARS_Y + BARS_H - h, 1, h, quality(v))

def render(s):
    cv = Canvas()
    header(cv, "PING", ACCENT, short(s["host"], 84, 8, 0.14))
    if not s["n"]:
        draw_smooth(cv, "--", L, 16, 22, GRAY2, 0.17)
    elif s["ms"] is None:
        draw_smooth(cv, "LOST", L, 18, 18, SYS_RED, 0.17)
    else:
        t = ms_text(s["ms"])
        size = fit_size(t, 50, (24, 20, 16), 0.17)
        draw_smooth(cv, t, L, 16 + (24 - size) // 2, size, quality(s["ms"]), 0.17)
        draw_smooth(cv, "MS", L + smooth_width(t, size, 0.17) + 4, 16 + (24 - size) // 2 + size - 8, 8, LABEL2, 0.15)
    for i, (name, v) in enumerate((("MIN", s["lo"]), ("AVG", s["avg"]), ("MAX", s["hi"]))):
        draw_smooth(cv, name, 96, 15 + i * 10, 7, GRAY1, 0.15)
        rsmooth(cv, v, R, 15 + i * 10, 7, LABEL if v != "--" else GRAY2, 0.16)
    bars(cv, s["hist"])
    if s["hint"] and s["many"]:
        footer(cv, ins_label("F9") + " NEXT HOST")
    elif not s["n"]:
        footer(cv, "MEASURING")
    else:
        draw_smooth(cv, "LOSS %d%%" % s["loss"], L, 77, 7, SYS_RED if s["loss"] else GRAY1, 0.15)
        rsmooth(cv, "%s %d/%d" % (s["method"], s["n"], HISTORY) if s["n"] < HISTORY else s["method"], R, 77, 7, GRAY1, 0.15)
    return cv

def _demo(values, host=0, method="ICMP"):
    a = App(persist=False, mono=lambda: 100.0)
    a.s["host"] = host
    for v in values:
        a.add(a.host(), v, method)
    a.hint_until = 0
    return a

def previews():
    good = [11 + (i * 7) % 6 + (9 if i % 13 == 4 else 0) for i in range(60)]
    rough = [None if i in (17, 18, 19, 41) else 60 + (i * 37) % 150 + (180 if i % 11 == 3 else 0) for i in range(59)] + [142]
    down = [28 + (i * 5) % 9 for i in range(40)] + [None] * 9
    return [("1_good.png", _demo(good).snapshot()), ("2_rough.png", _demo(rough, 1, "TCP").snapshot()),
            ("3_lost.png", _demo(down).snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    want = (40, 16, 24, 32) if ctypes.sizeof(ctypes.c_void_p) == 8 else (28, 16, 20, 24)
    check("ICMP_ECHO_REPLY layout", (ctypes.sizeof(ICMP_ECHO_REPLY), ICMP_ECHO_REPLY.Data.offset, ICMP_ECHO_REPLY.Ttl.offset,
                                     ICMP_ECHO_REPLY.OptionsData.offset), want)
    check("payload", len(PAYLOAD), 32)
    check("address in memory order", ip_to_addr("1.2.3.4").to_bytes(4, sys.byteorder), bytes((1, 2, 3, 4)))
    check("stats", stats([10.0, None, 30.0, 20.0]), (10.0, 20.0, 30.0, 25))
    check("stats: all lost", stats([None, None]), (None, None, None, 100))
    check("stats: empty", stats([]), (None, None, None, 0))
    check("colours", [quality(v) for v in (0, 49.9, 50, 99, 100, 199, 200, None)],
          [SYS_GREEN, SYS_GREEN, SYS_YELLOW, SYS_YELLOW, SYS_ORANGE, SYS_ORANGE, SYS_RED, SYS_RED])
    check("text", [ms_text(v) for v in (None, 0.0, 0.4, 0.6, 12.4, 12.5, 1000)], ["--", "<1", "<1", "1", "12", "13", "1000"])
    check("hosts setting", [clean_hosts(v) for v in (["a.example ", "", 5, "a.example", "b", "c", "d", "e"], [], "x",
                                                     ["y" * 41])],
          [["a.example", "b", "c", "d"], HOSTS, HOSTS, HOSTS])
    # ICMP answers -> ICMP; a host that never answers ICMP is tried over TCP; one that did answer before is "lost"
    icmp = {"1.1.1.1": [12.0, None], "9.9.9.9": [None, None]}
    p = Prober(icmp=lambda ip: icmp[ip].pop(0), tcp=lambda ip: 33.0, resolve=lambda h: h)
    check("icmp answer", p.probe("1.1.1.1"), (12.0, "ICMP"))
    check("icmp lost after it worked", p.probe("1.1.1.1"), (None, "ICMP"))
    check("icmp never answered: tcp", p.probe("9.9.9.9"), (33.0, "TCP"))
    def broken(ip):
        raise OSError("no icmp here")
    p = Prober(icmp=broken, tcp=lambda ip: None, resolve=lambda h: h)
    check("icmp unusable: tcp", (p.probe("1.1.1.1"), p.icmp), ((None, "TCP"), None))
    def nxdomain(h):
        raise socket.gaierror("unknown")
    check("name not found", Prober(icmp=None, tcp=lambda ip: 5.0, resolve=nxdomain).probe("nowhere.invalid"), (None, "DNS"))
    check("no icmp given away from Windows", Prober().icmp is None, os.name != "nt")
    a = App(persist=False, mono=lambda: 0.0)
    s = a.snapshot()
    check("waiting", (s["n"], s["ms"], s["lo"], s["loss"], s["host"]), (0, None, "--", 0, "1.1.1.1"))
    render(s)
    for v in (20.4, None, 61.0):
        a.add("1.1.1.1", v, "ICMP")
    a.add("8.8.8.8", 500.0, "ICMP")                          # a late answer for another host
    s = a.snapshot()
    check("snapshot", (s["n"], s["ms"], s["lo"], s["avg"], s["hi"], s["loss"], s["hist"], s["method"]),
          (3, 61.0, "20", "41", "61", 33, (20, -1, 61), "ICMP"))
    render(s)
    a.add("1.1.1.1", None, "ICMP")
    render(a.snapshot())
    for _ in range(100):
        a.add("1.1.1.1", 5.0)
    check("history is bounded", a.snapshot()["n"], HISTORY)
    a.on_key("F9")
    s = a.snapshot()
    check("F9 next host starts afresh", (s["host"], s["n"]), ("8.8.8.8", 0))
    a.on_key("F9")
    check("F9 wraps", a.snapshot()["host"], "1.1.1.1")
    a.s["hosts"] = ["a-very-long-host-name.internal.example.com"]; a.s["host"] = 0
    a.add(a.host(), 1000.0, "TCP")
    render(a.snapshot())
    for _, sn in previews():
        render(sn)
    print("ping sim:", "ok" if ok else "FAILED")
    return ok
