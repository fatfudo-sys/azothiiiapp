"""ROG AZOTH II Meeting Light.

A small "am I on air?" light: a red ON AIR with the app's name while the microphone or the camera is in use, otherwise a
board with Caps Lock, Num Lock and the input method (Chinese / English). A change of Caps Lock or of the input method
flashes a large sign for 1.5 seconds. It only reads: it mutes nothing, switches nothing and sends no key.
Keys: hold INS (only INS chords are taken, normal typing is untouched; F12 is not taken):
  INS automatic view / board only   INS+ESC quit      Ctrl+Alt+Q or the store's stop button quit too.
  The action is the chord-only key name F13.
Where the data comes from, all on this PC, nothing over a network:
  microphone / camera: the Windows privacy record in the registry (CapabilityAccessManager, ConsentStore), where an app
  with no stop time (LastUsedTimeStop = 0) is using the device now;
  Caps Lock / Num Lock: GetKeyState;
  input method: the default IME window of the window with the keyboard focus (inside the foreground window) is asked for
  its conversion mode (read only). This is a best effort that not every input method answers; "?" is shown when unknown.
Needs Windows 10 or later + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: unicodedata
# "F13" is only the name INS hands to on_key(). Its code is one Windows assigns to no key, so a real F13 (a macro pad or
# QMK board's mute key) is never taken from the meeting program.
KEYS = {0xE8: "F13"}
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
DEFAULTS = {"mic": True, "cam": True, "caps": True, "num": True, "ime": True, "flash": True, "ignore": []}
ACCENT, LIVE_C, CAPS_C, IME_C, FREE_C = SYS_TEAL, SYS_RED, SYS_ORANGE, SYS_CYAN, SYS_GREEN
FLASH_S, HINT_S = 1.5, 8
KEY_EVERY, USE_EVERY, OPT_EVERY = 0.2, 1.0, 3.0       # seconds between reads: keys and IME, devices, options
MAX_IGNORE, MAX_APPS = 10, 20
CONSENT = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\CapabilityAccessManager\\ConsentStore"
DEVICES = (("mic", "microphone"), ("cam", "webcam"))
FILETIME_1970 = 11644473600                            # seconds from 1601 (FILETIME) to 1970
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")
# program file name (without .exe) or package name (before the "_") in lower case -> the name shown
APP_NAMES = {"ms-teams": "TEAMS", "teams": "TEAMS", "msteams": "TEAMS", "zoom": "ZOOM", "discord": "DISCORD",
             "slack": "SLACK", "webex": "WEBEX", "ciscocollabhost": "WEBEX", "atmgr": "WEBEX", "skype": "SKYPE",
             "microsoft.skypeapp": "SKYPE", "chrome": "CHROME", "msedge": "EDGE", "firefox": "FIREFOX", "brave": "BRAVE",
             "opera": "OPERA", "obs64": "OBS", "obs32": "OBS", "wechat": "WECHAT", "weixin": "WECHAT",
             "wemeetapp": "TENCENT MTG", "voovmeetingapp": "VOOV", "feishu": "FEISHU", "lark": "LARK",
             "dingtalk": "DINGTALK", "line": "LINE", "telegram": "TELEGRAM", "whatsapp": "WHATSAPP",
             "5319275a.whatsappdesktop": "WHATSAPP", "microsoft.windowscamera": "CAMERA",
             "microsoft.windowssoundrecorder": "RECORDER", "microsoft.xboxgamingoverlay": "GAME BAR",
             "microsoft.yourphone": "PHONE LINK", "nvidia broadcast": "BROADCAST", "steam": "STEAM",
             "steamwebhelper": "STEAM", "voicemeeter8x64": "VOICEMEETER"}

# ---------------------------------------------------------------- microphone / camera (the Windows privacy record)
class WinReg:
    """Read-only access to the two hives, 64-bit view. Built only when used (winreg is Windows only)."""
    def __init__(self):
        import winreg
        self.w = winreg
        self.hives = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}
    def _open(self, hive, path):
        return self.w.OpenKey(self.hives[hive], path, 0, self.w.KEY_READ | self.w.KEY_WOW64_64KEY)
    def subkeys(self, hive, path):
        with self._open(hive, path) as k:
            return [self.w.EnumKey(k, i) for i in range(self.w.QueryInfoKey(k)[0])]
    def times(self, hive, path):
        """(LastUsedTimeStart, LastUsedTimeStop) as FILETIME numbers, None for a missing one."""
        out = []
        with self._open(hive, path) as k:
            for name in ("LastUsedTimeStart", "LastUsedTimeStop"):
                try:
                    out.append(self.w.QueryValueEx(k, name)[0])
                except OSError:
                    out.append(None)
        return tuple(out)

def scan(reg, capability):
    """Every app Windows has a record of for one capability: [(key name, is a package, start, stop)], or None when the
    registry cannot be read at all. Packaged apps sit directly under the capability, other programs under NonPackaged."""
    out, readable = [], False
    for hive in ("HKCU", "HKLM"):
        root = CONSENT + "\\" + capability
        try:
            names = reg.subkeys(hive, root)
            readable = True
        except FileNotFoundError:
            readable = True
            continue
        except OSError:
            continue
        for name in names:
            packaged = name != "NonPackaged"
            try:
                subs = [name] if packaged else reg.subkeys(hive, root + "\\NonPackaged")
            except OSError:
                continue
            for sub in subs:
                try:
                    start, stop = reg.times(hive, root + ("\\" if packaged else "\\NonPackaged\\") + sub)
                except (OSError, ValueError):
                    continue
                out.append((sub, packaged, start, stop))
    return out if readable else None

def unix_of(filetime):
    return filetime / 1e7 - FILETIME_1970

def in_use(entries, boot=None):
    """[(key name, is a package, unix start)] of the apps using the device now, the latest first. A record older than
    this Windows start is a leftover (an app that was cut off) and does not count."""
    found = {}
    for name, packaged, start, stop in entries or []:
        if stop != 0 or not isinstance(start, int) or start <= 0:
            continue
        since = unix_of(start)
        if boot is not None and since < boot - 120:
            continue
        if name not in found or since > found[name][2]:
            found[name] = (name, packaged, since)
    return sorted(found.values(), key=lambda e: -e[2])[:MAX_APPS]

def app_label(key, packaged):
    """A registry key name -> a short name: "C:#Program Files#Zoom#bin#Zoom.exe" -> ZOOM,
    "MSTeams_8wekyb3d8bbwe" -> TEAMS. Names without Latin letters become "AN APP"."""
    if packaged:
        base = key.split("_")[0]
    else:
        base = key.split("#")[-1].split("\\")[-1]
        base = base[:-4] if base.lower().endswith(".exe") else base
    known = APP_NAMES.get(base.lower())
    if known:
        return known
    if packaged:
        base = base.split(".")[-1]
    s = unicodedata.normalize("NFKD", base).upper()
    s = " ".join("".join(c if c in DRAWABLE else " " for c in s).split())
    return s[:14].strip() if any(c.isalpha() for c in s) else "AN APP"

def ignored(entry, words):
    """True when the user's ignore list names this app (part of its key or of the shown name, any case)."""
    hay = (entry[0] + "\n" + app_label(entry[0], entry[1])).lower()
    return any(w in hay for w in words)

