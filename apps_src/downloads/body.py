"""ROG AZOTH II Downloads.

What is arriving in the Downloads folder right now: a cardboard box on a conveyor belt for the file that is growing,
with its size on the box, the speed it grows at, and a taped-up box with a tick when it is finished. Only file names,
sizes and times are read, never what is inside a file. No total size is known, so there is no percentage.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next file   INS+LEFT previous file   INS+ENTER recent list / belt   INS+ESC quit   (F12 is not taken)
Data: the folder's listing on this PC. Nothing is sent anywhere.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: unicodedata
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15"}
PARTIAL = (".crdownload", ".part", ".partial", ".download", ".opdownload", ".tmp", ".!ut", ".aria2__temp")
SCAN_S = 1.5
WINDOW_S = 6.0                  # the speed is the growth over about this long
STALL_S = 5.0                   # a partial file that stops growing this long is stalled
STOP_S = 8.0                    # a file without a partial name that stops growing this long has simply stopped
GIVE_UP_S = 600.0               # a stalled partial file is forgotten after this
FRESH_S = 8.0                   # how long the finished box is celebrated
MAX_FILES = 4000
HINT_S = 6.0
BG = (12, 16, 30)
CARD, CARD_DARK, CARD_LIGHT, INK = (196, 146, 90), (150, 106, 62), (222, 178, 122), (48, 28, 14)
AMBER_HOT = (255, 184, 64)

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

# ---------------------------------------------------------------- reading the folder
def is_partial(name):
    return name.lower().endswith(PARTIAL)

def stem(name):
    """The name a browser's working file will get: "movie.mp4.part" -> "movie.mp4"."""
    low = name.lower()
    for ext in PARTIAL:
        if low.endswith(ext):
            return name[:-len(ext)]
    return name

def downloads_folder(chosen=""):
    """The folder to watch: the one from the settings, else Windows' Downloads folder (it may have been moved)."""
    chosen = (chosen or "").strip().strip('"')
    if chosen:
        return os.path.expandvars(os.path.expanduser(chosen))
    if os.name == "nt":
        try:
            import winreg
            sub = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as k:
                v = winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0]
            if isinstance(v, str) and v:
                return os.path.expandvars(v)
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Downloads")

class Folder:
    """Lists the folder as {name: (size, modified)}. Files are never opened."""
    def __init__(self):
        self.known = {}
    def scan(self, path, wall, watch=()):
        out = {}
        with os.scandir(path) as it:
            for n, e in enumerate(it):
                if n >= MAX_FILES:
                    break
                name = e.name
                if name.startswith(".") or name.lower() == "desktop.ini":
                    continue
                try:
                    if not e.is_file():
                        continue
                    st = e.stat()
                    size, mt = st.st_size, st.st_mtime
                    if name in watch or is_partial(name) or name not in self.known or wall - max(mt, st.st_ctime) < 600:
                        st = os.stat(e.path)           # the listing's size of a file being written lags behind on NTFS
                        size, mt = st.st_size, st.st_mtime
                except OSError:
                    continue
                out[name] = (size, mt)
        self.known = out
        return out

