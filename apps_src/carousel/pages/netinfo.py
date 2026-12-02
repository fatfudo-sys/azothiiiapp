"""ROG AZOTH II network info.

This PC's name, its address on the local network, the gateway (router) and the adapter in use, and on request
the public address the internet sees. The public address is private information: it stays hidden (TAP INS) and
is not even asked for until that key (F11) is pressed; it is never saved.
Keys (only these are swallowed, normal typing is untouched):
  F11 show / hide the public address   F12 quit
Local values come from this PC (socket, iphlpapi GetAdaptersInfo), read every 30 seconds. The public address
comes from api.ipify.org, asked every 30 minutes while it is shown; that service sees your address, nothing else
is sent.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: socket
# uses: net
KEYS = {0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F11"}
URL = "https://api.ipify.org?format=json"
POLL_S, LOCAL_S = 1800, 30.0
KINDS = {6: "ETHERNET", 71: "WI-FI", 23: "PPP", 243: "MOBILE", 244: "MOBILE"}     # IP_ADAPTER_INFO.Type
ERROR_BUFFER_OVERFLOW = 111

U8, U32, I32 = ctypes.c_uint8, ctypes.c_uint32, ctypes.c_int32
class IP_ADDR_STRING(ctypes.Structure):
    _fields_ = [("Next", ctypes.c_void_p), ("IpAddress", ctypes.c_char * 16), ("IpMask", ctypes.c_char * 16),
                ("Context", U32)]
class IP_ADAPTER_INFO(ctypes.Structure):
    _fields_ = [("Next", ctypes.c_void_p), ("ComboIndex", U32), ("AdapterName", ctypes.c_char * 260),
                ("Description", ctypes.c_char * 132), ("AddressLength", U32), ("Address", U8 * 8), ("Index", U32),
                ("Type", U32), ("DhcpEnabled", U32), ("CurrentIpAddress", ctypes.c_void_p),
                ("IpAddressList", IP_ADDR_STRING), ("GatewayList", IP_ADDR_STRING), ("DhcpServer", IP_ADDR_STRING),
                ("HaveWins", I32), ("PrimaryWinsServer", IP_ADDR_STRING), ("SecondaryWinsServer", IP_ADDR_STRING),
                ("LeaseObtained", ctypes.c_ssize_t), ("LeaseExpires", ctypes.c_ssize_t)]

def _addresses(first):
    """The addresses in an IP_ADDR_STRING list: the first entry is part of the adapter, the rest hang off Next."""
    out, node = [], first
    while len(out) < 32:
        ip = node.IpAddress.decode("ascii", "replace")
        if ip and ip != "0.0.0.0":
            out.append(ip)
        if not node.Next:
            break
        node = IP_ADDR_STRING.from_address(node.Next)
    return out

def win_adapters():
    """[dict(name, kind, ips, gateway)] from GetAdaptersInfo (IPv4 adapters)."""
    dll = ctypes.WinDLL("iphlpapi")
    dll.GetAdaptersInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(U32)]
    dll.GetAdaptersInfo.restype = U32
    size, buf, rc = U32(0), None, ERROR_BUFFER_OVERFLOW
    for _ in range(3):                                       # the list can grow between asking its size and reading it
        rc = dll.GetAdaptersInfo(buf, ctypes.byref(size))
        if rc != ERROR_BUFFER_OVERFLOW or not size.value:
            break
        buf = ctypes.create_string_buffer(size.value)
    if rc != 0 or buf is None:
        return []
    out, addr = [], ctypes.addressof(buf)                    # every Next pointer points into buf, which we still hold
    while addr and len(out) < 64:
        a = IP_ADAPTER_INFO.from_address(addr)
        gw = _addresses(a.GatewayList)
        out.append(dict(name=a.Description.decode("ascii", "replace"), kind=KINDS.get(int(a.Type), ""),
                        ips=_addresses(a.IpAddressList), gateway=gw[0] if gw else ""))
        addr = a.Next
    return out

def parse_route(text):
    """/proc/net/route -> [dict(name, kind, ips, gateway)] with the adapter of the default route, or []."""
    for line in text.splitlines()[1:]:
        f = line.split()
        if len(f) >= 4 and f[1] == "00000000" and int(f[3], 16) & 2:        # destination 0.0.0.0, flag "gateway"
            gw = ".".join(str(b) for b in bytes.fromhex(f[2])[::-1])        # the address is stored low byte first
            return [dict(name=f[0], kind="", ips=[], gateway=gw)]
    return []

def read_adapters():
    try:
        if os.name == "nt":
            return win_adapters()
        with open("/proc/net/route") as f:
            return parse_route(f.read())
    except Exception:
        return []

def pick_adapter(adapters, ip):
    """The adapter that carries address `ip`; failing that the first one with a gateway; None when there is none."""
    for a in adapters:
        if ip and ip in a["ips"]:
            return a
    return next((a for a in adapters if a["gateway"]), None)

def local_ip():
    """The address this PC uses towards the internet. Connecting a UDP socket only picks the route: nothing is sent."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()

