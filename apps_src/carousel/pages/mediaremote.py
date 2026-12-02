"""ROG AZOTH II media remote.

Three transport buttons for whatever is playing on this PC: previous track, play / pause, next track. A press
sends the ordinary Windows media key, so it works with any player that listens to those keys (Spotify, browsers,
the Windows media overlay). The page cannot know what is playing: it shows no track title and no volume.
Keys (only these are swallowed, normal typing is untouched):
  F9 previous track   F10 play / pause   F11 next track   F12 quit
Nothing is read and nothing leaves this PC: the page only presses VK_MEDIA_PREV_TRACK / PLAY_PAUSE / NEXT_TRACK.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F10", "INS+LEFT": "F9", "INS+RIGHT": "F11"}
# key -> (button, virtual-key code, what the footer says)
ACTIONS = {"F9": (0, 0xB1, "PREVIOUS TRACK"), "F10": (1, 0xB3, "PLAY / PAUSE"), "F11": (2, 0xB0, "NEXT TRACK")}
LIT_S, NOTE_S = 1.5, 4.0       # how long the pressed button stays lit, and how long the footer names the action

def send_media(vk):
    """Press and release one media key for the whole system. True when it was sent, False away from Windows.
    The kit's keyboard hook ignores injected keys, so this press does not come back to the app."""
    if os.name != "nt":
        return False
    try:
        u = ctypes.WinDLL("user32")
        u.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_uint32, ctypes.c_size_t]
        u.keybd_event.restype = None
        u.keybd_event(vk, 0, 0x1, 0)                           # KEYEVENTF_EXTENDEDKEY: key down
        u.keybd_event(vk, 0, 0x1 | 0x2, 0)                     # ... | KEYEVENTF_KEYUP
        return True
    except Exception:
        return False

class App:
    def __init__(self, send=None, mono=time.monotonic, persist=True):
        self.send, self.mono, self.persist = send or send_media, mono, persist     # nothing to save: no settings
        self.btn, self.at, self.ok, self.sent = -1, 0.0, True, 0
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        if key not in ACTIONS:
            return
        self.btn, vk, _ = ACTIONS[key]
        try:
            self.ok = bool(self.send(vk))
        except Exception:
            self.ok = False
        self.sent += self.ok
        self.at = self.mono()
    def snapshot(self):
        age = self.mono() - self.at if self.btn >= 0 else NOTE_S
        return dict(lit=self.btn if age < LIT_S else -1, note=self.btn if age < NOTE_S else -1, ok=self.ok)

ACCENT = SYS_PINK
NOTES = [a[2] for a in sorted(ACTIONS.values())]

def tri(cv, x, y, w, h, c, left=False):
    """A filled triangle w x h pointing right (or left)."""
    for r in range(h):
        n = max(1, int(w * (1 - abs((r + 0.5) / h * 2 - 1)) + 0.5))
        cv.rect(x + w - n if left else x, y + r, n, 1, c)

def icon(cv, kind, cx, cy, c):
    """Previous (0), play / pause (1) or next (2), 17 x 13 pixels around (cx, cy)."""
    x, y = cx - 8, cy - 6
    if kind == 0:
        cv.rect(x, y, 2, 13, c); tri(cv, x + 3, y, 7, 13, c, True); tri(cv, x + 10, y, 7, 13, c, True)
    elif kind == 2:
        tri(cv, x, y, 7, 13, c); tri(cv, x + 7, y, 7, 13, c); cv.rect(x + 15, y, 2, 13, c)
    else:
        tri(cv, x, y, 8, 13, c); cv.rect(x + 10, y, 3, 13, c); cv.rect(x + 14, y, 3, 13, c)

def render(s):
    cv = Canvas()
    header(cv, "MEDIA KEYS", ACCENT)
    for i, name in enumerate(("F9", "F10", "F11")):
        x, lit = X0 + 1 + i * 40, s["lit"] == i
        cv.rrect(x, 15, 37, 43, 6, (ACCENT if s["ok"] else SYS_ORANGE) if lit else GRAY6)
        icon(cv, i, x + 18, 36, BLACK if lit else LABEL)
        csmooth(cv, ins_label(name, INS_KEYS), 63, 7, LABEL if lit else LABEL2, 0.16, x + 18)
    if s["note"] < 0:
        for i, name in enumerate(("PREV", "PLAY", "NEXT")):
            csmooth(cv, name, 77, 7, GRAY2, 0.15, X0 + 19 + i * 40)
    elif s["ok"]:
        footer(cv, NOTES[s["note"]], LABEL2)
    else:
        footer(cv, "COULD NOT SEND KEY", SYS_ORANGE)
    return cv

def previews():
    t = [100.0]
    a = App(send=lambda vk: True, mono=lambda: t[0], persist=False)
    one = a.snapshot()
    a.on_key("F10")
    two = a.snapshot()
    a.on_key("F11")
    return [("1_ready.png", one), ("2_play_pause.png", two), ("3_next.png", a.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    t, sent = [50.0], []
    def send(vk):
        sent.append(vk); return True
    a = App(send=send, mono=lambda: t[0], persist=False)
    check("nothing lit at first", a.snapshot(), dict(lit=-1, note=-1, ok=True))
    for key in ("F9", "F10", "F11"):
        a.on_key(key)
    check("the three media keys, in order", sent, [0xB1, 0xB3, 0xB0])
    check("the pressed button lights up", a.snapshot(), dict(lit=2, note=2, ok=True))
    t[0] += LIT_S - 0.1
    check("still lit just before the time is up", a.snapshot()["lit"], 2)
    t[0] += 0.2
    check("then only the footer names it", (a.snapshot()["lit"], a.snapshot()["note"]), (-1, 2))
    t[0] += NOTE_S
    check("and then the page is quiet again", a.snapshot(), dict(lit=-1, note=-1, ok=True))
    a.on_key("F9"); t[0] += 0.5; a.on_key("F10")
    check("a second press moves the light", (a.snapshot()["lit"], a.sent), (1, 5))
    a.on_key("F5")
    check("other keys do nothing", (sent[-1], len(sent), a.snapshot()["lit"]), (0xB3, 5, 1))
    b = App(send=lambda vk: False, mono=lambda: t[0], persist=False)
    b.on_key("F10")
    check("a key that could not be sent is reported", (b.snapshot()["ok"], b.sent), (False, 0))
    c = App(send=lambda vk: 1 // 0, mono=lambda: t[0], persist=False)
    c.on_key("F11")
    check("a failing sender does not crash the page", c.snapshot(), dict(lit=2, note=2, ok=False))
    check("away from Windows nothing is sent", send_media(0xB3) if os.name != "nt" else False, False)
    check("footer texts in button order", NOTES, ["PREVIOUS TRACK", "PLAY / PAUSE", "NEXT TRACK"])
    d = App(persist=False)
    render(d.snapshot())
    for sn in (a.snapshot(), b.snapshot(), c.snapshot(), dict(lit=0, note=0, ok=True)):
        render(sn)
    for _, sn in previews():
        render(sn)
    print("mediaremote sim:", "ok" if ok else "FAILED")
    return ok
