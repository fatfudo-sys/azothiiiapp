"""ROG AZOTH II Taipei Bus Arrivals -- when your bus comes, for the stops you watch.

One card per route and stop: the route big, where it is heading, the stop, and the estimated arrival ("3 分",
"進站中", "未發車", "末班駛離", "今日停駛"). A list view shows four at a time. A short beep when a watched bus is two
minutes away or less (once for each bus; it can be switched off).
Chinese text is drawn with the Windows font "Microsoft JhengHei" (through GDI); elsewhere the English names are shown.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next card   INS+LEFT previous card   INS+ENTER cards / list   INS+ESC quit
  Spare keys: F9 next   F10 previous   F11 cards / list   F12 quit
Data: Taipei City open data bus feeds (tcgbusfs.blob.core.windows.net, no key): estimated times every 30 or 60 s;
the route and stop lists once a day, kept in the app's folder so names can be matched offline.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, codecs, datetime, gzip, re, unicodedata
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
# hold INS (see the kit README): tap = next card, INS+< / > = previous / next, INS+ENTER = list
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
BASE = "https://tcgbusfs.blob.core.windows.net/blobbus/"
URL_EST, URL_STOPS, URL_ROUTES = BASE + "GetEstimateTime.gz", BASE + "GetStop.gz", BASE + "GetRoute.gz"
OPTS = {"stops": [], "every": 30, "beep": True}
MAX_LINES, MAX_CARDS = 10, 20
NAMES_RETRY = 600                              # a failed download of the name lists is tried again after ten minutes
ACCENT = SYS_GREEN
BIG_PX, MID_PX, SMALL_PX = 16, 13, 12         # Chinese text heights in pixels
ELLIPSIS = chr(0x2026)
CACHE_NAME = "taipeibus_names.json.gz"

# ---------------------------------------------------------------- the data files
# Each file is gzip-compressed JSON: {"EssentialInfo": {...}, "BusInfo": [{...}, {...}, ...]} where every BusInfo row
# is a flat object. They are read as a stream and only the rows wanted are kept, so the whole file is never in memory.
OBJ = re.compile(r"\{[^{}]*\}")
SID = re.compile(r'"stopid"\s*:\s*"?(-?\d+)', re.I)

def feed_chunks(chunks, keep, limit=150_000_000):
    """Hand every flat {...} object in a stream of (maybe gzip) bytes to keep(text)."""
    unz, dec, tail, total, head = None, codecs.getincrementaldecoder("utf-8-sig")("replace"), "", 0, b""
    for raw in chunks:
        if head is not None:                                   # the first two bytes say whether it is gzip
            head += raw
            if len(head) < 2:
                continue
            raw, head = head, None
            if raw[:2] == b"\x1f\x8b":
                unz = zlib.decompressobj(16 + zlib.MAX_WBITS)
        data = unz.decompress(raw) if unz else raw
        total += len(data)
        if total > limit:
            raise ValueError("file too large")
        text = tail + dec.decode(data)
        end = text.rfind("}")
        if end < 0:
            tail = text
        else:
            for m in OBJ.finditer(text, 0, end + 1):
                keep(m.group())
            tail = text[end + 1:]
        if len(tail) > 1_000_000:
            raise ValueError("not a list of rows")

def row(text):
    """One BusInfo row with its keys in lower case (the feeds are not consistent: RouteID, routeId ...), or {}."""
    try:
        d = json.loads(text)
    except ValueError:
        return {}
    return {str(k).lower(): v for k, v in d.items()} if isinstance(d, dict) else {}

def as_int(v, default=None):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default

def estimates_from(chunks, want):
    """{(route id, stop id): seconds or a special code} for the wanted pairs. Codes: -1 not departed, -2 not stopping
    (traffic control), -3 last bus gone, -4 no service today."""
    out, sids = {}, {s for _, s in want}
    def keep(text):
        m = SID.search(text)                                   # most rows are skipped without parsing them
        if m and int(m.group(1)) not in sids:
            return
        d = row(text)
        rid, sid = as_int(d.get("routeid")), as_int(d.get("stopid"))
        if sid in sids and (rid, sid) in want:
            eta = as_int(d.get("estimatetime"))
            if eta is not None:
                out[(rid, sid)] = eta
    feed_chunks(chunks, keep)
    return out

def names_from(route_chunks, stop_chunks):
    """The two name lists, compact: routes {id: [name, name en, departure, destination, departure en, destination en]},
    stops [[id, route id, name, name en, direction 0/1, order], ...]."""
    routes, stops = {}, []
    def keep_route(text):
        d = row(text)
        rid = as_int(d.get("id"))
        if rid is not None and d.get("namezh"):
            routes[str(rid)] = [str(d.get(k) or "") for k in ("namezh", "nameen", "departurezh", "destinationzh",
                                                                "departureen", "destinationen")]
    def keep_stop(text):
        d = row(text)
        sid, rid = as_int(d.get("id")), as_int(d.get("routeid"))
        if sid is not None and rid is not None and d.get("namezh"):
            stops.append([sid, rid, str(d["namezh"]), str(d.get("nameen") or ""), as_int(d.get("goback"), 0),
                          as_int(d.get("seqno"), 0)])
    feed_chunks(route_chunks, keep_route)
    feed_chunks(stop_chunks, keep_stop)
    if not routes or not stops:
        raise ValueError("empty name lists")
    return {"routes": routes, "stops": stops}

def fetch_names():
    return names_from(_stream(URL_ROUTES), _stream(URL_STOPS))

def _stream(url, timeout=60):
    """The bytes of a download, 64 KB at a time (a generator, so nothing is read before it is needed)."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        while True:
            b = r.read(65536)
            if not b:
                return
            yield b

