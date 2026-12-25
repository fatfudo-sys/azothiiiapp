"""ROG AZOTH II Pull Requests to Review (待審 PR).

The pull requests waiting for your review, as order tickets on a kitchen rail: one ticket each, coloured by how
long ago it was opened, with the newest titles written on the chalkboard below, and how many of your own are open.
Keys (only these are swallowed, normal typing is untouched):
  INS next ticket   INS+LEFT previous   INS+ENTER check now   INS+ESC quit   (spares: F13, F14, F15)
Data: the GitHub search API (api.github.com/search/issues) with a token of your own, entered on the store page.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar, re, unicodedata, urllib.error, urllib.parse, urllib.request
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15", "INS+BACKSPACE": None, "INS+1": None, "INS+2": None,
            "INS+3": None, "INS+RIGHT": "F13", "INS+UP": None, "INS+DOWN": None}
DEFAULTS = {"token": "", "direct": False, "drafts": False, "mine": True, "private": False, "every": 5, "sound": False}
API = "https://api.github.com/search/issues?"
SHOWN, SLOTS, CYCLE_S, HOLD_S, ARRIVE_S = 10, 6, 8, 30, 10
AUTH_WAIT, RETRY_S, AGAIN_S, OLD_S = 1800, 90, 30, 2700
LIMIT_BYTES = 1_500_000

# ---------------------------------------------------------------- GitHub
class ApiError(Exception):
    """A failure in a few fixed words; `wait` = seconds GitHub asks for."""
    def __init__(self, words, wait=0):
        super().__init__(words)
        self.wait = wait

class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect must not carry the token somewhere else: it is treated as an error."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def clean_token(t):
    t = str(t if isinstance(t, str) else "").strip()
    return t if re.match(r"^[A-Za-z0-9_]{20,255}$", t) else ""

def queries(opt):
    """(search for what waits for you, search for your own open ones or "")."""
    who = "user-review-requested" if opt.get("direct") else "review-requested"
    q = "is:open is:pr archived:false %s:@me" % who
    if not opt.get("drafts"):
        q += " draft:false"
    return q, "is:open is:pr archived:false author:@me" if opt.get("mine", True) else ""

def url_of(q, n):
    return API + urllib.parse.urlencode({"q": q, "sort": "created", "order": "desc", "per_page": n})

def error_of(code, headers, now):
    """What an HTTP error status means."""
    def head(name):
        try:
            return float((headers or {}).get(name))
        except (TypeError, ValueError):
            return None
    if code == 401:
        return ApiError("TOKEN REFUSED", AUTH_WAIT)
    if code in (403, 429):
        after, left, reset = head("Retry-After"), head("X-RateLimit-Remaining"), head("X-RateLimit-Reset")
        if code == 429 or after or left == 0:
            wait = after or (reset - now if reset else 0)
            return ApiError("RATE LIMITED", min(3600, max(60, wait)))
        return ApiError("NOT ALLOWED", AUTH_WAIT)
    if code == 422:
        return ApiError("SEARCH REFUSED", AUTH_WAIT)
    return ApiError("GITHUB %d" % code)

def github_get(url, token):
    req = urllib.request.Request(url, headers={"User-Agent": "azoth-prwatch", "Accept": "application/vnd.github+json",
                                               "Authorization": "Bearer " + token, "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=15) as r:
            data, end = b"", time.monotonic() + 25
            while len(data) <= LIMIT_BYTES:
                piece = r.read1(65536)
                if not piece:
                    break
                data += piece
                if time.monotonic() > end:
                    raise ApiError("TOO SLOW")
        if len(data) > LIMIT_BYTES:
            raise ApiError("ANSWER TOO LARGE")
        return json.loads(data.decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise error_of(e.code, e.headers, time.time())
    except ApiError:
        raise
    except ValueError:
        raise ApiError("BAD ANSWER")
    except Exception:
        raise ApiError("NO CONNECTION")

def iso_time(s):
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)Z", str(s))
    return calendar.timegm(tuple(int(x) for x in m.groups()) + (0, 0, 0)) if m else 0

def text_of(v, n):
    return " ".join("".join(c if c >= " " else " " for c in v).split())[:n] if isinstance(v, str) else ""

def parse(j):
    """A search answer -> (total, pull requests newest first). ValueError when it is not a search answer."""
    if not isinstance(j, dict) or type(j.get("total_count")) is not int or not isinstance(j.get("items"), list):
        raise ValueError("not a search answer")
    out = []
    for it in j["items"][:SHOWN]:
        if not isinstance(it, dict) or type(it.get("number")) is not int:
            continue
        user = it.get("user") if isinstance(it.get("user"), dict) else {}
        repo = text_of(it.get("repository_url"), 300).rstrip("/").split("/")
        out.append(dict(num=it["number"], title=text_of(it.get("title"), 160) or "(no title)",
                        repo=repo[-1] if repo else "", author=text_of(user.get("login"), 40),
                        at=iso_time(it.get("created_at"))))
    if not out and (j["total_count"] > 0 or j.get("incomplete_results") is True):
        raise ValueError("an empty answer that does not mean none")            # never a false ALL CLEAR
    out.sort(key=lambda p: -p["at"])
    return max(0, j["total_count"]), out

def fetch_all(opt, token, get=github_get):
    q, mine = queries(opt)
    try:
        total, items = parse(get(url_of(q, SHOWN), token))
        own = parse(get(url_of(mine, 1), token))[0] if mine else None
    except ValueError:
        raise ApiError("BAD ANSWER")
    return dict(total=total, items=items, mine=own)

def age_text(sec):
    sec = max(0, int(sec))
    if sec < 3600:
        return "%dM" % (sec // 60)
    if sec < 86400:
        return "%dH" % (sec // 3600)
    days = sec // 86400                                       # three characters fit on a ticket
    return "%dD" % days if days < 100 else "%dW" % (days // 7) if days < 700 else "%dY" % min(99, days // 365)

# ---------------------------------------------------------------- titles: the kit typeface, or a Windows font for CJK
def needs_font(s):
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s))

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s).upper().replace("[", "(").replace("]", ")")
    return " ".join("".join(ch for ch in s if ch in GLYPHS).split())

def utf16_len(s):
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI and read back as rows of coverage digits 0-f (as in Next Meeting)."""
    WB, HB = 256, 24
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
    def width(self, s):
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx

def trim(s, width, size, weight=0.15):
    if smooth_width(s, size, weight) <= width:
        return s
    while s and smooth_width(s + "..", size, weight) > width:
        s = s[:-1]
    return s.rstrip() + ".."

def wrap_words(s, width, size, maxlines):
    words, lines, cur = s.split(), [], ""
    for i, w in enumerate(words):
        cand = (cur + " " + w).strip()
        if smooth_width(cand, size) <= width or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
            if len(lines) == maxlines - 1:
                cur = " ".join(words[i:])
                break
    lines.append(cur)
    return [trim(ln, width, size) for ln in lines[:maxlines]]

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None, options=None, text=None):
        self.now, self.mono, self.fetch = now, mono, fetch or fetch_all
        self.options = options or ((lambda: load_options(DEFAULTS)) if persist else (lambda: dict(DEFAULTS)))
        self.text, self.text_tried, self.cache = text, text is not None, {}
        self.lock, self.wake, self.stopping = threading.Lock(), threading.Event(), threading.Event()
        self.opt, self.key, self.data, self.err, self.at, self.next = dict(DEFAULTS), None, None, "", 0.0, 0.0
        self.tried, self.seen, self.arrived, self.new, self.looked = -1e9, None, -1e9, (), False
        self.sel, self.moved = 0, -1e9
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def stop(self):
        self.stopping.set()
        self.wake.set()
    def _run(self):
        while not self.stopping.is_set():
            try:
                self.tick()
            except Exception:
                self.err = "ERROR"
            self.wake.wait(2.0)
            self.wake.clear()
    def tick(self):
        opt = self.options()
        token = clean_token(opt.get("token"))
        key = (token, bool(opt.get("direct")), bool(opt.get("drafts")), bool(opt.get("mine", True)))
        with self.lock:
            self.opt, self.looked = opt, True
            if key != self.key:
                self.key, self.data, self.err, self.next, self.tried = key, None, "", 0.0, -1e9
                self.seen, self.arrived, self.sel = None, -1e9, 0
            if not token or self.now() < self.next:
                return
            self.tried = self.now()
        data, err, wait = None, "", 0
        try:
            data = self.fetch(opt, token)
        except ApiError as e:
            err, wait = str(e), e.wait
        every = opt.get("every")
        every = 60 * (every if type(every) in (int, float) and 1 <= every <= 120 else 5)
        with self.lock:
            now = self.now()
            if data is None:
                self.err, self.next = err, now + (wait or RETRY_S)
                return
            ids = {(p["repo"], p["num"]) for p in data["items"]}
            if self.data is None:                              # the newest first, then each in turn
                self.sel, self.moved = 0, self.mono() - (HOLD_S - CYCLE_S)
            if self.seen is not None:
                fresh = [i for i, p in enumerate(data["items"]) if (p["repo"], p["num"]) not in self.seen]
                before = (self.data or {}).get("total", 0)     # with all of them listed, an unseen one is new
                if fresh and (data["total"] > before or max(data["total"], before) <= SHOWN):
                    self.arrived, self.new, self.sel = now, tuple(fresh), fresh[0]
                    self.moved = self.mono()
                    if opt.get("sound"):
                        beep((1568, 80), (2093, 200))
            self.seen = (self.seen or set()) | ids
            self.data, self.err, self.at, self.next = data, "", now, now + every
    def count(self):
        with self.lock:
            return min(SHOWN, len(self.data["items"])) if self.data else 0
    def on_key(self, key):
        n = self.count()
        if key in ("F13", "F14") and n:
            self.sel = (self.shown_sel() + (1 if key == "F13" else -1)) % n
            self.moved = self.mono()
        elif key == "F15":
            with self.lock:
                if self.now() - self.tried >= AGAIN_S and not self.err == "RATE LIMITED":
                    self.next = 0.0
            self.wake.set()
    def shown_sel(self):
        """The ticket on the chalkboard: the chosen one for a while after a key, then each in turn, newest first."""
        n = self.count()
        if not n:
            return 0
        idle = self.mono() - self.moved - HOLD_S
        return self.sel % n if idle < 0 else (self.sel + 1 + int(idle // CYCLE_S)) % n
    def title_lines(self, title):
        """("S", lines) in the kit typeface or ("R", rasters) through a Windows font; at most two lines."""
        if title in self.cache:
            return self.cache[title]
        out = None
        if needs_font(title):
            if not self.text_tried:
                self.text_tried = True
                try:
                    self.text = GdiText()
                except Exception:
                    self.text = None
            if self.text is not None:
                try:
                    lines, cur = [], ""
                    for ch in title:
                        if cur and self.text.width(cur + ch) > R - L and len(lines) < 1:
                            lines.append(cur)
                            cur = ""
                        cur += ch
                    while len(cur) > 1 and self.text.width(cur) > R - L:
                        cur = cur[:-2] + "\u2026"
                    out = ("R", tuple(self.text.raster(x) for x in lines + [cur]))
                except Exception:
                    self.text = None
        if out is None:
            a = ascii_only(title) or "?"
            size = 9 if smooth_width(a, 9) <= R - L else 8
            out = ("S", tuple(wrap_words(a, R - L, size, 2)), size)
        if len(self.cache) > 100:
            self.cache.clear()
        self.cache[title] = out
        return out
    def snapshot(self):
        with self.lock:
            now, opt = self.now(), self.opt
            data, err, at, arrived, new = self.data, self.err, self.at, self.arrived, self.new
            has_token, looked = bool(self.key and self.key[0]), self.looked
        s = dict(state="ok", t=int(now), total=0, mine=None, err=err, old=False, ages=(), sel=0, card=None, arrive=-1, new=())
        if not has_token:
            s.update(state="setup" if looked else "loading", t=0)
            if looked and str(opt.get("token") or "").strip():
                s["err"] = "TOKEN LOOKS WRONG"
            return s
        if data is None:
            s.update(state="error" if err else "loading")
            if err:
                s["t"] = 0
            return s
        items = data["items"]
        s.update(total=data["total"], mine=data["mine"], old=now - at > OLD_S,
                 ages=tuple((age_text(now - p["at"]), int(max(0, now - p["at"]) // 86400)) if p["at"] else ("?", 0)
                            for p in items[:SHOWN]))
        if items:
            i = self.shown_sel()
            p, private = items[i], bool(opt.get("private"))
            room = R - L - 4 - smooth_width("#%d" % p["num"], 7, 0.16)
            s.update(sel=i, card=dict(
                where="PRIVATE" if private else trim(ascii_only(p["repo"]) or "REPO", room, 7, 0.16),
                num="#%d" % p["num"], who="" if private else ascii_only(p["author"]),
                age=age_text(now - p["at"]) if p["at"] else "?",
                title=("S", ("TITLE HIDDEN",), 9) if private else self.title_lines(p["title"])))
        if now - arrived < ARRIVE_S:
            s.update(arrive=int(now - arrived), new=new)
        return s

# ---------------------------------------------------------------- drawing: a chalkboard and a ticket rail
BOARD, CHALK, CHALK2 = (24, 48, 38), (234, 240, 228), (142, 170, 150)
YELLOW, INK = (250, 214, 100), (48, 34, 26)

def board(cv):
    cv.rect(X0, 0, VIZ_W, H, BOARD)
    for i in range(70):                                        # chalk dust
        cv.blend(X0 + int(viz_rand(i, 11) * 119), int(viz_rand(i, 12) * 86), CHALK, 0.10 + 0.12 * viz_rand(i, 13))

def rail(cv, y=15):
    cv.rect(X0, y, VIZ_W, 3, (168, 176, 190))
    cv.rect(X0, y, VIZ_W, 1, (224, 230, 240))
    cv.rect(X0, y + 3, VIZ_W, 1, (60, 68, 80))

def ticket(cv, x, y, h, sway, color, label, chosen):
    """One order ticket hanging from the rail, its lower end swinging, with a torn edge."""
    w = 16
    pts = [(x, y), (x + w, y), (x + w + sway, y + h)]
    for k in range(1, 5):
        pts.append((x + w - k * 4 + sway, y + h - (2.5 if k % 2 else 0)))
    viz_poly(cv, [(px + 1.5, py + 1.5) for px, py in pts], (10, 22, 18), 0.7)
    viz_poly(cv, pts, color)
    cv.rect(x + 5, y - 4, 6, 6, (70, 76, 90))
    cv.rect(x + 6, y - 3, 4, 1, (180, 188, 200))
    off = int(round(sway * 0.5))
    csmooth(cv, label, y + 5, fit_size(label, 15, (8, 7)), INK, 0.17, x + 8 + off)
    for k in range(2 if h < 26 else 3):
        cv.rect(x + 3 + off, y + 16 + k * 3, 10 - k * 3, 1, viz_mix(color, INK, 0.5))
    if chosen:
        cv.polyline([(x + 4 + off, y + h + 3), (x + 8 + off, y + h + 1), (x + 12 + off, y + h + 3)], 1.6, YELLOW)

def age_color(days):
    return (240, 232, 204) if days < 1 else (250, 198, 74) if days < 3 else (244, 122, 92)

def bell(cv, x, y, swing):
    cv.dot(x + swing, y + 4, 4.0, YELLOW)
    cv.rect(int(x + swing) - 4, y + 4, 9, 4, YELLOW)
    cv.rect(int(x + swing) - 6, y + 8, 13, 2, YELLOW)
    cv.dot(x - swing, y + 11, 1.6, YELLOW)

def rail_view(cv, s):
    board(cv)
    t, total = s["t"], s["total"]
    draw_smooth(cv, "REVIEW", L, 3, 8, CHALK, 0.17)
    x = L + smooth_width("REVIEW", 8, 0.17) + 5
    draw_smooth(cv, str(min(total, 999)), x, 1, 12, YELLOW, 0.18)
    if s["arrive"] >= 0:
        bell(cv, 128, 1, (-2, 2)[s["arrive"] % 2] if s["arrive"] < 6 else 0)
        rsmooth(cv, "NEW!", 118, 3, 8, YELLOW, 0.18)
    elif s["err"] or s["old"]:
        word = s["err"] or "OLD"
        if smooth_width(word, 7, 0.16) > 56:
            word = {"NO CONNECTION": "NO LINK", "TOKEN REFUSED": "TOKEN?", "RATE LIMITED": "LIMITED"}.get(word, "ERROR")
        rsmooth(cv, word, R, 3, 7, (244, 150, 92), 0.16)
    elif s["mine"] is not None:
        mine = "MINE %s" % (s["mine"] if s["mine"] < 100 else "99+")
        rsmooth(cv, mine, R, 3, 8 if x + smooth_width(str(min(total, 999)), 12, 0.18) + 4
                <= R - smooth_width(mine, 8, 0.16) else 7, CHALK2, 0.16)
    rail(cv)
    n = len(s["ages"])
    more = total - (SLOTS - 1) if total > SLOTS else 0
    visible = min(n, SLOTS - 1 if more else SLOTS)             # GitHub may list fewer than it counts
    first = max(0, min(s["sel"] - visible + 1, n - visible))
    for k in range(visible):
        i = first + k
        label, days = s["ages"][i]
        chosen = i == s["sel"]
        x = 24 + k * 19
        if i in s["new"] and 0 <= s["arrive"] < 4:              # a new ticket slides in along the rail
            x -= (3 - s["arrive"]) * 15                        # from the left, where the newest hang
        sway = math.sin(t * 1.9 + i * 1.7) * 1.4
        ticket(cv, x, 19, 27 if chosen else 22, sway, age_color(days), label, chosen)
    if more:
        cv.rframe(118, 20, 20, 20, 3, CHALK2, 1.0)
        csmooth(cv, "+%d" % min(more, 99), 27, fit_size("+%d" % min(more, 99), 16, (8, 7)), CHALK, 0.17, 128)
    c = s["card"]
    cv.rect(X0 + 2, 51, VIZ_W - 4, 1, (70, 100, 84))
    draw_smooth(cv, c["where"], L, 54, 7, YELLOW, 0.16)
    rsmooth(cv, c["num"], R, 54, 7, YELLOW, 0.16)
    title = c["title"]
    if title[0] == "S":
        lines, size = title[1], title[2]
        for i, ln in enumerate(lines):
            draw_smooth(cv, ln, L, (64 if len(lines) == 1 else 63) + i * (size + 3), size, CHALK, 0.16)
    else:
        for i, rows in enumerate(title[1]):
            for dy, row in enumerate(rows):
                for dx, ch in enumerate(row[:R - L]):
                    if ch != "0":
                        cv.blend(L + dx, 62 + i * 12 + dy, CHALK, int(ch, 16) / 15.0)
    if title[0] == "S" and len(title[1]) == 1:
        foot = ("BY %s  " % c["who"] if c["who"] else "") + (c["age"] + " AGO" if c["age"] != "?" else "")
        draw_smooth(cv, trim(foot, R - L, 7), L, 77, 7, CHALK2, 0.15)

def empty_view(cv, s):
    board(cv)
    rail(cv)
    t = s["t"]
    for x in (34, 62, 90, 118):
        cv.rect(x, 11, 6, 7, (70, 76, 90))
    bell(cv, 80, 22, 0)
    csmooth(cv, "ALL CLEAR", 42, 13, CHALK, 0.17)
    csmooth(cv, "NOTHING TO REVIEW", 61, 8, CHALK2, 0.16)
    if s["mine"] is not None:
        csmooth(cv, "%d OF YOURS OPEN" % min(s["mine"], 999), 74, 7, YELLOW, 0.16)
    for i, (x, y) in enumerate(((40, 30), (120, 28), (55, 34), (108, 36))):      # chalk sparkles
        r = 2.0 + 1.5 * math.sin(t * 1.3 + i * 2.1)
        cv.polyline([(x - r, y), (x + r, y)], 1.0, CHALK)
        cv.polyline([(x, y - r), (x, y + r)], 1.0, CHALK)

def notice(cv, s, title, lines, color):
    board(cv)
    rail(cv)
    for k in range(3):
        ticket(cv, 46 + k * 26, 19, 21, math.sin(s["t"] * 1.9 + k * 2), (150, 170, 150), "?", False)
    csmooth(cv, title, 47, fit_size(title, R - L, (11, 10, 9, 8, 7), 0.17), color, 0.17)
    for i, ln in enumerate(lines):
        csmooth(cv, ln, 63 + i * 11, fit_size(ln, R - L, (8, 7)), CHALK2, 0.15)

def render(s):
    cv = Canvas()
    state = s["state"]
    if state == "setup":
        notice(cv, s, s["err"] or "ADD YOUR TOKEN", ["GITHUB TOKEN GOES IN", "THE STORE SETTINGS"], YELLOW)
    elif state == "loading":
        notice(cv, s, "LOADING" + "." * (s["t"] % 4), ["ASKING GITHUB"], CHALK)
    elif state == "error":
        hint = {"TOKEN REFUSED": "CHECK THE TOKEN", "NOT ALLOWED": "CHECK TOKEN RIGHTS"}.get(s["err"], "WILL TRY AGAIN")
        notice(cv, s, s["err"], [hint], (244, 150, 92))
    elif not s["card"]:
        empty_view(cv, s)
    else:
        rail_view(cv, s)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample screens (invented pull requests)
SAMPLE = (("web-shop", 482, "mira", "Fix cart total rounding", 2), ("api", 1210, "leo", "Add retry with backoff to uploads", 5),
          ("docs", 77, "june", "Update install guide for Windows", 26),
           ("mobile", 356, "arlo", "Dark mode for settings page", 50),
          ("api", 1187, "noor", "Cache user permissions per request", 80),
          ("infra", 93, "theo", "Speed up CI by caching modules", 130),
          ("web-shop", 455, "ivy", "Refactor checkout form validation", 200))
SAMPLE_NOW = 1_800_000_000

def sample_data(k=4, skip=0, mine=2):
    items = [dict(repo=r, num=n, author=a, title=t, at=SAMPLE_NOW - h * 3600) for r, n, a, t, h in SAMPLE[skip:skip + k]]
    return dict(total=k, items=items, mine=mine)

def sample_app(data, clock=None, **opt):
    clock = clock or {"t": SAMPLE_NOW}
    a = App(persist=False, now=lambda: clock["t"], mono=lambda: clock["t"], fetch=lambda o, t: data["v"],
            options=lambda: dict(DEFAULTS, token="ghp_" + "x" * 36, **opt))
    a.clock = clock
    return a

def previews():
    shots = []
    for name, data, sel in (("1_rail.png", sample_data(4, 1), 0), ("2_busy.png", sample_data(7), 3),
                            ("3_clear.png", sample_data(0), 0)):
        a = sample_app({"v": data})
        a.tick()
        a.sel, a.moved = sel, a.mono()
        shots.append((name, a.snapshot()))
    return shots

def demo():
    data = {"v": sample_data(3, 2)}
    a = sample_app(data)
    a.tick()
    a.sel, a.moved = 0, a.mono()
    out = []
    def shot(dt=0.5):
        out.append(dict(a.snapshot(), t=len(out) * 0.5))
        a.clock["t"] += dt
    for i in range(12):
        if i % 4 == 3:
            a.on_key("F13")
        shot()
    data["v"] = sample_data(5, 0)                              # two new ones arrive
    a.next = 0
    a.tick()
    for i in range(11):
        shot(1.0)
    data["v"] = sample_data(0)                                 # and at the end all are reviewed
    a.next = 0
    a.tick()
    for i in range(5):
        shot()
    return out

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL %s: got %r want %r" % (name, got, want))
    answer = {"total_count": 3, "incomplete_results": False, "items": [
        {"number": 5, "title": "Old one", "repository_url": "https://api.github.com/repos/o/alpha",
         "user": {"login": "a"}, "created_at": "2026-12-01T00:00:00Z"},
        {"number": 9, "title": "New\none", "repository_url": "https://api.github.com/repos/o/beta",
         "user": None, "created_at": "2026-12-03T00:00:00Z"}, {"bad": 1}]}
    total, items = parse(answer)
    check("parse", (total, [(p["repo"], p["num"], p["title"]) for p in items]),
          (3, [("beta", 9, "New one"), ("alpha", 5, "Old one")]))
    for bad in (None, {}, {"message": "Bad credentials"}, {"total_count": "1", "items": []}):
        try:
            parse(bad)
            check("bad answer", "accepted", bad)
        except ValueError:
            pass
    check("queries", queries(DEFAULTS), ("is:open is:pr archived:false review-requested:@me draft:false",
                                         "is:open is:pr archived:false author:@me"))
    check("direct", queries({"direct": True, "drafts": True, "mine": False}),
          ("is:open is:pr archived:false user-review-requested:@me", ""))
    urls = []
    def get(url, token):
        urls.append(url)
        return answer
    check("fetch", fetch_all(DEFAULTS, "t", get)["mine"], 3)
    check("only the GitHub search", all(u.startswith(API) for u in urls), True)
    check("token shape", (clean_token(" ghp_" + "a" * 36 + " "), clean_token("x y"), clean_token("a\r\nb" * 9)),
          ("ghp_" + "a" * 36, "", ""))
    check("401", str(error_of(401, {}, 0)), "TOKEN REFUSED")
    e = error_of(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1300"}, 1000)
    check("rate", (str(e), e.wait), ("RATE LIMITED", 300))
    check("403", str(error_of(403, {}, 0)), "NOT ALLOWED")
    check("no redirect", NoRedirect().redirect_request(None, None, 302, "", {}, "https://elsewhere"), None)
    check("ages", (age_text(120), age_text(7200), age_text(200000)), ("2M", "2H", "2D"))
    data = {"v": sample_data(3, 1)}
    a = sample_app(data)
    a.tick()
    s = a.snapshot()
    check("ok", (s["total"], s["sel"], s["arrive"], s["card"]["num"]), (3, 0, -1, "#1210"))
    check("token never in a snapshot", "ghp_" in repr(s), False)
    a.on_key("F14")
    check("previous wraps", a.snapshot()["sel"], 2)
    a.clock["t"] += HOLD_S + 1
    check("then turns", a.snapshot()["sel"], 0)
    data["v"] = sample_data(4, 0)
    a.next = 0
    a.tick()
    s = a.snapshot()
    check("arrival", (s["new"], s["arrive"], s["card"]["num"]), ((0,), 0, "#482"))
    swap = {"v": sample_data(3, 1)}
    b = sample_app(swap)
    b.tick()
    swap["v"], b.next = sample_data(3, 2), 0                   # one reviewed, another requested: same total
    b.tick()
    check("one in, one out", (b.snapshot()["arrive"], b.snapshot()["new"]), (0, (2,)))
    short = dict(sample_data(2), total=40)
    b = sample_app({"v": short})
    b.tick()
    render(b.snapshot())                                       # fewer listed than counted must still draw
    for bad in ({"total_count": 3, "items": []}, {"total_count": 0, "items": [], "incomplete_results": True}):
        try:
            parse(bad)
            check("no false all clear", "accepted", bad)
        except ValueError:
            pass
    check("long waits", (age_text(99 * 86400), age_text(400 * 86400), age_text(4000 * 86400)), ("99D", "57W", "10Y"))
    def boom(o, t):
        raise ApiError("RATE LIMITED", 600)
    a.fetch, a.next = boom, 0
    a.tick()
    s = a.snapshot()
    check("kept on error", (s["total"], s["err"], a.next - a.now()), (4, "RATE LIMITED", 600))
    a.on_key("F15")
    check("a limit is waited out", a.next > a.now(), True)
    p = sample_app({"v": sample_data(2)}, private=True)
    p.tick()
    s = p.snapshot()
    check("private", (s["card"]["where"], s["card"]["who"], s["card"]["title"][1]), ("PRIVATE", "", ("TITLE HIDDEN",)))
    empty = App(persist=False)
    check("loading", empty.snapshot()["state"], "loading")
    empty.tick()
    check("setup", empty.snapshot()["state"], "setup")
    class Font:
        def width(self, s): return len(s) * 11
        def raster(self, s): return ("f" * min(256, len(s) * 11),) * 15
    f = App(persist=False, text=Font())
    got = f.title_lines("\u4fee\u6b63\u8cfc\u7269\u8eca\u91d1\u984d" * 6)
    check("cjk title", (got[0], len(got[1]), all(len(r[0]) <= R - L for r in got[1])), ("R", 2, True))
    check("keys", sorted(KEYS), [0x7C, 0x7D, 0x7E])
    check("quit key", QUIT_KEY, False)
    shots = [s for _, s in previews()] + demo()
    base = empty.snapshot()
    shots += [dict(base, state="loading"), dict(base, state="error", err="TOKEN REFUSED"), dict(base, err="TOKEN LOOKS WRONG"),
              dict(previews()[1][1], card=dict(previews()[1][1]["card"], title=got), total=500, err="NO CONNECTION")]
    start = time.perf_counter()
    for s in shots:
        cv = render(s)
        check("safe area", any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)
                               for k in range(3)), False)
    check("fast", (time.perf_counter() - start) / len(shots) < 0.1, True)
    print("prwatch sim:", "ok" if ok else "FAILED")
    return ok