# ---------------------------------------------------------------- what is arriving
class Tracker:
    """Plain logic over successive listings: which files grow, how fast, and which of them have just been finished."""
    def __init__(self):
        self.prev, self.prev_t, self.live, self.done = None, 0.0, {}, []

    def _new(self, now, size, before=None):
        t0, s0 = before if before else (now, size)
        samples = [(t0, s0), (now, size)] if before else [(now, size)]
        return {"samples": samples, "grew": now, "since": t0, "base": s0, "size": size, "moved": bool(before)}

    def update(self, now, wall, files):
        """One listing taken at monotonic time `now` (wall clock `wall`). Returns the files finished just now."""
        if self.prev is None:                                   # first look: a fresh partial file is already under way
            for name, (size, mt) in files.items():
                if is_partial(name) and wall - mt < 60:
                    self.live[name] = self._new(now, size)
            self.prev, self.prev_t = files, now
            return []
        prev, finished = self.prev, []
        gone = [n for n in self.live if n not in files]
        for name in gone:
            f = self.live.pop(name)
            if not is_partial(name):
                continue
            # A rename gives a new name, or fills the placeholder (empty, or with the final name). A file that was
            # already there with data of its own (another download, a log) is not what this one turned into.
            then = [n for n, (s, _) in files.items() if s >= f["size"] * 0.98 and s > 0
                    and (n not in prev or prev[n][0] != s and (prev[n][0] == 0 or n == stem(name)))]
            if not then:
                continue                                        # cancelled or removed: nothing to celebrate
            best = min(then, key=lambda n: (n != stem(name), files[n][0] - f["size"]))
            if is_partial(best):                                # renamed to another working name: keep following it
                f["samples"].append((now, files[best][0]))
                f["size"] = files[best][0]
                self.live[best] = f
            else:
                self.live.pop(best, None)
                finished.append({"name": best, "size": files[best][0], "at": now, "kind": "done"})
        just = {d["name"] for d in finished}                    # finished a moment ago: not a new arrival
        for name, (size, mt) in files.items():
            if name in just:
                continue
            f = self.live.get(name)
            if f is None:
                old = prev.get(name)
                if old is not None and size > old[0]:
                    self.live[name] = self._new(now, size, (self.prev_t, old[0]))
                elif old is None and is_partial(name) and wall - mt < 600:
                    self.live[name] = self._new(now, size)
                continue
            if size > f["size"]:
                f["grew"], f["moved"] = now, True
            elif size < f["size"]:
                f["samples"], f["base"] = [], size
            f["size"] = size
            f["samples"] = [p for p in f["samples"] if now - p[0] <= WINDOW_S] or f["samples"][-1:]
            f["samples"].append((now, size))
            quiet = now - f["grew"]
            if is_partial(name):
                if quiet > GIVE_UP_S:
                    del self.live[name]
            elif quiet >= STOP_S:
                del self.live[name]
                finished.append({"name": name, "size": size, "at": now, "kind": "stopped"})
        self.prev, self.prev_t = files, now
        self.done = (finished[::-1] + self.done)[:6]
        return finished

    def items(self, now):
        """The files under way, the growing ones first, then oldest first: {"name", "size", "speed" (bytes a second),
        "st", "since", "got"}."""
        out = []
        for name, f in self.live.items():
            (t0, s0), size = f["samples"][0], f["size"]
            quiet = now - f["grew"]
            speed = max(0.0, (size - s0) / (now - t0)) if now - t0 >= 0.5 and quiet < STALL_S else 0.0
            st = "down" if speed > 0 else "stall" if f["moved"] and quiet >= STALL_S else "wait"
            out.append({"name": name, "size": size, "speed": speed, "st": st, "since": f["since"],
                        "got": max(0, size - f["base"])})
        out.sort(key=lambda d: (d["st"] != "down", d["since"], d["name"]))
        return out

# ---------------------------------------------------------------- formatting
def size_parts(n):
    """(number, unit) as Windows counts: 1 KB = 1024 bytes."""
    n = float(max(0, n))
    for unit, step in (("KB", 1024.0), ("MB", 1024.0 ** 2), ("GB", 1024.0 ** 3)):
        v = n / step
        if v < 999.5 or unit == "GB":
            return ("%.0f" % v if v >= 99.5 or unit == "KB" else "%.1f" % v if v >= 9.95 else "%.2f" % v), unit

def size_text(n):
    return "%s %s" % size_parts(n)

def clock_text(s):
    s = int(max(0, s))
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)

# ---------------------------------------------------------------- the app
OPTION_DEFAULTS = {"folder": "", "hide_names": False, "beep": False}