def fetch_estimates(want):
    return estimates_from(_stream(URL_EST), want)

# ---------------------------------------------------------------- matching what the user typed
def norm(s):
    """For comparing names: full-width to half-width, 台 = 臺, no spaces, upper case."""
    s = unicodedata.normalize("NFKC", s or "").replace("台", "臺")
    return "".join(s.split()).upper()

def parse_line(line):
    """"307@臺北車站" or "307@臺北車站@撫遠街" (only the direction toward that destination) -> (route, stop, toward)."""
    parts = [p.strip() for p in unicodedata.normalize("NFKC", line or "").split("@")]
    if len(parts) < 2 or not parts[0] or not parts[1]:
        return None
    return parts[0], parts[1], parts[2] if len(parts) > 2 else ""

def resolve(lines, names):
    """The cards for the watched lines: one for each direction of the route that stops there (or one with an error)."""
    routes, cards = names["routes"], []
    by_name = {}
    for rid, r in routes.items():
        for n in {norm(r[0]), norm(r[1])} - {""}:
            by_name.setdefault(n, []).append(int(rid))
    for line in [x for x in lines if x.strip()][:MAX_LINES]:
        p = parse_line(line)
        if not p:
            cards.append(dict(line=line, err="format"))
            continue
        rids = by_name.get(norm(p[0]))
        if not rids:
            cards.append(dict(line=line, err="route"))
            continue
        q, toward = norm(p[1]), norm(p[2])
        cand = [s for s in names["stops"] if s[1] in rids]
        for test in (lambda n: n == q, lambda n: n.startswith(q), lambda n: q in n):
            hit = [s for s in cand if test(norm(s[2])) or test(norm(s[3]))]
            if hit:
                break
        best = {}
        for s in sorted(hit, key=lambda s: (s[1], s[4], s[5])):
            best.setdefault((s[1], s[4]), s)                   # the first matching stop of each direction
        found = []
        for (rid, go), s in sorted(best.items()):
            r = routes.get(str(rid), [""] * 6)
            dest, dest_en = (r[3], r[5]) if go == 0 else (r[2], r[4])
            if toward and toward not in norm(dest) and toward not in norm(dest_en):
                continue
            found.append(dict(line=line, err="", rid=rid, sid=s[0], route=r[0], route_en=r[1], dest=dest, dest_en=dest_en,
                              stop=s[2], stop_en=s[3]))
        cards.extend(found or [dict(line=line, err="stop")])
    return cards[:MAX_CARDS]

def eta_state(sec):
    """(kind, minutes) for an estimate in seconds, or a special code, or None when the feed has no row."""
    if sec is None:
        return "none", 0
    if sec < 0:
        return {-1: "notyet", -2: "skip", -3: "last", -4: "off"}.get(sec, "none"), 0
    if sec < 60:
        return "now", 0
    return "min", sec // 60

STATUS = {"now": ("進站中", "ARRIVING"), "notyet": ("未發車", "NOT DEPARTED"), "skip": ("交管不停靠", "NOT STOPPING"),
          "last": ("末班駛離", "LAST BUS GONE"), "off": ("今日停駛", "NO SERVICE"), "none": ("暫無資料", "NO ESTIMATE")}
ERRORS = {"format": "NEEDS ROUTE AND STOP", "route": "ROUTE NOT FOUND", "stop": "STOP NOT FOUND"}
SHORT = {"now": "NOW", "notyet": "NOT YET", "skip": "SKIP", "last": "ENDED", "off": "NO SVC", "none": "--"}

def eta_color(kind, mins):
    if kind == "now" or (kind == "min" and mins <= 2):
        return SYS_ORANGE
    if kind == "min":
        return SYS_GREEN if mins <= 10 else LABEL
    return {"notyet": GRAY1, "skip": SYS_ORANGE, "last": SYS_RED, "off": SYS_RED}.get(kind, GRAY2)

def beep_due(armed, key, sec):
    """The beep rule, once for each bus: a card is armed until its bus is two minutes away or less, then beeps once and
    stays quiet until the estimate jumps above three minutes again (that bus has passed) or turns into a code."""
    if sec is not None and 0 <= sec <= 120:
        if armed.get(key, True):
            armed[key] = False
            return True
        return False
    if sec is None or sec < 0 or sec > 180:
        armed[key] = True
    return False

