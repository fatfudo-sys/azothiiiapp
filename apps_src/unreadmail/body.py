"""ROG AZOTH II Unread Mail (未讀郵件數).

How many unread messages wait in your own mailbox, drawn as an airmail envelope. It signs in over IMAP with TLS
and asks only for the number: STATUS (UNSEEN). No folder is opened, no message is read, fetched or marked.
Keys (only these are swallowed, normal typing is untouched):
  INS check now   INS+ENTER envelope / folder boxes   INS+ESC quit   (spares: F13 check, F14 view)
Data: your mail provider's IMAP server, with the account and app password you enter on the store page.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, imaplib, re, socket, ssl, unicodedata
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+ENTER": "F14", "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
DEFAULTS = {"host": "", "port": 993, "user": "", "password": "", "folders": ["INBOX"], "every": 5, "sound": False}
TIMEOUT, AUTH_WAIT, RETRY_S, AGAIN_S, ARRIVE_S, OLD_S = 15, 1800, 60, 60, 8, 2700
MAX_FOLDERS = 3

# ---------------------------------------------------------------- the mailbox
class MailError(Exception):
    """A failure in a few fixed words: never anything the server or the library said (it could echo the account)."""

def utf7_folder(name):
    """A folder name in IMAP's modified UTF-7 (RFC 3501), so that Chinese folder names work."""
    out, run = [], []
    def flush():
        if run:
            b = base64.b64encode("".join(run).encode("utf-16-be")).decode("ascii").rstrip("=")
            out.append("&" + b.replace("/", ",") + "-")
            del run[:]
    for ch in name:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            run.append(ch)
    flush()
    return "".join(out)

