"""ROG AZOTH II OBS Status (OBS 直播狀態).

A studio monitor for the OBS on this PC: LIVE / REC, how long, the scene, dropped frames and bitrate, and a second
page of level meters (CPU, FPS, skipped frames). It talks to obs-websocket (built into OBS 28 and later) on
127.0.0.1 and only asks: GetStreamStatus, GetRecordStatus, GetStats, GetCurrentProgramScene. It changes nothing.
Keys (only these are swallowed, normal typing is untouched):
  INS monitor / meters   INS+ESC quit   (spare: F13)
Needs Windows + Python 3 (stdlib only), OBS with its WebSocket server on, keyboard screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, hashlib, socket, unicodedata
# uses: viz
KEYS = {0x7C: "F13"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
DEFAULTS = {"password": "", "port": 4455, "scene": True, "beep": False}
READ_ONLY = ("GetStreamStatus", "GetRecordStatus", "GetStats", "GetCurrentProgramScene")
TIMEOUT, LIMIT, RETRY_S, AUTH_WAIT = 4, 1_000_000, 4, 60
WINDOW_S, DROP_WARN, HISTORY = 10, 0.01, 40

# ---------------------------------------------------------------- a small WebSocket client, this PC only
class ObsError(Exception):
    """why: "off" (nothing there), "password" (one is needed), "wrong" (refused), "lost"."""
    def __init__(self, why):
        super().__init__(why)
        self.why = why

def mask(data, key):
    n = len(data)
    if not n:
        return b""
    pad = (key * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "little") ^ int.from_bytes(pad, "little")).to_bytes(n, "little")

def frame(payload, opcode=1, masked=True):
    n = len(payload)
    head = bytes((0x80 | opcode,))
    bit = 0x80 if masked else 0
    if n < 126:
        head += bytes((bit | n,))
    elif n < 65536:
        head += bytes((bit | 126,)) + struct.pack(">H", n)
    else:
        head += bytes((bit | 127,)) + struct.pack(">Q", n)
    if not masked:
        return head + payload
    key = os.urandom(4)
    return head + key + mask(payload, key)

class Socket:
    def __init__(self, port, timeout=TIMEOUT):
        self.s = socket.create_connection(("127.0.0.1", port), timeout)    # never another computer, never a proxy
        self.s.settimeout(timeout)
        self.buf = b""
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        self.s.sendall(("GET / HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n"
                        "Sec-WebSocket-Protocol: obswebsocket.json\r\n\r\n" % (port, key)).encode("ascii"))
        while b"\r\n\r\n" not in self.buf:
            if len(self.buf) > 8192:
                raise ValueError("headers too long")
            self._more()
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        want = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        got = [ln.split(":", 1)[1].strip() for ln in lines[1:] if ln.lower().startswith("sec-websocket-accept:")]
        if " 101 " not in lines[0] + " " or got != [want]:
            raise ValueError("not a WebSocket")
    def _more(self):
        piece = self.s.recv(65536)
        if not piece:
            raise ConnectionError("closed")
        self.buf += piece
    def _take(self, n, end):
        while len(self.buf) < n:
            if time.monotonic() > end:
                raise socket.timeout()
            self._more()
        out, self.buf = self.buf[:n], self.buf[n:]
        return out
    def recv(self):
        """The next text message. A close frame raises ObsError ("wrong" for the authentication code 4009)."""
        end, whole = time.monotonic() + TIMEOUT * 2, b""
        while True:
            a, b = self._take(2, end)
            opcode, n = a & 0x0F, b & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._take(2, end))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._take(8, end))[0]
            if n > LIMIT or len(whole) + n > LIMIT:
                raise ValueError("message too large")
            key = self._take(4, end) if b & 0x80 else b""
            data = self._take(n, end)
            if key:
                data = mask(data, key)
            if opcode == 8:
                code = struct.unpack(">H", data[:2])[0] if len(data) >= 2 else 0
                raise ObsError("wrong" if code == 4009 else "lost")
            if opcode == 9:
                self.s.sendall(frame(data[:125], 10))
            elif opcode in (0, 1, 2):
                whole += data
                if a & 0x80:
                    return whole.decode("utf-8")
    def send(self, obj):
        self.s.sendall(frame(json.dumps(obj).encode("utf-8")))
    def close(self):
        try:
            self.s.close()
        except OSError:
            pass

def auth_string(password, salt, challenge):
    """obs-websocket 5: base64(sha256(base64(sha256(password + salt)) + challenge))."""
    secret = base64.b64encode(hashlib.sha256((password + salt).encode("utf-8")).digest())
    return base64.b64encode(hashlib.sha256(secret + challenge.encode("utf-8")).digest()).decode("ascii")

class Obs:
    """One signed-in connection that can only ask the four read-only requests."""
    def __init__(self, port, password):
        self.ws, self.n = None, 0
        try:
            self.ws = Socket(port)
            hello = json.loads(self.ws.recv())
            auth = hello["d"].get("authentication")
            ident = {"rpcVersion": 1, "eventSubscriptions": 0}          # no events: we only ask
            if auth:
                if not password:
                    raise ObsError("password")
                ident["authentication"] = auth_string(password, str(auth["salt"]), str(auth["challenge"]))
            self.ws.send({"op": 1, "d": ident})
            if json.loads(self.ws.recv()).get("op") != 2:
                raise ObsError("lost")
        except ObsError:
            self.close()
            raise
        except Exception:
            self.close()
            raise ObsError("off")
    def ask(self, kind):
        if kind not in READ_ONLY:
            raise ValueError("this app only reads")
        self.n += 1
        rid = str(self.n)
        try:
            self.ws.send({"op": 6, "d": {"requestType": kind, "requestId": rid}})
            for _ in range(20):
                m = json.loads(self.ws.recv())
                d = m.get("d") or {}
                if m.get("op") == 7 and d.get("requestId") == rid:
                    ok = (d.get("requestStatus") or {}).get("result")
                    data = d.get("responseData")
                    return data if ok and isinstance(data, dict) else {}
        except ObsError:
            raise
        except Exception:
            raise ObsError("lost")
        raise ObsError("lost")
    def close(self):
        if self.ws is not None:
            self.ws.close()

def num(d, key):
    v = d.get(key)
    return v if type(v) in (int, float) and v == v and 0 <= v < 1e15 else 0

def read_all(obs):
    stream, record, stats = (obs.ask(k) for k in READ_ONLY[:3])
    scene = obs.ask(READ_ONLY[3])
    name = scene.get("sceneName") or scene.get("currentProgramSceneName") or ""
    return dict(
        live=bool(stream.get("outputActive")), again=bool(stream.get("outputReconnecting")),
        live_ms=num(stream, "outputDuration"), skipped=num(stream, "outputSkippedFrames"),
        total=num(stream, "outputTotalFrames"), bytes=num(stream, "outputBytes"),
        rec=bool(record.get("outputActive")), paused=bool(record.get("outputPaused")), rec_ms=num(record, "outputDuration"),
        cpu=num(stats, "cpuUsage"), fps=num(stats, "activeFps"), disk=num(stats, "availableDiskSpace"),
        r_skip=num(stats, "renderSkippedFrames"), r_total=num(stats, "renderTotalFrames"),
        scene=" ".join(str(name).split())[:60])

def utf16_len(s):
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI and read back as rows of coverage digits 0-f (as in Next Meeting)."""
    WB, HB = 160, 24
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")
        class BMI(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                        ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]
        for fn, res, args in (("CreateCompatibleDC", wt.HDC, [wt.HDC]),
                              ("CreateFontW", wt.HFONT, [ctypes.c_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]),
                              ("SelectObject", wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]),
                              ("CreateDIBSection", wt.HBITMAP, [wt.HDC, ctypes.c_void_p, wt.UINT,
                                                                ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]),
                              ("SetTextColor", wt.DWORD, [wt.HDC, wt.DWORD]),
                              ("SetBkMode", ctypes.c_int, [wt.HDC, ctypes.c_int]),
                              ("TextOutW", wt.BOOL, [wt.HDC, ctypes.c_int, ctypes.c_int, wt.LPCWSTR, ctypes.c_int]),
                              ("GetTextExtentPoint32W", wt.BOOL, [wt.HDC, wt.LPCWSTR, ctypes.c_int,
                                                                  ctypes.POINTER(wt.SIZE)])):
            f = getattr(gdi32, fn); f.restype = res; f.argtypes = args
        self.g = gdi32
        self.dc = gdi32.CreateCompatibleDC(None)
        bmi = BMI(ctypes.sizeof(BMI), self.WB, -self.HB, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        if not bmp or not self.bits.value:
            raise OSError("CreateDIBSection failed")
        gdi32.SelectObject(self.dc, bmp)
        gdi32.SelectObject(self.dc, gdi32.CreateFontW(-11, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei"))
        gdi32.SetBkMode(self.dc, 1)
        gdi32.SetTextColor(self.dc, 0xFFFFFF)
        self.buf = (ctypes.c_ubyte * (self.WB * self.HB * 4)).from_address(self.bits.value)
    def raster(self, s):
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()
        b = bytes(self.buf)
        return tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

def kit_name(s):
    """The scene name in the kit typeface, or "" when only a Windows font can show it."""
    n = unicodedata.normalize("NFKD", s).upper()
    if any(ord(c) > 0x24F and c.isalnum() for c in n):
        return ""
    return "".join(c for c in n if c in GLYPHS).strip()

def disk_text(gb):
    return "%d GB" % gb if gb < 1000 else "%.1f TB" % (gb / 1024.0)

def timecode(ms):
    s = int(ms // 1000)
    return "%02d:%02d:%02d" % (min(99, s // 3600), s % 3600 // 60, s % 60)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, now=time.time, connect=Obs, options=None, text=None):
        self.now, self.connect = now, connect
        self.options = options or ((lambda: load_options(DEFAULTS)) if persist else (lambda: dict(DEFAULTS)))
        self.persist, self.text, self.text_tried, self.rasters = persist, text, text is not None, {}
        self.lock, self.stopping = threading.Lock(), threading.Event()
        self.opt, self.key, self.obs = dict(DEFAULTS), None, None
        self.state, self.data, self.next = "looking", None, 0.0
        self.samples, self.drops, self.kbps, self.drop, self.warned = [], [], 0, 0.0, False
        self.meters = bool((load_settings({"meters": False}) if persist else {"meters": False})["meters"])
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self):
        self.stopping.set()
    def _run(self):
        while not self.stopping.is_set():
            try:
                self.tick()
            except Exception:
                self._drop_link("off")
            self.stopping.wait(1.0)
        if self.obs is not None:
            self.obs.close()
    def _drop_link(self, why):
        if self.obs is not None:
            self.obs.close()
            self.obs = None
        with self.lock:
            self.state, self.data = why, None
            self.samples, self.drops, self.kbps, self.drop, self.warned = [], [], 0, 0.0, False
        self.next = self.now() + (AUTH_WAIT if why == "wrong" else RETRY_S)
    def tick(self):
        opt = self.options()
        port = opt.get("port")
        port = int(port) if type(port) in (int, float) and 0 < port < 65536 else 4455
        password = opt.get("password") if isinstance(opt.get("password"), str) else ""
        self.opt = opt
        if (port, password) != self.key:
            self.key = (port, password)
            self._drop_link("looking")
            self.next = 0.0
        try:
            if self.obs is None:
                if self.now() < self.next:
                    return
                self.obs = self.connect(port, password)
            d = read_all(self.obs)
        except ObsError as e:
            self._drop_link("off" if e.why == "lost" else e.why)
            return
        self.take(d, self.now())
    def take(self, d, now):
        """Work out bitrate and the share of frames dropped over the last seconds."""
        with self.lock:
            if not d["live"] or (self.samples and d["total"] < self.samples[-1][2]):
                self.samples, self.drops = [], []
            if d["live"]:
                last = self.samples[-1] if self.samples else None
                self.samples = [x for x in self.samples if now - x[0] <= WINDOW_S]
                self.samples.append((now, d["skipped"], d["total"], d["bytes"]))
                if last:
                    self.drops = (self.drops + [max(0, d["skipped"] - last[1])])[-HISTORY:]
            first, end = (self.samples[0], self.samples[-1]) if self.samples else (None, None)
            span = end[0] - first[0] if first else 0
            self.kbps = max(0, (end[3] - first[3]) * 8 / 1000.0 / span) if span > 0 else 0
            frames = end[2] - first[2] if first else 0
            self.drop = max(0.0, (end[1] - first[1]) / frames) if frames > 0 else 0.0
            self.data = d
            self.state = "live" if d["live"] else "rec" if d["rec"] else "idle"
            bad = d["live"] and self.drop >= DROP_WARN
        if bad and not self.warned and self.opt.get("beep"):
            beep((500, 200), (380, 300))
        self.warned = bad
    def on_key(self, key):
        if key == "F13":
            self.meters = not self.meters
            if self.persist:
                save_settings({"meters": self.meters})
    def name_of(self, scene):
        if not scene:
            return ("S", "")
        s = kit_name(scene)
        if s:
            return ("S", s)
        if scene not in self.rasters:
            if not self.text_tried:
                self.text_tried = True
                try:
                    self.text = GdiText()
                except Exception:
                    self.text = None
            try:
                if len(self.rasters) > 50:
                    self.rasters.clear()
                self.rasters[scene] = ("R", self.text.raster(scene[:14]))
            except Exception:
                return ("S", "SCENE")
        return self.rasters[scene]
    def snapshot(self):
        with self.lock:
            state, d, drops, kbps, drop = self.state, self.data, list(self.drops), self.kbps, self.drop
        s = dict(state=state, meters=self.meters, t=int(self.now()))
        if d is None:
            if state in ("password", "wrong"):
                s["t"] = 0
            return s
        s.update(live=d["live"], rec=d["rec"], paused=d["paused"], again=d["again"],
                 time=timecode(d["live_ms"] if d["live"] else d["rec_ms"]), rec_time=timecode(d["rec_ms"]),
                 scene=self.name_of(d["scene"]) if self.opt.get("scene", True) else ("S", ""),
                 drop=round(drop * 100, 1), dropped=int(d["skipped"]), drops=tuple(min(12, int(x)) for x in drops),
                 mbps=round(kbps / 1000.0, 1), cpu=int(round(d["cpu"])), fps=int(round(d["fps"])),
                 disk=int(d["disk"] // 1024),
                 render=round(100.0 * d["r_skip"] / d["r_total"], 1) if d["r_total"] else 0.0)
        return s

# ---------------------------------------------------------------- drawing: a studio monitor
RED_ON, AMBER_ON, GREEN_ON = (255, 52, 46), (255, 170, 20), (60, 214, 90)
BARS = ((192, 192, 192), (192, 192, 0), (0, 192, 192), (0, 192, 0), (192, 0, 192), (192, 0, 0), (0, 0, 192))

def color_bars(cv, t):
    """The test card of a monitor without a signal, dimmed, with a slow rolling band."""
    for i, c in enumerate(BARS):
        x0, x1 = X0 + i * VIZ_W // 7, X0 + (i + 1) * VIZ_W // 7
        cv.rect(x0, 0, x1 - x0, 62, viz_mix(BLACK, c, 0.55))
        cv.rect(x0, 62, x1 - x0, 8, viz_mix(BLACK, BARS[6 - i] if i % 2 == 0 else (18, 18, 18), 0.55))
    viz_vgrad(cv, ((0, 0, 0), (110, 110, 110)), 70, 16)
    roll = (t * 9) % (H + 20) - 10
    viz_shade(cv, 0.72, range(roll, roll + 9))

def brackets(cv, color, pad=3, n=11):
    for x, dx in ((X0 + pad, 1), (X1 - pad, -1)):
        for y, dy in ((pad, 1), (H - 1 - pad, -1)):
            cv.rect(min(x, x + dx * n), y, n + 1, 1, color)
            cv.rect(x, min(y, y + dy * n), 1, n + 1, color)

def put_scene(cv, scene, y, color):
    if scene[0] == "S":
        s = scene[1]
        while s and smooth_width(s, 8, 0.16) > VIZ_W - 16:
            s = s[:-1]
        csmooth(cv, s, y, 8, color, 0.16)
    else:
        w = min(len(scene[1][0]) if scene[1] else 0, VIZ_W - 16)
        for dy, row in enumerate(scene[1]):
            for dx, ch in enumerate(row[:w]):
                if ch != "0" and y - 3 + dy < H:
                    cv.blend(CX - w // 2 + dx, y - 3 + dy, color, int(ch, 16) / 15.0)

def tally(cv, x, y, word, color, lit=True):
    w = smooth_width(word, 8, 0.18) + 17
    cv.rrect(x, y, w, 13, 4, color if lit else viz_mix(BLACK, color, 0.5))
    cv.dot(x + 6.5, y + 6.5, 2.6, LABEL)
    draw_smooth(cv, word, x + 12, y + 3, 8, LABEL, 0.18)
    return w

def monitor_view(cv, s):
    live, rec, t = s["live"], s["rec"], s["t"]
    viz_vgrad(cv, ((18, 20, 28), (6, 7, 11)))
    if live:                                                   # the tally light: a red frame that breathes slowly
        col = (232, 36, 34) if t % 2 else (190, 26, 28)
        cv.rframe(X0, 0, VIZ_W, H, 5, col, 3.0)
    else:
        brackets(cv, (190, 196, 210))
    x = X0 + 6
    if live:
        x += tally(cv, x, 6, "RETRY" if s["again"] else "LIVE", AMBER_ON if s["again"] else RED_ON) + 4
    if rec:
        word = "PAUSE" if s["paused"] else "REC"
        w = smooth_width(word, 8, 0.18) + 17
        tally(cv, X1 - 5 - w, 6, word, (120, 122, 134) if s["paused"] else (150, 34, 40) if live else RED_ON,
              s["paused"] or t % 2 == 1 or live)
    if not live and not rec:
        csmooth(cv, "STANDBY", 19, 14, LABEL, 0.17)
        for i in range(3):                                     # a slowly turning lens ring
            cv.ring(CX, 50.0, 11.0, 2.0, (90, 100, 130), 0.2, t * 40 + i * 120)
        cv.dot(CX, 50.0, 4.5, (60, 120, 190))
        cv.dot(CX - 1.5, 48.5, 1.4, (200, 230, 255))
        put_scene(cv, s["scene"], 66, LABEL2)
        draw_smooth(cv, "OBS READY", X0 + 7, 7, 7, GREEN_ON, 0.17)
        rsmooth(cv, disk_text(s["disk"]).replace(" GB", "G"), X1 - 7, 7, 7, LABEL2, 0.16)
        return
    size = fit_size(s["time"], VIZ_W - 14, (19, 17, 15), 0.16)
    csmooth(cv, s["time"], 25, size, LABEL, 0.16)
    put_scene(cv, s["scene"], 50, (170, 190, 220))
    if not live:                                               # recording only: how much room is left
        draw_smooth(cv, "DISK FREE", X0 + 8, 67, 7, LABEL2, 0.15)
        rsmooth(cv, disk_text(s["disk"]), X1 - 8, 65, 10, LABEL if s["disk"] >= 10 else AMBER_ON, 0.17)
        return
    bad = s["drop"] >= DROP_WARN * 100
    col = RED_ON if s["drop"] >= 5 else AMBER_ON if bad else GREEN_ON
    cv.rrect(X0 + 6, 62, VIZ_W - 12, 18, 3, (58, 34, 10) if bad else (22, 24, 34))
    draw_smooth(cv, "DROP", X0 + 9, 64, 7, col if bad else LABEL2, 0.16)
    draw_smooth(cv, "%.1f%%" % min(99.9, s["drop"]), X0 + 9, 72, 7, col, 0.18)
    n = len(s["drops"])
    for i, v in enumerate(s["drops"][-32:]):                   # one column a second, taller = more frames lost
        px = 59 + (32 - min(32, n)) + i
        h = 1 + (min(12, v) if v else 0)
        cv.rect(px, 78 - h, 1, h, AMBER_ON if v else (60, 110, 80))
    rsmooth(cv, "%.1f" % s["mbps"], X1 - 9, 64, 8, LABEL, 0.18)
    rsmooth(cv, "MBPS", X1 - 9, 73, 7, LABEL2, 0.14)

def vu(cv, x, frac, hot, label, value):
    """A segmented level meter, 10 lamps tall."""
    lit = int(round(10 * max(0.0, min(1.0, frac))))
    for k in range(10):
        col = RED_ON if k >= hot + 1 else AMBER_ON if k >= hot - 1 else GREEN_ON
        if k >= lit:
            col = viz_mix((10, 12, 18), col, 0.16)
        cv.rrect(x, 62 - k * 5, 21, 4, 1.5, col)
    csmooth(cv, value, 6, fit_size(value, 27, (8, 7), 0.17), LABEL, 0.17, x + 11)
    csmooth(cv, label, 72, 7, LABEL2, 0.16, x + 11)

def meters_view(cv, s):
    cv.rect(X0, 0, VIZ_W, H, (12, 13, 20))
    if s["live"]:
        cv.rect(X0, 0, VIZ_W, 2, (222, 34, 34))
    vu(cv, 25, s["cpu"] / 100.0, 8, "CPU", "%d%%" % s["cpu"])
    vu(cv, 55, s["fps"] / 60.0, 11, "FPS", str(s["fps"]))
    vu(cv, 85, s["render"] / 5.0, 2, "LAG", "%.1f%%" % min(99.9, s["render"]))
    vu(cv, 115, s["drop"] / 5.0, 2, "DROP", "%.1f%%" % min(99.9, s["drop"]))

def signal_view(cv, s):
    color_bars(cv, s["t"])
    title, sub = {"off": ("NO SIGNAL", "START OBS ON THIS PC"), "looking": ("LOOKING", "FOR OBS"),
                  "password": ("PASSWORD?", "ADD IT IN THE STORE"),
                  "wrong": ("WRONG PASSWORD", "CHECK THE STORE PAGE")}.get(s["state"], ("NO SIGNAL", ""))
    cv.rrect(X0 + 5, 16, VIZ_W - 10, 42, 5, (8, 8, 12), 0.93)
    csmooth(cv, title, 24, fit_size(title, VIZ_W - 18, (13, 11, 9, 8), 0.17), LABEL, 0.17)
    csmooth(cv, sub, 45, fit_size(sub, VIZ_W - 22, (8, 7)), (255, 210, 90), 0.16)

def render(s):
    cv = Canvas()
    if "live" not in s:
        signal_view(cv, s)
    elif s["meters"]:
        meters_view(cv, s)
    else:
        monitor_view(cv, s)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample screens
def sample(state="live", t=0, secs=2537, drop=0.0, drops=None, meters=False, scene="GAMEPLAY", rec=True):
    """An invented broadcast for the screenshots and the animation."""
    if state in ("off", "looking", "password", "wrong"):
        return dict(state=state, meters=meters, t=t)
    live = state == "live"
    rec = rec and state != "idle"
    drops = drops if drops is not None else (0,) * 32
    return dict(state=state, meters=meters, t=t, live=live, rec=rec, paused=False, again=False, time=timecode(secs * 1000),
                rec_time=timecode(secs * 1000), scene=("S", scene), drop=drop, dropped=int(sum(drops)), drops=tuple(drops),
                mbps=round(6.0 - drop * 0.4 + 0.1 * (t % 3), 1), cpu=int(18 + 6 * viz_rand(t, 3) + drop * 6),
                fps=60 if drop < 2 else 52, disk=214, render=round(drop * 0.3, 1))

def previews():
    drops = tuple([0] * 14 + [2, 5, 9, 12, 7, 3, 0, 0, 0, 0, 1, 4, 8, 6, 2, 0, 0, 0])
    return [("1_live.png", sample("live", 1, 5130, 2.4, drops)),
            ("2_meters.png", dict(sample("live", 2, 5130, 2.4, drops, meters=True), cpu=68)),
            ("3_no_signal.png", sample("off", 3))]

def demo():
    out = [sample("off", i) for i in range(3)]
    out += [sample("idle", 3 + i, scene="STARTING SOON") for i in range(4)]
    hist = [0] * 32
    for i in range(14):
        v = (0, 0, 0, 0, 0, 3, 8, 11, 6, 2, 0, 0, 0, 0)[i]
        hist = hist[1:] + [v]
        out.append(sample("live", 7 + i, 2537 + i, 2.6 if 6 <= i <= 9 else 0.0, hist))
    for i, (cpu, drop) in enumerate(((24, 0.0), (37, 0.0), (58, 1.2), (76, 3.1), (66, 1.9), (41, 0.3))):
        out.append(dict(sample("live", 21 + i, 2551 + i, drop, meters=True), cpu=cpu))
    return out

class FakeObs:
    """A stand-in for OBS on 127.0.0.1, speaking enough of obs-websocket 5 for --sim."""
    def __init__(self, password="", live=True):
        self.password, self.live, self.asked = password, live, []
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()
    def _serve(self):
        while True:
            try:
                c, _ = self.srv.accept()
                c.settimeout(5)
                self._talk(c)
            except OSError:
                return
            except Exception:
                pass
    def _read(self, f):
        a, b = f.read(2)
        n = b & 0x7F
        if n == 126:
            n = struct.unpack(">H", f.read(2))[0]
        key = f.read(4)
        return json.loads(mask(f.read(n), key).decode())
    def _talk(self, c):
        f = c.makefile("rb")
        key = ""
        while True:
            line = f.readline().decode("latin-1").strip()
            if line.lower().startswith("sec-websocket-key:"):
                key = line.split(":", 1)[1].strip()
            if not line:
                break
        acc = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        c.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nSec-WebSocket-Accept: %s\r\n\r\n" % acc).encode())
        def send(o):
            c.sendall(frame(json.dumps(o).encode(), 1, False))
        d = {"rpcVersion": 1}
        if self.password:
            d["authentication"] = {"salt": "s4lt", "challenge": "ch4llenge"}
        send({"op": 0, "d": d})
        got = self._read(f)
        if self.password and got["d"].get("authentication") != auth_string(self.password, "s4lt", "ch4llenge"):
            c.sendall(frame(struct.pack(">H", 4009), 8, False))
            c.close()
            return
        send({"op": 2, "d": {"negotiatedRpcVersion": 1}})
        data = {"GetStreamStatus": {"outputActive": self.live, "outputDuration": 61000, "outputSkippedFrames": 3,
                                    "outputTotalFrames": 3600, "outputBytes": 45000000},
                "GetRecordStatus": {"outputActive": False},
                "GetStats": {"cpuUsage": 12.4, "activeFps": 59.9, "availableDiskSpace": 204800.0,
                             "renderSkippedFrames": 1, "renderTotalFrames": 1000, "padding": "x" * 300},
                "GetCurrentProgramScene": {"currentProgramSceneName": "Main Camera"}}
        while True:
            m = self._read(f)
            kind = m["d"]["requestType"]
            self.asked.append(kind)
            c.sendall(frame(b"hi", 9, False))                  # a ping in between must be answered and skipped
            send({"op": 7, "d": {"requestId": m["d"]["requestId"], "requestStatus": {"result": True, "code": 100},
                                 "responseData": data[kind]}})
            self._read_pong(f)
    def _read_pong(self, f):
        a, b = f.read(2)
        f.read(4 + (b & 0x7F))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL %s: got %r want %r" % (name, got, want))
    check("mask round trip", mask(mask(b"hello world", b"abcd"), b"abcd"), b"hello world")
    check("auth", auth_string("pw", "salt", "chal"), base64.b64encode(hashlib.sha256(
        base64.b64encode(hashlib.sha256(b"pwsalt").digest()) + b"chal").digest()).decode())
    fake = FakeObs("open sesame")
    clock = {"t": 100.0}
    opts = {"password": "open sesame", "port": fake.port}
    a = App(persist=False, now=lambda: clock["t"], options=lambda: dict(DEFAULTS, **opts))
    a.tick()
    s = a.snapshot()
    check("live", (s["state"], s["time"], s["scene"], s["fps"], s["disk"], s["render"]),
          ("live", "00:01:01", ("S", "MAIN CAMERA"), 60, 200, 0.1))
    clock["t"] += 2
    a.tick()
    check("second poll", a.snapshot()["state"], "live")
    check("only read-only requests", set(fake.asked) <= set(READ_ONLY), True)
    try:
        a.obs.ask("StartStream")
        check("refuses", "sent", "ValueError")
    except ValueError:
        pass
    check("password never in a snapshot", "sesame" in repr(a.snapshot()), False)
    opts["password"] = "nope"
    a.tick()
    check("wrong password", a.snapshot()["state"], "wrong")
    opts["password"] = ""
    a.tick()
    check("needs password", a.snapshot()["state"], "password")
    fake.srv.close()
    opts.update(password="x", port=1)
    a.tick()
    check("not running", a.snapshot()["state"], "off")
    b = App(persist=False, now=lambda: clock["t"])
    base = dict(live=True, again=False, live_ms=0, skipped=0, total=1000, bytes=0, rec=False, paused=False, rec_ms=0,
                cpu=1, fps=60, disk=0, r_skip=0, r_total=0, scene="")
    b.take(base, 0.0)
    b.take(dict(base, total=1600, skipped=12, bytes=7500000), 10.0)
    check("rates", (b.snapshot()["drop"], b.snapshot()["mbps"], b.snapshot()["drops"]), (2.0, 6.0, (12,)))
    b.take(dict(base, live=False, rec=True, rec_ms=3723000), 11.0)
    check("rec only", (b.snapshot()["state"], b.snapshot()["time"], b.snapshot()["drop"]), ("rec", "01:02:03", 0.0))
    b.on_key("F13")
    check("view", b.meters, True)
    check("disk", (disk_text(214), disk_text(18000)), ("214 GB", "17.6 TB"))
    check("keys", sorted(KEYS), [0x7C])
    check("quit key", QUIT_KEY, False)
    shots = [s for _, s in previews()] + demo()
    shots += [sample(x) for x in ("looking", "password", "wrong", "rec", "idle")]
    shots += [dict(sample("rec"), paused=True), dict(sample("live"), again=True, scene=("R", ("f" * 160,) * 15), drop=100.0),
              sample("live", meters=True, drop=30.0, rec=False)]
    start = time.perf_counter()
    for s in shots:
        cv = render(s)
        check("safe area", any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)
                               for k in range(3)), False)
    check("fast", (time.perf_counter() - start) / len(shots) < 0.1, True)
    print("obsstatus sim:", "ok" if ok else "FAILED")
    return ok