def boot_time():
    """When Windows last started (unix seconds), or None."""
    try:
        k = ctypes.WinDLL("kernel32")
        k.GetTickCount64.restype = ctypes.c_ulonglong
        return time.time() - k.GetTickCount64() / 1000.0
    except (AttributeError, OSError):
        return None

# ---------------------------------------------------------------- Caps Lock, Num Lock, input method (read only)
class WinKeys:
    """The toggle state of Caps Lock and Num Lock."""
    def __init__(self):
        self.u = ctypes.WinDLL("user32")
        self.u.GetKeyState.argtypes = [ctypes.c_int]
        self.u.GetKeyState.restype = ctypes.c_short
    def read(self):
        self.u.GetKeyState(0)                                  # lets this thread's copy of the key state catch up
        return bool(self.u.GetKeyState(0x14) & 1), bool(self.u.GetKeyState(0x90) & 1)

def ime_mode(langid, opened, conv):
    """What typing gives: "zh", "ja", "ko" (the input method's own script), "en" (letters) or None (unknown).
    langid: the keyboard language of the window (0 unknown); opened / conv: the IME's answers, None when it gave none."""
    lang = langid & 0x3FF
    if langid and lang not in (0x04, 0x11, 0x12):              # not Chinese, Japanese, Korean: a plain keyboard layout
        return "en"
    if opened == 0:
        return "en"
    if conv is None:
        return None
    if not conv & 0x1:                                         # IME_CMODE_NATIVE clear: letters
        return "en"
    return {0x04: "zh", 0x11: "ja", 0x12: "ko"}.get(lang)

class GuiThreadInfo(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD)] + [(n, wt.HWND) for n in (
        "hwndActive", "hwndFocus", "hwndCapture", "hwndMenuOwner", "hwndMoveSize", "hwndCaret")] + [("rcCaret", wt.RECT)]

