"""ROG AZOTH II On This Day Photos.

Photos you took on today's date in past years, one after another, like a phone's memories: "3 YEARS AGO 2023".
It looks through your Pictures folder (and any folders you add) in the background, reads the date each photo was
taken from its EXIF data (or else the file's date) and keeps a small index, so later starts are quick. With no
photos from today it says which nearby date has some, and INS+RIGHT jumps there.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next photo   INS+LEFT previous   INS+RIGHT next date with photos   INS+ENTER back to today   INS+ESC quit
  Spare keys: F9 next   F10 next date   F11 previous   F8 today   F12 quit
Everything stays on this PC: nothing is uploaded, and the index is a file in the app's own data folder.
JPEG, PNG and BMP are shown (GDI+ on Windows); HEIC cannot be read and is left out. The first scan of a large
folder can take a few minutes; after that only new or changed files are read, and the folders are looked at
again once a day. Store page options: extra folders, how many years back, seconds per photo, fill or fit.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, datetime
# uses: image
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+LEFT": "F11", "INS+RIGHT": "F10", "INS+ENTER": "F8", "INS+BACKSPACE": None,
            "INS+1": "F9", "INS+2": "F10", "INS+3": "F11"}
FW, FH = X1 - X0 + 1, H
ACCENT = SYS_ORANGE
EXTS = (".jpg", ".jpeg", ".png", ".bmp")
HEIC = (".heic", ".heif")
MAX_FILES = 200000                     # files looked at in one scan, pictures or not
HEAD = 131072                          # bytes read from the start of a photo to find its EXIF date
RESCAN_S, OPTS_S, HINT_S, OVERLAY_S, KEEP = 86400, 10, 6, 2, 6
YEARS = (0, 5, 10)                     # 0: all years
EVERY = (10, 20, 30, 60)
OPTION_DEFAULTS = {"folders": [], "years": 0, "every": 20, "fit": "fill"}
MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
INDEX_VERSION = 1

# ---------------------------------------------------------------- where the photos are
def pictures_folder():
    """The user's Pictures folder: the Windows known folder (it may have been moved, e.g. to OneDrive), else
    %USERPROFILE%/Pictures, else ~/Pictures. "" when none exists."""
    if os.name == "nt":
        try:
            class GUID(ctypes.Structure):
                _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16),
                            ("d", ctypes.c_ubyte * 8)]
            gid = GUID(0x33E28130, 0x4E1E, 0x4676, (ctypes.c_ubyte * 8)(0x83, 0x5A, 0x98, 0x39, 0x5C, 0x3B, 0xC3, 0xBB))
            shell32, ole32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
            get = shell32.SHGetKnownFolderPath
            get.argtypes = [ctypes.POINTER(GUID), ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            get.restype = ctypes.c_long
            ole32.CoTaskMemFree.argtypes, ole32.CoTaskMemFree.restype = [ctypes.c_void_p], None
            out = ctypes.c_void_p()
            if get(ctypes.byref(gid), 0, None, ctypes.byref(out)) == 0 and out.value:
                try:
                    path = ctypes.wstring_at(out.value)
                finally:
                    ole32.CoTaskMemFree(out)
                if path and os.path.isdir(path):
                    return path
        except Exception:
            pass
        base = os.environ.get("USERPROFILE", "")
        path = os.path.join(base, "Pictures") if base else ""
    else:
        path = os.path.join(os.path.expanduser("~"), "Pictures")
    return path if path and os.path.isdir(path) else ""

def walk(folders, stats, cap=MAX_FILES):
    """Yield (path, size, modified time) of every JPEG, PNG and BMP under the folders. Hidden and system files and
    folders, names starting with . $ or ~, links and junctions are skipped; at most `cap` files are looked at.
    stats counts "files" looked at and "heic" files left out, and says whether the cap was "capped"."""
    stack, seen = [f for f in folders if f][::-1], set()
    while stack:
        d = stack.pop()
        key = os.path.normcase(os.path.abspath(d))
        if key in seen:
            continue
        seen.add(key)
        try:
            with os.scandir(d) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            continue
        subdirs = []
        for e in entries:
            if stats["files"] >= cap:
                stats["capped"] = True
                return
            if e.name[:1] in ".$~":
                continue
            try:
                if e.is_symlink() or getattr(e, "is_junction", lambda: False)():
                    continue
                st = e.stat(follow_symlinks=False)
                if getattr(st, "st_file_attributes", 0) & 0x406:   # hidden, system, reparse point
                    continue
                if e.is_dir(follow_symlinks=False):
                    subdirs.append(e.path)
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
            except OSError:
                continue
            stats["files"] += 1
            ext = os.path.splitext(e.name)[1].lower()
            if ext in HEIC:
                stats["heic"] += 1
            elif ext in EXTS:
                yield e.path, st.st_size, st.st_mtime
        stack.extend(subdirs[::-1])

# ---------------------------------------------------------------- dates
def exif_date(text, today=None):
    """"YYYY:MM:DD HH:MM:SS" (also with - or / between the date's parts) -> "YYYY-MM-DD", or None for an empty,
    impossible (0000:00:00, 31 June) or unbelievable date (before 1900, or after tomorrow)."""
    if not isinstance(text, str):
        return None
    s = text.strip().replace("-", ":").replace("/", ":")
    try:
        y, m, d = int(s[0:4]), int(s[5:7]), int(s[8:10])
        if s[4] != ":" or s[7] != ":":
            return None
        day = datetime.date(y, m, d)
    except (ValueError, IndexError):
        return None
    if y < 1900 or (today is not None and day > today + datetime.timedelta(days=1)):
        return None
    return day.isoformat()

def read_head(path, n=HEAD):
    with open(path, "rb") as f:
        return f.read(n)

def photo_date(path, mtime, today, head=read_head):
    """The day a photo was taken: EXIF DateTimeOriginal (or another EXIF date), else the file's modified day."""
    try:
        d = exif_date(read_exif(head(path)).get("date"), today)
    except Exception:
        d = None
    if d:
        return d
    try:
        return datetime.date.fromtimestamp(mtime).isoformat()
    except (OverflowError, OSError, ValueError):
        return None

def scan(folders, old, today, stats, cap=MAX_FILES, head=read_head, stop=None):
    """Walk the folders -> {path: [size, mtime, "YYYY-MM-DD"]}. A file whose size and time are the same as in `old`
    keeps its date without being read again. stats also counts "read" (files opened for their date)."""
    files = {}
    for path, size, mtime in walk(folders, stats, cap):
        if stop is not None and stop.is_set():
            break
        prev = old.get(path)
        if prev and prev[0] == size and prev[1] == mtime:
            files[path] = prev
            continue
        stats["read"] = stats.get("read", 0) + 1
        d = photo_date(path, mtime, today, head)
        if d:
            files[path] = [size, mtime, d]
    return files

def load_index(path):
    """{"scanned": time, "folders": [...], "files": {path: [size, mtime, date]}} from the index file; empty if bad."""
    out = {"scanned": 0.0, "folders": [], "files": {}}
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("version") != INDEX_VERSION:
            return out
        out["scanned"] = float(d.get("scanned", 0))
        out["folders"] = [x for x in d.get("folders", []) if isinstance(x, str)]
        for p, v in d.get("files", {}).items():
            if (isinstance(v, list) and len(v) == 3 and type(v[0]) is int and type(v[1]) in (int, float)
                    and exif_date(v[2]) == v[2]):
                out["files"][p] = v
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return out

def save_index(path, scanned, folders, files):
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"version": INDEX_VERSION, "scanned": scanned, "folders": folders, "files": files}, f,
                      separators=(",", ":"))
        os.replace(path + ".tmp", path)
        return True
    except OSError:
        return False

