"""ROG AZOTH II Git Workspace.

The state of the local Git repositories you choose: the branch, how far it is ahead of and behind its upstream (drawn
as a small commit graph), and how many files are staged, edited, new or in conflict.
It only reads: it runs `git status` and `git rev-parse` without a window, with optional locks and the fsmonitor hook
switched off, and never fetches, pulls, commits or writes anything. "Behind" is therefore as of your last fetch.
Keys: hold INS (only INS chords are taken, normal typing is untouched; F12 is not taken):
  INS or INS+RIGHT next page   INS+LEFT previous page   INS+ENTER read again now   INS+ESC quit
  Ctrl+Alt+Q or the store's stop button quit too.
Nothing is sent anywhere. Needs Git, Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom
Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: shutil, unicodedata
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}       # chord-only names: the keyboard has no F13-F15, no real key is taken
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15"}
DEFAULTS = {"repos": [], "every": 30}
MAX_REPOS = 8
ROWS = 4
TIMEOUT_S = 20

# ---------------------------------------------------------------- names (kit typeface for Latin, Windows GDI for the rest)
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

def needs_font(s):
    """True when the text has letters the kit typeface cannot show even without accents (Chinese, kana, Hangul ...)."""
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

def face_for(s):
    if any(0xAC00 <= ord(c) <= 0xD7A3 or 0x1100 <= ord(c) <= 0x11FF or 0x3130 <= ord(c) <= 0x318F for c in s):
        return "Malgun Gothic"
    return "Microsoft JhengHei"

def utf16_len(s):
    """The length Windows counts: an emoji or a rare CJK letter is two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with the kit typeface (as in Now Playing)."""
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
    def _use(self, s, px):
        key = (face_for(s), px)
        if key not in self.fonts:                              # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[key] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, key[0])
        self.g.SelectObject(self.dc, self.fonts[key])
    def width(self, s, px):
        self._use(s, px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(s, px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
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

def label(gdi, s, max_w, size, fallback):
    """A name ready to draw, at most max_w pixels wide: ["T", text, size] for the kit typeface, ["R", width, rows]
    for a GDI raster; `fallback` (Latin) where the name cannot be drawn at all."""
    if needs_font(s):
        if gdi:
            try:
                px, cut = size + 3, s
                while cut and gdi.width(cut, px) > max_w:
                    cut = cut[:-1]
                w, rows = gdi.raster(cut, px)
                return ["R", w, rows]
            except Exception:
                pass
        s = ""
    text = ascii_only(s) or fallback
    for z in (size, size - 1, size - 2):
        if z >= 7 and smooth_width(text, z, 0.17) <= max_w:
            return ["T", text, z]
    while text and smooth_width(text, 7, 0.17) > max_w:
        text = text[:-1]
    return ["T", text, 7]

def draw_label(cv, item, x, y, color, centre=False):
    """Draw a label() with its capitals' top near y; centre=True centres it on x."""
    y = int(round(y))
    if item[0] == "T":
        w = smooth_width(item[1], item[2], 0.17)
        draw_smooth(cv, item[1], x - w / 2.0 if centre else x, y, item[2], color, 0.17)
        return
    w, rows = item[1], item[2]
    left = int(x - w / 2.0) if centre else int(x)
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:max(0, X1 + 1 - left)]):
            if ch != "0":
                cv.blend(left + dx, y - 2 + dy, color, int(ch, 16) / 15.0)