class WinIme:
    """Asks the default IME window of the window being typed into for its mode. Nothing is changed, nothing typed."""
    WM_IME_CONTROL, GET_CONVERSION, GET_OPEN, ABORT_IF_HUNG = 0x283, 0x001, 0x005, 0x2
    def __init__(self):
        u, imm = ctypes.WinDLL("user32"), ctypes.WinDLL("imm32")
        u.GetForegroundWindow.argtypes, u.GetForegroundWindow.restype = [], wt.HWND
        u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        u.GetWindowThreadProcessId.restype = wt.DWORD
        u.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(GuiThreadInfo)]
        u.GetGUIThreadInfo.restype = wt.BOOL
        u.GetKeyboardLayout.argtypes, u.GetKeyboardLayout.restype = [wt.DWORD], ctypes.c_void_p
        u.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT,
                                          ctypes.POINTER(ctypes.c_size_t)]
        u.SendMessageTimeoutW.restype = ctypes.c_ssize_t
        imm.ImmGetDefaultIMEWnd.argtypes, imm.ImmGetDefaultIMEWnd.restype = [wt.HWND], wt.HWND
        self.u, self.imm = u, imm
    def _ask(self, hwnd, what):
        out = ctypes.c_size_t(0)
        ok = self.u.SendMessageTimeoutW(hwnd, self.WM_IME_CONTROL, what, 0, self.ABORT_IF_HUNG, 100, ctypes.byref(out))
        return out.value if ok else None
    def read(self):
        front = self.u.GetForegroundWindow()
        if not front:
            return None
        thread = self.u.GetWindowThreadProcessId(front, None)
        info = GuiThreadInfo(cbSize=ctypes.sizeof(GuiThreadInfo))
        if self.u.GetGUIThreadInfo(thread, ctypes.byref(info)) and info.hwndFocus:
            front = info.hwndFocus                             # a hosted app's frame belongs to another thread
            thread = self.u.GetWindowThreadProcessId(front, None)
        langid = (self.u.GetKeyboardLayout(thread) or 0) & 0xFFFF
        if langid and langid & 0x3FF not in (0x04, 0x11, 0x12):
            return "en"                                        # no need to ask
        target = self.imm.ImmGetDefaultIMEWnd(front)
        if not target:
            return None
        conv = self._ask(target, self.GET_CONVERSION)
        if conv is None:                                       # hung or refused (an administrator window): unknown
            return None
        return ime_mode(langid, self._ask(target, self.GET_OPEN), conv)

# ---------------------------------------------------------------- the app
def clean_options(d):
    """The store page's answers, made safe: real booleans and a short ignore list in lower case."""
    out = {k: bool(d.get(k, v)) for k, v in DEFAULTS.items() if k != "ignore"}
    raw = d.get("ignore")
    words = [w.strip().lower() for w in raw if isinstance(w, str)] if isinstance(raw, list) else []
    out["ignore"] = [w for w in words if len(w) >= 2][:MAX_IGNORE]
    return out