def by_day(files):
    """"MM-DD" -> [("YYYY-MM-DD", path), ...]."""
    out = {}
    for p, v in files.items():
        out.setdefault(v[2][5:], []).append((v[2], p))
    return out

def leap(y):
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)

def matches(days, day, years=0):
    """The photos to show on `day`: taken on its month and day in an earlier year (within `years` back, 0 = all),
    newest first. In a year without 29 February, the photos of 29 February come on the 28th."""
    keys = [day.strftime("%m-%d")]
    if day.month == 2 and day.day == 28 and not leap(day.year):
        keys.append("02-29")
    out = []
    for k in keys:
        for date, path in days.get(k, ()):
            y = int(date[:4])
            if y < day.year and (not years or day.year - y <= years):
                out.append((date, path))
    out.sort(reverse=True)
    return out

def next_date(days, day, years=0):
    """The first day after `day` (within a year) that has photos to show, or None."""
    for k in range(1, 367):
        d = day + datetime.timedelta(days=k)
        if matches(days, d, years):
            return d
    return None

def day_label(day):
    return "%d %s" % (day.day, MONTHS[day.month - 1])

def years_ago(n):
    return "1 YEAR AGO" if n == 1 else "%d YEARS AGO" % n

def clean_options(raw):
    o = dict(OPTION_DEFAULTS)
    o.update({k: v for k, v in raw.items() if k in o})
    o["folders"] = [str(x).strip().strip('"') for x in o["folders"] if str(x).strip()][:20] \
        if isinstance(o["folders"], list) else []
    o["years"] = int(o["years"]) if type(o["years"]) in (int, float) and int(o["years"]) in YEARS else 0
    o["every"] = int(o["every"]) if type(o["every"]) in (int, float) and int(o["every"]) in EVERY else 20
    o["fit"] = o["fit"] if o["fit"] in ("fill", "fit") else "fill"
    return o

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, today=datetime.date.today, clock=time.monotonic, wall=time.time, options=None,
                 home=pictures_folder, index_path=None, decode=None, head=read_head, cap=MAX_FILES):
        """today, clock (seconds, for timing), wall (epoch, for the daily rescan): injected for the checks.
        home() -> the default folder; decode(path, fit) -> frame or None; head(path) -> first bytes of a file."""
        self.today, self.clock, self.wall, self.home, self.head, self.cap = today, clock, wall, home, head, cap
        self.persist = persist
        self.options = options or ((lambda: load_options(OPTION_DEFAULTS)) if persist else (lambda: dict(OPTION_DEFAULTS)))
        self.index_path = index_path or (os.path.join(os.path.dirname(SAVE), "azoth_%s_index.json" % APP) if persist else "")
        self.decode = decode or (lambda path, fit: load_frame(path, FW, FH, fit))
        self.lock, self.stopping, self.thread = threading.Lock(), threading.Event(), None
        self.opts, self.folders = clean_options({}), []
        self.files, self.days, self.loaded, self.scanned, self.scanning = {}, {}, False, 0.0, False
        self.stats = {"files": 0, "heic": 0, "capped": False}
        self.offset, self.pos, self.frames, self.bad = 0, 0, {}, set()
        self.sel_key, self.sel = None, []
        now = clock()
        self.since, self.next_opts, self.hint_until, self.overlay_until = now, 0.0, now + HINT_S, 0.0
        self.want_scan = False
    def _configure(self):
        self.next_opts = self.clock() + OPTS_S
        try:
            o = clean_options(self.options())
        except Exception:
            o = clean_options({})
        try:
            home = self.home()
        except Exception:
            home = ""
        folders = ([home] if home else []) + [f for f in o["folders"] if f != home]
        with self.lock:
            if o["fit"] != self.opts["fit"]:
                self.frames = {}
            self.opts = o
            if folders != self.folders:
                self.folders, self.want_scan = folders, True
    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
    def stop(self):
        self.stopping.set()
    def _run(self):
        while not self.stopping.is_set():
            try:
                busy = self.work()
            except Exception:
                busy = False
            if not busy:
                self.stopping.wait(0.5)
    def selection(self):
        """(the day on show, its photos); worked out again only when the day, the index or the options change."""
        day = self.today() + datetime.timedelta(days=self.offset)
        key = (day, id(self.days), self.opts["years"], len(self.bad))
        if key != self.sel_key:
            cur = self.sel[self.pos][1] if self.sel_key and self.sel and key[0] == self.sel_key[0] else None
            self.sel_key = key
            self.sel = [x for x in matches(self.days, day, self.opts["years"]) if x[1] not in self.bad]
            paths = [p for _, p in self.sel]
            self.pos = paths.index(cur) if cur in paths else 0
        return day, self.sel
    def _publish(self, files, scanned):
        with self.lock:
            self.files, self.days, self.scanned = files, by_day(files), scanned
    def work(self):
        """One piece of background work: read the options, load the index, scan the folders when needed (the whole
        scan in one go), or read one photo that is wanted soon. False when there was nothing to do."""
        if self.clock() >= self.next_opts:
            self._configure()
        if not self.loaded:
            idx = load_index(self.index_path) if self.index_path else {"scanned": 0.0, "folders": [], "files": {}}
            self.loaded = True
            self._publish(idx["files"], idx["scanned"])
            if idx["folders"] == self.folders and self.wall() - idx["scanned"] < RESCAN_S:
                self.want_scan = False
            return True
        if self.want_scan or self.wall() - self.scanned >= RESCAN_S:
            with self.lock:
                self.want_scan, self.scanning, folders = False, True, list(self.folders)
                self.stats = {"files": 0, "heic": 0, "capped": False}
            try:
                files = scan(folders, self.files, self.today(), self.stats, self.cap, self.head, self.stopping)
            finally:
                with self.lock:
                    self.scanning = False
            if self.stopping.is_set():
                return False
            now = self.wall()
            self._publish(files, now)
            if self.index_path:
                save_index(self.index_path, now, folders, files)
            return True
        with self.lock:
            day, sel = self.selection()
            n, fit = len(sel), self.opts["fit"]
            want = [sel[(self.pos + k) % n][1] for k in (0, 1, -1)] if n else []
            path = next((p for p in want if p not in self.frames), None)
            for old in [p for p in self.frames if p not in want][:max(0, len(self.frames) - KEEP)]:
                del self.frames[old]
        if path is None:
            return False
        try:
            frame = self.decode(path, fit)
        except Exception:
            frame = None
        with self.lock:
            if fit != self.opts["fit"]:
                return True
            if frame is None:
                self.bad.add(path)
            else:
                self.frames[path] = frame
        return True
    def on_key(self, key):
        now = self.clock()
        with self.lock:
            day, sel = self.selection()
            n = len(sel)
            if key == "F9" and n:
                self.pos = (self.pos + 1) % n
            elif key == "F11" and n:
                self.pos = (self.pos - 1) % n
            elif key == "F10":
                nxt = next_date(self.days, day, self.opts["years"])
                if nxt is not None:
                    self.offset, self.pos = (nxt - self.today()).days, 0
            elif key == "F8":
                self.offset, self.pos = 0, 0
            self.selection()
        self.since, self.overlay_until, self.hint_until = now, now + OVERLAY_S, 0.0
    def snapshot(self):
        now = self.clock()
        if self.thread is None:                                # no background thread (checks): one step per look
            self.work()
        with self.lock:
            day, sel = self.selection()
            n = len(sel)
            if n > 1 and now - self.since >= self.opts["every"]:
                nxt = (self.pos + 1) % n
                if sel[nxt][1] in self.frames:                 # still being read: stay rather than show a gap
                    self.pos, self.since = nxt, now
            frame, taken = None, None
            if n:
                taken = sel[self.pos][0]
                frame = self.frames.get(sel[self.pos][1])
            if frame is not None:
                state = "show"
            elif n:
                state = "wait"
            elif not self.days and (self.scanning or not self.loaded or self.want_scan):
                state = "indexing"
            elif not self.folders:
                state = "nofolder"
            else:
                state = "empty"
            nxt = next_date(self.days, day, self.opts["years"]) if state == "empty" else None
            return dict(state=state, frame=frame, day=day_label(day), today=self.offset == 0, pos=self.pos + 1 if n else 0,
                        count=n, ago=day.year - int(taken[:4]) if taken else 0, year=int(taken[:4]) if taken else 0,
                        next=day_label(nxt) if nxt else "", photos=len(self.files),
                        progress=self.stats["files"] // 100 * 100 if self.scanning else 0,
                        overlay=now < self.overlay_until, hint=now < self.hint_until)