def quoted(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'

def plain(v, n=200):
    """An option as one line of text: control characters (a line break would end an IMAP command) are dropped."""
    return "".join(c for c in str(v if isinstance(v, str) else "") if ord(c) >= 32 and ord(c) != 127).strip()[:n]

def account(opt):
    """The usable settings, or None while something is missing."""
    host = plain(opt.get("host")).lower()
    host = re.sub(r"^[a-z]+://", "", host).split("/")[0].split(":")[0]
    user, password = plain(opt.get("user")), plain(opt.get("password"), 500)
    port = opt.get("port")
    port = int(port) if type(port) in (int, float) and 0 < port < 65536 else 993
    folders = []
    for f in opt.get("folders") if isinstance(opt.get("folders"), list) else []:
        f = plain(f, 100)
        if f and f not in folders:
            folders.append(f)
    if not (re.match(r"^[a-z0-9.\-]+$", host) and user and password):
        return None
    return (host, port, user, password, tuple(folders[:MAX_FOLDERS]) or ("INBOX",))

def unseen(data):
    """The number in a STATUS answer, e.g. [b'"INBOX" (UNSEEN 3)']."""
    flat = []
    for x in data or []:
        flat += list(x) if isinstance(x, tuple) else [x]
    m = re.search(rb"UNSEEN\s+(\d+)", b" ".join(x for x in flat if isinstance(x, bytes)), re.I)
    return int(m.group(1)) if m else None

def fetch_counts(acct, factory=imaplib.IMAP4_SSL):
    """((folder, unread or None), ...). Only LOGIN, STATUS (UNSEEN) and LOGOUT: nothing is opened or changed."""
    host, port, user, password, folders = acct
    try:
        password.encode("ascii")
        user.encode("ascii")
    except UnicodeEncodeError:
        raise MailError("PLAIN LETTERS ONLY")
    box = None
    try:
        box = factory(host, port, ssl_context=ssl.create_default_context(), timeout=TIMEOUT)
        try:
            box.login(quoted(user), password)
        except imaplib.IMAP4.abort:
            raise
        except imaplib.IMAP4.error as e:
            words = str(e).lower()
            if "application-specific" in words or "app password" in words or "app-specific" in words:
                raise MailError("NEEDS APP PASSWORD")
            raise MailError("SIGN-IN FAILED")
        out = []
        for f in folders:
            try:
                typ, data = box.status(quoted(utf7_folder(f)), "(UNSEEN)")
            except imaplib.IMAP4.abort:
                raise
            except imaplib.IMAP4.error:
                typ, data = "NO", []
            out.append((f, unseen(data) if typ == "OK" else None))
        if all(n is None for _, n in out):
            raise MailError("NO SUCH FOLDER")
        return tuple(out)
    except MailError:
        raise
    except ssl.SSLCertVerificationError:
        raise MailError("BAD CERTIFICATE")
    except ssl.SSLError:
        raise MailError("TLS FAILED")
    except socket.gaierror:
        raise MailError("SERVER NOT FOUND")
    except (OSError, imaplib.IMAP4.error):
        raise MailError("NO CONNECTION")
    except Exception:
        raise MailError("ERROR")
    finally:
        if box is not None:
            try:
                box.logout()
            except Exception:
                pass

AUTH_ERRORS = ("SIGN-IN FAILED", "NEEDS APP PASSWORD", "PLAIN LETTERS ONLY")

# ---------------------------------------------------------------- folder names in Chinese: Windows fonts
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
    """The folder name in the kit typeface, or "" when it has letters only a Windows font can show."""
    n = unicodedata.normalize("NFKD", s).upper()
    if any(ord(c) > 0x24F and c.isalnum() for c in n):
        return ""
    return "".join(c for c in n if c in GLYPHS).strip()

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, now=time.time, fetch=None, options=None, text=None):
        self.now, self.fetch = now, fetch or fetch_counts
        self.options = options or ((lambda: load_options(DEFAULTS)) if persist else (lambda: dict(DEFAULTS)))
        self.persist, self.text, self.text_tried, self.rasters = persist, text, text is not None, {}
        self.lock, self.wake, self.stopping = threading.Lock(), threading.Event(), threading.Event()
        self.acct, self.counts, self.err, self.at, self.next, self.tried = None, None, "", 0.0, 0.0, -1e9
        self.arrived, self.looked, self.busy = -1e9, False, False
        self.boxes = bool((load_settings({"boxes": False}) if persist else {"boxes": False})["boxes"])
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
        acct = account(opt)
        with self.lock:
            self.looked = True
            if acct != self.acct:
                self.acct, self.counts, self.err, self.next, self.tried = acct, None, "", 0.0, -1e9
                self.arrived = -1e9
            if acct is None or self.now() < self.next:
                return
            self.tried, self.busy = self.now(), True
        counts, err = None, ""
        try:
            counts = self.fetch(acct)
        except MailError as e:
            err = str(e)
        every = opt.get("every")
        every = 60 * (every if type(every) in (int, float) and 1 <= every <= 120 else 5)
        with self.lock:
            now = self.now()
            self.busy = False
            if counts is not None:
                before = dict(self.counts or ())                # only folders answered both times are compared
                both = [(n, before[f]) for f, n in counts if n is not None and before.get(f) is not None]
                if sum(n for n, _ in both) > sum(m for _, m in both):
                    self.arrived = now
                    if opt.get("sound"):
                        beep((988, 90), (1319, 160))
                self.counts, self.err, self.at, self.next = counts, "", now, now + every
            else:
                self.err = err
                self.next = now + (AUTH_WAIT if err in AUTH_ERRORS else max(RETRY_S, min(every, 300)))
    def on_key(self, key):
        if key == "F13":
            with self.lock:
                wait = AGAIN_S if self.counts is not None or self.err in AUTH_ERRORS else 10
                if self.now() - self.tried >= wait:
                    self.next = 0.0                            # never a hammering of the sign-in
            self.wake.set()
        elif key == "F14":
            self.boxes = not self.boxes
            if self.persist:
                save_settings({"boxes": self.boxes})
    def name_of(self, folder):
        """("S", capitals) for the kit typeface, or ("R", rows) through a Windows font."""
        s = kit_name(folder)
        if s:
            return ("S", s)
        if folder not in self.rasters:
            if not self.text_tried:
                self.text_tried = True
                try:
                    self.text = GdiText()
                except Exception:
                    self.text = None
            try:
                self.rasters[folder] = ("R", self.text.raster(folder[:12]))
            except Exception:
                self.rasters[folder] = ("S", "FOLDER")
        return self.rasters[folder]
    def snapshot(self):
        with self.lock:
            now = self.now()
            s = dict(t=int(now), boxes=self.boxes, err=self.err, state="ok", total=0, folders=(), when="", old=False,
                     arrive=-1)
            if self.acct is None:
                s["state"] = "setup" if self.looked else "loading"
                return dict(s, t=0)
            if self.counts is None:
                s["state"] = "error" if self.err else "loading"
                return dict(s, t=0 if self.err else s["t"])
            counts, at, arrived = self.counts, self.at, self.arrived
        s.update(total=total(counts), folders=tuple((self.name_of(f), n) for f, n in counts),
                 when=time.strftime("%H:%M", time.localtime(at)), old=now - at > OLD_S)
        if now - arrived < ARRIVE_S:
            s["arrive"] = int(now - arrived)
        return s

