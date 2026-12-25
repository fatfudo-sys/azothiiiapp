"""ROG AZOTH II Game Stamina.

Stamina timers for games where energy refills over time, kept by hand and fully offline: the current value, the time
until it is full and the clock time when that is. The bar turns amber near full and flashes when full. Values are
saved with the time they were set, so they keep refilling while the app is closed. Presets for Genshin Impact, Honkai:
Star Rail, Zenless Zone Zero and Wuthering Waves, or your own "name=max,minutes" lines. Nothing is read from a game.
Keys: hold INS (only INS chords are used, no ordinary key is ever taken):
  INS next timer   INS+DOWN take off the set amount   INS+UP add 10   INS+RIGHT / LEFT add / take 1
  INS+ENTER set to full, or to zero when full   INS+BACKSPACE undo   INS+ESC quit
  F8-F12 are not used and stay with other programs. Ctrl+Alt+Q or the store's stop button also quit.
No network. The preset numbers can change with game patches.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar, unicodedata
# The first four names sit on codes no keyboard has. The last three have no key code at all (their dictionary key is
# only a word, which the hook can never match), so only an INS chord produces them: no real key is ever taken.
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16", "undo": "UNDO", "plus": "PLUS1", "minus": "MINUS1"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+DOWN": "F14", "INS+UP": "F15", "INS+ENTER": "F16", "INS+BACKSPACE": "UNDO",
            "INS+RIGHT": "PLUS1", "INS+LEFT": "MINUS1", "INS+1": None, "INS+2": None, "INS+3": None}
# id: (name on screen, what the game calls it, maximum, minutes per point, amount INS+DOWN takes off, colour)
PRESETS = {"genshin": ("GENSHIN", "RESIN", 200, 8, 20, SYS_CYAN),
           "starrail": ("STAR RAIL", "POWER", 300, 6, 40, SYS_PURPLE),
           "zzz": ("ZZZ", "BATTERY", 240, 6, 60, SYS_GREEN),
           "wuwa": ("WUWA", "WAVEPLATE", 240, 6, 40, SYS_TEAL)}
ALIASES = {"genshin": "genshin", "genshinimpact": "genshin", "原神": "genshin",
           "starrail": "starrail", "hsr": "starrail", "honkaistarrail": "starrail", "星鐵": "starrail",
           "崩鐵": "starrail", "星穹鐵道": "starrail", "崩壞星穹鐵道": "starrail", "星铁": "starrail",
           "zzz": "zzz", "zenlesszonezero": "zzz", "絕區零": "zzz", "绝区零": "zzz",
           "wuwa": "wuwa", "wutheringwaves": "wuwa", "鳴潮": "wuwa", "鸣潮": "wuwa"}
OPTIONS = {"timers": ["genshin", "starrail", "zzz", "wuwa"], "use": 0, "warn": 90, "beep": False}
USE_CHOICES = (0, 10, 20, 30, 40, 60, 80)
WARN_CHOICES = (80, 90, 95)
MAX_TIMERS, MAX_CAP, MAX_UNDO, OPT_EVERY = 12, 100000, 20, 3.0
NOTE_S, HINT_S = 3, 12                                 # the longest a note or a key hint stays
AHEAD_S, SETTLE_S = 60, 600                            # a saved time this far ahead of the clock; how long until it is moved
AMBER_FULL, CUSTOM_COLOR, CUSTOM_USE = (255, 191, 0), SYS_PINK, 10
WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

# ---------------------------------------------------------------- the store page's lines
def number(s, lo, hi, kind=int):
    try:
        v = kind(s.strip())
    except (ValueError, AttributeError):
        return None
    return v if lo <= v <= hi else None

def alias_of(name):
    return ALIASES.get("".join(c for c in name.casefold() if c.isalnum()))

def parse_line(line, use_opt=0):
    """'genshin', 'genshin,40', 'name=max,minutes' or 'name=max,minutes,amount' -> a timer, or None when unusable."""
    s = unicodedata.normalize("NFKC", line).strip() if isinstance(line, str) else ""
    name, eq, rest = s.partition("=")
    name = " ".join(name.split())
    fields = (rest if eq else name).split(",")
    if not eq:
        name, fields = fields[0].strip(), fields[1:]
    pid = alias_of(name)
    if pid:
        title, what, cap, minutes, use, colour = PRESETS[pid]
    elif eq and name:                                          # only what is shown is cut: the key is the whole name
        title, what, colour, use = name[:24].rstrip(), "STAMINA", CUSTOM_COLOR, CUSTOM_USE
        cap = minutes = None
    else:
        return None
    use = use_opt or use
    if eq:                                                     # max,minutes[,amount]
        if len(fields) not in (2, 3):
            return None
        cap, minutes = number(fields[0], 1, MAX_CAP), number(fields[1], 0.1, 10080, float)
        fields = fields[2:]
    if len(fields) > 1 or cap is None or minutes is None:
        return None
    if fields:
        use = number(fields[0], 1, MAX_CAP)
        if use is None:
            return None
    return dict(key=pid or "c:" + name.casefold(), name=title, what=what, max=cap, step=minutes * 60.0,
                use=min(use, cap), color=colour)

def parse_timers(lines, use_opt=0):
    """-> (timers, number of lines that could not be read). Blank lines, # comments and repeats are skipped."""
    out, bad, seen = [], 0, set()
    for ln in lines if isinstance(lines, list) else []:
        if not isinstance(ln, str) or not ln.strip() or ln.strip().startswith("#"):
            continue
        t = parse_line(ln, use_opt)
        if t is None:
            bad += 1
        elif t["key"] not in seen and len(out) < MAX_TIMERS:
            seen.add(t["key"]); out.append(t)
    return out, bad