# ---------------------------------------------------------------- reading git (never writing)
def parse_status(text):
    """`git status --porcelain=v2 --branch --show-stash` -> plain counts."""
    r = {"branch": "", "oid": "", "upstream": "", "ahead": 0, "behind": 0, "gone": False, "staged": 0, "edited": 0,
         "new": 0, "clash": 0, "stash": 0}
    has_ab = False
    for line in text.split("\n"):
        f = line.rstrip("\r").split(" ")
        if f[0] == "#" and len(f) >= 3:
            if f[1] == "branch.head":
                r["branch"] = " ".join(f[2:])
            elif f[1] == "branch.oid":
                r["oid"] = f[2]
            elif f[1] == "branch.upstream":
                r["upstream"] = " ".join(f[2:])
            elif f[1] == "branch.ab" and len(f) >= 4:
                try:
                    r["ahead"], r["behind"], has_ab = abs(int(f[2])), abs(int(f[3])), True
                except ValueError:
                    pass
            elif f[1] == "stash":
                r["stash"] = int(f[2]) if f[2].isdigit() else 0
        elif f[0] in ("1", "2") and len(f) > 1 and len(f[1]) == 2:
            r["staged"] += f[1][0] != "."
            r["edited"] += f[1][1] != "."
        elif f[0] == "u":
            r["clash"] += 1
        elif f[0] == "?":
            r["new"] += 1
    r["gone"] = bool(r["upstream"]) and not has_ab
    if r["branch"] == "(detached)":
        r["branch"] = "DETACHED " + r["oid"][:7]
    return r

def git_command(git, path, *args):
    """Read-only by construction: no optional locks (status then leaves the index file alone), no fsmonitor program."""
    return [git, "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", path] + list(args)

def git_env(base):
    env = {k: v for k, v in base.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", LC_ALL="C")
    return env

def run_git(cmd):
    """-> (exit code, stdout, stderr). No window, no input, never waits for ever."""
    p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT_S, env=git_env(os.environ),
                       creationflags=0x08000000 if os.name == "nt" else 0)          # CREATE_NO_WINDOW
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