def read_local():
    """dict(name, ip, gateway, adapter, kind) of this machine; "" for what cannot be found."""
    try:
        name = socket.gethostname()
    except Exception:
        name = ""
    try:
        ip = local_ip()
    except Exception:
        ip = ""
    a = pick_adapter(read_adapters(), ip) or dict(name="", kind="", gateway="")
    return dict(name=name, ip=ip, gateway=a["gateway"], adapter=a["name"], kind=a["kind"])

def parse_public(j):
    """The answer of api.ipify.org -> the address, checked to be an address (IPv4 or IPv6) and nothing else."""
    ip = j.get("ip") if isinstance(j, dict) else None
    if not isinstance(ip, str) or not 3 <= len(ip) <= 45 or any(ch not in "0123456789abcdefABCDEF.:" for ch in ip):
        raise ValueError("no address in the answer")
    return ip.upper()

def clean(s):
    """Text in the letters this screen can draw (adapter names come with (R), lower case and worse)."""
    s = str(s or "").upper().replace("(R)", "").replace("(TM)", "")
    return " ".join("".join(ch if ch in GLYPHS else " " for ch in s).split())

class App:
    def __init__(self, persist=True, reader=read_local, mono=time.monotonic, fetch=None):
        self.persist, self.reader, self.mono = persist, reader, mono
        self.poller = Poller(fetch or (lambda: parse_public(http_json(URL))), POLL_S)
        self.lock, self.quit = threading.Lock(), threading.Event()
        self.local, self.shown = None, False                 # the public address is hidden again at every start
        self.live = self.polling = False
        self.hint_until = mono() + 8
    def start(self):
        self.live = True
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self):
        self.quit.set()
    def _run(self):
        while not self.quit.is_set():
            self.tick()
            self.quit.wait(LOCAL_S)
    def tick(self):
        try:
            d = self.reader()
        except Exception:
            d = dict(name="", ip="", gateway="", adapter="", kind="")
        with self.lock:
            self.local = d
    def on_key(self, key):
        if key == "F11":
            self.shown = not self.shown
            if self.shown and self.live and not self.polling:
                self.polling = True                          # the first request goes out only now
                self.poller.start()
        self.hint_until = self.mono() + 5
    def view(self, public, err):
        """The snapshot for the given state of the public-address poller (previews and checks call it directly)."""
        with self.lock:
            d = self.local
        d = d or dict(name="", ip="", gateway="", adapter="", kind="")
        tap = "TAP " + ins_label("F11", INS_KEYS)                # the key as it is pressed here
        pub = tap if not self.shown else public if public else "NO ANSWER" if err else "ASKING"
        return dict(wait=self.local is None, name=clean(d["name"]), ip=d["ip"], gateway=d["gateway"],
                    adapter=clean(d["adapter"]), kind=d["kind"], public=pub, shown=self.shown,
                    hint=self.mono() < self.hint_until)
    def snapshot(self):
        public, _, err, _ = self.poller.get()
        return self.view(public, err)

