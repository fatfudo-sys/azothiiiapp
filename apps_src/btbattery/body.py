"""ROG AZOTH II Bluetooth Battery.

The battery level of the Bluetooth devices paired with this PC, as liquid in little glass vials: green when full,
yellow below half, red when low. Only what Windows itself reports is shown; a device that reports nothing gets an empty
vial with a question mark, never a guess.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next device   INS+LEFT previous device   INS+ENTER read again now   INS+ESC quit   (F12 is not taken)
Data: one hidden PowerShell helper reads Windows' own device properties (Get-PnpDevice, Get-PnpDeviceProperty). It only
reads: nothing is connected, paired or changed, no network is used and nothing is sent anywhere.
Needs Windows 10 or later + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: re, unicodedata
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15"}
PER_PAGE = 3
CYCLE_S = 5                     # the highlighted device moves on by itself ...
MANUAL_S = 30                   # ... unless a key was used this recently
BG = (5, 12, 20)
GLASS, GLASS_SEL = (52, 74, 94), (224, 240, 255)
FULL, HALF, LOW, STALE = (40, 214, 170), (240, 196, 44), (255, 74, 70), (104, 122, 142)
# "no container" and the PC's own container: neither says that two nodes are the same device
NO_BOX = ("00000000-0000-0000-0000-000000000000", "00000000-0000-0000-ffff-ffffffffffff")

# ---------------------------------------------------------------- names (Latin with the kit typeface, others with GDI)
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper().replace("[", "(").replace("]", ")")
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def needs_font(s):
    """True when the text has letters the kit typeface cannot show even without accents (Chinese, kana, Hangul ...)."""
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

def utf16_len(s):
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f."""
    WB, HB = 256, 28
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")                         # our own instance: argtypes stay ours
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
                              ("GdiFlush", wt.BOOL, []),
                              ("GetTextExtentPoint32W", wt.BOOL, [wt.HDC, wt.LPCWSTR, ctypes.c_int,
                                                                  ctypes.POINTER(wt.SIZE)])):
            f = getattr(gdi32, fn); f.restype = res; f.argtypes = args
        self.g, self.fonts = gdi32, {}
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
    def _size(self, s, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 500, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz
    def width(self, s, px):
        return self._size(s, px).cx
    def raster(self, s, px):
        sz = self._size(s, px)
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: the kit typeface
        return None

class Names:
    """Turns a name into something render() can draw: ("K", latin) for the kit typeface or ("R", width, rows)."""
    def __init__(self, gdi=None):
        self.gdi, self.cache = gdi, {}
    def item(self, s, max_w, px, fallback):
        key = (s, max_w, px, fallback)
        out = self.cache.get(key)
        if out is None:
            if len(self.cache) > 200:
                self.cache.clear()
            out = None
            if self.gdi is not None and needs_font(s):
                try:
                    cut = s
                    while len(cut) > 1 and self.gdi.width(cut + ("" if cut == s else ".."), px) > max_w:
                        cut = cut[:-1]
                    out = ("R",) + self.gdi.raster(cut if cut == s else cut + "..", px)
                except Exception:
                    out = None
            if out is None:
                out = ("K", ascii_only(s) or fallback)
            self.cache[key] = out
        return out

def trim(s, max_w, size, weight=0.15):
    if smooth_width(s, size, weight) <= max_w:
        return s
    while s and smooth_width(s + "..", size, weight) > max_w:
        s = s[:-1]
    return s.rstrip() + ".."

def draw_item(cv, item, x, y, size, color, max_w, centre=None, weight=0.15):
    """A name from Names.item() with its capitals' top at y; centre = x of the middle instead of a left edge."""
    if item[0] == "R":
        w, rows = item[1], item[2]
        x = int(centre - min(w, max_w) / 2) if centre is not None else x
        for dy, row in enumerate(rows):
            for dx, ch in enumerate(row[:max_w]):
                if ch != "0" and X0 <= x + dx <= X1:
                    cv.blend(x + dx, y - 2 + dy, color, int(ch, 16) / 15.0)
    else:
        s = trim(item[1], max_w, size, weight)
        if centre is not None:
            csmooth(cv, s, y, size, color, weight, centre)
        else:
            draw_smooth(cv, s, x, y, size, color, weight)

# ---------------------------------------------------------------- the PowerShell helper (Windows PowerShell 5.1)
# Prints one JSON line with every Bluetooth device node, then sleeps. Non-ASCII is escaped as \uXXXX so the console's
# code page cannot spoil Chinese names. No double quotes anywhere: the whole script travels as one -Command argument.
PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
function Emit($o) {
  $j = $o | ConvertTo-Json -Compress -Depth 4
  $j = [regex]::Replace($j, '[^\x00-\x7f]', { param($m) '\u{0:x4}' -f [int][char]$m.Value })
  try { [Console]::Out.WriteLine($j); [Console]::Out.Flush() } catch { exit 0 }
}
$batt = '{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2'
$conn = '{83DA6326-97A6-4088-9453-A1923F573B29} 15'
while ($true) {
  try {
    $items = New-Object System.Collections.ArrayList
    $devs = Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'BTH*' -and $_.InstanceId -notlike 'BTH\MS_*' }
    foreach ($d in @($devs)) {
      if ($null -eq $d) { continue }
      $b = $null; $c = $null; $g = ''
      $keys = @($batt, $conn, 'DEVPKEY_Device_ContainerId')
      foreach ($p in @(Get-PnpDeviceProperty -InstanceId $d.InstanceId -KeyName $keys -ErrorAction SilentlyContinue)) {
        if ($null -eq $p.Data) { continue }
        if ($p.KeyName -like '*104EA319*') { $b = [int]$p.Data }
        elseif ($p.KeyName -like '*83DA6326*') { $c = [bool]$p.Data }
        else { $g = [string]$p.Data }
      }
      [void]$items.Add(@{ id = $d.InstanceId; name = $d.FriendlyName; batt = $b; conn = $c; box = $g })
    }
    Emit @{ items = @($items.ToArray()) }
  } catch { Emit @{ err = $_.Exception.Message } }
  Start-Sleep -Seconds __EVERY__
}
"""

def spawn_helper(every):
    """Start the hidden PowerShell helper; its stdout gives one JSON line every `every` seconds. Raises off Windows."""
    if os.name != "nt":
        raise OSError("needs Windows")
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    exe = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    if not os.path.exists(exe):
        exe = "powershell.exe"
    script = PS_SCRIPT.replace("__EVERY__", str(int(every)))
    # RemoteSigned, for this process only: Windows' own PnpDevice module can then load where scripts are switched off
    return subprocess.Popen([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned", "-Command", script],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=0x08000000)              # CREATE_NO_WINDOW

class Backoff:
    """When to (re)start the helper: soon after a long healthy run, later and later after quick failures."""
    def __init__(self):
        self.fails, self.next_at, self.started, self.got = 0, 0.0, 0.0, False
    def due(self, now):
        return now >= self.next_at
    def start(self, now):
        self.started, self.got = now, False
    def data(self):
        self.got, self.fails = True, 0
    def exited(self, now):
        if self.got and now - self.started >= 30:
            self.next_at = now + 2
        else:
            self.fails += 1
            self.next_at = now + min(600, 10 * 2 ** min(8, self.fails - 1))
    def reset(self):
        self.fails, self.next_at = 0, 0.0

# ---------------------------------------------------------------- what the helper said
def clean(v, n=80):
    if not isinstance(v, str):
        return ""
    return " ".join("".join(c if c >= " " and c != "\x7f" else " " for c in v).split())[:n]

def parse_line(line):
    """One line from the helper -> ("items", [device nodes]), ("err", text) or None for anything unusable."""
    if isinstance(line, bytes):
        line = line.decode("utf-8", "replace")
    try:
        d = json.loads(line.strip().lstrip("\ufeff"))
    except (ValueError, AttributeError):
        return None
    if not isinstance(d, dict):
        return None
    if "err" in d:
        return ("err", clean(d.get("err"), 60) or "error")
    items = d.get("items")
    if isinstance(items, dict):                       # PowerShell may write a one-item list as the item itself
        items = [items]
    if not isinstance(items, list):
        return None
    return ("items", [i for i in items[:400] if isinstance(i, dict)])

def level_of(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return int(v) if 0 <= v <= 100 else None

def kind_of(name):
    s = name.upper()
    for kind, words in (("audio", ("HEADSET", "HEADPHONE", "BUDS", "AIRPODS", "EARPHONE", "WH-", "WF-", "耳機", "耳机")),
                        ("pad", ("CONTROLLER", "GAMEPAD", "GAME PAD", "DUALSENSE", "DUALSHOCK", "XBOX", "JOY-CON",
                                 "手把", "手柄")),
                        ("mouse", ("MOUSE", "MX MASTER", "MX ANYWHERE", "TRACKBALL", "HARPE", "KERIS", "GLADIUS",
                                   "滑鼠", "鼠标")),
                        ("keys", ("KEYBOARD", "KEYS", "AZOTH", "FALCHION", "KEYCHRON", "鍵盤", "键盘")),
                        ("speaker", ("SPEAKER", "SOUNDBAR", "喇叭", "音箱")),
                        ("phone", ("PHONE", "PIXEL", "GALAXY S", "手機", "手机"))):
        if any(w in s for w in words):
            return kind
    return "other"

def group(items):
    """Device nodes -> one entry per physical device: {"name", "batt", "conn", "kind"}.
    A headset shows up as several nodes (the device itself and one per service) that share a "container"; the battery
    level may sit on any of them. Nodes without a device node of their own (adapters, enumerators) are left out."""
    boxes = {}
    for it in items:
        iid = clean(it.get("id"), 300).upper()
        if not iid.startswith("BTH") or iid.startswith("BTH\\"):
            continue
        box = clean(it.get("box")).lower().strip("{}")
        if not box or box in NO_BOX:
            found = re.search(r"(?:DEV_|&)([0-9A-F]{12})(?:\\|_|&|$)", iid)
            box = found.group(1) if found else iid
        boxes.setdefault(box, []).append((bool(re.match(r"BTH(ENUM|LE)\\DEV_", iid)), it))
    out = []
    for nodes in boxes.values():
        own = [it for is_dev, it in nodes if is_dev]
        if not own:
            continue
        nodes = own + [it for is_dev, it in nodes if not is_dev]
        name = next((clean(it.get("name")) for it in nodes if clean(it.get("name"))), "")
        batt = next((level_of(it.get("batt")) for it in nodes if level_of(it.get("batt")) is not None), None)
        conns = [it.get("conn") for it in nodes if isinstance(it.get("conn"), bool)]
        out.append({"name": name, "batt": batt, "conn": any(conns) if conns else None, "kind": kind_of(name)})
    out.sort(key=lambda d: (d["conn"] is False, d["batt"] is None, d["name"].upper()))
    return out

# ---------------------------------------------------------------- the app
OPTION_DEFAULTS = {"every": 180, "low": 20, "connected_only": False}
EVERY = (60, 180, 600)

def clamp_options(o):
    out = dict(OPTION_DEFAULTS, **(o or {}))
    out["every"] = out["every"] if out["every"] in EVERY else 180
    low = out["low"]
    out["low"] = int(max(5, min(50, low))) if isinstance(low, (int, float)) and math.isfinite(low) else 20
    return out

class App:
    def __init__(self, now=time.monotonic, options=None, spawn=spawn_helper, text=None, persist=True):
        self.now, self.persist, self.spawn = now, persist, spawn
        self.opts = clamp_options(options)
        self.names = Names(text)
        self.lock, self.quit, self.again = threading.Lock(), threading.Event(), threading.Event()
        self.devs, self.got_at, self.error, self.proc = None, 0.0, "", None
        self.backoff = Backoff()
        self.sel, self.touched = 0, -1e9

    def start(self):
        if self.persist:
            self.opts = clamp_options(load_options(OPTION_DEFAULTS))
        if self.names.gdi is None:
            self.names.gdi = windows_text()
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self.quit.set()
        self._kill()

    def _kill(self):
        p = self.proc
        if p is not None:
            try:
                p.kill()
            except Exception:
                pass

    def feed(self, line):
        got = parse_line(line)
        if not got:
            return
        with self.lock:
            if got[0] == "items":
                self.devs, self.got_at, self.error = group(got[1]), self.now(), ""
                self.backoff.data()
            else:
                self.error = "WINDOWS SAID NO"

    def _run(self):
        while not self.quit.is_set():
            if self.persist:
                self.opts = clamp_options(load_options(OPTION_DEFAULTS))
            if not self.backoff.due(self.now()):
                if self.again.wait(1.0):
                    self.again.clear()
                    self.backoff.reset()
                continue
            self.again.clear()
            self.backoff.start(self.now())
            every = self.opts["every"]
            try:
                self.proc = self.spawn(every)
                threading.Thread(target=self._watch, args=(self.proc, every), daemon=True).start()
                for line in iter(self.proc.stdout.readline, b""):
                    if self.quit.is_set():
                        break
                    self.feed(line)
                self.proc.wait(5)
            except Exception:
                with self.lock:
                    self.error = "NEEDS WINDOWS" if os.name != "nt" else "POWERSHELL FAILED"
            self._kill()
            if self.again.is_set():                               # asked for: start again at once
                self.backoff.reset()
                continue
            self.backoff.exited(self.now())
            with self.lock:
                if self.devs is None and not self.error:
                    self.error = "NO ANSWER"

    def _watch(self, proc, every):
        """Restart a helper whose interval the user changed."""
        while proc.poll() is None and not self.quit.is_set():
            self.quit.wait(5)
            if not self.persist:
                continue
            self.opts = clamp_options(load_options(OPTION_DEFAULTS))      # the other settings apply at once
            if self.opts["every"] != every:
                self.again.set()
                self._kill()
                return

    def shown(self):
        devs = self.devs or []
        return [d for d in devs if d["conn"] is not False] if self.opts["connected_only"] else devs

    def on_key(self, key):
        if key == "F15":
            self.again.set()
            self._kill()
            return
        with self.lock:
            n = len(self.shown())
        if n:
            now = self.now()
            if now - self.touched >= MANUAL_S:
                self.sel = int(now / CYCLE_S) % n                 # start from the one highlighted right now
            self.sel = (self.sel + (1 if key == "F13" else -1)) % n
            self.touched = now

    def snapshot(self):
        now = self.now()
        with self.lock:
            devs, error, got_at, known = list(self.shown()), self.error, self.got_at, self.devs is not None
        state = "ok" if devs else ("off" if self.devs else "none") if known else "error" if error else "wait"
        sel = 0
        if devs:
            sel = self.sel % len(devs) if now - self.touched < MANUAL_S else int(now / CYCLE_S) % len(devs)
        page = sel // PER_PAGE
        items = []
        for i, d in enumerate(devs[page * PER_PAGE:(page + 1) * PER_PAGE]):
            short = self.names.item(d["name"], 36, 10, "DEVICE %d" % (page * PER_PAGE + i + 1))
            items.append({"batt": d["batt"], "conn": d["conn"], "kind": d["kind"], "short": short,
                          "name": self.names.item(d["name"], 114, 11, "DEVICE %d" % (page * PER_PAGE + i + 1))})
        return {"state": state, "error": error, "devs": items, "sel": sel - page * PER_PAGE, "page": page,
                "pages": max(1, (len(devs) + PER_PAGE - 1) // PER_PAGE), "low": self.opts["low"],
                "old": bool(known and (error or now - got_at > 2 * self.opts["every"] + 90)), "t": int(now)}

# ---------------------------------------------------------------- drawing
VW, VTOP, VBOT = 28, 24, 68           # a vial: width, top and bottom of the glass

def liquid_colour(batt, low, conn):
    if conn is False:
        return STALE
    return LOW if batt <= low else HALF if batt < 50 else FULL

def draw_vial(cv, cx, batt, low, conn, selected, t, seed):
    x = cx - VW // 2
    alarm = batt is not None and batt <= low and conn is not False
    rim = GLASS_SEL if selected else GLASS
    if alarm and t % 2 == 0:
        rim = LOW
    cv.rrect(cx - 7, VTOP - 5, 14, 5, 2, rim)                      # the cap
    cv.rrect(x, VTOP, VW, VBOT - VTOP, 11, rim)
    cv.rrect(x + 2, VTOP + 2, VW - 4, VBOT - VTOP - 4, 9, (13, 24, 36))
    if batt is None:
        for y in range(VTOP + 8, VBOT - 8, 6):                     # an empty, dashed column: nothing is known
            cv.rect(cx - 1, y, 2, 3, (40, 58, 76))
        cv.dot(cx, 47, 8.5, (13, 24, 36))
        csmooth(cv, "?", 40 + (t + seed) % 2 * 2, 13, LABEL2, 0.18, cx)
        return
    colour = liquid_colour(batt, low, conn)
    top, bottom, r = VTOP + 4, VBOT - 3, 8.5
    level = bottom - (bottom - top) * batt / 100.0
    lively = conn is not False
    for col in range(x + 3, x + VW - 3):
        px = col + 0.5
        edge = max(x + 3 + r - px, px - (x + VW - 3 - r), 0.0)       # how far into the rounded corner
        floor = bottom - (r - max(0.0, r * r - edge * edge) ** 0.5)
        wave = 1.6 * math.sin(col * 0.42 + t * 2.3 + seed) if lively and 2 < batt < 98 else 0.0
        surface = int(level + wave + 0.5)
        for y in range(max(top - 1, surface), int(floor + 0.5)):
            f = (y - surface) / max(1.0, bottom - surface)
            shade = 1.18 if y == surface else 1.0 - 0.42 * f
            cv.pset(col, y, tuple(min(255, int(v * shade)) for v in colour))
    if lively and batt > 12:
        span = bottom - level - 5
        for k in range(3):                                            # bubbles on their way up
            by = bottom - 3 - (t * 5 + k * 13 + seed * 7) % max(1, int(span))
            cv.dot(x + 8 + (k * 7 + seed * 3) % 13, by, 1.3, LABEL, 0.55)
    cv.rrect(x + 4, VTOP + 6, 2, VBOT - VTOP - 18, 1, LABEL, 0.22)   # a highlight on the glass

def draw_icon(cv, kind, cx, cy, c):
    """About 13 x 11 pixels, centred: what sort of device this is."""
    if kind == "audio":
        cv.polyline(_arc(cx, cy, 5.5, 5.5, 180, 360, 10), 1.6, c)
        cv.rrect(cx - 7, cy - 1, 4, 7, 2, c)
        cv.rrect(cx + 3, cy - 1, 4, 7, 2, c)
    elif kind == "mouse":
        cv.rframe(cx - 4, cy - 6, 9, 13, 4.5, c, 1.5)
        cv.rect(cx, cy - 4, 1, 4, c)
    elif kind == "keys":
        cv.rframe(cx - 8, cy - 4, 16, 10, 2, c, 1.4)
        for i in range(4):
            cv.rect(cx - 5 + i * 3, cy - 1, 1, 1, c)
        cv.rect(cx - 3, cy + 2, 7, 1, c)
    elif kind == "pad":
        cv.rrect(cx - 8, cy - 4, 17, 9, 4, c)
        cv.rect(cx - 6, cy - 1, 5, 1, BG)
        cv.rect(cx - 4, cy - 3, 1, 5, BG)
        cv.dot(cx + 4, cy - 1.5, 1.2, BG)
        cv.dot(cx + 6, cy + 1, 1.2, BG)
    elif kind == "speaker":
        cv.rframe(cx - 5, cy - 6, 11, 13, 2, c, 1.4)
        cv.ring(cx + 0.5, cy + 2, 2.6, 1.3, c)
        cv.dot(cx + 0.5, cy - 3, 1.2, c)
    elif kind == "phone":
        cv.rframe(cx - 4, cy - 7, 9, 14, 2, c, 1.4)
        cv.rect(cx - 1, cy + 3, 3, 1, c)
    else:                                                        # the Bluetooth rune
        cv.polyline([(cx - 3.5, cy - 3), (cx + 3.5, cy + 3), (cx, cy + 6), (cx, cy - 6), (cx + 3.5, cy - 3),
                     (cx - 3.5, cy + 3)], 1.4, c)

def render(s):
    cv = Canvas()
    cv.rect(X0, 0, X1 - X0 + 1, H, BG)
    t = s["t"]
    if s["state"] != "ok":
        draw_vial(cv, CX, None, s["low"], None, False, t, 0)
        title, sub = {"wait": ("READING", "ASKING WINDOWS"), "none": ("NO DEVICES", "PAIR ONE IN WINDOWS"),
                      "off": ("ALL OFF", "NONE IS CONNECTED"),
                      "error": ("CAN'T READ", s["error"] or "NO ANSWER")}[s["state"]]
        csmooth(cv, title, 2, 11, LABEL, 0.17)
        csmooth(cv, sub, 74, 7, LABEL2 if s["state"] != "error" else SYS_ORANGE, 0.16)
        return cv
    devs, sel = s["devs"], s["sel"]
    d = devs[sel]
    draw_item(cv, d["name"], 0, 2, 8, LABEL, 114, CX)
    if s["old"]:
        status, colour = "OLD DATA", SYS_ORANGE
    elif d["batt"] is None:
        status, colour = "REPORTS NO BATTERY", SYS_ORANGE
    elif d["conn"] is False:
        status, colour = "NOT CONNECTED - LAST", STALE
    elif d["batt"] <= s["low"]:
        status, colour = "LOW - CHARGE SOON", LOW
    else:
        status, colour = ("CONNECTED" if d["conn"] else "BATTERY"), FULL
    csmooth(cv, status, 12, 6, colour, 0.18)
    centres = {1: (CX,), 2: (58, 102), 3: (40, 80, 120)}[len(devs)]
    for i, (cx, dev) in enumerate(zip(centres, devs)):
        draw_vial(cv, cx, dev["batt"], s["low"], dev["conn"], i == sel, t, i + 1)
        batt = dev["batt"]
        if batt is not None:                                       # the icon sits on the liquid, on a dark disc
            cv.dot(cx + 0.5, 45.5, 9.5, BG, 0.62)
            draw_icon(cv, dev["kind"], cx, 45, LABEL)
        else:
            draw_icon(cv, dev["kind"], cx, 58, GRAY1)
        text = "%d%%" % batt if batt is not None else "--"
        value = STALE if dev["conn"] is False or batt is None else liquid_colour(batt, s["low"], True)
        csmooth(cv, text, 72, 10, value if i == sel else tuple(v * 2 // 3 for v in value), 0.18, cx)
    if s["pages"] > 1:
        for p in range(s["pages"]):
            cv.dot(CX - (s["pages"] - 1) * 3 + p * 6, 83.8, 1.4, LABEL if p == s["page"] else GRAY3)
    return cv

# ---------------------------------------------------------------- samples, previews, demo, checks
def node(n, name, batt=None, conn=True, service=False, box=None):
    mac = "%012X" % (0xA1B2C3000000 + n)
    iid = "BTHENUM\\{0000111E-0000-1000-8000-00805F9B34FB}_VID&1\\7&1&0&%s_C0" % mac if service else \
          "BTHENUM\\DEV_%s\\7&1&0&BLUETOOTHDEVICE_%s" % (mac, mac)
    return {"id": iid, "name": name, "batt": batt, "conn": conn, "box": box or "{box-%d}" % n}

def sample_line(levels=(82, 46, 14, 63, None, 91), pad_conn=True):
    a, b, c, d, e, f = levels
    return json.dumps({"items": [
        node(1, "Studio Headset", None), node(1, "Studio Headset Hands-Free AG", a, service=True),
        node(2, "Travel Mouse", b), node(3, "Game Pad", c, conn=pad_conn), node(4, "Slim Keyboard", d, conn=False),
        node(5, "Mini Speaker", e), node(6, "Open Earbuds", f),
        {"id": "BTH\\MS_BTHBRB\\7&1&0&1", "name": "Microsoft Bluetooth Enumerator", "batt": None, "conn": None, "box": ""}]})

def sample_app(line, t=0.0, **options):
    clock = [t]
    a = App(now=lambda: clock[0], options=options, persist=False)
    if line:
        a.feed(line)
    return a, clock

def previews():
    b, _ = sample_app(json.dumps({"items": [node(2, "Travel Mouse", 12), node(3, "Game Pad", 6)]}), 1.0)
    low = b.snapshot()
    a, clock = sample_app(sample_line(), 1.0)
    clock[0] = 11.0
    one = a.snapshot()
    clock[0] = 16.0                                              # the second page: a sleeping keyboard and a mute speaker
    two = a.snapshot()
    return [("1_devices.png", one), ("2_low.png", low), ("3_more.png", two)]

def demo():
    a, clock = sample_app(sample_line(), 0.0)
    frames = []
    for i in range(22):
        clock[0] = float(i)
        if i in (6, 12, 18):
            a.feed(sample_line((82 - i // 6, 46 - i // 6, 14 - i // 6, 63, None, 91 - i // 6)))
        frames.append(a.snapshot())
    return frames

def sim():
    ok = [True]
    def check(name, got, want):
        if got != want:
            ok[0] = False
            print("btbattery sim FAIL %s: got %r want %r" % (name, got, want))
    got = parse_line(sample_line())
    devs = group(got[1])
    check("one entry per device", [d["name"] for d in devs],
          ["Game Pad", "Open Earbuds", "Studio Headset", "Travel Mouse", "Mini Speaker", "Slim Keyboard"])
    check("level from the service node", {d["name"]: d["batt"] for d in devs}["Studio Headset"], 82)
    check("kinds", [d["kind"] for d in devs], ["pad", "audio", "audio", "mouse", "speaker", "keys"])
    check("no container id", len(group([dict(node(9, "X"), box=""), dict(node(9, "X HF", 50, service=True), box=NO_BOX[0])])), 1)
    check("service alone is not a device", group([node(9, "svc", 50, service=True)]), [])
    check("bad levels", [level_of(v) for v in (101, -1, "50", True, None, 0, 100)], [None] * 5 + [0, 100])
    check("bad lines", [parse_line(x) for x in (b"", b"oops", b"[1]", b'{"x":1}')], [None] * 4)
    check("error line", parse_line(b'{"err":"Access denied"}'), ("err", "Access denied"))
    check("single item not a list", parse_line(json.dumps({"items": node(1, "A", 5)}))[1][0]["batt"], 5)
    check("chinese kind", kind_of("藍牙耳機"), "audio")
    check("a headset is not a pad", kind_of("Xbox Wireless Headset"), "audio")
    for box in NO_BOX + ("{%s}" % NO_BOX[0],):
        check("shared box %s" % box, len(group([node(1, "A", 1, box=box), node(2, "B", 2, box=box)])), 2)
    check("options clamp", clamp_options({"every": 7, "low": 99}), {"every": 180, "low": 50, "connected_only": False})
    b = Backoff()
    waits = []
    for i in range(9):
        b.start(0)
        b.exited(0)
        waits.append(b.next_at)
    check("back-off grows and is capped", waits[:4] + waits[-1:], [10, 20, 40, 80, 600])
    b.start(0)
    b.data()
    b.exited(100)
    check("healthy run restarts soon", b.next_at, 102)

    a, clock = sample_app(sample_line(), 1.0)
    s = a.snapshot()
    check("first page", (s["state"], len(s["devs"]), s["pages"], s["sel"]), ("ok", 3, 2, 0))
    a.on_key("F13")
    check("next device", a.snapshot()["sel"], 1)
    a.on_key("F14")
    a.on_key("F14")
    s = a.snapshot()
    check("wraps to the last page", (s["page"], s["sel"]), (1, 2))
    clock[0] = 100.0
    check("cycles by itself again", a.snapshot()["sel"], (100 // CYCLE_S) % 6 % 3)
    check("goes old", (s["old"], (clock.__setitem__(0, 1000.0), a.snapshot()["old"])[1]), (False, True))
    a.on_key("F15")
    check("read again is asked", a.again.is_set(), True)
    c, _ = sample_app(sample_line(), 1.0, connected_only=True)
    check("connected only", [d["conn"] for d in c.shown()], [True] * 5)
    off, _ = sample_app(json.dumps({"items": [node(1, "A", 5, conn=False)]}), connected_only=True)
    check("paired but none connected", off.snapshot()["state"], "off")
    empty, _ = sample_app(json.dumps({"items": []}))
    check("none", empty.snapshot()["state"], "none")
    waiting, _ = sample_app(None)
    check("waiting", waiting.snapshot()["state"], "wait")

    def no_windows(every):
        raise OSError("needs Windows")
    broken = App(now=lambda: 0.0, spawn=no_windows, persist=False)
    t = threading.Thread(target=broken._run, daemon=True)
    t.start()
    for _ in range(100):
        if broken.error:
            break
        time.sleep(0.02)
    broken.stop()
    check("helper cannot start", broken.snapshot()["state"], "error")
    check("script has no double quotes", '"' in PS_SCRIPT, False)
    check("keys are chords only", (all(0x7C <= k <= 0x7F for k in KEYS), QUIT_KEY), (True, False))
    zero, _ = sample_app(sample_line((0, 100, 3, 50, None, None), False))
    snaps = [empty.snapshot(), waiting.snapshot(), broken.snapshot(), zero.snapshot(), off.snapshot()]
    snaps += [p[1] for p in previews()] + demo()
    for snap in snaps:
        cv = render(snap)
        for x in (0, X0 - 1, X1 + 1, W - 1):
            if any(cv.px[(y * W + x) * 3 + k] for y in range(H) for k in range(3)):
                check("safe area column %d" % x, "drawn", "black")
                break
    print("btbattery sim: %s" % ("ok" if ok[0] else "FAIL"))
    return ok[0]