class App:
    def __init__(self, now=time.monotonic, wall=time.time, lister=None, options=None, text=None, persist=True):
        self.now, self.wall, self.persist = now, wall, persist
        self.opts = dict(OPTION_DEFAULTS, **(options or {}))
        self.lister, self.folder, self.path = lister, Folder(), None
        self.names = Names(text)
        self.tracker, self.lock, self.quit = Tracker(), threading.Lock(), threading.Event()
        self.state = "scan"
        self.view, self.sel, self.sel_name = "belt", 0, ""
        self.hint_until, self.fresh = now() + HINT_S, None

    def start(self):
        if self.names.gdi is None:
            self.names.gdi = windows_text()
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self.quit.set()

    def _run(self):
        n = 0
        while not self.quit.is_set():
            if self.persist and n % 4 == 0:
                self.opts = load_options(OPTION_DEFAULTS)
            n += 1
            self.scan()
            self.quit.wait(SCAN_S)

    def scan(self):
        now, wall = self.now(), self.wall()
        try:
            if self.lister is not None:
                files = self.lister()
            else:
                path = downloads_folder(self.opts["folder"])
                if self.path not in (None, path):
                    with self.lock:
                        self.tracker, self.folder = Tracker(), Folder()
                self.path = path
                files = self.folder.scan(path, wall, tuple(self.tracker.live))
        except (OSError, ValueError):                   # ValueError: a path typed with a character no path can hold
            self.state = "nofolder"
            return
        with self.lock:
            finished = self.tracker.update(now, wall, files)
            self.state = "ok"
        if finished:
            self.fresh = finished[-1]
            if self.opts["beep"] and finished[-1]["kind"] == "done":
                beep((880, 90), (1320, 140))

    def on_key(self, key):
        self.hint_until = self.now() + HINT_S
        with self.lock:
            files = self.tracker.items(self.now())
        if key == "F15":
            self.view = "list" if self.view == "belt" else "belt"
        elif files and key in ("F13", "F14"):
            self.sel = (self.sel + (1 if key == "F13" else -1)) % len(files)
            self.sel_name = files[self.sel]["name"]
            self.view = "belt"

    def _label(self, name, max_w, kind="FILE"):
        if self.opts["hide_names"]:
            ext = os.path.splitext(stem(name))[1]
            return ("K", (ascii_only(ext[1:])[:5] + " " if ext else "") + kind)
        return self.names.item(stem(name), max_w, 11, kind)

    def snapshot(self):
        now = self.now()
        with self.lock:
            files = self.tracker.items(now)
            done = list(self.tracker.done)
        names = [f["name"] for f in files]
        if self.sel_name in names:
            self.sel = names.index(self.sel_name)
        self.sel = min(self.sel, max(0, len(files) - 1))
        fresh = self.fresh if self.fresh and now - self.fresh["at"] < FRESH_S else None
        moving = any(f["st"] == "down" for f in files)
        shown = files[:4]
        if self.view == "belt" and files:                  # the chosen one first, whichever of however many it is
            shown = [files[self.sel]] + (files[:self.sel] + files[self.sel + 1:])[:2]
        return {"state": self.state, "view": self.view, "sel": self.sel,
                "t": int(now) if moving or fresh else 0, "hint": now < self.hint_until,
                "files": [{"name": self._label(f["name"], 84 if len(files) > 1 else 108), "st": f["st"],
                           "size": size_text(f["size"]), "bytes": int(f["size"]) >> 20,
                           "speed": size_parts(f["speed"]), "rate": int(f["speed"] / 65536),
                           "got": size_text(f["got"]), "age": clock_text(now - f["since"])} for f in shown],
                "count": len(files),
                "done": [{"name": self._label(d["name"], 68), "size": size_text(d["size"]), "kind": d["kind"],
                          "bytes": int(d["size"]) >> 20} for d in done[:4]],
                "fresh": {"name": self._label(fresh["name"], 112), "size": size_text(fresh["size"]),
                          "bytes": int(fresh["size"]) >> 20, "kind": fresh["kind"]} if fresh else None}

# ---------------------------------------------------------------- drawing
FLOOR = 71                      # boxes stand on this line, the belt is right below

def box_height(mb):
    """A box grows with the file, on a log scale (1 MB small, 4 GB and more full size)."""
    return int(17 + min(13.0, math.log2(max(1, mb)) * 1.15))