def total(counts):
    return sum(n for _, n in counts if n is not None)

# ---------------------------------------------------------------- drawing: an airmail envelope
PAPER, PAPER_HI, CREAM, FADED = (84, 62, 44), (98, 74, 52), (244, 232, 206), (190, 168, 136)
AIR = ((176, 52, 46), (190, 178, 152), (46, 84, 160), (190, 178, 152))

def airmail(cv, shift):
    """The envelope: paper, and the slanted red and blue border creeping slowly round it."""
    cv.rect(X0, 0, VIZ_W, H, PAPER)
    px = cv.px
    cols = [bytes((c[2], c[1], c[0])) for c in AIR]
    for y in range(H):
        edge_row = y < 5 or y >= H - 5
        for x in (range(X0, X1 + 1) if edge_row else list(range(X0, X0 + 5)) + list(range(X1 - 4, X1 + 1))):
            i = (y * W + x) * 3
            px[i:i + 3] = cols[((x + y + shift) // 6) % 4]
    cv.rect(X0 + 5, 5, VIZ_W - 10, 1, (60, 42, 30))

def stamp(cv, x, y):
    """A perforated stamp with a small sunrise."""
    cv.rect(x, y, 29, 33, CREAM)
    for i in range(x + 2, x + 29, 5):
        cv.dot(i + 0.5, y, 1.8, PAPER)
        cv.dot(i + 0.5, y + 33, 1.8, PAPER)
    for j in range(y + 3, y + 33, 5):
        cv.dot(x, j + 0.5, 1.8, PAPER)
        cv.dot(x + 29, j + 0.5, 1.8, PAPER)
    viz_vgrad(cv, ((90, 150, 200), (240, 170, 120)), y + 4, 25, x + 4, 21)
    cv.dot(x + 14.5, y + 19, 5.0, (255, 214, 90))
    viz_poly(cv, [(x + 4, y + 29), (x + 4, y + 23), (x + 11, y + 18), (x + 19, y + 26), (x + 25, y + 21), (x + 25, y + 29)],
             (52, 96, 92))

def postmark(cv, cx, cy, text, t):
    ink = (232, 214, 180)
    cv.ring(cx, cy, 14.0, 1.2, ink, a=0.85)
    cv.ring(cx, cy, 10.5, 0.8, ink, a=0.55)
    for k in range(3):
        pts = [(cx + 14 + i * 3, cy - 6 + k * 6 + math.sin((i + k + t) * 1.5) * 1.5) for i in range(8)]
        cv.polyline(pts, 1.0, ink, 0.55)
    w = smooth_width(text, 7, 0.17)
    cv.rect(int(cx - w / 2) - 1, int(cy) - 5, w + 2, 10, PAPER)
    csmooth(cv, text, int(cy) - 4, 7, CREAM, 0.17, int(cx))

def mini_envelope(cv, x, y, w=17, h=11, col=CREAM):
    x, y = int(x), int(y)
    cv.rrect(x, y, w, h, 1.5, col)
    cv.polyline([(x + 1, y + 1), (x + w / 2.0, y + h * 0.62), (x + w - 1, y + 1)], 1.0, (150, 60, 50))

def put_name(cv, name, x, y, color, width):
    if name[0] == "S":
        s = name[1]
        while s and smooth_width(s, 7, 0.16) > width:
            s = s[:-1]
        draw_smooth(cv, s, x, y, 7, color, 0.16)
    else:
        for dy, row in enumerate(name[1]):
            for dx, ch in enumerate(row[:width]):
                if ch != "0" and y - 3 + dy < H:
                    cv.blend(x + dx, y - 3 + dy, color, int(ch, 16) / 15.0)

def message(cv, s, title, sub, color):
    airmail(cv, s["t"] * 2)
    stamp(cv, 102, 11)
    mini_envelope(cv, 32, 15, 46, 28, CREAM)
    csmooth(cv, title, 51, fit_size(title, 103, (10, 9, 8, 7), 0.17), color, 0.17)
    csmooth(cv, sub, 66, fit_size(sub, 103, (8, 7)), CREAM, 0.15)

def count_view(cv, s):
    airmail(cv, s["t"] * 2)
    stamp(cv, 103, 11)
    postmark(cv, 88.0, 42.0, s["when"], s["t"])
    n = s["total"]
    if n == 0:                                                 # nothing waiting: the flap is shut with a wax seal
        cv.polyline([(29, 14), (52, 34), (75, 14)], 1.6, FADED)
        cv.rframe(29, 13, 47, 33, 2, FADED, 1.4)
        cv.dot(52, 33, 8.5, (170, 44, 38))
        cv.polyline([(48, 33), (51, 36), (57, 29)], 2.0, (255, 218, 200))
        draw_smooth(cv, "ALL READ", 29, 54, 11, CREAM, 0.17)
    else:
        text = str(n) if n < 1000 else "999+"
        size = fit_size(text, 43, (36, 30, 24, 18, 16, 14), 0.18)      # it ends before the postmark
        bounce = 2 if s["arrive"] >= 0 and s["arrive"] % 2 == 0 else 0
        draw_smooth(cv, text, 29, 12 + (36 - size) // 2 - bounce, size, CREAM, 0.18)
        draw_smooth(cv, "NEW MAIL!" if s["arrive"] >= 0 else "UNREAD", 29, 54, 11 if s["arrive"] < 0 else 10,
                    (255, 214, 90) if s["arrive"] >= 0 else CREAM, 0.17)
    if s["err"] or s["old"]:
        label = s["err"] or "OLD"
        size = fit_size(label, 103, (7,))
        cv.rrect(27, 68, smooth_width(label, size, 0.17) + 8, 12, 4, (150, 66, 20))
        draw_smooth(cv, label, 31, 70, size, CREAM, 0.17)
    elif len(s["folders"]) == 1:
        put_name(cv, s["folders"][0][0], 29, 71, FADED, 100)
    else:
        x = 29
        for name, c in s["folders"]:                          # one dot and number for each folder
            txt = "--" if c is None else str(min(999, c))
            cv.dot(x + 2.5, 74.5, 2.4, (255, 214, 90) if c else FADED)
            draw_smooth(cv, txt, x + 8, 71, 7, CREAM, 0.17)
            x += 14 + smooth_width(txt, 7, 0.17) + 6
    if 0 <= s["arrive"] <= 3:                                  # a letter rises up the right side into the stamp
        k = s["arrive"] / 3.0
        x, y = 112 - 8 * k, 70 - 52 * k
        if k < 1:
            for i in range(3):
                cv.polyline([(x + 5 + i * 7, y + 18), (x + 5 + i * 7, y + 24 + (i % 2) * 4)], 1.0, CREAM, 0.7)
        mini_envelope(cv, x, y, 24, 15)

def boxes_view(cv, s):
    """The sorting room: one pigeonhole per folder, its letters stacked inside."""
    cv.rect(X0, 0, VIZ_W, H, (52, 34, 22))
    n = max(1, len(s["folders"]))
    w = (VIZ_W - 4 - (n - 1) * 3) // n
    for i, (name, c) in enumerate(s["folders"]):
        x = X0 + 2 + i * (w + 3)
        cv.rrect(x, 3, w, 62, 4, (24, 15, 10))
        cv.rect(x, 65, w, 3, (150, 108, 68))
        for k in range(min(8, c or 0)):
            tilt = int(viz_rand(k, i + 1) * 5) - 2
            mini_envelope(cv, x + (w - 27) // 2 + tilt, 55 - k * 5, 27, 10, viz_mix(CREAM, (170, 150, 120), (k % 3) / 3.0))
        txt = "--" if c is None else str(min(999, c))
        cv.rrect(x + w // 2 - 13, 6, 26, 14, 7, (176, 52, 46) if c else (70, 52, 38))
        csmooth(cv, txt, 9, 8, CREAM, 0.17, x + w // 2)
        if name[0] == "S":
            label = name[1]
            while label and smooth_width(label, 7, 0.16) > w - 3:       # a gap to the next name
                label = label[:-1]
            csmooth(cv, label, 74, 7, CREAM, 0.16, x + w // 2)
        else:
            width = min(w, len(name[1][0]) if name[1] else 0)
            put_name(cv, name, x + (w - width) // 2, 74, CREAM, w)

def render(s):
    cv = Canvas()
    if s["state"] == "setup":
        message(cv, s, "SET UP MAIL", "IN STORE SETTINGS", (255, 214, 90))
    elif s["state"] == "loading":
        message(cv, s, "CHECKING" + "." * (s["t"] % 4), "SIGNING IN SAFELY", CREAM)
    elif s["state"] == "error":
        message(cv, s, s["err"], "CHECK THE SETTINGS" if s["err"] in AUTH_ERRORS + ("NO SUCH FOLDER",) else "WILL TRY AGAIN",
                (255, 190, 120))
    elif s["boxes"]:
        boxes_view(cv, s)
    else:
        count_view(cv, s)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample screens
def sample(total_n=7, boxes=False, t=0, arrive=-1, state="ok", err=""):
    """An invented mailbox for the screenshots and the animation."""
    folders = ((("S", "INBOX"), total_n), (("S", "WORK"), 2), (("S", "BILLS"), 1)) if boxes else ((("S", "INBOX"), total_n),)
    return dict(state=state, t=t, boxes=boxes, err=err, total=total_n, folders=folders, when="14:05", old=False, arrive=arrive)

def previews():
    return [("1_unread.png", sample(7, t=1)), ("2_folders.png", sample(5, True, t=2)), ("3_all_read.png", sample(0, t=3))]

def demo():
    out = [sample(0, t=i) for i in range(4)]
    out += [sample(1, t=4 + i, arrive=i) for i in range(6)]
    out += [sample(3, t=10 + i, arrive=i) for i in range(5)]
    out += [sample(3, t=15), sample(3, t=16)]
    out += [sample(n, True, t=17 + i) for i, n in enumerate((3, 4, 5, 5))]
    return out

class FakeBox:
    """Stands in for imaplib.IMAP4_SSL in --sim: notes every call."""
    def __init__(self, log, fail=""):
        self.log, self.fail = log, fail
    def __call__(self, host, port, ssl_context=None, timeout=None):
        self.log.append(("open", host, port, ssl_context.verify_mode == ssl.CERT_REQUIRED, ssl_context.check_hostname))
        if self.fail == "net":
            raise ConnectionRefusedError()
        return self
    def login(self, user, password):
        self.log.append(("login",))
        if self.fail == "auth":
            raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] bad " + password)
    def status(self, folder, what):
        self.log.append(("status", folder, what))
        if "Nope" in folder:
            return "NO", [b"no such mailbox"]
        return "OK", [folder.encode() + b" (UNSEEN %d)" % (3 if "INBOX" in folder else 2)]
    def logout(self):
        self.log.append(("logout",))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL %s: got %r want %r" % (name, got, want))
    check("utf7", (utf7_folder("INBOX"), utf7_folder("A&B"), utf7_folder("\u53f0\u5317")), ("INBOX", "A&-B", "&U,BTFw-"))
    check("unseen", (unseen([b'"INBOX" (UNSEEN 12)']), unseen([(b"{5}", b"x"), b" (unseen 4)"]), unseen([None])), (12, 4, None))
    good = {"host": "imaps://Mail.Example.org:993/", "user": "tester", "password": "s3cret pw", "folders": ["INBOX", "Nope"]}
    acct = account(good)
    check("account", acct, ("mail.example.org", 993, "tester", "s3cret pw", ("INBOX", "Nope")))
    check("incomplete", (account(dict(good, password="")), account(dict(good, host="bad host"))), (None, None))
    check("no line breaks", account(dict(good, user="a\r\nb"))[2], "ab")
    log = []
    got = fetch_counts(acct, FakeBox(log))
    check("counts", got, (("INBOX", 3), ("Nope", None)))
    check("read-only commands", [c[0] for c in log], ["open", "login", "status", "status", "logout"])
    check("verified TLS", log[0][3:], (True, True))
    check("only UNSEEN", [c[2] for c in log if c[0] == "status"], ["(UNSEEN)", "(UNSEEN)"])
    for fail, want in (("auth", "SIGN-IN FAILED"), ("net", "NO CONNECTION")):
        try:
            fetch_counts(acct, FakeBox([], fail))
            check(fail, "no error", want)
        except MailError as e:
            check(fail, str(e), want)
    try:
        fetch_counts(acct[:3] + ("\u5bc6\u78bc",) + acct[4:], FakeBox([]))
    except MailError as e:
        check("ascii", str(e), "PLAIN LETTERS ONLY")
    clock, answers = {"t": 1000.0}, [(("INBOX", 1),), (("INBOX", 4),), "SIGN-IN FAILED"]
    calls = []
    def fake(a):
        calls.append(clock["t"])
        v = answers[min(len(calls) - 1, 2)]
        if isinstance(v, str):
            raise MailError(v)
        return v
    a = App(persist=False, now=lambda: clock["t"], fetch=fake, options=lambda: dict(DEFAULTS, **good))
    check("before", a.snapshot()["state"], "loading")
    a.tick()
    check("first", (a.snapshot()["total"], a.snapshot()["arrive"]), (1, -1))
    clock["t"] += 100
    a.tick()
    check("not yet", len(calls), 1)
    a.on_key("F13")
    a.tick()
    check("key check", (a.snapshot()["total"], a.snapshot()["arrive"]), (4, 0))
    a.on_key("F13")
    a.tick()
    check("not twice in a minute", len(calls), 2)
    clock["t"] += 400
    a.tick()
    check("kept on error", (a.snapshot()["total"], a.snapshot()["err"]), (4, "SIGN-IN FAILED"))
    clock["t"] += 600
    a.tick()
    check("no hammering after a refused sign-in", len(calls), 3)
    check("setup", account(DEFAULTS), None)
    tries = []
    def refused(acct):
        tries.append(1)
        raise MailError("SIGN-IN FAILED")
    r = App(persist=False, now=lambda: clock["t"], fetch=refused, options=lambda: dict(DEFAULTS, **good))
    for wait in (0, 30, 40):
        clock["t"] += wait
        r.on_key("F13")
        r.tick()
    check("a refused sign-in is retried once a minute at most", len(tries), 2)
    seen = [(("INBOX", 3), ("Work", 5)), (("INBOX", 3), ("Work", None)), (("INBOX", 3), ("Work", 5))]
    b = App(persist=False, now=lambda: clock["t"], fetch=lambda acct: seen.pop(0), options=lambda: dict(DEFAULTS, **good))
    for _ in range(3):
        b.tick()
        clock["t"] += 400
    check("a folder that answers again is not new mail", b.arrived, -1e9)
    a.on_key("F14")
    check("view", a.boxes, True)
    check("password never in a snapshot", "s3cret" in repr(a.snapshot()), False)
    check("keys", sorted(KEYS), [0x7C, 0x7D])
    check("quit key", QUIT_KEY, False)
    shots = [s for _, s in previews()] + demo()
    shots += [sample(state="setup"), sample(state="loading"), sample(state="error", err="NEEDS APP PASSWORD"),
              sample(1234, err="NO CONNECTION"), dict(sample(2), folders=((("R", ("f" * 60,) * 15), 2),))]
    start = time.perf_counter()
    for s in shots:
        cv = render(s)
        check("safe area", any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)
                               for k in range(3)), False)
    check("fast", (time.perf_counter() - start) / len(shots) < 0.1, True)
    print("unreadmail sim:", "ok" if ok else "FAILED")
    return ok