def find_git():
    found = shutil.which("git")
    if found:
        return os.path.abspath(found)
    for root in (os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        for sub in (("Git", "cmd", "git.exe"), ("Programs", "Git", "cmd", "git.exe")):
            p = os.path.join(root or "", *sub)
            if root and os.path.isfile(p):
                return p
    return None

def fetch_age(git_dir, now):
    """Seconds since the last fetch (the age of FETCH_HEAD), or None if there never was one."""
    try:
        return max(0, int(now - os.path.getmtime(os.path.join(git_dir, "FETCH_HEAD"))))
    except OSError:
        return None

def read_repo(git, path, run, now):
    """One repository -> counts, or {"error": text}."""
    if not git:
        return {"error": "GIT NOT FOUND"}
    if not os.path.isdir(path):
        return {"error": "NO FOLDER"}
    try:
        code, out, err = run(git_command(git, path, "status", "--porcelain=v2", "--branch", "--show-stash",
                                         "--untracked-files=normal", "--ignore-submodules=dirty"))
        if code != 0:
            low = err.lower()
            return {"error": "NOT A REPO" if "not a git repository" in low else
                    "NOT TRUSTED BY GIT" if "safe.directory" in low or "dubious" in low else "GIT ERROR %d" % code}
        r = parse_status(out)
        code, out, _ = run(git_command(git, path, "rev-parse", "--git-dir"))
        r["fetched"] = fetch_age(os.path.join(path, out.strip()), now) if code == 0 and out.strip() else None
        return r
    except subprocess.TimeoutExpired:
        return {"error": "TOO SLOW"}
    except OSError:
        return {"error": "CANNOT RUN GIT"}

def repo_paths(value):
    out = []
    for s in value if isinstance(value, list) else []:
        s = str(s).strip().strip('"').strip()
        if s and s not in out:
            out.append(s)
    return out[:MAX_REPOS]

def folder_name(path):
    parts = [p for p in path.replace("\\", "/").split("/") if p and not p.endswith(":")]
    return parts[-1] if parts else path

def age_text(sec):
    if sec is None:
        return ""
    if sec >= 100 * 86400:
        return "99D+"
    for div, unit, top in ((60, "M", 3600), (3600, "H", 86400), (86400, "D", 10 ** 9)):
        if sec < top:
            return "%d%s" % (sec // div, unit)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, now=time.time, run=run_git, options=None, persist=True, git=None):
        self.now, self.run, self.persist, self.fixed, self.git = now, run, persist, options, git
        o = dict(DEFAULTS, **(options or {}))
        self.paths, self.every = repo_paths(o["repos"]), o["every"]
        self.found = {}                                # path -> read_repo result; replaced, never changed in place
        self.page, self.read_at, self.busy = 0, -1e9, False
        self.gdi, self.labels = None, {}
        self.wake, self.quit = threading.Event(), threading.Event()

    def start(self):
        self.gdi = windows_text()
        self.git = self.git or find_git()
        self.options()
        threading.Thread(target=self.watch, daemon=True).start()

    def stop(self):
        self.quit.set()
        self.wake.set()

    def watch(self):
        while not self.quit.is_set():
            self.wake.clear()
            self.scan()
            self.wake.wait(self.every)

    def scan(self):
        self.busy = True
        for path in list(self.paths):
            if self.quit.is_set():
                break
            found = read_repo(self.git, path, self.run, self.now())
            self.found = dict(self.found, **{path: found})
        self.busy = False

    def options(self):
        if self.persist and self.fixed is None:
            o = load_options(DEFAULTS)
            paths = repo_paths(o["repos"])
            every = o["every"] if o["every"] in (10, 30, 60, 300) else 30
            if paths != self.paths or every != self.every:
                self.paths, self.every, self.labels = paths, every, {}
                self.wake.set()

    def pages(self):
        """[("list", first row)] + [("repo", index)]; one repository needs no list."""
        n = len(self.paths)
        lists = [("list", i) for i in range(0, n, ROWS)] if n > 1 else []
        return lists + [("repo", i) for i in range(n)]

    def on_key(self, key):
        pages = self.pages()
        if key in ("F13", "F14") and pages:
            self.page = (self.page + (1 if key == "F13" else -1)) % len(pages)
        elif key == "F15":
            self.busy = True
            self.wake.set()

    def name(self, i, max_w, size):
        key = (self.paths[i], max_w, size)
        if key not in self.labels:
            self.labels[key] = label(self.gdi, folder_name(self.paths[i]), max_w, size, "REPO %d" % (i + 1))
        return self.labels[key]

    def branch(self, text, max_w):
        key = ("branch", text, max_w)
        if key not in self.labels:
            self.labels[key] = label(self.gdi, text, max_w, 8, "BRANCH")
        return self.labels[key]

    def snapshot(self):
        now = self.now()
        if not 0 <= now - self.read_at < 3:
            self.read_at = now
            self.options()
        pages = self.pages()
        if not pages:
            return {"kind": "empty", "t": int(now)}
        self.page %= len(pages)
        kind, i = pages[self.page]
        s = {"kind": kind, "page": self.page, "pages": len(pages), "busy": self.busy}
        if kind == "list":
            rows = []
            for k in range(i, min(i + ROWS, len(self.paths))):
                r = self.found.get(self.paths[k])
                rows.append({"name": self.name(k, 97 - badges_width(r), 9), "r": r})
            s.update(rows=rows, total=len(self.paths))
        else:
            r = self.found.get(self.paths[i])
            s.update(name=self.name(i, 84, 10), r=r, t=int(now), no=i + 1, total=len(self.paths))
            if r and "error" not in r:
                ago = age_text(r.get("fetched"))
                right = smooth_width(ago + " AGO", 7, 0.15) if ago and r["upstream"] else 10    # or the "..." while reading
                s["branch"] = self.branch(r["branch"], int(R - L - right - 5))
                s["r"] = dict(r, fetched=ago)
        return s

# ---------------------------------------------------------------- drawing
MINE, THEIRS, RAIL = (64, 222, 128), (80, 160, 255), (92, 100, 122)
EDIT, CLASH, FRESH, STASH = (255, 164, 40), (255, 72, 64), (170, 178, 196), (190, 130, 255)

def mood(r):
    """The colour of a repository's lamp."""
    if r is None:
        return GRAY3
    if "error" in r or r["clash"]:
        return CLASH
    if r["staged"] or r["edited"] or r["new"]:
        return EDIT
    return THEIRS if r["ahead"] or r["behind"] else MINE

def files_of(r):
    return r["staged"] + r["edited"] + r["new"] + r["clash"]

def node(cv, x, y, c, hollow=False):
    cv.dot(x, y, 4.3, c)
    cv.dot(x, y, 2.2, BLACK if hollow else (235, 245, 255))

def badges_width(r):
    """How much of a list row the figures on its right take."""
    if r is None:
        return 10
    if "error" in r:
        return smooth_width("ERROR", 7, 0.17)
    w = smooth_width(str(min(files_of(r), 99)), 8, 0.18) + 9 if files_of(r) else 0
    for count in (r["ahead"], r["behind"]):
        if count:
            w += smooth_width(str(min(count, 99)), 8, 0.18) + 10
    return w or 10

def arrow(cv, x, y, up, c):
    for k in range(4):
        cv.rect(x + 3 - k, y + (k if up else 6 - k), 1 + 2 * k, 1, c)
    cv.rect(x + 2, y + (4 if up else 0), 3, 3, c)

def render_list(cv, s):
    draw_smooth(cv, "GIT", L, 2, 9, (240, 100, 60), 0.19)
    rsmooth(cv, "READING" if s["busy"] else "%d REPOS" % s["total"], R, 3, 7, LABEL2, 0.16)
    for k, row in enumerate(s["rows"]):
        y, r = 14 + k * 18, row["r"]
        cv.rrect(X0 + 1, y, 117, 16, 5, GRAY6)
        cv.dot(28.5, y + 8, 3.8, mood(r))
        draw_label(cv, row["name"], 36, y + 4, LABEL)
        if r is None:
            rsmooth(cv, "...", 135, y + 5, 7, LABEL2)
        elif "error" in r:
            rsmooth(cv, "ERROR", 135, y + 5, 7, CLASH, 0.17)
        else:
            x = 135
            n = files_of(r)
            if n:
                text = str(min(n, 99))
                w = smooth_width(text, 8, 0.18) + 7
                cv.rrect(x - w, y + 2, w, 12, 4, CLASH if r["clash"] else EDIT)
                draw_smooth(cv, text, x - w + 4, y + 4, 8, (20, 10, 0), 0.19)
                x -= w + 2
            for count, up, c in ((r["behind"], False, THEIRS), (r["ahead"], True, MINE)):
                if count:
                    text = str(min(count, 99))
                    x -= smooth_width(text, 8, 0.18)
                    draw_smooth(cv, text, x, y + 4, 8, c, 0.18)
                    x -= 8
                    arrow(cv, x, y + 4, up, c)
                    x -= 2
            if not n and not r["ahead"] and not r["behind"]:
                cv.polyline([(126, y + 8), (129, y + 11), (134, y + 5)], 2.0, MINE)

def count_label(cv, text, n, x, y, c, right=False):
    s = "%s %d" % (text, min(n, 999))
    (rsmooth if right else draw_smooth)(cv, s, x, y, 7, c, 0.17)

def graph(cv, r, t):
    """Where the branch stands: the shared history on the left, your commits going up, the upstream's going on."""
    low, high, fork = 50, 33, 46
    pulse = 6.0 + (t % 2) * 1.8
    cv.polyline([(22, low), (fork, low)], 2.6, RAIL)
    node(cv, 28, low, RAIL, True)
    if not r["upstream"] or r["gone"]:
        cv.polyline([(fork, low), (112, low)], 2.6, MINE)
        node(cv, fork + 2, low, MINE)
        cv.dot(112, low, pulse, MINE, 0.3)
        node(cv, 112, low, MINE)
        csmooth(cv, "UPSTREAM GONE" if r["gone"] else "NO UPSTREAM", 29, 7, EDIT if r["gone"] else LABEL2, 0.17)
        return
    ahead, behind = r["ahead"], r["behind"]
    node(cv, fork, low, (200, 208, 228))
    if not ahead and not behind:
        cv.polyline([(fork, low), (100, low)], 2.6, MINE)
        cv.dot(100, low, pulse, MINE, 0.3)
        node(cv, 100, low, MINE)
        csmooth(cv, "IN SYNC", 30, 9, MINE, 0.19, 100)
        return
    if behind:
        k = min(behind, 4)
        cv.polyline([(fork, low), (fork + 14 * k, low)], 2.6, THEIRS)
        for i in range(k):
            node(cv, fork + 14 * (i + 1), low, THEIRS)
        count_label(cv, "BEHIND", behind, 137, 55, THEIRS, True)
    if ahead:
        k = min(ahead, 4)
        end = fork + 14 + 16 * (k - 1)
        cv.polyline([(fork, low), (fork + 6, low - 4), (fork + 9, high + 3), (fork + 14, high), (max(end, fork + 15), high)],
                    2.6, MINE)
        cv.dot(end, high, pulse, MINE, 0.3)
        for i in range(k):
            node(cv, fork + 14 + 16 * i, high, MINE)
        count_label(cv, "AHEAD", ahead, 137, 22, MINE, True)

def chips(cv, r):
    items = [("STAGED", r["staged"], MINE), ("EDITED", r["edited"], EDIT), ("NEW", r["new"], FRESH)]
    if r["clash"]:
        items = [("CLASH", r["clash"], CLASH)] + items[:2]
    if not files_of(r):
        cv.rrect(34, 66, 92, 17, 8, (16, 62, 36))
        cv.polyline([(43, 74), (47, 78), (55, 70)], 2.2, MINE)
        draw_smooth(cv, "CLEAN TREE", 61, 71, 8, MINE, 0.18)
        return
    for k, (name, n, c) in enumerate(items):
        x = 21 + k * 40
        on = n > 0
        cv.rrect(x, 64, 38, 22, 5, tuple(v // 4 for v in c) if on else GRAY6)
        csmooth(cv, str(min(n, 999)), 66, 10, c if on else GRAY2, 0.19, x + 19)
        ctext(cv, name, 78, 1, LABEL if on else GRAY2, x + 19)

def render(s):
    cv = Canvas()
    if s["kind"] == "empty":
        t = s["t"]
        cv.polyline([(30, 24), (130, 24)], 2.6, RAIL)
        cv.polyline([(46, 24), (58, 11), (108, 11)], 2.6, MINE)
        node(cv, 46, 24, (200, 208, 228))
        for i in range(t % 4):
            node(cv, 66 + i * 16, 11, MINE)
        csmooth(cv, "GIT WORKSPACE", 37, 9, LABEL, 0.18)
        csmooth(cv, "ADD REPO FOLDERS", 55, 8, (240, 100, 60), 0.18)
        csmooth(cv, "ON THE STORE PAGE", 68, 7, LABEL2, 0.16)
    elif s["kind"] == "list":
        render_list(cv, s)
    else:
        r = s["r"]
        cv.dot(26, 6.5, 3.6, mood(r))
        draw_label(cv, s["name"], 33, 2, LABEL)
        if s["total"] > 1:
            rsmooth(cv, "%d/%d" % (s["no"], s["total"]), R, 3, 7, LABEL2, 0.16)
        if r is None:
            csmooth(cv, "READING...", 40, 9, LABEL2)
        elif "error" in r:
            cv.ring(CX, 37, 14, 3.5, CLASH)
            cv.rrect(CX - 2, 29, 4, 11, 2, CLASH)
            cv.dot(CX, 45, 2.4, CLASH)
            csmooth(cv, r["error"], 62, fit_size(r["error"], 112, (10, 9, 8, 7), 0.17), LABEL, 0.17)
        else:
            draw_label(cv, s["branch"], L, 13, (110, 214, 255))
            if s["busy"]:
                rsmooth(cv, "...", R, 13, 7, LABEL2)
            elif r["fetched"] and r["upstream"]:
                rsmooth(cv, r["fetched"] + " AGO", R, 13, 7, GRAY1, 0.15)
            graph(cv, r, s["t"])
            if r["stash"]:
                count_label(cv, "STASH", r["stash"], L, 56, STASH)
            chips(cv, r)
    cv.rect(0, 0, X0, H, BLACK)                        # the side strips stay black
    cv.rect(X1 + 1, 0, W - X1 - 1, H, BLACK)
    return cv

# ---------------------------------------------------------------- previews, demo, checks
def sample(branch, ahead=0, behind=0, staged=0, edited=0, new=0, clash=0, stash=0, upstream="origin/main",
           fetched=7200):
    return {"branch": branch, "oid": "0" * 40, "upstream": upstream, "ahead": ahead, "behind": behind, "gone": False,
            "staged": staged, "edited": edited, "new": new, "clash": clash, "stash": stash, "fetched": fetched}

def sample_app(now, repos):
    a = App(now=lambda: now[0], run=None, options={"repos": ["D:/code/" + n for n in repos]}, persist=False, git="git")
    a.found = {"D:/code/" + n: v for n, v in repos.items()}
    return a

def previews():
    now = [1000.0]
    repos = {"web-shop": sample("feature/cart", ahead=3, behind=1, staged=2, edited=4, new=1, stash=1),
             "api-server": sample("main"), "notes": sample("main", ahead=2), "firmware": sample("fix/usb", edited=1, clash=2)}
    a = sample_app(now, repos)
    listing = a.snapshot()
    a.on_key("F13")
    detail = a.snapshot()
    a.on_key("F13")
    return [("1_graph.png", detail), ("2_list.png", listing), ("3_clean.png", a.snapshot())]

def demo():
    now = [1000.0]
    repos = {"web-shop": sample("feature/cart", edited=3, new=1), "api-server": sample("main"),
             "notes": sample("main", behind=2)}
    a = sample_app(now, repos)
    path = "D:/code/web-shop"
    steps = {2: dict(edited=1, staged=2, new=1), 4: dict(edited=1, staged=3, new=0), 6: dict(edited=0, staged=0, ahead=1),
             9: dict(edited=2, ahead=2), 11: dict(ahead=2, behind=1, edited=2), 13: dict(behind=1, edited=0, ahead=3)}
    frames = []
    for i in range(20):
        if i in steps:
            a.found = dict(a.found, **{path: dict(a.found[path], **steps[i])})
        if i in (2, 16, 18):
            a.on_key("F13")                            # list -> web-shop ... -> api-server, notes
        if i == 15:
            a.on_key("F14")                            # back to the list
        frames.append(a.snapshot())
        now[0] += 1
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("gitstatus sim: %s: got %r, want %r" % (name, got, want))
    text = "\n".join(["# branch.oid 1234567890abcdef", "# branch.head main", "# branch.upstream origin/main",
                      "# branch.ab +2 -5", "# stash 3", "1 M. N... 100644 100644 100644 a b one.txt",
                      "1 .M N... 100644 100644 100644 a b two words.txt", "1 MM N... 100644 100644 100644 a b c.txt",
                      "2 R. N... 100644 100644 100644 a b R100 new.txt\told.txt",
                      "u UU N... 100644 100644 100644 100644 a b c d clash.txt", "? fresh.txt", "! ignored.txt", ""])
    r = parse_status(text)
    check("branch", (r["branch"], r["ahead"], r["behind"], r["stash"], r["gone"]), ("main", 2, 5, 3, False))
    check("files", (r["staged"], r["edited"], r["new"], r["clash"]), (3, 2, 1, 1))
    r = parse_status("# branch.oid abcdef0123\r\n# branch.head (detached)\r\n")
    check("detached", r["branch"], "DETACHED abcdef0")
    check("upstream gone", parse_status("# branch.head x\n# branch.upstream origin/x\n")["gone"], True)
    cmd = git_command("git", "p", "status")
    check("no locks, no fsmonitor", cmd[1:4], ["--no-optional-locks", "-c", "core.fsmonitor=false"])
    env = git_env({"GIT_DIR": "elsewhere", "PATH": "x"})
    check("env", ("GIT_DIR" in env, env["GIT_OPTIONAL_LOCKS"], env["PATH"]), (False, "0", "x"))
    calls = []
    def run(c):
        calls.append(c[6:])
        if "fail" in c[5]:
            return 128, "", "fatal: not a git repository"
        return 0, ".git\n" if "rev-parse" in c else "# branch.head main\n", ""
    here = os.path.dirname(os.path.abspath(__file__))
    check("read", read_repo("git", here, run, 0)["branch"], "main")
    check("only reading commands", [c[0] for c in calls], ["status", "rev-parse"])
    check("no folder", read_repo("git", os.path.join(here, "nope-nope"), run, 0)["error"], "NO FOLDER")
    check("no git", read_repo(None, here, run, 0)["error"], "GIT NOT FOUND")
    def slow(c):
        raise subprocess.TimeoutExpired(c, 1)
    check("too slow", read_repo("git", here, slow, 0)["error"], "TOO SLOW")
    check("not a repo", read_repo("git", here, lambda c: (128, "", "fatal: not a git repository"), 0)["error"], "NOT A REPO")
    check("paths", repo_paths([' "C:\\a b" ', "", "C:\\a b", "x"]), ["C:\\a b", "x"])
    check("names", (folder_name("C:\\code\\my-app\\"), folder_name("/srv/x"), folder_name("C:\\")), ("my-app", "x", "C:\\"))
    check("ages", (age_text(None), age_text(120), age_text(7200), age_text(200000), age_text(10 ** 9)),
          ("", "2M", "2H", "2D", "99D+"))
    long = sample_app([0.0], {"r": sample("feature/a-very-long-branch-name-indeed", fetched=86400 * 45)}).snapshot()
    check("branch leaves room for the age", L + smooth_width(long["branch"][1], long["branch"][2], 0.17)
          < R - smooth_width("45D AGO", 7, 0.15) - 2, True)
    now = [50.0]
    shots = [App(now=lambda: 0.0, run=None, options={}, persist=False).snapshot()]
    a = sample_app(now, {"a": sample("main", ahead=99, behind=12, staged=1000, stash=2), "b": {"error": "NOT A REPO"},
                         "c": sample("x", upstream=""), "d": sample("main"), "\u7db2\u7ad9": sample("m", behind=2)})
    check("pages", [p[0] for p in a.pages()], ["list", "list"] + ["repo"] * 5)
    for _ in range(len(a.pages())):
        shots.append(a.snapshot())
        a.on_key("F13")
    check("wraps", a.page, 0)
    a.on_key("F14")
    check("back", (a.snapshot()["kind"], a.snapshot()["name"][:2]), ("repo", ["T", "REPO 5"]))
    one = sample_app(now, {"solo": sample("main", ahead=1)})
    check("one repo, no list", one.snapshot()["kind"], "repo")
    one.found = {}
    shots.append(one.snapshot())
    for s in shots:
        cv = render(s)
        side = any(cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                   for c in range(3))
        check("inside the safe area", side, False)
    check("chord-only keys", (set(KEYS) <= {0x7C, 0x7D, 0x7E, 0x7F}, QUIT_KEY), (True, False))
    if ok:
        print("gitstatus sim: ok")
    return ok