def elapsed(sec):
    s = int(max(0, sec))
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else "%02d:%02d" % (s // 60, s % 60)

class App:
    def __init__(self, now=time.time, mono=time.monotonic, persist=True, options=None, reg=None, keys=None, ime=None,
                 boot=None):
        """now: wall clock; mono: timers; options() -> the store page's answers; reg: like WinReg; keys, ime: objects
        with read(); boot() -> when Windows started. Without them the Windows ones are made when first needed."""
        self.now, self.mono, self.persist = now, mono, persist
        self.options = options or ((lambda: load_options(DEFAULTS)) if persist else (lambda: dict(DEFAULTS)))
        self.reg, self.keys, self.ime = reg, keys, ime
        self.made = set()                                      # which Windows readers were tried
        self.boot = boot or boot_time
        self.lock, self.stopping, self.thread = threading.Lock(), threading.Event(), None
        self.opt = clean_options({})
        self.use = {"mic": None, "cam": None}                  # None = unknown, else [(label, since)]
        self.state = {"caps": None, "num": None, "ime": None}
        self.known = {}                                        # the last known value of each, to notice a change
        self.flash = None                                      # (kind, value, until)
        self.board_only = load_settings({"board": False})["board"] if persist else False
        t = mono()
        self.hint_until, self.next = t + HINT_S, {"opt": t, "keys": t, "use": t}
    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
    def stop(self):
        self.stopping.set()
    def _run(self):
        while not self.stopping.is_set():
            try:
                self.tick()
            except Exception:
                pass
            self.stopping.wait(KEY_EVERY)
    def _reader(self, name, make):
        """The injected reader, or the Windows one, tried once; None where it cannot be made."""
        if getattr(self, name) is None and name not in self.made:
            self.made.add(name)
            try:
                setattr(self, name, make())
            except Exception:                                  # not Windows
                pass
        return getattr(self, name)
    def tick(self):
        """Read whatever is due (on the background thread)."""
        t = self.mono()
        if t >= self.next["opt"]:
            self.next["opt"] = t + OPT_EVERY
            opt = clean_options(self.options())
            with self.lock:
                if opt != self.opt:
                    self.opt, self.next["use"] = opt, t
                    for k in ("caps", "ime"):                  # switched off and on again: no stale comparison
                        if not opt[k]:
                            self.known.pop(k, None)
        if t >= self.next["keys"]:
            self.next["keys"] = t + KEY_EVERY - 0.01
            self.read_keys()
        if t >= self.next["use"]:
            self.next["use"] = t + USE_EVERY - 0.01
            self.read_use()
    def read_keys(self):
        opt, caps, num, mode = self.opt, None, None, None
        if opt["caps"] or opt["num"]:
            try:
                caps, num = self._reader("keys", WinKeys).read()
            except Exception:
                caps, num = None, None
        if opt["ime"]:
            try:
                mode = self._reader("ime", WinIme).read()
            except Exception:
                mode = None
        with self.lock:
            before = self.state["ime"]
            self.state = {"caps": caps, "num": num, "ime": mode}
            for kind, value in (("ime", mode), ("caps", caps)):  # Caps last: it wins when both change at once
                if value is None:
                    continue
                if kind == "ime" and self.known.get(kind, value) != value and value != before:
                    continue                                   # a new mode counts when it is read twice in a row
                if opt["flash"] and opt[kind] and kind in self.known and self.known[kind] != value:
                    self.flash = (kind, value, self.mono() + FLASH_S)
                self.known[kind] = value
    def read_use(self):
        opt = self.opt
        reg = self._reader("reg", WinReg) if opt["mic"] or opt["cam"] else None
        try:
            boot = self.boot()
        except Exception:
            boot = None
        found = {}
        for key, capability in DEVICES:
            found[key] = None
            if not opt[key] or reg is None:
                continue
            try:
                entries = scan(reg, capability)
                if entries is not None:
                    found[key] = [(app_label(e[0], e[1]), e[2]) for e in in_use(entries, boot) if not ignored(e, opt["ignore"])]
            except Exception:
                found[key] = None
        with self.lock:
            self.use = found
    def on_key(self, key):
        if key != "F13":
            return
        self.board_only = not self.board_only
        if self.persist:
            save_settings({"board": self.board_only})
        self.hint_until = self.mono() + 3
    def snapshot(self):
        t = self.mono()
        with self.lock:
            opt, use, state, flash = self.opt, dict(self.use), dict(self.state), self.flash
        if flash and t < flash[2] and opt["flash"] and opt[flash[0]]:
            return dict(screen="flash", kind=flash[0], value=flash[1])
        live = {k: use[k] for k in ("mic", "cam") if use[k]}
        apps, since = [], None
        for label, start in sorted((a for v in live.values() for a in v), key=lambda a: -a[1]):
            if label not in apps:
                apps.append(label)
            since = start if since is None else min(since, start)
        base = dict(live=bool(live), mic="mic" in live, cam="cam" in live, apps=apps[:1], more=max(0, len(apps) - 1),
                    since=elapsed(self.now() - since) if since is not None else "")
        hint = t < self.hint_until
        if live and not self.board_only:
            return dict(base, screen="onair", hint=hint)
        tiles = [(k, state[k]) for k in ("caps", "num", "ime") if opt[k]]
        devices = [(k, None if use[k] is None else bool(use[k])) for k in ("mic", "cam") if opt[k]]
        return dict(base, screen="board", tiles=tiles, devices=devices, hint=hint, only=self.board_only,
                    since=base["since"] if live else "")

# ---------------------------------------------------------------- drawing
# 中 and 英 as strokes on a unit square (the kit typeface has no Chinese, and no Windows font is needed this way)
HANZI = {
    "zh": [[(0.10, 0.22), (0.90, 0.22), (0.90, 0.68), (0.10, 0.68), (0.10, 0.22)], [(0.50, 0.00), (0.50, 1.00)]],
    "en": [[(0.06, 0.13), (0.94, 0.13)], [(0.31, 0.00), (0.31, 0.26)], [(0.69, 0.00), (0.69, 0.26)],
           [(0.21, 0.66), (0.21, 0.42), (0.79, 0.42), (0.79, 0.66)], [(0.50, 0.29), (0.50, 0.66)],
           [(0.03, 0.66), (0.97, 0.66)], [(0.48, 0.67), (0.36, 0.86), (0.07, 1.00)],
           [(0.52, 0.67), (0.66, 0.86), (0.94, 1.00)]],
}
WORDS = {"ja": "KANA", "ko": "HAN", None: "?"}

def draw_mode(cv, mode, cx, y, size, color):
    """The input method mode in a box `size` pixels high, centred on cx."""
    if mode in HANZI:
        t = max(1.1, size * 0.085)
        for stroke in HANZI[mode]:
            cv.polyline([(cx - size / 2.0 + px * size, y + py * size) for px, py in stroke], t, color)
    else:
        word = WORDS.get(mode, "?")
        h = fit_size(word, int(size * 1.6), (size, int(size * 0.7), int(size * 0.5), int(size * 0.4), 7), 0.17)
        csmooth(cv, word, y + (size - h) // 2, h, color, 0.17, cx)

def mic_icon(cv, cx, cy, c):
    cv.rrect(cx - 2, cy - 5, 5, 8, 2.5, c)
    cv.polyline([(cx - 3.5, cy), (cx - 3, cy + 3), (cx + 0.5, cy + 5), (cx + 4, cy + 3), (cx + 4.5, cy)], 1.2, c)
    cv.polyline([(cx + 0.5, cy + 5), (cx + 0.5, cy + 7)], 1.2, c)

def cam_icon(cv, cx, cy, c):
    cv.rrect(cx - 7, cy - 4, 10, 9, 2, c)
    cv.polyline([(cx + 4, cy), (cx + 7, cy - 3), (cx + 7, cy + 3), (cx + 4, cy)], 1.6, c)

def app_line(s, prefix, size, weight):
    """The app's name (and "+2" for the others) in at most the width of the page: a long name is cut, the count stays."""
    name = s["apps"][0] if s["apps"] else "AN APP"
    tail = " +%d" % s["more"] if s["more"] else ""
    while len(name) > 1 and smooth_width(prefix + name + tail, size, weight) > R - L - 2:
        name = name[:-1].rstrip()
    return prefix + name + tail

def render_onair(cv, s):
    cv.rframe(X0, 0, X1 - X0 + 1, 75, 8, LIVE_C, 2.0)
    csmooth(cv, "ON AIR", 9, 21, LIVE_C, 0.19)
    what = "MIC + CAMERA" if s["mic"] and s["cam"] else "MICROPHONE" if s["mic"] else "CAMERA"
    w = smooth_width(what, 7, 0.17) + (32 if s["mic"] and s["cam"] else 20)
    x = int(CX - w / 2.0)
    if s["mic"]:
        mic_icon(cv, x + 4, 40, LIVE_C)
        x += 12
    if s["cam"]:
        cam_icon(cv, x + 7, 40, LIVE_C)
        x += 18
    draw_smooth(cv, what, x + 2, 37, 7, LABEL2, 0.17)
    size = fit_size(app_line(s, "", 8, 0.16), R - L - 2, (11, 10, 9, 8), 0.16)
    csmooth(cv, app_line(s, "", size, 0.16), 50, size, LABEL, 0.16)
    csmooth(cv, s["since"], 64, 7, GRAY1, 0.15)
    if s["hint"]:
        footer(cv, "%s  BOARD VIEW" % ins_label("F13", INS_KEYS))

def render_flash(cv, s):
    on = s["value"]
    if s["kind"] == "caps":
        if on:
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, CAPS_C)
        ink = BLACK if on else LABEL
        csmooth(cv, "CAPS LOCK", 12, 10, ink, 0.17)
        csmooth(cv, "ON" if on else "OFF", 34, 34, ink if on else LABEL2, 0.19)
    else:
        cv.rframe(X0, 0, X1 - X0 + 1, H, 8, IME_C, 2.0)
        csmooth(cv, "INPUT", 8, 8, IME_C, 0.17)
        draw_mode(cv, on, CX, 24, 50, LABEL)

def render_tile(cv, kind, value, x, w):
    y, h, cx = 15, 40, x + w / 2.0
    name = {"caps": "CAPS", "num": "NUM", "ime": "INPUT"}[kind]
    lit = kind == "caps" and value is True
    cv.rrect(x, y, w, h, 6, CAPS_C if lit else GRAY6)
    csmooth(cv, name, y + 4, 7, BLACK if lit else LABEL2, 0.17, cx)
    if kind == "ime":
        draw_mode(cv, value, cx, y + 15, 20, IME_C if value else GRAY2)
        return
    word = "--" if value is None else "ON" if value else "OFF"
    color = BLACK if lit else GRAY2 if not value else ACCENT
    csmooth(cv, word, y + 19, fit_size(word, w - 4, (13, 11, 9), 0.18), color, 0.18, cx)

def render_board(cv, s):
    if s["live"]:
        cv.rrect(X0, 0, X1 - X0 + 1, 12, 5, LIVE_C)
        csmooth(cv, app_line(s, "LIVE: ", 8, 0.18), 2, 8, BLACK, 0.18)
    else:
        header(cv, "MEET LIGHT", ACCENT, "BOARD" if s["only"] else "")
    n = len(s["tiles"])
    if n:
        w = min(56, (X1 - X0 + 1 - 3 * (n - 1)) // n)
        x = CX - (w * n + 3 * (n - 1)) // 2
        for i, (kind, value) in enumerate(s["tiles"]):
            render_tile(cv, kind, value, x + i * (w + 3), w)
    else:
        cv.ring(CX, 35, 15, 2.0, LIVE_C if s["live"] else FREE_C)
        csmooth(cv, "LIVE" if s["live"] else "FREE", 31, 8, LABEL, 0.17)
    m = len(s["devices"])
    for i, (kind, busy) in enumerate(s["devices"]):
        cx = CX if m == 1 else (X0 + 30, X1 - 30)[i]
        word = "%s %s" % ("MIC" if kind == "mic" else "CAM", "--" if busy is None else "LIVE" if busy else "FREE")
        color = GRAY2 if busy is None else LIVE_C if busy else FREE_C
        w = smooth_width(word, 7, 0.16) + 8
        x = cx - w / 2.0
        cv.dot(x + 2.5, 65.5, 2.5, color)
        draw_smooth(cv, word, x + 8, 62, 7, LABEL if busy else LABEL2, 0.16)
    if s["hint"]:
        footer(cv, "%s  %s" % (ins_label("F13", INS_KEYS), "AUTO VIEW" if s["only"] else "BOARD ONLY"))
    elif s["live"]:
        footer(cv, s["since"], GRAY1)

def render(s):
    cv = Canvas()
    {"onair": render_onair, "flash": render_flash, "board": render_board}[s["screen"]](cv, s)
    return cv

# ---------------------------------------------------------------- sample screens and checks
class Fake:
    def __init__(self, value): self.value = value
    def __call__(self): return self.value
    def read(self): return self.value

class FakeReg:
    """{(hive, path under ConsentStore): (start, stop)}; keys on the way exist by implication."""
    def __init__(self, apps=None):
        self.apps = apps or {}
    def subkeys(self, hive, path):
        head = path[len(CONSENT) + 1:] + "\\"
        out = sorted({p[len(head):].split("\\")[0] for h, p in self.apps if h == hive and p.startswith(head)})
        if not out:
            raise FileNotFoundError(path)
        return out
    def times(self, hive, path):
        return self.apps[(hive, path[len(CONSENT) + 1:])]

def filetime(unix):
    return int((unix + FILETIME_1970) * 1e7)

T0 = 1_800_000_000                                     # the sample moment (unix seconds)
ZOOM = "C:#Users#sample#AppData#Roaming#Zoom#bin#Zoom.exe"

def demo(apps=None, keys=(False, True), ime="zh", **opts):
    """An app with fake readers that has read everything once."""
    mono, clock = Fake(500.0), Fake(T0)
    options = Fake(dict(DEFAULTS, **opts))
    a = App(now=clock, mono=mono, persist=False, options=options, reg=FakeReg(apps), keys=Fake(keys), ime=Fake(ime),
            boot=Fake(T0 - 86400))
    a.hint_until = 0.0
    a.tick()
    return a, mono, clock

def step(a, mono, seconds=1.0):
    mono.value += seconds
    a.tick()

def sample_apps():
    return {("HKCU", "microphone\\NonPackaged\\" + ZOOM): (filetime(T0 - 754), 0),
            ("HKCU", "webcam\\NonPackaged\\" + ZOOM): (filetime(T0 - 700), 0)}

def previews():
    one = demo(sample_apps())[0].snapshot()
    two = demo(keys=(False, True), ime="zh")[0].snapshot()
    a, mono, _ = demo(keys=(False, True))
    a.keys.value = (True, True)
    step(a, mono, 0.3)
    three = a.snapshot()
    return [("1_onair.png", one), ("2_board.png", two), ("3_caps.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # names
    check("program names", [app_label(k, False) for k in (ZOOM, "C:#Program Files#Google#Chrome#Application#chrome.exe",
          "D:#Tools#my_recorder-2.EXE", "C:#apps#錄音機.exe", "", "C:#x#AVeryLongProgramNameIndeed.exe")],
          ["ZOOM", "CHROME", "MY_RECORDER-2", "AN APP", "AN APP", "AVERYLONGPROGR"])
    check("package names", [app_label(k, True) for k in ("MSTeams_8wekyb3d8bbwe", "Microsoft.WindowsCamera_8wekyb3d8bbwe",
          "5319275A.WhatsAppDesktop_cv1g1gvanyjgm", "Contoso.VoiceNotes_abc123")],
          ["TEAMS", "CAMERA", "WHATSAPP", "VOICENOTES"])
    # the privacy record
    reg = FakeReg({("HKCU", "microphone\\MSTeams_8wekyb3d8bbwe"): (filetime(T0 - 100), 0),
                   ("HKCU", "microphone\\Done_app"): (filetime(T0 - 500), filetime(T0 - 400)),
                   ("HKCU", "microphone\\Never_used"): (None, None),
                   ("HKCU", "microphone\\NonPackaged\\" + ZOOM): (filetime(T0 - 50), 0),
                   ("HKCU", "microphone\\NonPackaged\\C:#old.exe"): (filetime(T0 - 200000), 0),
                   ("HKLM", "microphone\\NonPackaged\\C:#svc#rec.exe"): (filetime(T0 - 300), 0),
                   ("HKLM", "microphone\\NonPackaged\\C:#zero.exe"): (0, 0)})
    got = in_use(scan(reg, "microphone"), T0 - 86400)
    check("in use: stop time 0, latest first; packaged, NonPackaged, both hives; leftovers out",
          [(app_label(n, p), int(T0 - s)) for n, p, s in got], [("ZOOM", 50), ("TEAMS", 100), ("REC", 300)])
    check("without a boot time the old record counts", len(in_use(scan(reg, "microphone"), None)), 4)
    check("no record of the camera", scan(reg, "webcam"), [])
    class Denied:
        def subkeys(self, hive, path): raise PermissionError(path)
    check("registry not readable: unknown", scan(Denied(), "webcam"), None)
    class Flaky(FakeReg):
        def times(self, hive, path):
            if "MSTeams" in path:
                raise OSError("gone")
            return FakeReg.times(self, hive, path)
    check("a key that vanishes is skipped", len(in_use(scan(Flaky(reg.apps), "microphone"), T0 - 86400)), 2)
    # input method decisions
    check("ime", [ime_mode(*x) for x in ((0x0404, 1, 1), (0x0404, 1, 0), (0x0804, 0, 1), (0x0404, None, 0x401),
                                          (0x0404, 1, None), (0x0409, None, None), (0x0411, 1, 9), (0x0412, 1, 1),
                                          (0, 1, 1), (0, 1, 0), (0, None, None))],
          ["zh", "en", "en", "zh", None, "en", "ja", "ko", None, "en", None])
    check("options made safe", clean_options({"mic": 0, "ignore": [" Obs ", "x", "", 5] + ["ab"] * 20, "extra": 1}),
          dict(DEFAULTS, mic=False, ignore=["obs"] + ["ab"] * 9))
    check("a broken ignore list", clean_options({"ignore": "obs"})["ignore"], [])
    # on air
    a, mono, clock = demo(sample_apps())
    s = a.snapshot()
    check("on air", (s["screen"], s["mic"], s["cam"], s["apps"], s["more"], s["since"]),
          ("onair", True, True, ["ZOOM"], 0, "12:34"))
    clock.value += 1
    check("the time counts", a.snapshot()["since"], "12:35")
    a.on_key("F13")
    s = a.snapshot()
    check("board only, still says ON AIR", (s["screen"], s["live"], s["only"], s["devices"]),
          ("board", True, True, [("mic", True), ("cam", True)]))
    a.on_key("F9")
    check("another key does nothing", a.board_only, True)
    a.on_key("F13")
    check("and back", a.snapshot()["screen"], "onair")
    a.reg.apps = {k: (v[0], filetime(T0)) for k, v in a.reg.apps.items()}
    step(a, mono)
    s = a.snapshot()
    check("released: the board", (s["screen"], s["live"], s["devices"]), ("board", False, [("mic", False), ("cam", False)]))
    a, _, _ = demo(sample_apps(), ignore=["zoom"])
    check("ignored apps do not count", a.snapshot()["screen"], "board")
    two = dict(sample_apps())
    two[("HKCU", "microphone\\MSTeams_8wekyb3d8bbwe")] = (filetime(T0 - 5), 0)
    s = demo(two)[0].snapshot()
    check("two apps: the latest named, one more", (s["apps"], s["more"], s["since"]), (["TEAMS"], 1, "12:34"))
    s = demo(sample_apps(), mic=False)[0].snapshot()
    check("microphone indicator off", (s["mic"], s["cam"]), (False, True))
    check("both off: never on air", demo(sample_apps(), mic=False, cam=False)[0].snapshot()["screen"], "board")
    # flashes
    a, mono, _ = demo()
    check("the first reading does not flash", a.snapshot()["screen"], "board")
    a.keys.value = (True, True)
    step(a, mono, 0.3)
    check("Caps Lock on flashes", a.snapshot(), dict(screen="flash", kind="caps", value=True))
    step(a, mono, 1.1)
    check("still there after 1.1 s", a.snapshot()["screen"], "flash")
    step(a, mono, 0.5)
    check("gone after 1.5 s", (a.snapshot()["screen"], a.snapshot()["tiles"][0]), ("board", ("caps", True)))
    a.ime.value = "en"
    step(a, mono, 0.3)
    check("one reading of a new mode does not flash", (a.snapshot()["screen"], a.snapshot()["tiles"][2]),
          ("board", ("ime", "en")))
    step(a, mono, 0.3)
    check("input method flashes", a.snapshot(), dict(screen="flash", kind="ime", value="en"))
    step(a, mono, 2)
    a.ime.value = None
    step(a, mono, 0.3)
    check("unknown does not flash", (a.snapshot()["screen"], a.snapshot()["tiles"][2]), ("board", ("ime", None)))
    a.ime.value = "en"
    step(a, mono, 0.3)
    check("back from unknown, same mode: no flash", a.snapshot()["screen"], "board")
    a.keys.value = (True, False)
    step(a, mono, 0.3)
    check("Num Lock does not flash", (a.snapshot()["screen"], a.snapshot()["tiles"][1]), ("board", ("num", False)))
    a, mono, _ = demo()
    for mode in ("en", "zh", "en", "zh"):                      # a window passed through on the way to another
        a.ime.value = mode
        step(a, mono, 0.3)
    check("a mode seen only once never flashes", a.snapshot()["screen"], "board")
    # the focused window, not the frame around it, is asked (a hosted app: another thread, another layout)
    class FakeUser:
        focus = 22
        def GetForegroundWindow(self): return 11
        def GetWindowThreadProcessId(self, hwnd, pid): return hwnd * 10
        def GetGUIThreadInfo(self, thread, info):
            info._obj.hwndFocus = self.focus if thread == 110 else None
            return 1
        def GetKeyboardLayout(self, thread): return {110: 0x0409, 220: 0x0404}[thread]
        def SendMessageTimeoutW(self, hwnd, msg, what, lp, flags, ms, out):
            out._obj.value = 1 if hwnd == 1022 else 0
            return 1
    class FakeImm:
        def ImmGetDefaultIMEWnd(self, hwnd): return 1000 + hwnd
    w = WinIme.__new__(WinIme)
    w.u, w.imm = FakeUser(), FakeImm()
    check("the focused window is asked", w.read(), "zh")
    w.u.focus = None
    check("without one, the foreground window", w.read(), "en")
    a, mono, _ = demo(flash=False)
    a.keys.value, a.ime.value = (True, True), "en"
    step(a, mono, 0.3)
    check("flash switched off", a.snapshot()["screen"], "board")
    a, mono, _ = demo(caps=False)
    a.keys.value = (True, True)
    step(a, mono, 0.3)
    check("Caps indicator off: no flash, no tile", (a.snapshot()["screen"], [k for k, _ in a.snapshot()["tiles"]]),
          ("board", ["num", "ime"]))
    a, mono, _ = demo(sample_apps())
    a.keys.value = (True, True)
    step(a, mono, 0.3)
    check("a flash shows over ON AIR too", a.snapshot()["screen"], "flash")
    # options change while running
    a, mono, _ = demo(sample_apps())
    a.options.value = dict(DEFAULTS, mic=False, cam=False)
    step(a, mono, OPT_EVERY)
    check("new options apply", a.snapshot()["screen"], "board")
    # nothing readable (not Windows)
    class Broken:
        def read(self): raise OSError("no")
    a = App(persist=False, mono=Fake(1.0), now=Fake(T0), reg=Denied(), keys=Broken(), ime=Broken(), boot=Fake(None))
    a.tick()
    s = a.snapshot()
    check("unreadable: dashes, no crash", (s["screen"], s["tiles"], s["devices"]),
          ("board", [("caps", None), ("num", None), ("ime", None)], [("mic", None), ("cam", None)]))
    a = App(persist=False, boot=lambda: 1 / 0)
    a.made = {"reg", "keys", "ime"}
    a.tick()
    check("no readers at all", a.snapshot()["screen"], "board")
    # keys
    check("only a chord-only name, F12 left alone", (KEYS, QUIT_KEY), ({0xE8: "F13"}, False))
    check("no F-key of any keyboard is swallowed", [vk for vk in KEYS if 0x70 <= vk <= 0x87], [])
    check("INS table", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+ESC": "QUIT"})
    check("elapsed", [elapsed(x) for x in (-5, 0, 61, 3599, 3600, 90061)],
          ["00:00", "00:00", "01:01", "59:59", "1:00:00", "25:01:01"])
    # drawing: every kind of screen stays inside the safe area
    shots = [sn for _, sn in previews()]
    check("sample screens", [sn["screen"] for sn in shots], ["onair", "board", "flash"])
    long = dict(shots[0], apps=["WWWWWWWWWWWWWW"], more=12, since="25:01:01", hint=True)
    extra = [long, dict(shots[0], mic=False), dict(shots[0], cam=False, apps=[]), dict(shots[1], hint=True),
             dict(shots[1], only=True, live=True, apps=["WWWWWWWWWWWWWW"], more=3, since="1:00:00"),
             dict(shots[1], tiles=[], devices=[]), dict(shots[1], tiles=[("ime", None)], devices=[("mic", None)]),
             dict(shots[1], tiles=[("caps", True), ("ime", "ja")], devices=[("cam", True)]),
             dict(screen="flash", kind="caps", value=False)]
    extra += [dict(screen="flash", kind="ime", value=v) for v in ("zh", "en", "ja", "ko")]
    for sn in shots + extra:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", (sn["screen"], sn.get("kind"), y), True)
                break
    print("meetlight sim:", "ok" if ok else "FAILED")
    return ok