# ---------------------------------------------------------------- the arithmetic: a value and the time it was true
def current(st, spec, now):
    """The value now, from the saved [value, time]; None when the timer was never set."""
    if st is None:
        return None
    v, t = st
    if v >= spec["max"]:
        return spec["max"]
    return min(spec["max"], v + int(max(0.0, now - t) // spec["step"]))

def full_at(st, spec):
    v, t = st
    return t if v >= spec["max"] else t + (spec["max"] - v) * spec["step"]

def changed(st, spec, new, now):
    """The [value, time] after setting the value to `new`: progress towards the next point is kept, except when the
    timer was full (then refilling starts now)."""
    new = max(0, min(spec["max"], int(new)))
    cur = current(st, spec, now)
    if new >= spec["max"] or cur is None or cur >= spec["max"]:
        return [new, float(now)]
    return [new, now - max(0.0, now - st[1]) % spec["step"]]   # a clock behind the saved time earns no progress

def good_state(v):
    return isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                       for x in v) and 0 <= v[0] <= MAX_CAP and 0 <= v[1] < 1e11

def duration(secs):
    """'45M', '2H 05M', '3D 4H', '99D+'."""
    m = max(1, int(-(-secs // 60)))
    if m >= 100 * 1440:
        return "99D+"
    if m < 60:
        return "%dM" % m
    return "%dH %02dM" % divmod(m, 60) if m < 1440 else "%dD %dH" % (m // 1440, m % 1440 // 60)

def clock_text(t, now, localtime):
    """'22:15', 'TMR 07:30', 'SUN 07:30' or '1/9 07:30' as seen from `now`; '' when months away."""
    if abs(t - now) >= 100 * 86400:
        return ""
    a, n = localtime(t), localtime(now)
    hm = "%02d:%02d" % (a[3], a[4])
    day = tuple(a[:3])
    if day == tuple(n[:3]):
        return hm
    noon = now - n[3] * 3600 - n[4] * 60 + 43200           # from about noon a day either way is right across a DST change
    if day == tuple(localtime(noon + 86400)[:3]):
        return "TMR " + hm
    if day == tuple(localtime(noon - 86400)[:3]):
        return "YDAY " + hm
    return "%s %s" % (WEEKDAYS[a[6]], hm) if abs(t - now) < 6 * 86400 else "%d/%d %s" % (a[1], a[2], hm)

# ---------------------------------------------------------------- names: Latin in the kit typeface, others through GDI
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def ascii_only(s):
    s = unicodedata.normalize("NFKD", s or "").upper()
    return " ".join("".join(c for c in s if c in DRAWABLE).split())

def needs_font(s):
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) into a bitmap in memory, read back as rows of coverage
    digits 0-f. No window is opened. Built only for a name the kit typeface cannot show."""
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
                                                                  ctypes.POINTER(wt.SIZE)]),
                              ("GdiFlush", wt.BOOL, [])):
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
    def raster(self, s, px, width):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        units = lambda t: len(t.encode("utf-16-le", "surrogatepass")) // 2   # GDI counts UTF-16 units, not characters
        while True:
            self.g.GetTextExtentPoint32W(self.dc, s, units(s), ctypes.byref(sz))
            if sz.cx <= width or len(s) <= 1:
                break
            s = s[:-1]
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, units(s))
        self.g.GdiFlush()                                      # before the bitmap is read directly
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: the kit typeface
        return None

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, now=time.time, localtime=time.localtime, options=None, text=None, sound=None):
        self.persist, self.now, self.localtime = persist, now, localtime
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        self.sound = sound or (lambda: beep((880, 140), (1175, 260)))
        d = {"timers": {}, "undo": [], "sel": ""}
        self.s = load_settings(d) if persist else d
        self.s["timers"] = {k: v for k, v in self.s["timers"].items() if good_state(v)}
        self.s["undo"] = [u for u in self.s["undo"] if isinstance(u, list) and len(u) == 2 and isinstance(u[0], str)
                          and (u[1] is None or good_state(u[1]))][-MAX_UNDO:]
        self.text, self.text_ready, self.names = text, text is not None, {}
        self.specs, self.bad, self.warn, self.beep_on = [], 0, 90, False
        self.was_full = {}                                     # to beep only at the moment a timer fills up
        self.ahead = {}                                        # key -> since when its saved time has been in the future
        self.note, self.note_until = "", 0.0
        self.opt_at, self.hint_from, self.hint_until = -1e12, now(), now() + 12
        self.reload(now())
    def reload(self, now):
        """The store page's settings. A value that is not on offer falls back to the default."""
        self.opt_at = now
        o = self.options()
        o = o if isinstance(o, dict) else {}
        pick = lambda k, ok: int(o[k]) if type(o.get(k)) in (int, float) and o.get(k) in ok else OPTIONS[k]
        lines = o.get("timers") if isinstance(o.get("timers"), list) else OPTIONS["timers"]
        self.specs, self.bad = parse_timers(lines, pick("use", USE_CHOICES))
        self.warn = pick("warn", WARN_CHOICES)
        self.beep_on = o.get("beep") is True
    def start(self): pass
    def stop(self): pass
    def save(self):
        if self.persist:
            save_settings(self.s)
    def selected(self):
        """(index, timer) of the chosen one; (0, None) without timers."""
        for i, t in enumerate(self.specs):
            if t["key"] == self.s["sel"]:
                return i, t
        return 0, self.specs[0] if self.specs else None
    def state(self, key, now):
        """The saved [value, time] as it counts now. A time in the future means the clock went back: refilling goes on
        from when that was noticed. The saved time is only moved after a while, so a clock that is soon put right again
        (two systems sharing a PC, a late time sync) changes nothing."""
        st = self.s["timers"].get(key)
        if st is None or st[1] <= now + AHEAD_S:
            self.ahead.pop(key, None)
            return st
        since = self.ahead.get(key)
        if since is None or now < since:
            since = self.ahead[key] = float(now)
        if now - since < SETTLE_S:
            return [st[0], since]
        self.s["timers"][key] = st = [st[0], since]
        del self.ahead[key]
        self.save()
        return st
    def say(self, text, now):
        self.note, self.note_until = text, now + NOTE_S
    def apply(self, spec, new, now, note):
        key = spec["key"]
        old = self.state(key, now)
        self.s["undo"] = (self.s["undo"] + [[key, old]])[-MAX_UNDO:]
        self.s["timers"][key] = changed(old, spec, new, now)
        self.was_full[key] = self.s["timers"][key][0] >= spec["max"]       # set by hand: no beep
        self.s["sel"] = key
        self.say(note, now)
        self.save()
    def undo(self, now):
        by_key = {t["key"]: t for t in self.specs}
        while self.s["undo"]:
            key, old = self.s["undo"].pop()
            if key not in by_key:
                continue
            if old is None:
                self.s["timers"].pop(key, None)
            else:
                self.s["timers"][key] = old
            v = current(old, by_key[key], now)
            self.was_full[key] = v is not None and v >= by_key[key]["max"]
            self.s["sel"] = key
            self.say("UNDONE", now)
            self.save()
            return
        self.say("NOTHING TO UNDO", now)
    def on_key(self, key):
        now = self.now()
        if now >= self.hint_until:
            self.hint_from = now                               # a new round of hints starts with the first
        self.hint_until = now + 6
        i, spec = self.selected()
        if spec is None:
            return
        cur = current(self.state(spec["key"], now), spec, now)
        full = cur is not None and cur >= spec["max"]
        if key == "F13":
            self.s["sel"] = self.specs[(i + 1) % len(self.specs)]["key"]
            self.note_until = 0.0
            self.save()
        elif key == "F14":
            if cur is None:
                self.say("SET A VALUE FIRST", now)
            elif cur < spec["use"]:
                self.say("LESS THAN %d" % spec["use"], now)
            else:
                self.apply(spec, cur - spec["use"], now, "TOOK OFF %d" % spec["use"])
        elif key in ("F15", "PLUS1"):
            step = 10 if key == "F15" else 1
            if full:
                self.say("ALREADY FULL", now)
            else:
                self.apply(spec, (cur or 0) + step, now, "ADDED %d" % step)
        elif key == "MINUS1":
            if not cur:
                self.say("SET A VALUE FIRST" if cur is None else "ALREADY 0", now)
            else:
                self.apply(spec, cur - 1, now, "TOOK OFF 1")
        elif key == "F16":
            self.apply(spec, 0 if full else spec["max"], now, "SET TO 0" if full else "SET TO FULL")
        elif key == "UNDO":
            self.undo(now)
    def name_item(self, name, width):
        """The timer's name for the top line, at most `width` pixels: ("S", text) in the kit typeface or ("R", width, rows)
        from Windows."""
        if needs_font(name):
            if not self.text_ready:
                self.text, self.text_ready = windows_text(), True
            if self.text is not None:
                try:
                    if (name, width) not in self.names:
                        self.names[name, width] = ("R",) + self.text.raster(name, 11, width)
                    return self.names[name, width]
                except Exception:
                    self.text = None                           # GDI failed: the kit typeface from now on
        a = ascii_only(name) or "CUSTOM"
        while len(a) > 1 and smooth_width(a, 8, 0.17) > width:
            a = a[:-1].rstrip()
        return ("S", a)
    def watch_full(self, now):
        """Beep once when a timer reaches full while the app is running; how many are full now."""
        count, ring = 0, False
        for t in self.specs:
            v = current(self.state(t["key"], now), t, now)
            full = v is not None and v >= t["max"]
            ring = ring or (full and self.was_full.get(t["key"]) is False)
            self.was_full[t["key"]] = full
            count += full
        if ring and self.beep_on:
            self.sound()
        return count
    def snapshot(self):
        now = self.now()
        if now - self.opt_at >= OPT_EVERY or now < self.opt_at:
            self.reload(now)
        if self.note_until - now > NOTE_S:                     # set before the clock went back: it would stay for long
            self.note_until = 0.0
        if self.hint_until - now > HINT_S:
            self.hint_until = 0.0
        full_count = self.watch_full(now)
        note = self.note if now < self.note_until else ""
        hint = now < self.hint_until
        i, spec = self.selected()
        if spec is None:
            return dict(mode="none", bad=self.bad)
        st = self.state(spec["key"], now)
        cur = current(st, spec, now)
        full = cur is not None and cur >= spec["max"]
        room = R - L - smooth_width("%d/%d" % (i + 1, len(self.specs)), 8, 0.14) - 4          # left of the counter
        s = dict(mode="unset" if cur is None else "full" if full else "run", name=self.name_item(spec["name"], room),
                 what=spec["what"], color=spec["color"], cur=cur, max=spec["max"], use=spec["use"], pos=i + 1,
                 n=len(self.specs), others=full_count - full, bad=self.bad, note=note, hint=hint,
                 phase=int(now - self.hint_from) // 3 % 4 if hint else 0, near=False, frac=0.0, left="", at="", blink=0)
        if cur is None:
            return s
        s["frac"] = round(cur / spec["max"], 3)
        s["near"] = not full and cur * 100 >= spec["max"] * self.warn
        s["at"] = clock_text(full_at(st, spec), now, self.localtime)
        if full:
            s["blink"] = int(now) % 2
        else:
            s["left"] = duration(full_at(st, spec) - now)
        return s

# ---------------------------------------------------------------- drawing
def draw_name(cv, it, color):
    if it[0] == "S":
        draw_smooth(cv, it[1], L, 2, 8, color, 0.17)
        return
    for dy, row in enumerate(it[2]):
        for dx, ch in enumerate(row):
            if ch != "0" and L + dx <= X1:
                cv.blend(L + dx, dy - 1, color, int(ch, 16) / 15.0)

def hint_text(phase, use):
    """The key hints take turns, each short enough for one line."""
    if phase == 0:
        take = "%s -%d" % (ins_label("F14", INS_KEYS), use)
        both = "%s NEXT  %s" % (ins_label("F13", INS_KEYS), take)
        return both if smooth_width(both, 7) <= R - L + 1 else take      # a long custom amount needs the whole line
    if phase == 1:
        return "%s +10  %s +1" % (ins_label("F15", INS_KEYS), ins_label("PLUS1", INS_KEYS))
    if phase == 2:
        return "%s FULL / 0" % ins_label("F16", INS_KEYS)
    return "%s UNDO" % ins_label("UNDO", INS_KEYS)

def others_text(what, others):
    """The count of other full timers, shortened when it would run into what this game calls its stamina."""
    long = "%d OTHER FULL" % others
    fits = smooth_width(what, 7) + smooth_width(long, 7, 0.16) + 4 <= R - L + 1
    return long if fits else "%d FULL" % others

def footer_fit(cv, s, color):
    while s and smooth_width(s, 7) > R - L + 1:
        s = s[:-1].rstrip()
    footer(cv, s, color)

def render(s):
    cv = Canvas()
    if s["mode"] == "none":
        header(cv, "STAMINA", SYS_TEAL)
        csmooth(cv, "NO TIMERS", 24, 12, LABEL, 0.17)
        csmooth(cv, "ADD SOME ON THE", 45, 8, LABEL2)
        csmooth(cv, "STORE PAGE", 57, 8, LABEL2)
        footer_fit(cv, "%d LINES NOT READ" % s["bad"] if s["bad"] else "NAME=MAX,MINUTES", SYS_ORANGE if s["bad"] else GRAY2)
        return cv
    draw_name(cv, s["name"], s["color"])
    rsmooth(cv, "%d/%d" % (s["pos"], s["n"]), R, 2, 8, LABEL2, 0.14)
    draw_smooth(cv, s["what"], L, 14, 7, GRAY1)
    if s["others"]:
        rsmooth(cv, others_text(s["what"], s["others"]), R, 14, 7, AMBER_FULL, 0.16)
    hot = s["near"] or s["mode"] == "full"
    value = "--" if s["cur"] is None else str(s["cur"])
    cap = "/%d" % s["max"]
    cw = smooth_width(cap, 10, 0.16)
    size = fit_size(value, R - L - cw - 3, (26, 22, 18, 14, 12), 0.17)
    vw = smooth_width(value, size, 0.17)
    x = CX - (vw + 3 + cw) / 2.0
    y = 23 + (26 - size) // 2
    draw_smooth(cv, value, x, y, size, AMBER_FULL if hot else GRAY1 if s["cur"] is None else LABEL, 0.17)
    draw_smooth(cv, cap, x + vw + 3, y + size - 10, 10, LABEL2, 0.16)
    if s["mode"] == "full":                                    # flashes: bright and faint in turn, once a second
        cv.rrect(L, 52, R - L + 1, 7, 3.5, (90, 68, 0) if s["blink"] else AMBER_FULL)
    else:
        bar(cv, L, 52, R - L + 1, 7, s["frac"], AMBER_FULL if s["near"] else s["color"])
    if s["mode"] == "unset":
        csmooth(cv, "NOT SET YET", 64, 8, LABEL2, 0.16)
    elif s["mode"] == "full":
        text = "FULL SINCE " + s["at"]
        csmooth(cv, text, 64, fit_size(text, R - L + 1, (8, 7), 0.17), AMBER_FULL, 0.17)
    else:
        left, at = "IN " + s["left"], s["at"]
        size = 8 if smooth_width(left, 8, 0.16) + smooth_width(at, 8) + 6 <= R - L + 1 else 7
        draw_smooth(cv, left, L, 64, size, LABEL, 0.16)
        if smooth_width(left, size, 0.16) + smooth_width(at, size) + 3 <= R - L + 1:
            rsmooth(cv, at, R, 64, size, LABEL2)
    if s["note"]:
        footer_fit(cv, s["note"], LABEL)
    elif s["hint"]:
        footer_fit(cv, "%s SET FULL" % ins_label("F16", INS_KEYS) if s["mode"] == "unset" and s["phase"] == 0 else
                   hint_text(s["phase"], s["use"]), GRAY1)
    elif s["bad"]:
        footer_fit(cv, "%d LINES NOT READ" % s["bad"], SYS_ORANGE)
    elif s["mode"] == "run":
        footer_fit(cv, "TIME UNTIL FULL", GRAY2)
    return cv

# ---------------------------------------------------------------- sample screens and checks
T0 = 1798200000                                 # a fixed Friday, 2026-12-25 12:00 UTC, for samples and checks

def sample_app(opts=None, values=None, at=T0, text=None):
    """An app with a fake clock and no save file; values = {timer key: [value, time]}."""
    clock = [float(at)]
    o = dict(OPTIONS, **(opts or {}))
    rang = []
    a = App(persist=False, now=lambda: clock[0], localtime=time.gmtime, options=lambda: o, text=text,
            sound=lambda: rang.append(clock[0]))
    a.s["timers"] = dict(values or {})
    a.hint_until = 0.0
    return a, clock, rang

def previews():
    values = {"genshin": [87, T0 - 200], "starrail": [300, T0 - 3 * 3600], "zzz": [221, T0 - 60]}
    a, _, _ = sample_app(values=values)
    one = a.snapshot()
    b, c, _ = sample_app(values=values)
    b.s["sel"] = "zzz"
    b.hint_until = T0 + 5
    two = b.snapshot()
    d, _, _ = sample_app(values=values)
    d.s["sel"] = "starrail"
    three = d.snapshot()
    return [("1_running.png", one), ("2_near_full.png", two), ("3_full.png", three)]

class BoxText:
    """For the checks: every character a full box, 11 px wide."""
    def raster(self, s, px, width):
        w = min(width, px * len(s))
        return w, tuple("f" * w for _ in range(px + 4))

def outside(cv):
    """Pixels painted outside the safe area."""
    return sum(1 for y in range(H) for x in range(W) if (x < X0 or x > X1) and any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3]))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # never in the way of typing
    check("only chord-only codes", [k for k in KEYS if isinstance(k, int) and not 0x7C <= k <= 0x7F], [])
    check("names without a code", sorted(k for k in KEYS if not isinstance(k, int)), ["minus", "plus", "undo"])
    check("F12 left alone", QUIT_KEY, False)
    check("chords point at keys", [v for v in INS_KEYS.values() if v and v not in KEYS.values()], [])
    check("key table", ins_table(KEYS, INS_KEYS), {"INS": "F13", "INS+DOWN": "F14", "INS+UP": "F15", "INS+ENTER": "F16",
                                                   "INS+BACKSPACE": "UNDO", "INS+RIGHT": "PLUS1", "INS+LEFT": "MINUS1",
                                                   "INS+ESC": "QUIT"})
    layer = InsLayer(ins_table(KEYS, INS_KEYS))
    check("typing passes", [layer.key_down(vk)[0] for vk in (0x25, 0x26, 0x0D, 0x08, 0x7B, 0x78)], [False] * 6)
    # the lines
    specs, bad = parse_timers(OPTIONS["timers"])
    check("presets", [(t["key"], t["max"], t["step"] / 60, t["use"]) for t in specs],
          [("genshin", 200, 8, 20), ("starrail", 300, 6, 40), ("zzz", 240, 6, 60), ("wuwa", 240, 6, 40)])
    check("presets read", bad, 0)
    specs, bad = parse_timers(["原神,40", "Genshin=160,8", "絕區零", "Daily＝120，5，30", "my game=10,0.5", "", "# x",
                               "nothing", "a=0,6", "b=10,x", "c=10", "d=10,5,0", "zzz,2,3", "=5,5", 7])
    check("lines", [(t["key"], t["name"], t["max"], t["use"]) for t in specs],
          [("genshin", "GENSHIN", 200, 40), ("zzz", "ZZZ", 240, 60), ("c:daily", "Daily", 120, 30),
           ("c:my game", "my game", 10, 10)])
    check("unreadable lines counted", bad, 7)
    check("own cap for a preset", parse_timers(["genshin=160,8"])[0][0]["max"], 160)
    check("store page amount, a line wins", [t["use"] for t in parse_timers(["genshin", "zzz,20", "x=30,1"], 80)[0]],
          [80, 20, 30])
    check("12 at most", len(parse_timers(["t%d=10,1" % i for i in range(20)])[0]), 12)
    # the arithmetic
    spec = parse_line("genshin")
    check("never set", current(None, spec, T0), None)
    check("refills by the minute", [current([100, T0], spec, T0 + s) for s in (-50, 0, 479, 480, 960, 10 ** 8)],
          [100, 100, 100, 101, 102, 200])
    check("full time", full_at([190, T0], spec), T0 + 4800)
    check("spending keeps the progress", changed([100, T0], spec, 80, T0 + 500), [80, T0 + 480])
    check("from full it starts now", changed([200, T0], spec, 180, T0 + 500), [180, T0 + 500])
    check("refilled while closed, then spent", changed([190, T0], spec, 180, T0 + 10 ** 6), [180, T0 + 10 ** 6])
    check("limits", [changed(None, spec, v, T0)[0] for v in (-5, 999)], [0, 200])
    check("durations", [duration(s) for s in (1, 3540, 3600, 27840, 93600, 10 ** 9)],
          ["1M", "59M", "1H 00M", "7H 44M", "1D 2H", "99D+"])
    check("hints fit a line", [h for h in (hint_text(p, 100000) for p in range(4)) if smooth_width(h, 7) > R - L + 1], [])
    check("clock words", [clock_text(T0 + s, T0, time.gmtime) for s in (3600, 86400, -86400, 3 * 86400, 20 * 86400)],
          ["13:00", "TMR 12:00", "YDAY 12:00", "MON 12:00", "1/14 12:00"])
    # days across a DST change (US Eastern, 2027: ahead from 14 March 07:00 UTC to 7 November 06:00 UTC)
    utc = lambda *t: calendar.timegm(t + (0,) * (6 - len(t)))
    def eastern(t):
        return time.gmtime(t - (4 if utc(2027, 3, 14, 7) <= t < utc(2027, 11, 7, 6) else 5) * 3600)
    check("day words around DST", [clock_text(t, now, eastern) for now, t in (
              (utc(2027, 3, 14, 4, 30), utc(2027, 3, 15, 4, 15)), (utc(2027, 3, 14, 4, 30), utc(2027, 3, 14, 11, 30)),
              (utc(2027, 11, 7, 4, 30), utc(2027, 11, 8, 12, 30)), (utc(2027, 11, 8, 4, 30), utc(2027, 11, 6, 16)))],
          ["MON 00:15", "TMR 07:30", "TMR 07:30", "YDAY 12:00"])
    # the clock going back
    check("no free progress from a clock behind", changed([100, 1000000], spec, 101, 999990), [101, 999990])
    a, clock, _ = sample_app(values={"genshin": [100, T0]})
    clock[0] = T0 - 86400                                      # the PC was a day ahead and has been put right
    check("clock back: not full, not lower", a.snapshot()["cur"], 100)
    clock[0] += 4800
    check("and refilling goes on", (a.snapshot()["cur"], a.s["timers"]["genshin"]), (110, [100, T0 - 86400]))
    clock[0] = T0 + 60
    check("nothing is lost when the old time comes round", a.snapshot()["cur"], 200)    # not back to 100
    a, clock, _ = sample_app(values={"genshin": [100, T0]})
    clock[0] = T0 - 8 * 3600                                   # wrong for a moment only
    a.snapshot()
    clock[0] = T0 + 480
    check("put right again: nothing extra", (a.snapshot()["cur"], a.s["timers"]["genshin"]), (101, [100, T0]))
    a, clock, _ = sample_app()
    a.on_key("F16")
    clock[0] -= 3600
    s = a.snapshot()
    check("note and hint do not outlast a clock step", (s["note"], s["hint"]), ("", False))
    # keys
    a, clock, rang = sample_app()
    s = a.snapshot()
    check("starts unset", (s["mode"], s["cur"], s["pos"], s["n"]), ("unset", None, 1, 4))
    a.on_key("F14"); check("nothing to take off yet", (a.snapshot()["note"], a.s["timers"]), ("SET A VALUE FIRST", {}))
    a.on_key("F16"); s = a.snapshot()
    check("full", (s["mode"], s["cur"], s["at"]), ("full", 200, "12:00"))
    a.on_key("F14"); s = a.snapshot()
    check("take off", (s["cur"], s["left"], s["at"], s["note"]), (180, "2H 40M", "14:40", "TOOK OFF 20"))
    a.on_key("F15"); a.on_key("PLUS1"); a.on_key("MINUS1"); a.on_key("MINUS1")
    check("add 10, +1, -1, -1", a.snapshot()["cur"], 189)
    a.on_key("F15"); a.on_key("F15"); a.on_key("F15")
    check("adding stops at full", (a.snapshot()["cur"], a.snapshot()["note"]), (200, "ALREADY FULL"))
    a.on_key("F16"); check("full -> zero", a.snapshot()["cur"], 0)
    a.on_key("F14"); check("not below zero", (a.snapshot()["cur"], a.snapshot()["note"]), (0, "LESS THAN 20"))
    a.on_key("MINUS1"); check("already empty", a.snapshot()["note"], "ALREADY 0")
    a.on_key("F16"); check("not full -> full", a.snapshot()["cur"], 200)
    a.on_key("UNDO"); check("undo", (a.snapshot()["cur"], a.snapshot()["note"]), (0, "UNDONE"))
    a.on_key("UNDO"); check("undo again", a.snapshot()["cur"], 200)
    a.on_key("F13"); check("next timer", (a.snapshot()["pos"], a.snapshot()["cur"], a.snapshot()["others"]), (2, None, 1))
    a.on_key("UNDO"); check("undo goes to the timer it changed", a.snapshot()["pos"], 1)
    for _ in range(30):
        a.on_key("UNDO")
    check("undo runs out at never set", (a.snapshot()["mode"], a.snapshot()["note"]), ("unset", "NOTHING TO UNDO"))
    for _ in range(40):
        a.on_key("PLUS1")
    check("undo list is bounded", len(a.s["undo"]), MAX_UNDO)
    for _ in range(4):
        a.on_key("F13")
    check("round again", a.snapshot()["pos"], 1)
    check("no beep by default, nor for setting by hand", rang, [])
    # near full, full, the beep
    a, clock, rang = sample_app({"beep": True}, {"genshin": [179, T0]})
    check("below the warning", a.snapshot()["near"], False)
    clock[0] += 480
    check("amber from 90%", (a.snapshot()["cur"], a.snapshot()["near"], rang), (180, True, []))
    clock[0] = T0 + 21 * 480
    s = a.snapshot()
    a.snapshot()
    check("one beep when it fills", (s["mode"], len(rang)), ("full", 1))
    clock[0] += 1
    check("flashes", a.snapshot()["blink"] != s["blink"], True)
    a.on_key("F16"); a.on_key("F16"); a.snapshot()
    check("set by hand: no more beeps", len(rang), 1)
    a, clock, rang = sample_app({"beep": True}, {"genshin": [200, T0 - 9000]})
    a.snapshot()
    check("already full at start: quiet", rang, [])
    check("closed for a day: full", sample_app(values={"genshin": [0, T0 - 2 * 86400]})[0].snapshot()["mode"], "full")
    # options and saved values that make no sense
    a, _, _ = sample_app({"use": 7, "warn": "x", "beep": "yes", "timers": "genshin"})
    check("clamped", (a.warn, a.beep_on, [t["use"] for t in a.specs]), (90, False, [20, 40, 60, 40]))
    check("broken saved values", [good_state(v) for v in (None, [1], [1, "x"], [-1, 0], [True, 1], [5, T0])],
          [False] * 5 + [True])
    a, _, _ = sample_app({"timers": []})
    a.on_key("F14")
    check("no timers", a.snapshot()["mode"], "none")
    # names
    a, _, _ = sample_app({"timers": ["體力=100,5"]})
    check("no Windows font: a Latin stand-in", a.snapshot()["name"], ("S", "CUSTOM"))
    b, _, _ = sample_app({"timers": ["體力=100,5"]}, text=BoxText())
    check("CJK through the font", b.snapshot()["name"][0], "R")
    # two long names that differ only at the end are two timers
    specs, bad = parse_timers(["Honkai Star Rail account 1=300,6", "Honkai Star Rail account 2=300,6"])
    check("long names stay apart", (len(specs), bad, [t["name"] for t in specs]), (2, 0, ["Honkai Star Rail account"] * 2))
    check("short names keep their saved key", parse_line("My Game=10,1")["key"], "c:my game")
    # nothing on the top two lines runs into its neighbour
    def patch(cv, x0, x1, y0, y1):
        return b"".join(bytes(cv.px[(y * W + x0) * 3:(y * W + x1 + 1) * 3]) for y in range(y0, y1 + 1))
    hit = []
    for pid, preset in PRESETS.items():
        s = sample_app({"timers": [pid]}, {pid: [1, T0]})[0].snapshot()
        end = L + smooth_width(preset[1], 7) + 2
        for n in (1, 11):
            if patch(render(s), L, end, 13, 23) != patch(render(dict(s, others=n)), L, end, 13, 23):
                hit.append((pid, n))
    check("others-full text clear of the label", hit, [])
    for lines in (["Honkai account number %d=10,1" % i for i in range(12)], ["帳號很長很長很長的體力 %d=10,1" % i for i in range(12)]):
        a, _, _ = sample_app({"timers": lines}, text=BoxText())
        hit = []
        for t in a.specs:
            a.s["sel"] = t["key"]
            s = a.snapshot()
            start = R - smooth_width("%d/%d" % (s["pos"], s["n"]), 8, 0.14) - 2
            bare = dict(s, name=("S", ""))
            if patch(render(s), start, X1, 0, 12) != patch(render(bare), start, X1, 0, 12):
                hit.append(s["pos"])
        check("name clear of the counter (%s)" % s["name"][0], hit, [])
    # every state draws inside the safe area
    states = [p for _, p in previews()] + [a.snapshot(), b.snapshot(), sample_app({"timers": []})[0].snapshot(),
                                           sample_app({"timers": ["?"]})[0].snapshot()]
    big = "A VERY LONG NAME FOR A TIMER=100000,10080,100000"
    key = parse_line(big)["key"]
    for values in ({}, {key: [99999, T0]}, {key: [100000, T0]}, {key: [0, T0]}):
        a, clock, _ = sample_app({"timers": [big, "genshin"]}, dict(values, genshin=[200, T0]))
        a.hint_until = T0 + HINT_S
        for _ in range(3):
            states.append(a.snapshot())
            clock[0] += 3
        a.hint_until = 0
        a.bad = 3
        states.append(a.snapshot())
    check("nothing outside the safe area", [(i, st["mode"]) for i, st in enumerate(states) if outside(render(st))], [])
    print("stamina sim: ok" if ok else "stamina sim: FAILED")
    return ok