def draw_box(cv, x, w, h, label, closed=False, tape=None):
    y = FLOOR - h
    cv.rrect(x, y, w, h, 2, CARD)
    cv.rect(x + w - 5, y + 1, 4, h - 2, CARD_DARK)
    cv.rect(x + 1, y, w - 2, 2, CARD_LIGHT)
    if closed:
        cv.rect(x + w // 2 - 3, y, 7, h, tape or CARD_LIGHT)
        cv.rrect(x + 3, y + h // 2 - 6, w - 6, 13, 3, (240, 232, 214))
        csmooth(cv, label, y + h // 2 - 3, 7, INK, 0.17, x + w // 2)
    else:                                                        # the two flaps stand open
        viz_flap(cv, x, y, -5)
        viz_flap(cv, x + w, y, 5)
        csmooth(cv, label, y + h // 2 - 3, 8 if w >= 40 else 7, INK, 0.18, x + (w - 3) // 2)

def viz_flap(cv, x, y, dx):
    cv.polyline([(x, y + 1), (x + dx, y - 4)], 2.6, CARD_DARK)

def draw_belt(cv, phase):
    cv.rrect(X0 + 1, FLOOR, 117, 5, 2, (66, 70, 88))
    for x in range(X0 + 3 + phase % 10, X1 - 4, 10):
        cv.polyline([(x, FLOOR + 1.5), (x + 3, FLOOR + 3.5)], 1.4, (132, 138, 160))
    for i in range(6):
        cx = X0 + 9 + i * 20
        cv.dot(cx, 80.5, 4.6, (44, 48, 66))
        cv.ring(cx, 80.5, 4.0, 1.2, (104, 110, 134))
        a = phase * 0.7 + i
        cv.polyline([(cx - 2.6 * math.cos(a), 80.5 - 2.6 * math.sin(a)),
                     (cx + 2.6 * math.cos(a), 80.5 + 2.6 * math.sin(a))], 1.2, (150, 156, 180))

def draw_check(cv, cx, cy, r, color):
    cv.dot(cx, cy, r, color)
    cv.polyline([(cx - r * 0.5, cy), (cx - r * 0.12, cy + r * 0.4), (cx + r * 0.52, cy - r * 0.36)], max(1.5, r * 0.28), BG)

def render_list(cv, s):
    draw_smooth(cv, "RECENT", L, 2, 8, AMBER_HOT, 0.17)
    rsmooth(cv, "%d NOW" % s["count"], R, 2, 8, LABEL2)
    rows = [("go", f["name"], f["size"]) for f in s["files"][:4]]
    rows += [(d["kind"], d["name"], d["size"]) for d in s["done"]]
    if not rows:
        csmooth(cv, "NOTHING YET", 38, 10, LABEL2)
        csmooth(cv, "THIS SESSION", 54, 8, GRAY2)
    for i, (kind, name, size) in enumerate(rows[:4]):
        y = 15 + i * 17
        cv.rrect(X0 + 1, y, 117, 15, 4, (26, 32, 52))
        if kind == "done":
            draw_check(cv, X0 + 9, y + 7.5, 4.5, SYS_GREEN)
        elif kind == "go":
            cv.polyline([(X0 + 9, y + 3.5), (X0 + 9, y + 10)], 1.8, AMBER_HOT)
            cv.polyline([(X0 + 6, y + 7.5), (X0 + 9, y + 11), (X0 + 12, y + 7.5)], 1.6, AMBER_HOT)
        else:
            cv.rrect(X0 + 6, y + 5, 6, 6, 1, GRAY1)
        draw_item(cv, name, X0 + 17, y + 4, 7, LABEL, 62)
        rsmooth(cv, size, X1 - 4, y + 4, 7, LABEL2, 0.16)

def render(s):
    cv = Canvas()
    cv.rect(X0, 0, X1 - X0 + 1, H, BG)
    if s["view"] == "list":
        render_list(cv, s)
        return cv
    files, fresh, t = s["files"], s["fresh"], s["t"]
    f = files[0] if files else None                                    # on the belt the chosen file comes first
    if s["state"] == "nofolder":
        csmooth(cv, "NO FOLDER", 14, 13, SYS_ORANGE, 0.17)
        csmooth(cv, "CHECK THE SETTINGS", 33, 8, LABEL2)
        draw_box(cv, CX - 20, 40, 22, "?", closed=True)
        draw_belt(cv, 0)
    elif fresh:
        draw_item(cv, fresh["name"], 0, 3, 8, LABEL, 114, CX)
        done = fresh["kind"] == "done"
        csmooth(cv, "DONE!" if done else "STOPPED", 15, 17 if done else 13, SYS_GREEN if done else LABEL2, 0.18)
        h = box_height(fresh["bytes"])
        draw_box(cv, CX - 25, 50, h, fresh["size"], closed=True, tape=SYS_GREEN if done else GRAY1)
        if done:
            for i in range(10):                                   # a few sparks around the finished box
                x = X0 + 4 + int(viz_hash(i, t) * 110)
                y = 16 + int(viz_hash(i + 40, t) * 46)
                if not (50 < x < 112):
                    cv.dot(x, y, 1.6, (SYS_GREEN, AMBER_HOT, SYS_CYAN)[i % 3])
        draw_belt(cv, 0)
    elif f is None:
        csmooth(cv, "SCANNING" if s["state"] == "scan" else "NO DOWNLOADS", 8, 11, LABEL, 0.17)
        if s["done"]:
            d = s["done"][0]
            draw_check(cv, X0 + 8, 31, 4.5, SYS_GREEN if d["kind"] == "done" else GRAY1)
            draw_item(cv, d["name"], X0 + 16, 28, 7, LABEL2, 98)
        else:
            csmooth(cv, "THE BELT IS WAITING", 27, 7, LABEL2)
        cv.rrect(CX - 17, FLOOR - 19, 34, 19, 2, (58, 62, 82))
        cv.rect(CX - 16, FLOOR - 19, 32, 2, (88, 94, 118))
        draw_smooth(cv, "Z", CX + 21, 46, 9, GRAY1, 0.17)
        draw_smooth(cv, "Z", CX + 30, 36, 7, GRAY2, 0.17)
        draw_belt(cv, 0)
    else:
        moving = f["st"] == "down"
        many = s["count"] > 1
        draw_item(cv, f["name"], L, 2, 8, LABEL, 84 if many else 112)
        if many:
            rsmooth(cv, "%d/%d" % (s["sel"] + 1, s["count"]), R, 2, 8, AMBER_HOT, 0.17)
        if moving:
            num, unit = f["speed"]
            draw_smooth(cv, num, L, 14, 16, AMBER_HOT, 0.18)
            draw_smooth(cv, unit + "/S", L + smooth_width(num, 16, 0.18) + 3, 23, 7, AMBER_HOT, 0.17)
        else:
            stall = f["st"] == "stall"
            draw_smooth(cv, "STALLED" if stall else "WAITING", L, 15, 12, SYS_ORANGE if stall else LABEL2, 0.18)
        rsmooth(cv, "+" + f["got"], R, 14, 7, LABEL2, 0.16)
        rsmooth(cv, f["age"], R, 24, 7, GRAY1, 0.16)
        h = box_height(f["bytes"])
        if moving:                                                # pieces of data drop into the box
            for i in range(min(6, 2 + f["rate"] // 24)):
                x = 36 + (i * 17) % 32
                top, bottom = 31, FLOOR - h - 3
                y = top + (t * 7 + i * 11) % max(1, bottom - top)
                cv.rrect(x, y, 4, 4, 1, AMBER_HOT if i % 2 else SYS_CYAN)
        draw_box(cv, 28, 50, h, f["size"])
        others = files[1:3]
        for i, g in enumerate(others):
            x = 89 + i * 25
            num, unit = g["size"].split()
            cv.rrect(x, FLOOR - 21, 22, 21, 2, CARD_DARK)
            cv.rect(x + 1, FLOOR - 21, 20, 2, CARD)
            csmooth(cv, num, FLOOR - 16, 7, LABEL, 0.17, x + 11)
            csmooth(cv, unit, FLOOR - 8, 6, CARD_LIGHT, 0.18, x + 11)
        if not others:
            csmooth(cv, "NO TOTAL", 49, 6, GRAY2, 0.18, 110)
            csmooth(cv, "SIZE KNOWN", 58, 6, GRAY2, 0.18, 110)
        draw_belt(cv, t * (3 + min(4, f["rate"] // 16)) if moving else 0)
    return cv

def viz_hash(i, t):
    """A repeatable number 0..1 for the sparks."""
    return ((i * 2654435761 + t * 97531) % 1009) / 1009.0

# ---------------------------------------------------------------- samples, previews, demo, checks
MB = 1 << 20

def sample_app(script, **options):
    """An app on a fake clock whose folder follows `script(seconds)` -> {name: MB}."""
    clock = [1000.0]
    a = App(now=lambda: clock[0], wall=lambda: 5000.0 + clock[0], options=options, persist=False,
            lister=lambda: {n: (int(v * MB), 5000.0 + clock[0]) for n, v in script(clock[0] - 1000.0).items()})
    a.hint_until = 0

    def run(until):
        while clock[0] - 1000.0 < until:
            a.scan()
            clock[0] += 1.0
        clock[0] = 1000.0 + until
        return a
    return a, clock, run

def story(s):
    """Invented downloads: a video that finishes at 16 s, and a slower disk image."""
    files = {"holiday photos.zip": 812}
    if s >= 1:
        if s < 16:
            files["sample video.mp4.crdownload"] = 40 + 12.4 * min(s, 16) + (3 if int(s) % 3 == 0 else 0)
        else:
            files["sample video.mp4"] = 40 + 12.4 * 16
    if s >= 4:
        files["linux demo.iso.part"] = 300 + 6.8 * (min(s, 60) - 4)
    return files

def earlier(a):
    """Invented older entries, so that the recent list in the pictures is not nearly empty."""
    a.tracker.done = a.tracker.done + [{"name": "user manual.pdf", "size": 4 * MB, "at": 0.0, "kind": "done"},
                                       {"name": "team photo.jpg", "size": 7 * MB, "at": 0.0, "kind": "done"}]

def previews():
    a, _, run = sample_app(story)
    run(9)
    one = a.snapshot()
    run(17)
    done = a.snapshot()
    earlier(a)
    a.on_key("F15")
    a.hint_until = 0
    lst = a.snapshot()
    return [("1_downloading.png", one), ("2_done.png", done), ("3_recent.png", lst)]

def demo():
    a, _, run = sample_app(story)
    frames = []
    for i, when in enumerate((1, 3, 4, 5, 6, 7, 8, 9, 10, 12, 16, 17, 18, 25, 26, 27, 28, 29, 30, 31)):
        run(when)
        if i == 16:
            earlier(a)
        if i in (16, 18):                                        # a look at the recent list, then back to the belt
            a.on_key("F15")
        frames.append(dict(a.snapshot(), hint=False))
    return frames

def sim():
    ok = [True]
    def check(name, got, want):
        if got != want:
            ok[0] = False
            print("downloads sim FAIL %s: got %r want %r" % (name, got, want))
    check("partial names", [is_partial(n) for n in ("a.crdownload", "b.MP4.PART", "c.zip")], [True, True, False])
    check("stem", stem("movie.mp4.part"), "movie.mp4")
    check("sizes", [size_text(n) for n in (0, 1536, 5 * MB, 123 * MB, 1500 * MB)],
          ["0 KB", "2 KB", "5.00 MB", "123 MB", "1.46 GB"])
    check("clock", [clock_text(5), clock_text(3725)], ["0:05", "1:02:05"])

    def run(steps):
        tr, out = Tracker(), []
        for i, files in enumerate(steps):
            out += tr.update(float(i), 100.0 + i, {n: (s, 100.0 + i) for n, s in files.items()})
        return tr, out
    tr, fin = run([{"old.zip": 9}, {"old.zip": 9, "x.iso.crdownload": 100}, {"old.zip": 9, "x.iso.crdownload": 300},
                   {"old.zip": 9, "x.iso.crdownload": 500}])
    it = tr.items(3.0)[0]
    check("growing", (it["name"], it["st"], it["speed"]), ("x.iso.crdownload", "down", 200.0))
    check("stalled", tr.items(20.0)[0]["st"], "stall")
    check("nothing done yet", fin, [])
    tr.update(4.0, 104.0, {"old.zip": (9, 0), "x.iso": (600, 104.0)})
    check("renamed to final = done", [(d["name"], d["kind"]) for d in tr.done], [("x.iso", "done")])
    check("nothing left", tr.items(4.0), [])
    tr, fin = run([{}, {"a.tmp": 10}, {"a.tmp": 50}, {"Unconfirmed 1.crdownload": 80}, {"Unconfirmed 1.crdownload": 90},
                   {"setup.exe": 90}])
    check("tmp -> crdownload -> final", [(d["name"], d["kind"]) for d in fin], [("setup.exe", "done")])
    tr, fin = run([{}, {"v.mp4": 0, "v.mp4.part": 10}, {"v.mp4": 0, "v.mp4.part": 80}, {"v.mp4": 85}])
    check("firefox style", [(d["name"], d["size"]) for d in fin], [("v.mp4", 85)])
    check("and it is not listed twice", tr.items(3.0), [])
    tr, fin = run([{"keep.txt": 5}, {"keep.txt": 5, "c.part": 10}, {"keep.txt": 5, "c.part": 40}, {"keep.txt": 5}])
    check("cancelled is silent", (fin, tr.items(3.0)), ([], []))
    tr, fin = run([{"app.log": 900}, {"app.log": 900, "a.crdownload": 5}, {"app.log": 900, "a.crdownload": 6},
                   {"app.log": 901}])
    check("cancelled beside a growing file", fin, [])
    tr, fin = run([{}, {"a.crdownload": 5, "b.part": 700}, {"a.crdownload": 6, "b.part": 701}, {"b.part": 702}])
    check("cancelled beside another download", [(d["name"], d["speed"]) for d in tr.items(3.0)], [("b.part", 1.0)])
    tr, fin = run([{}, {"v.mp4": 0, "v.a1b2.mp4.part": 10}, {"v.mp4": 0, "v.a1b2.mp4.part": 80}, {"v.mp4": 85}])
    check("placeholder with a random part name", [d["name"] for d in fin], ["v.mp4"])
    tr, fin = run([{"log.txt": 1}, {"log.txt": 2}] + [{"log.txt": 3}] * 12)
    check("a plain file only stops", [d["kind"] for d in fin], ["stopped"])
    tr, fin = run([{"same.bin": 7}] * 4)
    check("unchanged files are ignored", (fin, tr.items(3.0)), ([], []))

    a, clock, go = sample_app(story)
    go(9)
    s = a.snapshot()
    check("two files", (s["count"], s["files"][0]["st"], s["t"] > 0), (2, "down", True))
    a.on_key("F13")
    check("next file", a.snapshot()["sel"], 1)
    a.on_key("F14")
    check("previous file", a.snapshot()["sel"], 0)
    a.on_key("F15")
    check("list view", a.snapshot()["view"], "list")
    a.on_key("F15")
    go(17)
    check("finished shown", a.snapshot()["fresh"]["kind"], "done")
    h, _, go2 = sample_app(story, hide_names=True)
    go2(9)
    check("hidden names", h.snapshot()["files"][0]["name"], ("K", "MP4 FILE"))

    six, _, go3 = sample_app(lambda s: {"%s.part" % n: 100 * (i + 1) + s for i, n in enumerate("abcdef")})
    go3(3)
    seen = []
    for i in range(6):
        s = six.snapshot()
        seen.append((s["sel"], s["files"][0]["name"][1]))
        six.on_key("F13")
    check("every one of six files can be shown", seen, list(enumerate("ABCDEF")))

    def gone():
        raise OSError("no folder")
    b = App(now=lambda: 0.0, wall=lambda: 0.0, lister=gone, persist=False)
    b.scan()
    check("no folder", b.snapshot()["state"], "nofolder")
    check("real listing", sorted(Folder().scan(os.path.dirname(os.path.abspath(__file__)), time.time()))[:1] != [], True)
    check("chosen folder", downloads_folder(' "%s" ' % tempfile.gettempdir()), tempfile.gettempdir())
    check("keys are chords only", (all(0x7C <= k <= 0x7F for k in KEYS), QUIT_KEY), (True, False))
    empty = App(now=lambda: 0.0, lister=dict, persist=False)
    snaps = [empty.snapshot(), b.snapshot()] + [p[1] for p in previews()] + demo()
    empty.scan()
    empty.view = "list"
    for snap in snaps + [empty.snapshot()]:
        cv = render(snap)
        for x in (0, X0 - 1, X1 + 1, W - 1):
            if any(cv.px[(y * W + x) * 3 + k] for y in range(H) for k in range(3)):
                check("safe area column %d" % x, "drawn", "black")
                break
    print("downloads sim: %s" % ("ok" if ok[0] else "FAIL"))
    return ok[0]
