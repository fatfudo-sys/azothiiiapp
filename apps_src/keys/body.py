"""ROG AZOTH II key display -- shows the keys you press on the keyboard's own screen.

Big keycaps: the keys held right now (e.g. CTRL + C); when nothing is held, the LAST combination stays up, dimmed,
because the screen refreshes only ~1.8x/s and quick taps would be missed otherwise. Below: the last few keys,
and in the corner how many keys were pressed since the start. SHORTCUTS mode leaves out plain typing (letters,
digits, punctuation, space without Ctrl / Alt / Win), so text you type on stream or in a recording stays private.
PRIVACY: nothing is recorded or saved. Key names are kept in memory only for the screen (the last few), the count
is a number, and the only thing written to disk is the chosen display mode. Nothing leaves this PC.
Typing is never swallowed: keys are only observed (`watch_key`). F9-F11 are this app's own keys and are not shown.
Keys (only these are swallowed, normal typing is untouched):
  INS big view / with history   INS+ENTER all keys / shortcuts only   INS+BACKSPACE clear history and count
  spare keys: F9 view   F10 all / shortcuts   F11 clear   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: collections
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): tap = view, INS+ENTER = all keys / shortcuts only, INS+BACKSPACE = clear
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "F11"}
EVENTS = queue.SimpleQueue()                   # key codes from the hook, read by the main loop
HISTORY = 10                                   # key names kept for the strip, in memory only

def watch_key(vk):
    """Called by the keyboard hook for every key press. Only hands the code on; never blocks, never swallows."""
    EVENTS.put(vk)

NAMES = {0x08: "BKSP", 0x09: "TAB", 0x0D: "ENTER", 0x10: "SHIFT", 0x11: "CTRL", 0x12: "ALT", 0x13: "PAUSE",
         0x14: "CAPS", 0x1B: "ESC", 0x20: "SPACE", 0x21: "PGUP", 0x22: "PGDN", 0x23: "END", 0x24: "HOME",
         0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x2C: "PRTSC", 0x2D: "INS", 0x2E: "DEL",
         0x5B: "WIN", 0x5C: "WIN", 0x5D: "MENU", 0x6A: "NUM*", 0x6B: "NUM+", 0x6D: "NUM-", 0x6E: "NUM.",
         0x6F: "NUM/", 0x90: "NUMLK", 0x91: "SCRLK", 0xA0: "SHIFT", 0xA1: "SHIFT", 0xA2: "CTRL", 0xA3: "CTRL",
         0xA4: "ALT", 0xA5: "ALT", 0xBA: "SEMI", 0xBB: "EQUAL", 0xBC: "COMMA", 0xBD: "MINUS", 0xBE: "DOT",
         0xBF: "SLASH", 0xC0: "TILDE", 0xDB: "LBRK", 0xDC: "BSLASH", 0xDD: "RBRK", 0xDE: "QUOTE"}
for _i in range(26): NAMES[0x41 + _i] = chr(65 + _i)
for _i in range(10): NAMES[0x30 + _i] = str(_i); NAMES[0x60 + _i] = "NUM" + str(_i)
for _i in range(12): NAMES[0x70 + _i] = "F" + str(_i + 1)
MODS = ("CTRL", "ALT", "SHIFT", "WIN")         # shown first, in this order
OWN = set(KEYS)                                # this app's keys: swallowed, and not shown (INS chords arrive as these)

def typing_key(vk):
    """A key that types a character: letters, digits, punctuation, space, number pad digits and operators."""
    return vk == 0x20 or 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A or 0x60 <= vk <= 0x6F or 0xBA <= vk <= 0xC0 \
        or 0xDB <= vk <= 0xDE

def order(names):
    """Key names without repeats, modifiers first (CTRL ALT SHIFT WIN), the others in the order pressed."""
    out = list(dict.fromkeys(names))
    out.sort(key=lambda n: MODS.index(n) if n in MODS else len(MODS))
    return tuple(out)

def key_is_down(vk):
    """Is the key down right now? Windows only; elsewhere every key counts as released."""
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
    except (AttributeError, OSError):
        return False

class App:
    def __init__(self, events=None, is_down=key_is_down, mono=time.monotonic, persist=True, saved=None):
        self.events = EVENTS if events is None else events
        self.is_down, self.mono, self.persist = is_down, mono, persist
        d = {"big": False, "shortcuts": False}                 # the display mode: the only thing ever saved
        s = saved if saved is not None else load_settings(d) if persist else d
        self.s = {k: s[k] if type(s.get(k)) is bool else v for k, v in d.items()}
        self.held = {}                                         # vk -> name, in the order they were pressed
        self.last, self.history, self.count = (), collections.deque(maxlen=HISTORY), 0
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        if key == "F9":
            self.s["big"] = not self.s["big"]
        elif key == "F10":
            self.s["shortcuts"] = not self.s["shortcuts"]
            self.last = ()
        elif key == "F11":
            self.last, self.count = (), 0
            self.history.clear()
        if self.persist and key in ("F9", "F10"):
            save_settings(self.s)
        self.hint_until = self.mono() + 5
    def _down(self, vk):
        try:
            return bool(self.is_down(vk))
        except Exception:
            return False                                       # cannot tell: treat it as a quick tap
    def down(self, vk, mods=None):
        """One key press. `mods`: modifiers pressed earlier in the same batch and already released, so that a
        quick CTRL+C that came and went between two frames still shows as CTRL + C."""
        mods = {} if mods is None else mods
        name = NAMES.get(vk)
        if not name or vk in OWN or vk in self.held:          # unknown, this app's own key, or already held
            return
        self.count += 1
        if self._down(vk):
            self.held[vk] = name
        keys = dict(mods); keys.update(self.held); keys[vk] = name
        if name in MODS:
            mods[vk] = name
        else:
            mods.clear()
        if self.s["shortcuts"] and typing_key(vk) and not any(n in ("CTRL", "ALT", "WIN") for n in keys.values()):
            return                                             # plain typing: counted, never shown
        self.last = order(keys.values())
        self.history.append(name)
    def pump(self):
        """Forget the keys that are no longer down, then take the key presses the hook saw since the last frame."""
        for vk in list(self.held):
            if not self._down(vk):
                del self.held[vk]
        mods = {}
        while True:
            try:
                self.down(self.events.get_nowait(), mods)
            except queue.Empty:
                break
    def snapshot(self):
        self.pump()
        held = bool(self.last) and order(self.held.values()) == self.last      # every key of it still down
        return dict(combo=list(self.last), held=held, history=list(self.history), count=self.count,
                    big=self.s["big"], shortcuts=self.s["shortcuts"], hint=self.mono() < self.hint_until)

ACCENT = SYS_TEAL
GAP = 9                                        # room for the + between two keycaps

def layout(names, sizes, width):
    """(size, rows): the largest text size at which the keycaps fit in one row, or else in two rows."""
    def row_w(row, size):
        return sum(smooth_width(n, size, 0.16) + 8 for n in row) + GAP * (len(row) - 1)
    for size in sizes:
        if row_w(names, size) <= width:
            return size, [names]
    for size in sizes:
        h = (len(names) + 1) // 2
        rows = [names[:h], names[h:]]
        if len(names) > 1 and all(row_w(r, size) <= width for r in rows):
            return size, rows
    return sizes[-1], [names[:(len(names) + 1) // 2], names[(len(names) + 1) // 2:]] if len(names) > 1 else [names]

def keycaps(cv, names, top, height, sizes, held):
    size, rows = layout(names, sizes, R - L + 1)
    cap_h = size + 8
    pitch = cap_h + 4
    y = top + (height - (len(rows) * pitch - 4)) // 2
    fill, text = (GRAY4, LABEL) if held else (GRAY6, LABEL2)
    for row in rows:
        widths = [smooth_width(n, size, 0.16) + 8 for n in row]
        x = CX - (sum(widths) + GAP * (len(row) - 1)) // 2
        for i, (n, w) in enumerate(zip(row, widths)):
            name = n
            while smooth_width(name, size, 0.16) + 8 > R - L + 1 and len(name) > 1:
                name = name[:-1]
            cv.rrect(max(X0, x), y, min(w, X1 - X0 + 1), cap_h, 4, fill)
            if held:
                cv.rframe(max(X0, x), y, min(w, X1 - X0 + 1), cap_h, 4, ACCENT, 1.2)
            draw_smooth(cv, name, max(X0, x) + 4, y + 4, size, text, 0.16)
            x += w
            if i < len(row) - 1:
                csmooth(cv, "+", y + 4 + (size - 9) // 2 - 1, 9, GRAY1, 0.16, x + GAP / 2.0)
                x += GAP
        y += pitch

def render(s):
    cv = Canvas()
    header(cv, "SHORTCUTS" if s["shortcuts"] else "KEYS", ACCENT, str(s["count"]))
    top, height = (13, 62) if s["big"] else (13, 52)
    if not s["combo"]:
        csmooth(cv, "PRESS A KEY", top + height // 2 - 5, 10, GRAY2, 0.16)
    else:
        sizes = (20, 18, 16, 14, 12, 10, 8) if s["big"] else (14, 12, 10, 8, 7)
        keycaps(cv, s["combo"], top, height, sizes, s["held"])
    if s["hint"]:
        footer(cv, "INS VIEW  INS+ENTER FILTER")
    elif not s["big"] and s["history"]:                        # the last keys, newest on the right
        toks, width = [], 0
        for name in reversed(s["history"]):
            w = smooth_width(name, 7) + 6
            if width + w > R - L + 6:
                break
            toks.append(name); width += w
        x = L
        for i, name in enumerate(reversed(toks)):
            draw_smooth(cv, name, x, 77, 7, LABEL if i == len(toks) - 1 else GRAY1, 0.15)
            x += smooth_width(name, 7) + 6
    return cv

class Keyboard:
    """Stand-in for the hook and GetAsyncKeyState: press() queues a key, release() lets it go."""
    def __init__(self):
        self.q, self.downs = queue.SimpleQueue(), set()
    def press(self, *vks):
        for vk in vks:
            self.q.put(vk); self.downs.add(vk)
    def release(self, *vks):
        for vk in vks or list(self.downs):
            self.downs.discard(vk)
    def tap(self, *vks):
        for vk in vks:
            self.press(vk); self.release(vk)
    def is_down(self, vk):
        return vk in self.downs

def _app(**kw):
    kb = Keyboard()
    a = App(events=kb.q, is_down=kb.is_down, mono=lambda: 0.0, persist=False, **kw)
    a.hint_until = -1
    return a, kb

def previews():
    a, kb = _app()
    kb.tap(0x48, 0x45, 0x4C, 0x4C, 0x4F, 0x20, 0x57, 0x4F, 0x52, 0x4C, 0x44)
    a.snapshot()
    kb.press(0xA2, 0xA0, 0x54)                                 # CTRL + SHIFT + T, held
    one = a.snapshot()
    kb.release()
    a.snapshot()
    kb.press(0x5B, 0xA0, 0x53)
    a.snapshot(); kb.release()
    two = a.snapshot()                                         # released: the last one stays, dimmed
    b, kb = _app(saved={"big": True, "shortcuts": True})
    kb.tap(0x50, 0x41, 0x53, 0x53)                             # typing is left out in SHORTCUTS mode
    kb.press(0xA2, 0xA4, 0x2E)
    b.count = 1342
    three = b.snapshot()
    return [("1_combo.png", one), ("2_last.png", two), ("3_shortcuts_big.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    a, kb = _app()
    s = a.snapshot()
    check("idle", (s["combo"], s["held"], s["count"], s["history"]), ([], False, 0, []))
    kb.press(0xA2, 0xA0, 0x43)                                 # the first version's preview: CTRL, SHIFT, C held
    s = a.snapshot()
    check("held combo, modifiers first", (s["combo"], s["held"], s["count"]), (["CTRL", "SHIFT", "C"], True, 3))
    kb.release(0x43)
    s = a.snapshot()
    check("partly released: still the combo, dimmed", (s["combo"], s["held"]), (["CTRL", "SHIFT", "C"], False))
    kb.release()
    kb.tap(0x48, 0x45, 0x4C, 0x4C, 0x4F)
    s = a.snapshot()
    check("quick taps: the last one stays", (s["combo"], s["held"], s["count"]), (["O"], False, 8))
    check("history", s["history"][-5:], ["H", "E", "L", "L", "O"])
    kb.press(0x41); a.snapshot(); kb.q.put(0x41)               # auto-repeat of a held key
    check("auto-repeat counts once", a.snapshot()["count"], 9)
    kb.release()
    for _ in range(20):
        kb.tap(0x5A)
    check("history keeps only the last few", len(a.snapshot()["history"]), HISTORY)
    kb.tap(0x78, 0x79, 0x7A, 0xFF, 0x07)
    check("own F keys and unknown codes are not shown", (a.snapshot()["count"], a.snapshot()["combo"]), (29, ["Z"]))
    kb.tap(0x2D)
    check("INS shows", a.snapshot()["combo"], ["INS"])
    kb.press(0xA4); kb.press(0x09); a.snapshot(); kb.release(0x09); kb.press(0x09)
    check("ALT held, TAB again", a.snapshot()["combo"], ["ALT", "TAB"])
    kb.release()
    a.on_key("F10")
    kb.tap(0x50, 0x57, 0x31, 0x20, 0xBE)
    s = a.snapshot()
    check("shortcuts mode hides plain typing", (s["combo"], s["history"][-1], s["count"], s["shortcuts"]),
          ([], "TAB", 37, True))
    kb.press(0xA0); kb.press(0x41)
    check("shift + letter is typing too", a.snapshot()["combo"], ["SHIFT"])
    kb.release()
    kb.press(0xA2); kb.press(0x56)
    check("a shortcut shows", a.snapshot()["combo"], ["CTRL", "V"])
    kb.release(); kb.tap(0x70)
    check("function keys show", a.snapshot()["combo"], ["F1"])
    a.on_key("F11")
    s = a.snapshot()
    check("clear", (s["combo"], s["history"], s["count"]), ([], [], 0))
    a.on_key("F9")
    check("big view", (a.snapshot()["big"], a.s), (True, {"big": True, "shortcuts": True}))
    b, _ = _app(saved={"big": "yes", "shortcuts": True, "history": ["A"]})
    check("saved mode, wrong types ignored, nothing else read", b.s, {"big": False, "shortcuts": True})
    check("broken key reader counts as released", (App(events=queue.SimpleQueue(), is_down=lambda vk: 1 / 0,
                                                        persist=False).snapshot()["held"]), False)
    check("watch_key only queues", (watch_key(0x41), EVENTS.get_nowait()), (None, 0x41))
    check("typing keys", [typing_key(v) for v in (0x41, 0x35, 0x20, 0xBE, 0x0D, 0x70, 0xA2, 0x25)],
          [True, True, True, True, False, False, False, False])
    check("INS chords", ins_table(KEYS, INS_KEYS),
          {"INS": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "F11", "INS+1": "F9", "INS+2": "F10", "INS+3": "F11",
           "INS+ESC": "QUIT"})
    long = dict(s, combo=["CTRL", "ALT", "SHIFT", "WIN", "PRTSC", "BSLASH"], held=True, history=["BSLASH"] * 9)
    check("six keycaps fit", all(len(r) <= 3 for r in layout(long["combo"], (14, 12, 10, 8, 7), R - L + 1)[1]), True)
    for _, sn in previews() + [("", s), ("", long), ("", dict(long, big=True)), ("", dict(s, hint=True)),
                               ("", dict(long, combo=["NUMLK"] * 9))]:
        render(sn)
    print("keys sim:", "ok" if ok else "FAILED")
    return ok