def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with the ASCII fallback."""
    WB, HB = 256, 24                                           # the drawing surface
    def __init__(self, face="Microsoft JhengHei"):
        gdi32 = ctypes.windll.gdi32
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
        self.g, self.face, self.fonts = gdi32, face, {}
        self.dc = gdi32.CreateCompatibleDC(None)
        bmi = BMI(ctypes.sizeof(BMI), self.WB, -self.HB, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        if not bmp or not self.bits.value:
            raise OSError("CreateDIBSection failed")
        gdi32.SelectObject(self.dc, bmp)
        gdi32.SetBkMode(self.dc, 1)
        gdi32.SetTextColor(self.dc, 0xFFFFFF)
        self.buf = (ctypes.c_ubyte * (self.WB * self.HB * 4)).from_address(self.bits.value)
    def _use(self, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4): grey edges, no colour fringes
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, self.face)
        self.g.SelectObject(self.dc, self.fonts[px])
    def width(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows)."""
    def __init__(self, table):
        self.t = table
    def width(self, s, px):
        g = self.t.get(str(px), {})
        return sum(g[ch][0] if ch in g else px // 2 for ch in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for ch in s:
            adv, rr = g.get(ch, (px // 2, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: ASCII fallback
        return None


DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def drawable(s):
    """Can the kit's own typeface draw this route name (307, 1503, BL25 ...)?"""
    return bool(s) and all(ch in DRAWABLE for ch in unicodedata.normalize("NFKC", s).upper())

def clip(measure, text, width):
    """The text cut to fit `width` pixels, with an ellipsis when something was cut."""
    if measure(text) <= width:
        return text
    while text and measure(text + ELLIPSIS) > width:
        text = text[:-1]
    return text + ELLIPSIS

# ---------------------------------------------------------------- the app
LIST_ROWS, ROW_H, ROUTE_W = 4, 18, 31

class App:
    def __init__(self, now=time.time, mono=time.monotonic, text=None, fetch_est=fetch_estimates,
                 fetch_list=fetch_names, beeper=beep, clock_text=None, persist=True):
        self.now, self.mono, self.persist = now, mono, persist
        self.clock_text = clock_text or (lambda t: time.strftime("%H:%M", time.localtime(t)))
        self.fetch_est, self.fetch_list, self.beeper = fetch_est, fetch_list, beeper
        self.text, self.text_ready = text, text is not None
        self.cache_path = os.path.join(os.path.dirname(SAVE), CACHE_NAME)
        self.opts, self.opts_at = dict(OPTS), -1e9
        self.names, self.names_try, self.names_exc = None, -1e9, None
        self.poller = Poller(self._fetch, OPTS["every"], 30)
        self.idx, self.list, self.n = 0, False, 0
        self.armed, self.rasters = {}, {}
        self.hint_until = mono() + 8
    def start(self):
        self._options()
        self.poller.start()
    def stop(self): pass
    def _options(self):
        m = self.mono()
        if self.persist and m - self.opts_at > 5:
            self.opts_at = m
            o = load_options(OPTS)
            o["stops"] = [str(x).strip() for x in o["stops"] if str(x).strip()][:MAX_LINES] \
                if isinstance(o["stops"], list) else []
            o["every"] = 60 if o["every"] == 60 else 30
            changed = o["stops"] != self.opts["stops"]
            self.opts = o
            self.poller.every = o["every"]
            if changed:
                self.poller.poke()                             # new stops: look them up now, not in a minute
        return self.opts
    # -- the name lists, kept for a day in the app's folder
    def _today(self):
        return time.strftime("%Y-%m-%d", time.localtime(self.now()))
    def _load_cache(self):
        try:
            with gzip.open(self.cache_path, "rt", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d.get("routes"), dict) and isinstance(d.get("stops"), list):
                return d
        except (OSError, ValueError, EOFError, AttributeError):
            pass
        return None
    def _save_cache(self, d):
        try:
            with gzip.open(self.cache_path + ".tmp", "wt", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(self.cache_path + ".tmp", self.cache_path)
        except OSError:
            pass
    def _ensure_names(self):
        if self.names is None and self.persist:
            self.names = self._load_cache()
        day = self._today()
        if (self.names is None or self.names.get("day") != day) and self.mono() - self.names_try >= NAMES_RETRY:
            self.names_try = self.mono()
            try:
                d = self.fetch_list()
                d["day"] = day
                self.names, self.names_exc = d, None
                if self.persist:
                    self._save_cache(d)
            except Exception as e:                             # yesterday's lists are still good enough
                self.names_exc = e
        if self.names is None:
            raise self.names_exc or ValueError("no stop list")
    def _fetch(self):
        self._ensure_names()
        key = tuple(self.opts["stops"])
        cards = resolve(key, self.names)
        want = {(c["rid"], c["sid"]) for c in cards if not c["err"]}
        return dict(key=key, cards=cards, est=self.fetch_est(want) if want else {})
    # -- keys
    def on_key(self, key):
        n = self.n or 1
        if key == "F9":
            self.idx = (self.idx + 1) % n
        elif key == "F10":
            self.idx = (self.idx - 1) % n
        elif key == "F11":
            self.list = not self.list
        self.hint_until = self.mono() + 5
    # -- Chinese text
    def _engine(self):
        if not self.text_ready:
            self.text, self.text_ready = windows_text(), True
        return self.text
    def _r(self, s, px, width=None):
        """A raster of s at px pixels (cut to `width`), or None when there is no way to draw Chinese."""
        t = self._engine()
        if t is None or not s:
            return None
        key = (s, px, width)
        if key not in self.rasters:
            try:
                if len(self.rasters) > 400:
                    self.rasters.clear()
                self.rasters[key] = t.raster(clip(lambda x: t.width(x, px), s, width) if width else s, px)
            except Exception:
                self.text = None                               # GDI failed: English names from now on
                return None
        return self.rasters[key]
    def _width(self, s, px):
        t = self._engine()
        try:
            return t.width(s, px) if t else 0
        except Exception:
            return 0
    def _card(self, c, kind, mins, row, both=False):
        """Everything one card or list row draws (rasters for Chinese, ASCII text for the fallback). A list row names the
        stop, or where the bus heads when the line watches both directions (`both`)."""
        if c["err"]:
            return dict(err=ERRORS[c["err"]], line_r=self._r(c["line"], SMALL_PX, R - L), line=ascii_only(c["line"]),
                        how=self._r("格式：路線@站牌", SMALL_PX))
        route = c["route"]
        d = dict(err="", kind=kind, mins=mins, color=eta_color(kind, mins),
                 status=SHORT[kind] if row and kind != "min" else STATUS.get(kind, ("", ""))[1],
                 route=route.upper() if drawable(route) else ascii_only(c["route_en"]) or "?")
        if not drawable(route):
            d["route_r"] = self._r(route, SMALL_PX if row else BIG_PX, ROUTE_W if row else 84)
        d["rw"] = d["route_r"][0] if d.get("route_r") else smooth_width(d["route"], 9, 0.17)
        if row:
            label, label_en = ("往" + c["dest"], "TO " + ascii_only(c["dest_en"])) if both and c["dest"] else \
                (c["stop"], ascii_only(c["stop_en"]))
            if kind == "min":
                d["eta_r"], ew = self._r("分", SMALL_PX), smooth_width(str(mins), 9) + 2 + self._width("分", SMALL_PX)
            else:
                d["eta_r"] = self._r(STATUS[kind][0], SMALL_PX)
                ew = self._width(STATUS[kind][0], SMALL_PX) if d["eta_r"] else smooth_width(d["status"], 7)
            if kind == "min" and not d["eta_r"]:
                ew = smooth_width(str(mins), 9) + 2 + smooth_width("MIN", 7)
            d["x"] = L + 1 + min(ROUTE_W, d["rw"]) + 5                  # where the stop name starts
            d["stop_r"] = self._r(label, SMALL_PX, R - d["x"] - ew - 4)
            d["stop"] = label_en
        else:
            d["dest_r"] = self._r("往" + c["dest"], SMALL_PX, R - L) if c["dest"] else None
            d["stop_r"] = self._r(c["stop"], MID_PX, R - L)
            d["eta_r"] = self._r("分" if kind == "min" else STATUS[kind][0], MID_PX if kind == "min" else BIG_PX)
            d.update(dest=("TO " + ascii_only(c["dest_en"])) if c["dest_en"] else "", stop=ascii_only(c["stop_en"]))
        d["cjk"] = self._engine() is not None
        return d
    def view(self, data, at, err):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        o, m, now = self._options(), self.mono(), self.now()
        base = dict(hint=m < self.hint_until, list=self.list)
        if not o["stops"]:
            return dict(base, state="empty", ex=self._r("例如 307@臺北車站", SMALL_PX))
        if not data or data["key"] != tuple(o["stops"]):
            return dict(base, state="wait", err=err, names=self.names is not None)
        secs = []
        for c in data["cards"]:
            sec = None if c["err"] else data["est"].get((c["rid"], c["sid"]))
            if sec is not None and sec >= 0:
                sec = max(0, sec - int(now - at))              # the estimate counts down between downloads
            secs.append(sec)
            if not c["err"] and beep_due(self.armed, (c["rid"], c["sid"]), sec) and o["beep"]:
                self.beeper((1319, 110), (1760, 170))
        n = self.n = len(data["cards"])
        self.idx %= n
        if self.list:
            first = self.idx // LIST_ROWS * LIST_ROWS
            shown = range(first, min(n, first + LIST_ROWS))
        else:
            shown = [self.idx]
        lines = [c["line"] for c in data["cards"]]
        cards = tuple((i, self._card(data["cards"][i], *eta_state(secs[i]), self.list,
                                     lines.count(data["cards"][i]["line"]) > 1)) for i in shown)
        return dict(base, state="ok", i=self.idx, n=n, cards=cards, err=bool(err),
                    old=now - at > 3 * o["every"] + 30, at=self.clock_text(at))
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err)

# ---------------------------------------------------------------- drawing
def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    _, rows = r
    lim = X1 + 1 - x
    for dy, row_ in enumerate(rows):
        for dx, ch in enumerate(row_[:lim]):
            if ch != "0":
                cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)

HINT, HINT_LIST = "INS NEXT  INS+3 LIST", "INS NEXT  INS+3 CARDS"     # INS+3 = INS+ENTER, shorter to show

def render_card(cv, s, c):
    rsmooth(cv, "%d/%d" % (s["i"] + 1, s["n"]), R, 2, 7, LABEL2, 0.15)
    rsmooth(cv, "OLD" if s["old"] else s["at"], R, 11, 7, SYS_ORANGE if s["old"] or s["err"] else LABEL2, 0.15)
    if c["err"]:
        if c["line_r"]:
            blit(cv, c["line_r"], L, 4, LABEL)
        else:
            draw_smooth(cv, c["line"][:16], L, 4, 8, LABEL)
        draw_smooth(cv, c["err"], L, 28, 8, SYS_ORANGE, 0.16)
        draw_smooth(cv, "CHECK THE STORE PAGE", L, 42, 7, LABEL2)
        if c["how"]:
            blit(cv, c["how"], L, 52, LABEL2)
        return
    if c.get("route_r"):
        blit(cv, c["route_r"], L, 0, ACCENT)
    else:
        size = fit_size(c["route"], 84, (16, 13, 11, 9), 0.17)
        draw_smooth(cv, c["route"], L, 3 + (16 - size) // 2, size, ACCENT, 0.17)
    if c["cjk"]:
        if c["dest_r"]:
            blit(cv, c["dest_r"], L, 22, LABEL2)
        blit(cv, c["stop_r"], L, 36, LABEL)
    else:
        draw_smooth(cv, clip(lambda t: smooth_width(t, 7), c["dest"], R - L), L, 24, 7, LABEL2)
        draw_smooth(cv, clip(lambda t: smooth_width(t, 8), c["stop"] or "?", R - L), L, 38, 8, LABEL)
    if c["kind"] == "min":
        num = str(c["mins"])
        draw_smooth(cv, num, L, 54, 22, c["color"], 0.17)
        x = L + smooth_width(num, 22, 0.17) + 4
        if c["eta_r"]:
            blit(cv, c["eta_r"], x, 60, c["color"])
        else:
            draw_smooth(cv, "MIN", x, 68, 8, c["color"], 0.16)
    elif c["eta_r"]:
        blit(cv, c["eta_r"], L, 55, c["color"])
    else:
        draw_smooth(cv, c["status"], L, 60, fit_size(c["status"], R - L, (12, 10, 8), 0.16), c["color"], 0.16)

def render_row(cv, s, i, c, y):
    if i == s["i"]:
        cv.rrect(X0 + 1, y - 1, X1 - X0 - 1, ROW_H - 1, 4, GRAY6)
    if c["err"]:
        if c["line_r"]:
            blit(cv, c["line_r"], L + 1, y, GRAY1)
        else:
            draw_smooth(cv, c["line"][:14], L + 1, y + 4, 8, GRAY1)
        rsmooth(cv, "?", R - 1, y + 4, 9, SYS_ORANGE, 0.17)
        return
    if c.get("route_r"):
        blit(cv, c["route_r"], L + 1, y, ACCENT)
    else:
        draw_smooth(cv, c["route"], L + 1, y + 3, fit_size(c["route"], ROUTE_W - 2, (9, 8, 7), 0.17), ACCENT, 0.17)
    xr = R - 1
    if c["kind"] == "min":
        if c["eta_r"]:
            blit(cv, c["eta_r"], xr - c["eta_r"][0] + 1, y, c["color"])
            xr -= c["eta_r"][0] + 2
        else:
            rsmooth(cv, "MIN", xr, y + 5, 7, c["color"], 0.15)
            xr -= smooth_width("MIN", 7) + 2
        rsmooth(cv, str(c["mins"]), xr, y + 3, 9, c["color"], 0.17)
    elif c["eta_r"]:
        blit(cv, c["eta_r"], xr - c["eta_r"][0] + 1, y, c["color"])
    else:
        rsmooth(cv, c["status"], xr, y + 4, 7, c["color"], 0.15)
    if c["cjk"]:
        if c["stop_r"]:
            blit(cv, c["stop_r"], c["x"], y, LABEL)
    else:
        w = R - c["x"] - 4 - (smooth_width(str(c["mins"]), 9) + 2 + smooth_width("MIN", 7) if c["kind"] == "min" else
                              smooth_width(c["status"], 7))
        draw_smooth(cv, clip(lambda t: smooth_width(t, 7), c["stop"], w), c["x"], y + 5, 7, LABEL)

def render(s):
    cv = Canvas()
    if s["state"] in ("empty", "wait"):
        csmooth(cv, "BUS", 6, 14, ACCENT, 0.17)
        if s["state"] == "empty":
            csmooth(cv, "NO STOPS YET", 28, 9, LABEL, 0.16)
            csmooth(cv, "ON THE STORE PAGE", 42, 7, LABEL2)
            if s["ex"]:
                blit(cv, s["ex"], CX - s["ex"][0] // 2, 52, LABEL2)
        else:
            csmooth(cv, "LOADING" if s["names"] else "LOADING STOPS", 30, 9, LABEL, 0.16)
            csmooth(cv, ("NO DATA: " + s["err"].upper())[:24] if s["err"] else "TAIPEI OPEN DATA", 46, 7,
                    SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, HINT if s["hint"] else "TAIPEI CITY OPEN DATA", GRAY1 if s["hint"] else GRAY2)
        return cv
    if s["list"]:
        for k, (i, c) in enumerate(s["cards"]):
            render_row(cv, s, i, c, 2 + k * ROW_H)
        if s["hint"]:
            footer(cv, HINT_LIST)
        elif s["n"] > LIST_ROWS:
            footer(cv, "%d-%d / %d" % (s["cards"][0][0] + 1, s["cards"][-1][0] + 1, s["n"]), GRAY2)
    else:
        render_card(cv, s, s["cards"][0][1])
        if s["hint"]:
            cv.rect(X0, 75, X1 - X0 + 1, H - 75, BLACK)
            footer(cv, HINT)
    return cv

# ---------------------------------------------------------------- previews and checks
# rows shaped like the real feeds (made up for the checks: the ids and times are not real)
ESSENTIAL = {"Location": {"name": "臺北市"}, "UpdateTime": "2026-12-02 08:15:30", "CoordinateSystem": "WGS84",
             "Version": 1.0}
SAMPLE_ROUTES = [
    {"Id": 10417, "providerId": 100, "providerName": "首都客運", "nameZh": "307", "nameEn": "307", "departureZh": "莒光",
     "destinationZh": "撫遠街", "departureEn": "Juguang", "destinationEn": "Fuyuan St."},
    {"Id": 10785, "nameZh": "紅30", "nameEn": "R30", "departureZh": "捷運圓山站", "destinationZh": "美麗華",
     "departureEn": "MRT Yuanshan Sta.", "destinationEn": "Miramar"},
    {"Id": 15132, "nameZh": "棕9", "nameEn": "BR9", "departureZh": "景美", "destinationZh": "師大分部",
     "departureEn": "Jingmei", "destinationEn": "NTNU Gongguan Campus"},
    {"Id": 11120, "nameZh": "299", "nameEn": "299", "departureZh": "輔大", "destinationZh": "永春高中",
     "departureEn": "Fu Jen Univ.", "destinationEn": "Yongchun Senior High School"},
    {"Id": 11262, "nameZh": "262", "nameEn": "262", "departureZh": "民生社區", "destinationZh": "中和",
     "departureEn": "Minsheng Community", "destinationEn": "Zhonghe"}]
SAMPLE_STOPS = [
    {"Id": 36231, "routeId": 10417, "nameZh": "臺北車站", "nameEn": "Taipei Main Sta.", "seqNo": 30, "goBack": "0"},
    {"Id": 36232, "routeId": 10417, "nameZh": "臺北車站", "nameEn": "Taipei Main Sta.", "seqNo": 18, "goBack": "1"},
    {"Id": 36240, "routeId": 10417, "nameZh": "臺北車站(忠孝)", "nameEn": "Taipei Main Sta.(Zhongxiao)", "seqNo": 31,
     "goBack": "0"},
    {"Id": 51002, "routeId": 10785, "nameZh": "捷運圓山站", "nameEn": "MRT Yuanshan Sta.", "seqNo": 1, "goBack": "0"},
    {"Id": 51090, "routeId": 10785, "nameZh": "美麗華", "nameEn": "Miramar", "seqNo": 22, "goBack": "0"},
    {"Id": 61200, "routeId": 15132, "nameZh": "師大分部", "nameEn": "NTNU Gongguan Campus", "seqNo": 25, "goBack": "0"},
    {"Id": 70011, "routeId": 11120, "nameZh": "公館", "nameEn": "Gongguan", "seqNo": 40, "goBack": "0"},
    {"Id": 70012, "routeId": 11120, "nameZh": "公館", "nameEn": "Gongguan", "seqNo": 12, "goBack": "1"},
    {"Id": 80400, "routeId": 11262, "nameZh": "中正紀念堂", "nameEn": "C.K.S. Memorial Hall", "seqNo": 15, "goBack": "1"}]
SAMPLE_EST = [
    {"RouteID": 10417, "StopID": 36231, "EstimateTime": "200", "GoBack": "0"},
    {"RouteID": 10417, "StopID": 36232, "EstimateTime": "-1", "GoBack": "1"},
    {"RouteID": 10785, "StopID": 51002, "EstimateTime": "40", "GoBack": "0"},
    {"RouteID": 15132, "StopID": 61200, "EstimateTime": "-3", "GoBack": "0"},
    {"RouteID": 11120, "StopID": 70011, "EstimateTime": "610", "GoBack": "0"},
    {"RouteID": 11262, "StopID": 80400, "EstimateTime": "-4", "GoBack": "1"},
    {"RouteID": 99999, "StopID": 36231, "EstimateTime": "5", "GoBack": "0"}]
SAMPLE_LINES = ["307@台北車站", "紅30＠圓山", "棕9@師大分部", "299@公館@永春", "262@中正紀念堂"]
SAMPLE_NOW = 1796170530.0                     # 2026-12-02 00:15:30 UTC = 08:15:30 in Taipei

def gz(rows, chunk=97):
    """A feed as the server sends it: gzip-compressed JSON, cut into small chunks to test the stream reader."""
    data = gzip.compress(json.dumps({"EssentialInfo": ESSENTIAL, "BusInfo": rows}, ensure_ascii=False).encode("utf-8"),
                         mtime=0)
    return [data[i:i + chunk] for i in range(0, len(data), chunk)]

# glyphs of the sample text (WenQuanYi Zen Hei, anti-aliased), so that the previews can show Chinese without Windows:
# {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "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"
)

class FakeClock:
    def __init__(self):
        self.t, self.w0 = 1000.0, SAMPLE_NOW - 1000.0
    def mono(self): return self.t
    def wall(self): return self.w0 + self.t

def _app(text="glyphs", lines=SAMPLE_LINES, beeps=None):
    c = FakeClock()
    if text == "glyphs":
        text = GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    a = App(now=c.wall, mono=c.mono, text=text, fetch_est=lambda want: estimates_from(gz(SAMPLE_EST), want),
            clock_text=lambda t: time.strftime("%H:%M", time.gmtime(t + 8 * 3600)),
            fetch_list=lambda: names_from(gz(SAMPLE_ROUTES), gz(SAMPLE_STOPS)),
            beeper=(lambda *t: beeps.append(t)) if beeps is not None else (lambda *t: None), persist=False)
    a.opts = dict(OPTS, stops=list(lines))
    a.hint_until = 0
    return a, c

class BoxText:
    """For the checks: every character a full box, 13 px wide (Chinese) or 7 px (anything else)."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 7 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def previews():
    a, c = _app()
    data = a._fetch()
    one = a.view(data, c.wall() - 10, "")
    a.on_key("F9"); a.on_key("F9"); a.hint_until = 0
    two = a.view(data, c.wall() - 10, "")
    a.on_key("F10"); a.on_key("F10"); a.on_key("F11"); a.hint_until = 0
    three = a.view(data, c.wall() - 10, "")
    return [("1_card.png", one), ("2_arriving.png", two), ("3_list.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # the stream reader: gzip or plain, any chunk size, nested header ignored, multi-byte characters split anywhere
    est_want = {(10417, 36231), (10417, 36232), (10785, 51002), (15132, 61200), (11262, 80400)}
    want_est = {(10417, 36231): 200, (10417, 36232): -1, (10785, 51002): 40, (15132, 61200): -3, (11262, 80400): -4}
    for size in (1, 7, 97, 100000):
        check("estimates, chunks of %d" % size, estimates_from(gz(SAMPLE_EST, size), est_want), want_est)
    plain = json.dumps({"EssentialInfo": ESSENTIAL, "BusInfo": SAMPLE_STOPS}, ensure_ascii=False).encode("utf-8")
    got = []
    feed_chunks([plain[i:i + 5] for i in range(0, len(plain), 5)], lambda t: got.append(row(t).get("namezh")))
    check("plain JSON, UTF-8 split across chunks", [g for g in got if g], [s["nameZh"] for s in SAMPLE_STOPS])
    check("a row's keys in any case", (row('{"RouteId": 1, "stopID": "2"}'), row("{bad}")), ({"routeid": 1, "stopid": "2"}, {}))
    try:
        feed_chunks([b"{" + b"x" * 1_100_000], lambda t: None)
        check("garbage is refused", "accepted", "error")
    except ValueError:
        pass
    names = names_from(gz(SAMPLE_ROUTES), gz(SAMPLE_STOPS))
    check("name lists", (len(names["routes"]), len(names["stops"]), names["routes"]["10417"][:4],
                         names["stops"][1]), (5, 9, ["307", "307", "莒光", "撫遠街"],
                                              [36232, 10417, "臺北車站", "Taipei Main Sta.", 1, 18]))
    check("special codes", [eta_state(x) for x in (None, -1, -2, -3, -4, -9, 0, 59, 60, 179, 610)],
          [("none", 0), ("notyet", 0), ("skip", 0), ("last", 0), ("off", 0), ("none", 0), ("now", 0), ("now", 0),
           ("min", 1), ("min", 2), ("min", 10)])
    # matching what people type
    check("norm: full-width, 台 = 臺, spaces", (norm("台北 車站"), norm("ＢＲ９"), norm("臺北車站（忠孝）")),
          ("臺北車站", "BR9", "臺北車站(忠孝)"))
    check("lines", (parse_line("307@臺北車站"), parse_line("307＠臺北車站＠撫遠街"), parse_line("307"),
                    parse_line("@x")), (("307", "臺北車站", ""), ("307", "臺北車站", "撫遠街"), None, None))
    cards = resolve(SAMPLE_LINES + ["999@不存在", "307@不存在", "亂打"], names)
    check("cards", [(c.get("route"), c.get("stop"), c.get("dest"), c["err"]) for c in cards],
          [("307", "臺北車站", "撫遠街", ""), ("307", "臺北車站", "莒光", ""), ("紅30", "捷運圓山站", "美麗華", ""),
           ("棕9", "師大分部", "師大分部", ""), ("299", "公館", "永春高中", ""), ("262", "中正紀念堂", "民生社區", ""),
           (None, None, None, "route"), (None, None, None, "stop"), (None, None, None, "format")])
    check("exact name beats a longer one", [c["sid"] for c in resolve(["307@臺北車站@撫遠街"], names)], [36231])
    check("prefix match", [c["sid"] for c in resolve(["307@臺北車站(忠"], names)], [36240])
    check("English names work too", [c["sid"] for c in resolve(["R30@MRT YUANSHAN STA."], names)], [51002])
    check("at most ten lines", len(resolve(["307@臺北車站@莒光"] * 12, names)), 10)
    # the beep rule
    armed, rings = {}, []
    for sec in (400, 200, 130, 115, 60, 20, 0, 150, 100, 500, 110, -3, 90, None, 100):
        rings.append(beep_due(armed, "k", sec))
    check("beep once for each bus", [i for i, r in enumerate(rings) if r], [3, 10, 12, 14])
    check("a bus already close at the start beeps", beep_due({}, "k", 30), True)
    # the app, with the sample feeds
    beeps = []
    a, c = _app(BoxText(), beeps=beeps)
    v = a.view(None, 0.0, "URLError")
    check("nothing yet", (v["state"], v["err"], v["names"]), ("wait", "URLError", False))
    data = a._fetch()
    check("one fetch", (len(data["cards"]), sorted(data["est"].values())), (6, [-4, -3, -1, 40, 200, 610]))
    v = a.view(data, c.wall() - 10, "")
    k = v["cards"][0][1]
    check("first card", (v["state"], v["i"], v["n"], k["kind"], k["mins"], k["route"], v["old"], v["at"][1]),
          ("ok", 0, 6, "min", 3, "307", False, "8"))
    check("the arriving bus beeps once", (len(beeps), a.view(data, c.wall() - 10, "") is not None, len(beeps)), (1, True, 1))
    c.t += 140
    a.view(data, c.wall() - 150, "")
    check("the estimate counts down between downloads: 307 is now 50 s away and beeps", len(beeps), 2)
    a.opts["beep"] = False
    a.armed.clear()
    a.view(data, c.wall() - 150, "")
    check("beep switched off", len(beeps), 2)
    c.t += 300
    check("stale data is flagged", a.view(data, c.wall() - 400, "URLError")["old"], True)
    for key, want in (("F10", 5), ("F9", 0), ("F9", 1)):
        a.on_key(key)
        check("card after " + key, a.view(data, c.wall(), "")["i"], want)
    a.on_key("F11")
    v = a.view(data, c.wall(), "")
    check("list view: the page with the selected card", (v["list"], [i for i, _ in v["cards"]]), (True, [0, 1, 2, 3]))
    check("list view: both directions of a line say where they head", [cc["stop_r"][0] > 0 for _, cc in v["cards"][:3]],
          [True, True, True])
    b2, _ = _app(None)
    b2.text_ready, b2.list = True, True
    check("list rows in English", [cc["stop"] for _, cc in b2.view(b2._fetch(), c.wall(), "")["cards"]],
          ["TO FUYUAN ST.", "TO JUGUANG", "MRT YUANSHAN STA.", "NTNU GONGGUAN CAMPUS"])
    a.on_key("F10"); a.on_key("F10")
    check("list view, second page", [i for i, _ in a.view(data, c.wall(), "")["cards"]], [4, 5])
    a.opts = dict(OPTS, stops=["262@中正紀念堂"])
    check("changed stops wait for their own data", a.view(data, c.wall(), "")["state"], "wait")
    a.opts = dict(OPTS)
    check("no stops", a.view(data, c.wall(), "")["state"], "empty")
    b, c2 = _app(None)
    b.text_ready = True                                        # as if GDI were missing: English names
    vb = b.view(b._fetch(), c2.wall(), "")
    kb = vb["cards"][0][1]
    check("ASCII fallback", (kb["cjk"], kb["stop"], kb["dest"], kb["route"]),
          (False, "TAIPEI MAIN STA.", "TO FUYUAN ST.", "307"))
    b.on_key("F9"); b.on_key("F9")
    check("a Chinese route name falls back to its English one",
          b.view(b._fetch(), c2.wall(), "")["cards"][0][1]["route"], "R30")
    class Broken:
        def width(self, s, px): raise OSError("gdi")
        def raster(self, s, px): raise OSError("gdi")
    d, c3 = _app(Broken())
    vd = d.view(d._fetch(), c3.wall(), "")
    check("a failing GDI falls back", (vd["cards"][0][1]["cjk"], d.text), (False, None))
    e, c4 = _app(BoxText())
    e.fetch_list = lambda: (_ for _ in ()).throw(OSError("offline"))
    try:
        e._fetch(); check("no lists, no cache: an error", "data", "error")
    except OSError:
        pass
    e.names = dict(names, day="2026-12-01")
    check("yesterday's lists are used while the new ones fail", len(e._fetch()["cards"]), 6)
    check("and not tried again for ten minutes", e.mono() - e.names_try < NAMES_RETRY, True)
    check("clip", clip(lambda t: len(t) * 10, "一二三四五", 35), "一二" + ELLIPSIS)
    check("INS chords: the hint's INS+3 is INS+ENTER", (ins_table(KEYS, INS_KEYS)["INS+ENTER"],
                                                          ins_table(KEYS, INS_KEYS)["INS+3"]), ("F11", "F11"))
    for t in (HINT, HINT_LIST, "ON THE STORE PAGE", "CHECK THE STORE PAGE", "TAIPEI CITY OPEN DATA"):
        check("fits: " + t, smooth_width(t, 7) <= R - L, True)
    shots = [sn for _, sn in previews()]
    r = shots[0]["cards"][0][1]["stop_r"]
    check("glyph rasters for the previews", (len(r[1]) >= MID_PX, all(len(x) == r[0] for x in r[1])), (True, True))
    for sn in shots + [v, vb, vd, a.view(None, 0.0, ""), a.view(None, 0.0, "HTTPError"),
                       dict(shots[0], hint=True), dict(shots[2], hint=True),
                       dict(vb, list=True, cards=tuple((i, b._card(cc, "min", 12, True)) for i, cc in
                                                       enumerate(resolve(SAMPLE_LINES, names)[:4])))]:
        render(sn)
    a.opts = dict(OPTS, stops=["999@不存在", "x"])
    err_view = a.view(a._fetch(), c.wall(), "")
    render(err_view)
    a.on_key("F11")
    render(a.view(a._fetch(), c.wall(), ""))
    render(dict(a.view(None, 0.0, ""), state="empty", ex=None))
    class UnitGdi:                                             # notes the lengths GDI is given and when it is flushed
        calls = []
        def CreateFontW(self, *a): return 0
        def SelectObject(self, dc, obj): pass
        def GetTextExtentPoint32W(self, dc, s, n, size): self.calls.append(n)
        def TextOutW(self, dc, x, y, s, n): self.calls.append(n)
        def GdiFlush(self): self.calls.append("flush")
    g = object.__new__(GdiText)
    g.g, g.dc, g.face, g.fonts = UnitGdi(), 0, "", {}
    g.bits = g.buf = ctypes.create_string_buffer(GdiText.WB * GdiText.HB * 4)
    g.width("A\U0001F600", 12); g.raster("A\U0001F600", 12)
    check("GDI gets UTF-16 units, then is flushed", g.g.calls, [3, 3, 3, "flush"])
    print("taipeibus sim:", "ok" if ok else "FAILED")
    return ok