# ---------------------------------------------------------------- drawing
VEIL = 0.62

def frame_icon(cv, x, y, c):
    """A small photo with a heart: what this app is about."""
    cv.rframe(x, y, 28, 22, 5, c, 1.6)
    cv.dot(x + 11.0, y + 9.5, 3.0, c); cv.dot(x + 17.0, y + 9.5, 3.0, c)
    cv.polyline([(x + 8.5, y + 11.0), (x + 14.0, y + 17.0), (x + 19.5, y + 11.0)], 2.2, c)

def thousands(n):
    return "{:,}".format(n)

def render(s):
    cv = Canvas()
    hint = "%s NEXT  %s DAY" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))
    if s["frame"] is None:
        st = s["state"]
        header(cv, "ON THIS DAY", ACCENT, "" if st == "empty" else s["day"])
        if st == "empty":
            draw_smooth(cv, "NO PHOTOS FROM", L, 17, 7, LABEL2, 0.15)
            draw_smooth(cv, s["day"], L, 28, 16, LABEL, 0.17)
            if s["next"]:
                text = "TRY %s FOR %s" % (ins_label("F10", INS_KEYS), s["next"])
                cv.rrect(X0, 52, X1 - X0 + 1, 18, 6, GRAY6)
                csmooth(cv, text, 57, fit_size(text, X1 - X0 - 8, (8, 7)), ACCENT, 0.15)
            else:
                text = "%s PHOTOS INDEXED" % thousands(s["photos"]) if s["photos"] else "NO PHOTOS FOUND YET"
                csmooth(cv, text, 57, fit_size(text, X1 - X0 - 4, (8, 7)), LABEL2, 0.15)
        else:
            colour = GRAY1 if st == "nofolder" else ACCENT
            frame_icon(cv, L, 18, colour)
            lines = {"indexing": ("LOOKING FOR", "YOUR PHOTOS"), "wait": ("ONE MOMENT", "PLEASE"),
                     "nofolder": ("NO PICTURES", "FOLDER FOUND")}.get(st, ("", ""))
            for i, t in enumerate(lines):
                draw_smooth(cv, t, L + 35, 19 + i * 11, fit_size(t, R - L - 35, (8, 7)), LABEL, 0.15)
            cv.rrect(X0, 48, X1 - X0 + 1, 22, 6, GRAY6)
            sub = {"indexing": "%s FILES SO FAR" % thousands(s["progress"]),
                   "wait": "%d PHOTO%s FOUND" % (s["count"], "S" if s["count"] != 1 else ""),
                   "nofolder": "ADD ONE ON STORE PAGE"}.get(st, "")
            csmooth(cv, sub, 55, fit_size(sub, X1 - X0 - 6, (8, 7)), SYS_CYAN if st != "nofolder" else LABEL2, 0.15)
        footer(cv, hint if s["hint"] or s["overlay"] else "NOTHING IS UPLOADED", GRAY1)
        return cv
    f, n = s["frame"], FW * 3
    for y in range(FH):
        i = (y * W + X0) * 3
        cv.px[i:i + n] = f[y * n:(y + 1) * n]
    if not s["today"] or s["overlay"]:                        # another day than today: which one
        w = int(smooth_width(s["day"], 7, 0.16)) + 11
        cv.rrect(X0 + 3, 3, w, 11, 5.5, BLACK, VEIL)
        draw_smooth(cv, s["day"], X0 + 8, 5, 7, ACCENT if not s["today"] else LABEL, 0.16)
    if s["count"] > 1:                                        # which photo of how many, top right
        idx = "%d/%d" % (s["pos"], s["count"])
        w = int(smooth_width(idx, 7, 0.16)) + 11
        cv.rrect(X1 - 2 - w, 3, w, 11, 5.5, BLACK, VEIL)
        draw_smooth(cv, idx, X1 - 2 - w + 5.5, 5, 7, LABEL, 0.16)
    cv.rrect(X0 + 2, 70, FW - 4, 14, 7, BLACK, VEIL)
    if s["hint"]:
        csmooth(cv, hint, 73, 7, SYS_YELLOW, 0.15)
        return cv
    ago, year = years_ago(s["ago"]), str(s["year"])
    gap = 9
    total = smooth_width(ago, 7, 0.16) + gap + smooth_width(year, 7, 0.17)
    x = CX - total / 2.0
    draw_smooth(cv, ago, x, 73, 7, LABEL, 0.16)
    x += smooth_width(ago, 7, 0.16) + gap
    cv.dot(x - gap / 2.0, 76.5, 1.2, LABEL2)
    draw_smooth(cv, year, x, 73, 7, ACCENT, 0.17)
    return cv