ACCENT = SYS_BLUE

def short(text, room, size, weight):
    while text and smooth_width(text, size, weight) > room:
        text = text[:-1].rstrip()
    return text

def render(s):
    cv = Canvas()
    header(cv, "NETWORK", ACCENT, s["kind"] if s["ip"] else "" if s["wait"] else "OFFLINE")
    rows = (("PC", s["name"], LABEL), ("IP", s["ip"], LABEL), ("ROUTER", s["gateway"], LABEL),
            ("PUBLIC", s["public"], LABEL if "." in s["public"] or ":" in s["public"] else GRAY1))
    for i, (name, value, col) in enumerate(rows):
        y = 15 + i * 15
        draw_smooth(cv, name, L, y + 1, 7, ACCENT if i == 3 else LABEL2, 0.16)
        room = R - L - smooth_width(name, 7, 0.16) - 6
        value = value or "--"
        size = fit_size(value, room, (9, 8, 7), 0.15)
        rsmooth(cv, short(value, room, size, 0.15), R, y + (9 - size) // 2, size, col if value != "--" else GRAY2, 0.15)
    if s["hint"]:
        footer(cv, ins_label("F11", INS_KEYS) + (" HIDE PUBLIC IP" if s["shown"] else " SHOW PUBLIC IP"))
    elif s["adapter"]:
        footer(cv, short(s["adapter"], R - L, 7, 0.15))
    return cv

HOME = dict(name="DESKTOP-7K2M9QF", ip="192.168.1.23", gateway="192.168.1.1",
            adapter="Intel(R) Wi-Fi 6 AX200 160MHz", kind="WI-FI")

def _demo(local, shown=False):
    a = App(persist=False, reader=lambda: local, mono=lambda: 100.0)
    a.tick()
    a.shown = shown
    a.hint_until = 0
    return a

def previews():
    wired = dict(name="studio-pc", ip="10.0.0.42", gateway="10.0.0.1", adapter="Realtek PCIe 2.5GbE Family Controller",
                 kind="ETHERNET")
    return [("1_hidden.png", _demo(HOME).view(None, "")), ("2_shown.png", _demo(wired, True).view("203.0.113.47", "")),
            ("3_offline.png", _demo(dict(name="DESKTOP-7K2M9QF", ip="", gateway="", adapter="", kind="")).view(None, ""))]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        check("64-bit layouts", (ctypes.sizeof(IP_ADDR_STRING), ctypes.sizeof(IP_ADAPTER_INFO),
                                 IP_ADAPTER_INFO.Description.offset,
                                 IP_ADAPTER_INFO.Type.offset, IP_ADAPTER_INFO.IpAddressList.offset,
                                 IP_ADAPTER_INFO.GatewayList.offset), (48, 704, 272, 420, 440, 488))
    else:
        check("32-bit layouts", (ctypes.sizeof(IP_ADDR_STRING), ctypes.sizeof(IP_ADAPTER_INFO)), (40, 640))
    # two adapters laid out in memory as GetAdaptersInfo does, the second with two addresses
    one, two, extra = IP_ADAPTER_INFO(), IP_ADAPTER_INFO(), IP_ADDR_STRING()
    one.Next, one.Description, one.Type = ctypes.addressof(two), b"Hyper-V Virtual Ethernet Adapter", 6
    one.IpAddressList.IpAddress, one.GatewayList.IpAddress = b"172.20.0.1", b"0.0.0.0"
    two.Description, two.Type = b"Intel(R) Wi-Fi 6 AX200 160MHz", 71
    two.IpAddressList.IpAddress, two.IpAddressList.Next = b"169.254.1.1", ctypes.addressof(extra)
    extra.IpAddress = b"192.168.1.23"
    two.GatewayList.IpAddress = b"192.168.1.1"
    check("address list", (_addresses(two.IpAddressList), _addresses(one.GatewayList)), (["169.254.1.1", "192.168.1.23"], []))
    ads = [dict(name="HYPER-V", kind="ETHERNET", ips=["172.20.0.1"], gateway=""),
           dict(name="VPN", kind="PPP", ips=["10.8.0.2"], gateway="10.8.0.1"),
           dict(name="WIFI", kind="WI-FI", ips=["169.254.1.1", "192.168.1.23"], gateway="192.168.1.1")]
    check("adapter by address", pick_adapter(ads, "192.168.1.23")["name"], "WIFI")
    check("adapter by gateway when the address is unknown", pick_adapter(ads, "")["name"], "VPN")
    check("no adapter", (pick_adapter([], "1.2.3.4"), pick_adapter(ads[:1], "")), (None, None))
    route = ("Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
             "eth0\t0001A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n"
             "eth0\t00000000\t0101A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n")
    check("/proc/net/route", parse_route(route), [dict(name="eth0", kind="", ips=[], gateway="192.168.1.1")])
    check("no default route", parse_route(route.split("\n")[0] + "\n"), [])
    check("public answer", (parse_public({"ip": "203.0.113.47"}), parse_public({"ip": "2001:db8::8a2e:370:7334"})),
          ("203.0.113.47", "2001:DB8::8A2E:370:7334"))
    for bad in ({}, {"ip": 5}, {"ip": "<html>"}, {"ip": ""}, [], {"ip": "1" * 60}):
        try:
            parse_public(bad)
            check("bad answer refused", bad, "ValueError")
        except ValueError:
            pass
    check("clean", [clean(v) for v in ("Intel(R) Wi-Fi 6 AX200 160MHz", "Realtek® USB GbE [#2]", None)],
          ["INTEL WI-FI 6 AX200 160MHZ", "REALTEK USB GBE #2", ""])
    tap = "TAP " + ins_label("F11", INS_KEYS)
    asked = []
    a = App(persist=False, reader=lambda: HOME, mono=lambda: 0.0, fetch=lambda: asked.append(1) or "203.0.113.47")
    s = a.snapshot()
    check("before the first reading", (s["wait"], s["public"], s["ip"]), (True, tap, ""))
    render(s)
    a.tick()
    s = a.snapshot()
    check("local values", (s["name"], s["ip"], s["gateway"], s["adapter"], s["kind"], s["public"], s["shown"]),
          ("DESKTOP-7K2M9QF", "192.168.1.23", "192.168.1.1", "INTEL WI-FI 6 AX200 160MHZ", "WI-FI", tap, False))
    check("hidden even when the address is known", a.view("203.0.113.47", "")["public"], tap)
    render(s)
    a.on_key("F11")
    check("F11 shows", [a.view(p, e)["public"] for p, e in ((None, ""), (None, "URLError"), ("203.0.113.47", ""),
                                                           ("203.0.113.47", "URLError"))],
          ["ASKING", "NO ANSWER", "203.0.113.47", "203.0.113.47"])
    check("nothing is asked outside live mode", (asked, a.polling), ([], False))
    for p, e in ((None, ""), (None, "URLError"), ("203.0.113.47", ""), ("2001:DB8:85A3:8D3:1319:8A2E:370:7348", "")):
        render(a.view(p, e))
    a.on_key("F11")
    check("F11 hides again", a.snapshot()["public"], tap)
    def boom():
        raise OSError("no")
    b = App(persist=False, reader=boom, mono=lambda: 0.0)
    b.tick()
    check("a reader that raises", (b.snapshot()["wait"], b.snapshot()["ip"]), (False, ""))
    render(b.snapshot())
    render(_demo(dict(HOME, name="A-VERY-LONG-COMPUTER-NAME-INDEED-01")).snapshot())
    live = read_local()                                      # the real values of this machine, whatever they are
    check("live reading", sorted(live) == ["adapter", "gateway", "ip", "kind", "name"]
          and all(isinstance(v, str) for v in live.values()), True)
    for _, sn in previews():
        render(sn)
    print("netinfo sim:", "ok" if ok else "FAILED")
    return ok