# ---------------------------------------------------------------- sample pictures and checks
def mix(a, b, f):
    f = max(0.0, min(1.0, f))
    return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))

def painted(colour):
    out = bytearray()
    for y in range(FH):
        for x in range(FW):
            r, g, b = colour(x / (FW - 1.0), y / (FH - 1.0))
            out += bytes((b, g, r))
    return bytes(out)

def beach(u, v):
    """A beach at sunset: the sun low over the sea, a palm tree, wet sand."""
    sea = 0.52
    if v > 0.72 + 0.04 * math.sin(u * 5):                     # sand
        return mix((226, 170, 120), (150, 100, 80), (v - 0.72) * 3)
    if v > sea:                                                # sea with a path of sunlight
        c = mix((236, 120, 90), (40, 50, 110), (v - sea) * 4)
        if abs(u - 0.7) < 0.03 + (v - sea) * 0.5 and int(v * 86) % 2:
            c = mix(c, (255, 220, 150), 0.6)
        return c
    trunk = 0.2 + (sea - v) * 0.25
    if abs(u - trunk) < 0.012 and v > 0.18:                    # palm trunk and leaves
        return (36, 24, 30)
    for a in range(6):
        ang = a * 1.05 + 0.3
        du, dv = u - 0.285, v - 0.18
        t = du * math.cos(ang) + dv * math.sin(ang)
        if 0 < t < 0.16 and abs(-du * math.sin(ang) + dv * math.cos(ang) - t * t * 2.2) < 0.012:
            return (36, 24, 30)
    if math.hypot((u - 0.7) * 1.38, v - 0.44) < 0.07:
        return (255, 226, 150)
    return mix(mix((255, 140, 80), (90, 60, 150), (sea - v) / sea * 1.3), (255, 200, 120),
               0.5 - math.hypot((u - 0.7) * 1.38, v - 0.44) * 1.5)

def snowday(u, v):
    """A snowy garden with a red cabin and a snowman under a blue winter sky."""
    ground = 0.62 + 0.03 * math.sin(u * 6)
    if math.hypot((u - 0.72) * 1.38, v - 0.66) < 0.11 or math.hypot((u - 0.72) * 1.38, v - 0.47) < 0.075:
        if math.hypot((u - 0.735) * 1.38, v - 0.45) < 0.012:
            return (30, 30, 30)
        return (250, 250, 255)
    if 0.12 < u < 0.42 and 0.38 < v < 0.66:                    # cabin with a window
        if 0.22 < u < 0.31 and 0.46 < v < 0.56:
            return (255, 210, 120)
        return (170, 40, 40)
    if 0.08 < u < 0.46 and v < 0.38 and v > 0.2 + abs(u - 0.27) * 0.9:
        return (240, 244, 252)                                 # snow on the roof
    if v > ground:
        return mix((236, 240, 250), (190, 205, 235), (v - ground) * 2.5)
    return mix((120, 170, 230), (210, 230, 250), v / ground)

class Clock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

def sample_app(files, day, **kw):
    """An app over a ready index (no disk, no scan), for the sample screens and the checks."""
    a = App(persist=False, today=lambda: day, home=lambda: "/photos", options=lambda: {}, **kw)
    a._configure()
    a.loaded, a.want_scan = True, False
    a._publish(files, a.wall())
    return a

def previews():
    c = Clock()
    day = datetime.date(2026, 12, 2)
    files = {"/photos/2023/beach.jpg": [1, 1.0, "2023-12-02"], "/photos/2016/snow.jpg": [1, 1.0, "2016-12-05"],
             "/photos/2020/x.jpg": [1, 1.0, "2020-12-02"]}
    for k in range(11):
        files["/photos/2019/%d.jpg" % k] = [1, 1.0, "2019-12-02"]
    frames = {"/photos/2023/beach.jpg": painted(beach), "/photos/2016/snow.jpg": painted(snowday)}
    a = sample_app(files, day, clock=c, decode=lambda p, f: frames.get(p, bytes(FW * FH * 3)))
    a.hint_until = 0.0
    a.thread = 1                                               # sample screens: frames are set by hand
    a.frames = dict(frames)
    one = a.snapshot()
    b = sample_app(files, day, clock=c)
    b.thread, b.frames = 1, dict(frames)
    b.on_key("F10")
    two = dict(b.snapshot(), overlay=False)
    e = sample_app(files, datetime.date(2026, 12, 3), clock=c)
    e.thread, e.hint_until = 1, 0.0
    three = e.snapshot()
    return [("1_three_years_ago.png", one), ("2_another_day.png", two), ("3_no_photos_today.png", three)]

# A real baseline JPEG of 32 x 32 (4:2:0, a restart marker after every block row, EXIF orientation 6 = turn right,
# DateTimeOriginal 2019:12:02 10:30:00): red | green over blue | white before it is turned upright.
JPEG_SAMPLE = ("/9j/4AAQSkZJRgABAQAAAQABAAD/4QBURXhpZgAATU0AKgAAAAgAAgESAAMAAAABAAYAAIdpAAQAAAABAAAAJgAAAAAAAZADAAIA"
               "AAAUAAAAOAAAAAAyMDE5OjEyOjAyIDEwOjMwOjAwAP/bAEMAAwICAwICAwMDAwQDAwQFCAUFBAQFCgcHBggMCgwMCwoLCw0OEhAN"
               "DhEOCwsQFhARExQVFRUMDxcYFhQYEhQVFP/bAEMBAwQEBQQFCQUFCRQNCw0UFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQU"
               "FBQUFBQUFBQUFBQUFBQUFBQUFP/AABEIACAAIAMBIgACEQEDEQH/xAAYAAEAAwEAAAAAAAAAAAAAAAAABAcICf/EABQQAQAAAAAA"
               "AAAAAAAAAAAAAAD/xAAXAQADAQAAAAAAAAAAAAAAAAAABwgJ/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/dAAQAAf/aAAwDAQACEQMR"
               "AD8ApoApGhb/0JACd0fv/9HMQC4y0f/S6igAP//Z")

def tiff(entries, exif_entries, order="<"):
    """A small EXIF (TIFF) block: IFD0 with the given (tag, type, value) entries and a pointer to an Exif IFD."""
    def ifd(ents, start):
        body, extra = struct.pack(order + "H", len(ents)), b""
        data_at = start + 2 + 12 * len(ents) + 4
        for tag, typ, val in ents:
            if typ == 2:
                raw = val.encode("latin-1") + b"\x00"
                body += struct.pack(order + "HHII", tag, 2, len(raw), data_at + len(extra))
                extra += raw
            elif typ == 3:
                body += struct.pack(order + "HHIHH", tag, 3, 1, val, 0)
            else:
                body += struct.pack(order + "HHII", tag, typ, 1, val)
        return body + bytes(4) + extra
    head = (b"II" if order == "<" else b"MM") + struct.pack(order + "HI", 42, 8)
    first_len = len(ifd(entries + [(0x8769, 4, 0)], 8))
    ifd0 = ifd(entries + [(0x8769, 4, 8 + first_len)], 8)
    return head + ifd0 + ifd(exif_entries, 8 + len(ifd0))

def jpeg_head(t):
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(t) + 8) + b"Exif\x00\x00" + t + b"\xff\xd9"

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    today = datetime.date(2026, 12, 2)
    # EXIF dates, also odd ones
    check("EXIF dates", [exif_date(x, today) for x in ("2023:12:02 10:00:00", "2023-12-02", "2023/12/02 1",
                                                        "0000:00:00 00:00:00",
                                                        "2023:02:29 10:00:00", "2024:02:29 08:00:00", "1899:01:01 00:00:00",
                                                        "2027:01:01 00:00:00", "", "    ", "garbage!!", None, 20231202,
                                                        "2023:13:01 00:00:00", "2023 12 02")],
          ["2023-12-02", "2023-12-02", "2023-12-02", None, None, "2024-02-29", None, None, None, None, None, None, None,
           None, None])
    for order in "<>":
        t = tiff([(0x0112, 3, 6), (0x0132, 2, "2020:01:01 00:00:00")], [(0x9003, 2, "2019:12:02 10:30:00")], order)
        check("EXIF in a JPEG header, byte order %s" % order, read_exif(jpeg_head(t)),
              {"orientation": 6, "date": "2019:12:02 10:30:00"})
    t = tiff([(0x0132, 2, "2020:01:01 00:00:00")], [(0x9004, 2, "2018:05:06 07:08:09")])
    check("DateTimeDigitized before DateTime", read_exif(jpeg_head(t)).get("date"), "2018:05:06 07:08:09")
    t = tiff([(0x0112, 3, 9)], [])
    check("only DateTime, odd orientation dropped", read_exif(jpeg_head(t)), {})
    good = tiff([], [(0x9003, 2, "2019:12:02 10:30:00")])
    bad = [good[:20], good[:6] + b"\xff\xff\xff\x7f" + good[10:], b"XX" + good[2:], good[:4] + bytes(4),
           good.replace(b"2019:12:02", b"\xff\xfe\x00:12:02"), bytes(3), b""]
    check("damaged EXIF never raises", [exif_date(read_exif(jpeg_head(x)).get("date")) for x in bad],
          [None, None, None, None, None, None, None])
    check("a pointer far outside", read_exif(jpeg_head(good[:8] + struct.pack("<H", 1) + struct.pack("<HHII", 0x8769, 4, 1,
                                                                                                         10 ** 9))), {})
    png = PNG_MAGIC + struct.pack(">I", 13) + b"IHDR" + bytes(17) + struct.pack(">I", len(good)) + b"eXIf" + good + bytes(4)
    check("EXIF in a PNG", read_exif(png).get("date"), "2019:12:02 10:30:00")
    check("no EXIF at all", (read_exif(b"\xff\xd8\xff\xdb" + bytes(80)), read_exif(b"BM" + bytes(60))), ({}, {}))
    # the image part: exact pixels through the standard-library readers (what runs away from Windows), and
    # load_image() for the plumbing (on Windows it goes through GDI+, which filters a little differently)
    jpg = base64.b64decode(JPEG_SAMPLE)
    near = lambda a, b: all(abs(x - y) <= 14 for x, y in zip(a, b))
    pure = lambda d, w, h, fit="fill": img_rows(img_frame(d, w, h, fit), w, h)
    img = pure(jpg, 16, 16)
    check("JPEG decoded and turned upright", [near(img[y][x], c) for x, y, c in (
        (2, 2, (30, 60, 220)), (13, 2, (230, 30, 30)), (2, 13, (250, 250, 250)), (13, 13, (30, 200, 40)))], [True] * 4)
    img = load_image(jpg, 16, 16)
    check("load_image: the same, as rows", (len(img), len(img[0]), near(img[2][2], (30, 60, 220))), (16, 16, True))
    rows = [[(200, 100, 0)] * 3 + [(0, 0, 255)] * 3] * 4
    pngf = (PNG_MAGIC + b"".join(struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d) & 0xFFFFFFFF)
                                 for k, d in ((b"IHDR", struct.pack(">IIBBBBB", 6, 4, 8, 2, 0, 0, 0)),
                                              (b"IDAT", zlib.compress(b"".join(b"\x00" + bytes(c for p in r for c in p)
                                                                               for r in rows))), (b"IEND", b""))))
    check("PNG decoded and scaled", pure(pngf, 2, 2), [[(200, 100, 0), (0, 0, 255)]] * 2)
    body = b"".join(b"".join(bytes((b, g, r)) for r, g, b in row) + bytes(2) for row in rows[::-1])
    bmpf = (b"BM" + struct.pack("<IHHI", 54 + len(body), 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 6, 4, 1, 24, 0, len(body), 2835, 2835, 0, 0) + body)
    check("BMP decoded and scaled", pure(bmpf, 2, 2), [[(200, 100, 0), (0, 0, 255)]] * 2)
    def fails(d):
        try:
            img_frame(d, 8, 8)
        except Exception:
            return True
        return False
    check("damaged pictures cannot be read", [fails(d) for d in (jpg[:200], b"\xff\xd8\xff" + bytes(50), pngf[:50], bmpf[:80],
                                                               jpg.replace(bytes((255, 192)), bytes((255, 194))))], [True] * 5)
    check("load_image gives None, never raises", [load_image(d, 8, 8) for d in (b"", b"HEIC....", b"\xff\xd8\xff" + bytes(50),
                                                                               "/no/such/file.jpg", None, 12)], [None] * 6)
    # years and days
    check("years ago", [years_ago(n) for n in (1, 2, 10)], ["1 YEAR AGO", "2 YEARS AGO", "10 YEARS AGO"])
    files = {"/p/a.jpg": [1, 1.0, "2023-12-02"], "/p/b.jpg": [1, 1.0, "2019-12-02"], "/p/c.jpg": [1, 1.0, "2026-12-02"],
             "/p/d.jpg": [1, 1.0, "2010-12-02"], "/p/e.jpg": [1, 1.0, "2020-02-29"], "/p/f.jpg": [1, 1.0, "2021-02-28"],
             "/p/g.jpg": [1, 1.0, "2024-12-05"], "/p/h.jpg": [1, 1.0, "2022-01-03"]}
    days = by_day(files)
    check("today: earlier years only, newest first", [d for d, _ in matches(days, today)],
          ["2023-12-02", "2019-12-02", "2010-12-02"])
    check("the last 10 years", [d for d, _ in matches(days, today, 10)], ["2023-12-02", "2019-12-02"])
    check("the last 5 years", [d for d, _ in matches(days, today, 5)], ["2023-12-02"])
    check("29 February comes on the 28th in other years", [d for d, _ in matches(days, datetime.date(2027, 2, 28))],
          ["2021-02-28", "2020-02-29"])
    check("in a leap year it has its own day", ([d for d, _ in matches(days, datetime.date(2028, 2, 28))],
                                                [d for d, _ in matches(days, datetime.date(2028, 2, 29))]),
          (["2021-02-28"], ["2020-02-29"]))
    check("next date with photos", (next_date(days, today), next_date(days, datetime.date(2026, 12, 6))),
          (datetime.date(2026, 12, 5), datetime.date(2027, 1, 3)))
    check("no photos at all: no next date", next_date({}, today), None)
    check("day labels", [day_label(d) for d in (today, datetime.date(2027, 1, 3))], ["2 DEC", "3 JAN"])
    o = clean_options({"folders": ["  D:\\Photos ", "", '"E:\\Pics"'], "years": 7, "every": 30, "fit": "x"})
    check("options", (o["folders"], o["years"], o["every"], o["fit"]), (["D:\\Photos", "E:\\Pics"], 0, 30, "fill"))
    check("options, bad types", clean_options({"folders": "C:\\", "years": "5", "every": True}),
          dict(OPTION_DEFAULTS))
    # the index file and the folder walk
    tmp = tempfile.mkdtemp(prefix="azoth_photomemories_")
    try:
        ipath = os.path.join(tmp, "index.json")
        save_index(ipath, 123.0, ["/p"], files)
        back = load_index(ipath)
        check("index round trip", (back["scanned"], back["folders"], back["files"]), (123.0, ["/p"], files))
        with open(ipath, "w") as f:
            f.write('{"version": 1, "files": {"/x": [1, 2, "2023-13-45"], "/y": "no", "/z": [5, 6.5, "2020-01-02"]}}')
        check("odd entries are dropped", load_index(ipath)["files"], {"/z": [5, 6.5, "2020-01-02"]})
        with open(ipath, "w") as f:
            f.write("not json")
        check("a damaged index is empty", load_index(ipath)["files"], {})
        check("a missing index is empty", load_index(os.path.join(tmp, "none.json"))["files"], {})
        root = os.path.join(tmp, "pics")
        for sub in ("2023", ".hidden", "$RECYCLE.BIN", "2023/deep/deeper"):
            os.makedirs(os.path.join(root, sub), exist_ok=True)
        def put(rel, data=b"x", when=None):
            p = os.path.join(root, rel)
            with open(p, "wb") as f:
                f.write(data)
            if when:
                os.utime(p, (when, when))
            return p
        a = put("2023/a.jpg", jpeg_head(tiff([], [(0x9003, 2, "2023:12:02 18:00:00")])))
        put("2023/b.JPG", b"\xff\xd8\xff\xd9", time.mktime((2021, 12, 2, 12, 0, 0, 0, 0, -1)))
        put("2023/deep/deeper/c.png", b"png", time.mktime((2020, 6, 1, 12, 0, 0, 0, 0, -1)))
        put("2023/d.heic"); put("2023/e.txt"); put(".hidden/f.jpg"); put("$RECYCLE.BIN/g.jpg"); put("~h.jpg")
        try:
            os.symlink(os.path.join(root, "2023"), os.path.join(root, "link"))
        except (OSError, NotImplementedError, AttributeError):
            pass
        reads = []
        def head(p, n=HEAD):
            reads.append(os.path.basename(p))
            return read_head(p, n)
        stats = {"files": 0, "heic": 0, "capped": False}
        got = scan([root, os.path.join(root, "2023")], {}, today, stats, head=head)
        check("the walk: pictures only, nothing hidden, no links, each folder once",
              sorted((os.path.relpath(p, root).replace(os.sep, "/"), v[2]) for p, v in got.items()),
              [("2023/a.jpg", "2023-12-02"), ("2023/b.JPG", "2021-12-02"), ("2023/deep/deeper/c.png", "2020-06-01")])
        check("files counted, HEIC left out", (stats["files"], stats["heic"], stats["capped"]), (5, 1, False))
        stats2 = {"files": 0, "heic": 0, "capped": False}
        reads.clear()
        again = scan([root], got, today, stats2, head=head)
        check("a second scan reads nothing that did not change", (again == got, reads), (True, []))
        put("2023/b.JPG", jpeg_head(tiff([], [(0x9003, 2, "2015:12:02 08:00:00")])))
        again = scan([root], got, today, stats2, head=head)
        check("a changed file is read again", (reads, again[os.path.join(root, "2023", "b.JPG")][2]), (["b.JPG"], "2015-12-02"))
        stats3 = {"files": 0, "heic": 0, "capped": False}
        few = scan([root], {}, today, stats3, cap=2)
        check("at most `cap` files", (len(few) <= 2, stats3["files"], stats3["capped"]), (True, 2, True))
        check("a folder that is not there", scan([os.path.join(tmp, "none")], {}, today, {"files": 0, "heic": 0}), {})
        # the whole app over the real folder: index written, used on the next start
        c = Clock()
        wall = Clock(1.8e9)
        app = App(persist=False, today=lambda: today, clock=c, wall=wall, home=lambda: root, index_path=ipath,
                  options=lambda: {}, decode=lambda p, f: bytes(FW * FH * 3))
        s = app.snapshot()
        check("starts by looking for photos", s["state"], "indexing")
        render(s)
        for _ in range(4):
            s = app.snapshot()
        check("then shows today's photo", (s["state"], s["count"], s["ago"], s["year"], s["photos"]), ("show", 2, 3, 2023, 3))
        check("the index is kept in the data folder", sorted(load_index(ipath)["files"]) == sorted(app.files), True)
        reads.clear()
        app2 = App(persist=False, today=lambda: today, clock=c, wall=wall, home=lambda: root, index_path=ipath,
                   options=lambda: {}, decode=lambda p, f: bytes(FW * FH * 3), head=head)
        app2.snapshot(); s = app2.snapshot()
        check("next start: from the index, no scan", (s["state"], reads, app2.scanning, app2.want_scan),
              ("show", [], False, False))
        wall.t += RESCAN_S
        app2.snapshot()
        check("a day later it looks again", app2.scanned, wall.t)
    finally:
        for dirpath, dirnames, filenames in os.walk(tmp, topdown=False):
            for name in filenames + dirnames:
                p = os.path.join(dirpath, name)
                if os.path.islink(p) or not os.path.isdir(p):
                    os.remove(p)
                else:
                    os.rmdir(p)
        os.rmdir(tmp)
    # keys, switching, empty days
    c = Clock()
    failing = {"/p/b.jpg"}
    a = sample_app(files, today, clock=c, decode=lambda p, f: None if p in failing else p.encode().ljust(FW * FH * 3))
    s = a.snapshot()
    check("today, first photo", (s["state"], s["pos"], s["count"], s["year"], s["today"]), ("show", 1, 3, 2023, True))
    a.snapshot(); a.snapshot()
    check("a photo that cannot be read is left out", (a.snapshot()["count"], sorted(a.bad)), (2, ["/p/b.jpg"]))
    a.on_key("F9")
    s = a.snapshot()
    check("INS: the next one", (s["pos"], s["year"], s["ago"], s["overlay"]), (2, 2010, 16, True))
    a.on_key("F9")
    check("round to the first", a.snapshot()["pos"], 1)
    a.on_key("F11")
    check("INS+<: the one before", a.snapshot()["pos"], 2)
    c.t += 19.9
    check("not before its 20 seconds", a.snapshot()["pos"], 2)
    c.t += 0.2
    check("then the next by itself", a.snapshot()["pos"], 1)
    a.on_key("F10")
    s = a.snapshot()
    check("INS+>: the next date with photos", (s["day"], s["today"], s["count"], s["year"]), ("5 DEC", False, 1, 2024))
    a.on_key("F10")
    check("and the next", a.snapshot()["day"], "3 JAN")
    a.on_key("F8")
    check("INS+ENTER: back to today", (a.snapshot()["day"], a.snapshot()["today"]), ("2 DEC", True))
    e = sample_app(files, datetime.date(2026, 12, 3), clock=c)
    s = e.snapshot()
    check("no photos today: the next date is named", (s["state"], s["day"], s["next"]), ("empty", "3 DEC", "5 DEC"))
    n = sample_app({}, today, clock=c).snapshot()
    check("no photos at all", (n["state"], n["next"]), ("empty", ""))
    nf = App(persist=False, today=lambda: today, clock=c, home=lambda: "", options=lambda: {})
    nf.snapshot()
    check("no folder at all", nf.snapshot()["state"], "nofolder")
    check("INS keys", ins_label("F10", INS_KEYS) + " " + ins_label("F8", INS_KEYS), "INS+> INS+ENTER")
    shots = previews()
    check("sample screens", [(sn["state"], sn["day"], sn["count"]) for _, sn in shots],
          [("show", "2 DEC", 13), ("show", "5 DEC", 1), ("empty", "3 DEC", 0)])
    extra = [dict(shots[0][1], hint=True), dict(shots[0][1], ago=10, year=2016, pos=999, count=999),
             dict(shots[2][1], state="indexing", progress=123400), dict(shots[2][1], state="wait", count=4),
             dict(shots[2][1], state="nofolder", hint=True), dict(shots[2][1], next="", photos=12345),
             dict(shots[2][1], next="", photos=0), dict(shots[2][1], day="31 DEC", next="29 FEB")]
    for _, sn in shots + [("", x) for x in extra]:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", False, True)
                break
    print("photomemories sim:", "ok" if ok else "FAILED")
    return ok
