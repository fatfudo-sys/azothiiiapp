"""ROG AZOTH II Omni Moods -- OMNI's helmet, big, with a face that follows how you type.

The whole screen is OMNI's round head (like the real mascot: a metal sphere, a bezel ring round a black round screen,
tilted red ear pods, a tab on top, dark cups at the sides), his face screen shows one of 32 named
expressions (READY TO ROCK, CHILLED OUT, IN LOVE ...) and the name is written small at the bottom. His ear pods flash
red for a moment whenever the face changes. In AUTO mode the face reacts to your typing speed, to pauses, to
Backspace storms, to the time of day and to the top of the hour; in MANUAL mode you choose.
Your typing is only counted (how many presses, how many Backspaces): which keys, and what you write, is never
looked at, kept or saved. Nothing you type is swallowed.
Keys (only INS chords and F keys are taken, normal typing is untouched):
  INS or INS+RIGHT next face   INS+LEFT previous   INS+UP / INS+DOWN next / previous group   INS+SPACE random face
  INS+ENTER AUTO <-> MANUAL (also lets go of a pinned face)   INS+BACKSPACE gallery of 6 faces at a time
  gallery: INS+LEFT / RIGHT / UP / DOWN choose, INS pin the chosen face (AUTO pauses), INS+BACKSPACE leave,
  INS+ENTER unpin and leave   INS+ESC or F12 quit
  spare keys: F9 = INS   F8 = INS+RIGHT   F10 = INS+ENTER   F11 = INS+BACKSPACE
Settings (store page, options): mode, sensitivity, random fun faces and how often, a pinned face.
ROG and OMNI belong to ASUS; this is a fan-made tool.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: collections, datetime, random
# uses: omniface
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN",
        0x20: "SPACE", 0x08: "BACK", 0x0D: "ENTER"}              # the plain keys are only ever used as INS chords
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "RIGHT", "INS+LEFT": "LEFT", "INS+UP": "UP", "INS+DOWN": "DOWN",
            "INS+SPACE": "SPACE", "INS+BACKSPACE": "BACK", "INS+ENTER": "ENTER", "INS+1": None, "INS+2": None,
            "INS+3": None}
ALIAS = {"F9": "INS", "F8": "RIGHT", "F10": "ENTER", "F11": "BACK"}   # spare keys act as the chords

# ---------------------------------------------------------------- what the hook may tell us
MARKS = queue.SimpleQueue()                    # 1 = a key was pressed, 2 = Backspace was pressed. Never which key.
COUNTED = set(range(0x30, 0x3A)) | set(range(0x41, 0x5B)) | set(range(0x60, 0x70)) | {0x20, 0x0D, 0x09} \
    | set(range(0xBA, 0xC1)) | set(range(0xDB, 0xE0))

def watch_key(vk):
    """Called by the hook for every key press: keep only 'a key' or 'a Backspace', then forget the key code."""
    if vk == 0x08:
        MARKS.put(2)
    elif vk in COUNTED:
        MARKS.put(1)

# ---------------------------------------------------------------- the expressions
GROUPS = ("COOL", "LOVE", "HAPPY", "FOCUS", "TIRED", "SHOCK", "OTHER")
GCOL = (SYS_CYAN, SYS_PINK, SYS_YELLOW, SYS_GREEN, SYS_INDIGO, SYS_ORANGE, SYS_TEAL)
# id | name on the screen | face in omniface | group | short name for the gallery
MOODS_TXT = """
ready_to_rock|READY TO ROCK|ready_to_rock|0|ROCK
chilled_out|CHILLED OUT|chilled_out|0|CHILL
smug|SMUG|smug|0|SMUG
brave|BRAVE|brave2|0|BRAVE
in_love|IN LOVE|in_love|1|LOVE
thank_you|THANK YOU|thanks2|1|THANKS
hug|HUG|hug2|1|HUG
crush|CRUSH|crush|1|CRUSH
party_time|PARTY TIME|party_time|2|PARTY
lucky|LUCKY|lucky|2|LUCKY
genius|GENIUS|genius|2|GENIUS
cheer|CHEER|cheer|2|CHEER
giggles|GIGGLES|giggles|2|GIGGLE
hello|HELLO|hello|2|HELLO
focused|FOCUSED|focused|3|FOCUS
studying|STUDYING|study2|3|STUDY
hacking|HACKING|hacking|3|HACK
loading|LOADING|loading2|3|LOAD
sleepy|SLEEPY|sleepy2|4|SLEEPY
yawn|YAWN|yawn2|4|YAWN
bored|BORED|bored|4|BORED
stressed|STRESSED|stressed2|4|STRESS
tired|TIRED|tired|4|TIRED
shocked|SHOCKED|wow|5|SHOCK
oops|OOPS|oops2|5|OOPS
salty|SALTY|salty2|5|SALTY
rage|RAGE|angry|5|RAGE
scared|SCARED|scared2|5|SCARED
ghost|GHOST|ghost2|6|GHOST
alien|ALIEN|alien2|6|ALIEN
robot|ROBOT|robot2|6|ROBOT
cat|CAT|cat2|6|CAT
"""
MOODS = [tuple(int(v) if k == 3 else v for k, v in enumerate(ln.split("|"))) for ln in MOODS_TXT.strip().splitlines()]
IDX = {m[0]: i for i, m in enumerate(MOODS)}
N = len(MOODS)
GSTART = [next(i for i, m in enumerate(MOODS) if m[3] == g) for g in range(len(GROUPS))]
FUN = [i for i, m in enumerate(MOODS) if m[3] in (2, 6) and m[0] != "hello"]       # the random fun faces

# ---------------------------------------------------------------- timing (seconds; the sensitivity option scales them)
HINT_S, MSG_S, FLASH_S, DWELL_S = 6.0, 1.6, 1.2, 2.0       # key hint, mode message, ear pod flash, least time per face
RATE_WIN, RATE_KEYS = 3.0, 18                              # 18 presses in 3 s = 6 keys a second: READY TO ROCK
ROCK_HOLD = 3.0
BS_WIN, BS_KEYS, BS_HOLD = 10.0, 8, 6.0                    # 8 Backspaces in 10 s: STRESSED, twice that: SALTY
CHILL_S, SLEEP_S, EVENING = 45.0, 180.0, 19                # quiet this long: CHILLED OUT (TIRED in the evening), SLEEPY
SHOCK_S, HELLO_S, PARTY_S, FUN_S, PEEK_S = 2.0, 4.0, 20.0, 10.0, 8.0
GAL_IDLE_S, OPTS_S = 30.0, 4.0
SENS = {"slow": 1.5, "normal": 1.0, "fast": 0.67}
OPTS = {"mode": "auto", "sensitivity": "normal", "fun": True, "fun_every": 5, "pinned": "none"}

def clean_opts(o):
    """Options from the store page, forced into range (a wrong value keeps its default)."""
    out = dict(OPTS)
    if isinstance(o, dict):
        for k, ok in (("mode", ("auto", "manual")), ("sensitivity", tuple(SENS)), ("pinned", ("none",) + tuple(IDX))):
            if o.get(k) in ok:
                out[k] = o[k]
        if isinstance(o.get("fun"), bool):
            out["fun"] = o["fun"]
        v = o.get("fun_every")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out["fun_every"] = min((3, 5, 10), key=lambda c: abs(c - v))
    return out

class App:
    def __init__(self, clock=time.monotonic, local=None, rng=None, persist=True, opts=None):
        self.clock, self.rng, self.persist = clock, rng or random.Random(), persist
        self.local = local or datetime.datetime.now
        self.fixed_opts = opts
        self.opts = clean_opts(opts if opts is not None else load_options(OPTS) if persist else OPTS)
        self.seen = dict(self.opts)                                # option values as last read from the store page
        now = clock()
        self.opts_at = now
        self.mode = self.opts["mode"]
        self.pin = IDX.get(self.opts["pinned"])
        self.cur = 0                                               # the face of MANUAL mode
        self.face, self.since, self.flash_until, self.urgent = IDX["smug"], now, 0.0, False
        self.gallery, self.sel, self.gal_at = False, 0, now
        self.peek, self.peek_until = None, 0.0
        self.k_times, self.bs_times = collections.deque(), collections.deque()    # only when, never what
        self.last_key = now                                        # quiet is counted from the start
        self.shock_until = self.hello_until = self.rock_until = self.storm_until = self.fun_until = 0.0
        self.storm_face, self.fun_face = IDX["stressed"], IDX["party_time"]
        self.fun_next = now + self.opts["fun_every"] * 60.0
        self.msg, self.msg_until, self.hint_until = "", 0.0, now + HINT_S
        self.last_hello = load_settings({"hello": ""})["hello"] if persist else ""
        if self.pin is not None:
            self.face = self.pin

    def start(self):
        typing_paused.set()                                        # only function keys are swallowed; INS chords still work

    def stop(self):
        typing_paused.clear()

    def _save(self):
        if self.persist:
            save_settings({"hello": self.last_hello})              # a date: so the first typing of a day says hello once

    def f(self):
        return SENS[self.opts["sensitivity"]]

    # ---------------------------------------------------------- typing counts
    def drain(self, now, drop=0):
        """Take what the hook counted. `drop` (1 or 2): an INS chord of Backspace, Space or Enter was just counted
        as typing by the hook; forget that one mark."""
        got = []
        while True:
            try:
                got.append(MARKS.get_nowait())
            except queue.Empty:
                break
        if drop:
            for j in (len(got) - 1, len(got) - 2):
                if 0 <= j < len(got) and got[j] == drop:
                    del got[j]
                    break
        for kind in got:
            self.press(kind, now)

    def press(self, kind, now):
        """One press counted (kind 2 = Backspace). Wakes the first-of-the-day and the waking-up faces."""
        long_quiet = now - self.last_key >= SLEEP_S * self.f()
        self.last_key = now
        self.k_times.append(now)
        if kind == 2:
            self.bs_times.append(now)
        self._prune(now)
        today = self.local().date().isoformat()
        if self.last_hello != today:
            self.last_hello = today
            self.hello_until = now + HELLO_S
            self._save()
        elif long_quiet:
            self.shock_until = now + SHOCK_S

    def _prune(self, now):
        for q, win in ((self.k_times, BS_WIN), (self.bs_times, BS_WIN)):
            while q and now - q[0] > win:
                q.popleft()

    # ---------------------------------------------------------- options
    def reload_opts(self, now):
        if self.fixed_opts is not None or not self.persist or now - self.opts_at < OPTS_S:
            return
        self.opts_at = now
        self.set_opts(clean_opts(load_options(OPTS)), now)

    def set_opts(self, o, now):
        """New options: mode and pinned apply when the store page changed them, the rest is used as it is."""
        o = clean_opts(o)
        if o["mode"] != self.seen["mode"]:
            self._set_mode(o["mode"], now, say=False)
        if o["pinned"] != self.seen["pinned"]:
            self.pin = IDX.get(o["pinned"])
        if o["fun_every"] != self.seen["fun_every"]:
            self.fun_next = min(self.fun_next, now + o["fun_every"] * 60.0)
        self.seen, self.opts = dict(o), o

    # ---------------------------------------------------------- keys
    def say(self, text, now):
        self.msg, self.msg_until = text, now + MSG_S

    def _set_mode(self, mode, now, say=True):
        self.mode = mode
        self.peek = None
        if mode == "manual":
            self.cur = self.face
        if say:
            self.say(mode.upper(), now)

    def on_key(self, key):
        now = self.clock()
        self.drain(now, {"BACK": 2, "SPACE": 1, "ENTER": 1}.get(key, 0))
        key = ALIAS.get(key, key)
        self.gal_at = now
        if self.gallery:
            self._gallery_key(key, now)
        elif key == "ENTER":
            if self.pin is not None:
                self.pin = None
                self.say("UNPINNED", now)
            else:
                self._set_mode("manual" if self.mode == "auto" else "auto", now)
        elif key == "BACK":
            self.gallery, self.sel = True, self.pin if self.pin is not None else self.face
        else:
            self._step(key, now)
        self.tick(now)

    def _shown(self):
        """The face that stepping starts from: the pinned one, a peek, the manual one or what AUTO shows."""
        if self.pin is not None:
            return self.pin
        if self.peek is not None:
            return self.peek
        return self.cur if self.mode == "manual" else self.face

    def _step(self, key, now):
        base = self._shown()
        if key in ("INS", "RIGHT"):
            new = (base + 1) % N
        elif key == "LEFT":
            new = (base - 1) % N
        elif key in ("UP", "DOWN"):
            g = (MOODS[base][3] + (1 if key == "UP" else -1)) % len(GROUPS)
            new = GSTART[g]
        else:                                                      # SPACE: any other face
            new = self.rng.choice([i for i in range(N) if i != base])
        if self.pin is not None:
            self.pin = new
        elif self.mode == "manual":
            self.cur = new
        else:
            self.peek, self.peek_until = new, now + PEEK_S         # AUTO: look at it for a while, then back to AUTO

    def _gallery_key(self, key, now):
        if key == "RIGHT":
            self.sel = (self.sel + 1) % N
        elif key == "LEFT":
            self.sel = (self.sel - 1) % N
        elif key == "DOWN":
            self.sel = (self.sel + 3) % N
        elif key == "UP":
            self.sel = (self.sel - 3) % N
        elif key == "SPACE":
            self.sel = self.rng.choice([i for i in range(N) if i != self.sel])
        elif key == "INS":
            if self.pin == self.sel:
                self.pin = None                                    # the pinned face again: let go, stay in the gallery
            else:
                self.pin, self.gallery = self.sel, False
        elif key == "ENTER":
            self.pin, self.gallery = None, False
        elif key == "BACK":
            self.gallery = False

    # ---------------------------------------------------------- what to show
    def _auto(self, now, dt):
        """(face, urgent) for AUTO mode, strongest reason first. Urgent faces skip the 2 s rule."""
        f = self.f()
        self._prune(now)
        rate = sum(1 for t in self.k_times if now - t <= RATE_WIN)
        bs_thr = max(3, int(round(BS_KEYS * f)))
        if len(self.bs_times) >= bs_thr:
            self.storm_until = now + BS_HOLD
            self.storm_face = IDX["salty" if len(self.bs_times) >= 2 * bs_thr else "stressed"]
        if rate >= max(4, int(round(RATE_KEYS * f))):
            self.rock_until = now + ROCK_HOLD
        if self.opts["fun"] and now >= self.fun_next:
            self.fun_face = self.rng.choice([i for i in FUN if i != self.face] or FUN)
            self.fun_until, self.fun_next = now + FUN_S, now + self.opts["fun_every"] * 60.0
        quiet = now - self.last_key
        if now < self.hello_until:
            return IDX["hello"], True
        if now < self.shock_until:
            return IDX["shocked"], True
        if dt.minute * 60 + dt.second < PARTY_S:
            return IDX["party_time"], True                         # the top of the hour
        if now < self.storm_until:
            return self.storm_face, True
        if now < self.rock_until:
            return IDX["ready_to_rock"], True
        if self.opts["fun"] and now < self.fun_until:
            return self.fun_face, False
        if quiet >= SLEEP_S * f:
            return IDX["sleepy"], False
        if quiet >= CHILL_S * f:
            return IDX["tired" if dt.hour >= EVENING else "chilled_out"], False
        return IDX["focused" if quiet < 10.0 else "smug"], False

    def tick(self, now):
        self.reload_opts(now)
        if self.gallery and now - self.gal_at > GAL_IDLE_S:
            self.gallery = False
        if self.peek is not None and now >= self.peek_until:
            self.peek = None
        if self.pin is not None:
            want, urgent = self.pin, True
        elif self.peek is not None:
            want, urgent = self.peek, True
        elif self.mode == "manual":
            want, urgent = self.cur, True
        else:
            want, urgent = self._auto(now, self.local())
        if want != self.face and (urgent or now - self.since >= DWELL_S):
            self.face, self.since, self.flash_until, self.urgent = want, now, now + FLASH_S, urgent

    def snapshot(self):
        now = self.clock()
        self.drain(now)
        self.tick(now)
        s = dict(view="gallery" if self.gallery else "face", face=self.face, flash=now < self.flash_until,
                 pinned=self.pin is not None, mode=self.mode, hint=now < self.hint_until,
                 msg=self.msg if now < self.msg_until else "")
        if self.gallery:
            s.update(sel=self.sel, pin=-1 if self.pin is None else self.pin)
        return s

# ---------------------------------------------------------------- drawing
ACCENT = SYS_RED                                  # ROG red

def pin_icon(cv, x, y, col):
    """A little push pin, 6 x 8 pixels."""
    cv.dot(x + 3, y + 2.5, 2.6, col)
    cv.rect(x, y + 4, 6, 1, col)
    cv.rect(x + 3, y + 5, 1, 3, col)

def name_line(cv, s, text, col):
    """The bottom line: the name, a pin when pinned, A or M for the mode; a message or the first key hint takes over."""
    if s["msg"]:
        csmooth(cv, s["msg"], 77, 7, SYS_YELLOW, 0.17)
        return
    if s["hint"]:
        t = "INS NEXT  INS+ENTER MODE"
        csmooth(cv, t, 77, fit_size(t, R - L, (7,), 0.15), GRAY1, 0.15)
        return
    csmooth(cv, text, 77, 7, col, 0.17)
    if s["pinned"]:
        pin_icon(cv, L, 76, SYS_RED)
    else:
        rsmooth(cv, "A" if s["mode"] == "auto" else "M", R, 77, 7, GRAY3, 0.17)

def render_face(cv, s):
    w, _ = omni_big_size(2)
    draw_omni_big(cv, CX - w // 2, 0, MOODS[s["face"]][2], 2, s["flash"])
    name_line(cv, s, MOODS[s["face"]][1], GCOL[MOODS[s["face"]][3]])

CELL_W, CELL_H = 38, 31

def render_gallery(cv, s):
    sel, pin = s["sel"], s["pin"]
    page = sel // 6
    header(cv, "MOODS", ACCENT, "%d/%d" % (page + 1, (N + 5) // 6))
    for k in range(6):
        i = page * 6 + k
        if i >= N:
            break
        x, y = X0 + (k % 3) * 40, 12 + (k // 3) * 32
        _, name, face, g, short = MOODS[i]
        cv.rrect(x, y, CELL_W, CELL_H, 6, GRAY5 if i == sel else GRAY6)
        if i == sel:
            cv.rframe(x, y, CELL_W, CELL_H, 6, GCOL[g], 1.0)
        hw, hh = omni_big_size(1)                             # the round head fills the cell; the name is on the bottom line
        draw_omni_big(cv, x + (CELL_W - hw) // 2, y + (CELL_H - hh) // 2, face, 1)
        if i == pin:
            pin_icon(cv, x + CELL_W - 7, y + CELL_H - 9, SYS_RED)
    name = MOODS[sel][1]
    draw_smooth(cv, name, L, 77, 7, GCOL[MOODS[sel][3]], 0.17)
    if sel == pin:
        rsmooth(cv, "PINNED", R, 77, 7, SYS_RED, 0.16)
    else:
        rsmooth(cv, "INS PIN", R, 77, 7, GRAY1, 0.15)

def render(s):
    cv = Canvas()
    (render_gallery if s["view"] == "gallery" else render_face)(cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks
def _snap(name, **kw):
    return dict(dict(view="face", face=IDX[name], flash=False, pinned=False, mode="auto", hint=False, msg=""), **kw)

def previews():
    return [("1_ready_to_rock.png", _snap("ready_to_rock")), ("2_chilled_out.png", _snap("chilled_out")),
            ("3_in_love.png", _snap("in_love"))]

class SimTime:
    """A clock for the checks: seconds since the start, and the matching local date and time."""
    def __init__(self, hour=10, minute=30, second=30, day=3):
        self.t, self.base = 1000.0, datetime.datetime(2026, 3, day, hour, minute, second)
    def __call__(self):
        return self.t
    def local(self):
        return self.base + datetime.timedelta(seconds=self.t - 1000.0)

def _app(hour=10, minute=30, second=30, seed=1, **opts):
    tm = SimTime(hour, minute, second)
    a = App(clock=tm, local=tm.local, rng=random.Random(seed), persist=False, opts=dict(OPTS, **dict(dict(fun=False), **opts)))
    a.last_hello = tm.local().date().isoformat()               # not the first typing of the day, unless a check wants it
    return a, tm

def _type(a, tm, n, per_s, bs=0):
    """n presses at per_s a second, the first `bs` of them Backspaces; the app is asked for a picture after each."""
    for i in range(n):
        tm.t += 1.0 / per_s
        a.press(2 if i < bs else 1, tm())
        a.snapshot()

def _wait(a, tm, secs, step=0.5):
    for _ in range(int(secs / step + 0.5)):
        tm.t += step
        a.snapshot()

def face(a):
    return MOODS[a.face][0]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    shots = []

    # every expression exists, is drawn without error in every size and fits its places
    check("32 expressions in 7 groups", (N, len(GROUPS), GSTART), (32, 7, [0, 4, 8, 14, 18, 23, 28]))
    check("ids and names are unique", (len(IDX), len({m[1] for m in MOODS}), len({m[4] for m in MOODS})), (N, N, N))
    check("faces exist", all(m[2] in EXPR_ALL for m in MOODS), True)
    check("names fit the line", max(smooth_width(m[1], 7, 0.17) for m in MOODS) <= R - L - 36, True)
    check("short names fit a cell", max(smooth_width(m[4], 7, 0.16) for m in MOODS) <= CELL_W - 2, True)
    check("the gallery heads fit a cell", omni_big_size(1)[0] <= CELL_W and omni_big_size(1)[1] <= CELL_H, True)
    seen, outside = {}, []
    for i, (mid, name, fc, g, short) in enumerate(MOODS):
        for sc in (1, 2, 3):
            for fl in (False, True):
                cv = Canvas()
                draw_omni_big(cv, 5, 2, fc, sc, fl)
                draw_face_big(cv, 60, 10, fc, sc)
        cv = Canvas()
        draw_face(cv, 10, 10, fc)
        small = bytes(cv.px)
        cv = render(_snap(mid))
        shots.append(_snap(mid, flash=True))
        px = bytes(cv.px)
        seen.setdefault(px, []).append(mid)
        if any(px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(0, X0)) + list(range(X1 + 1, W))
               for c in range(3)):
            outside.append(mid)
        fl = bytes(render(_snap(mid, flash=True, pinned=True, mode="manual")).px)
        if any(fl[(y * W + x) * 3 + c] for y in range(H) for x in range(W) if x < X0 or x > X1 for c in range(3)):
            outside.append(mid + " (flash)")
        render(_snap(mid, hint=True)); render(_snap(mid, msg="UNPINNED"))
        check("small face is drawn: " + mid, any(small), True)
    check("every face looks different", sorted(len(v) for v in seen.values()), [1] * N)
    check("big faces stay in the safe area", outside, [])
    w2, h2 = omni_big_size(2)
    check("the big head size", (w2, h2, omni_big_size(1)[0] < w2 < omni_big_size(3)[0], h2 <= 77), (78, 75, True, True))
    for sel in range(0, N, 5):
        for pin in (-1, sel, 3):
            cv = render(dict(view="gallery", face=0, flash=False, pinned=False, mode="auto", hint=False, msg="", sel=sel,
                             pin=pin))
            if any(cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(0, X0)) + list(range(X1 + 1, W))
                   for c in range(3)):
                check("gallery in the safe area, selection %d" % sel, "outside", "inside")
    shots.append(dict(view="gallery", face=0, flash=False, pinned=False, mode="auto", hint=False, msg="", sel=31, pin=31))
    check("INS chords name app keys", all(v is None or v in KEYS.values() for v in INS_KEYS.values()), True)

    # privacy: the hook keeps 'a key' or 'a Backspace', nothing else
    while not MARKS.empty():
        MARKS.get_nowait()
    for vk in (0x41, 0x42, 0x31, 0x20, 0x0D, 0xBC, 0x08, 0x08, 0x70, 0x25, 0x10, 0x11, 0x5B, 0x7A, 0x2D, 0x1B):
        watch_key(vk)
    got = []
    while not MARKS.empty():
        got.append(MARKS.get_nowait())
    check("watch_key keeps only counts: letters, digit, space, enter, comma, 2 Backspaces", got, [1, 1, 1, 1, 1, 1, 2, 2])
    a, tm = _app()
    for vk in (0x51, 0x57, 0x08, 0x45):
        watch_key(vk)
    a.snapshot()
    check("the app holds only times", all(isinstance(t, float) for q in (a.k_times, a.bs_times) for t in q), True)
    check("counted: 4 presses, 1 Backspace", (len(a.k_times), len(a.bs_times)), (4, 1))

    # AUTO: the base face and each trigger
    a, tm = _app()
    check("AUTO starts calm", (face(a), a.mode), ("smug", "auto"))
    _type(a, tm, 8, 3.0)
    check("some typing: focused", face(a), "focused")
    _wait(a, tm, 12)
    check("typing stopped: smug again", face(a), "smug")
    a, tm = _app()
    _type(a, tm, 30, 8.0)
    check("fast typing (8 a second): READY TO ROCK", face(a), "ready_to_rock")
    shots.append(a.snapshot())
    _wait(a, tm, 8)
    check("and back to normal after a while", face(a) in ("focused", "smug"), True)
    a, tm = _app()
    _type(a, tm, 40, 3.0)
    check("3 keys a second is not fast", face(a), "focused")
    a, tm = _app()
    _wait(a, tm, 44)
    check("44 s quiet: not yet", face(a), "smug")
    _wait(a, tm, 2)
    check("45 s quiet: CHILLED OUT", face(a), "chilled_out")
    _wait(a, tm, 132)
    check("178 s quiet: still chilled", face(a), "chilled_out")
    _wait(a, tm, 2)
    check("3 minutes quiet: SLEEPY", face(a), "sleepy")
    a, tm = _app(hour=20, minute=10)
    _wait(a, tm, 46)
    check("evening and quiet: TIRED", face(a), "tired")
    _wait(a, tm, 140)
    check("evening and very quiet: SLEEPY", face(a), "sleepy")
    a, tm = _app(hour=18, minute=59, second=0)
    _wait(a, tm, 50)
    check("before 19:00: CHILLED OUT, not tired", face(a), "chilled_out")
    a, tm = _app()
    _type(a, tm, 8, 1.0, bs=8)
    check("8 Backspaces in 10 s: STRESSED", face(a), "stressed")
    a, tm = _app()
    _type(a, tm, 8, 1.0, bs=4)
    check("4 Backspaces: nothing special", face(a) in ("focused", "smug", "ready_to_rock"), True)
    a, tm = _app()
    _type(a, tm, 20, 3.0, bs=17)
    check("a long Backspace storm: SALTY", face(a), "salty")
    shots.append(a.snapshot())
    _wait(a, tm, 20)
    check("the storm passes", face(a) not in ("salty", "stressed"), True)
    a, tm = _app()
    _wait(a, tm, 200)
    _type(a, tm, 1, 2.0)
    check("first key after a long quiet: SHOCKED", face(a), "shocked")
    shots.append(a.snapshot())
    _wait(a, tm, 1.0)
    check("still shocked after 1 s", face(a), "shocked")
    _wait(a, tm, 1.5)
    check("back after about 2 s", face(a), "focused")
    a, tm = _app()
    _wait(a, tm, 100)
    _type(a, tm, 1, 2.0)
    check("a shorter quiet does not shock", face(a), "focused")
    a, tm = _app()
    a.last_hello = ""
    _type(a, tm, 1, 2.0)
    check("first typing of the day: HELLO", face(a), "hello")
    shots.append(a.snapshot())
    _type(a, tm, 4, 2.0)
    _wait(a, tm, 3)
    check("HELLO lasts a few seconds only", face(a) in ("focused", "smug"), True)
    tm.t += 100; a.snapshot()
    _type(a, tm, 3, 2.0)
    check("no second hello the same day", face(a) != "hello", True)
    tm.t += 86400; a.snapshot()
    _type(a, tm, 1, 2.0)
    check("hello again the next day", face(a), "hello")
    a, tm = _app(hour=10, minute=59, second=50)
    _wait(a, tm, 5)
    check("not yet the top of the hour", face(a) != "party_time", True)
    _wait(a, tm, 7)
    check("top of the hour: PARTY TIME", face(a), "party_time")
    _wait(a, tm, 19)
    check("party over after 20 s", face(a) != "party_time", True)
    a, tm = _app(fun=True, fun_every=3)
    _wait(a, tm, 170)
    check("no fun face yet", face(a) in ("smug", "chilled_out"), True)
    _wait(a, tm, 15)
    check("fun face after 3 minutes", MOODS[a.face][3] in (2, 6) and a.face in FUN, True)
    _wait(a, tm, 12)
    check("fun face gone after 10 s", a.face not in FUN, True)
    a, tm = _app(fun=False, fun_every=3)
    _wait(a, tm, 400)
    check("fun switched off: no fun faces", a.face not in FUN, True)

    # priorities
    a, tm = _app(hour=10, minute=59, second=55)
    _type(a, tm, 8, 1.0, bs=8)
    check("party beats a Backspace storm", face(a), "party_time")
    a, tm = _app()
    a.last_hello = ""
    _wait(a, tm, 200)
    _type(a, tm, 1, 2.0)
    check("hello beats shocked", face(a), "hello")
    a, tm = _app()
    _type(a, tm, 40, 8.0, bs=12)
    check("a Backspace storm beats fast typing", face(a) in ("stressed", "salty"), True)
    a, tm = _app(fun=True, fun_every=3)
    _wait(a, tm, 175)
    _type(a, tm, 30, 8.0)
    check("fast typing beats a fun face", face(a), "ready_to_rock")
    a, tm = _app()
    _wait(a, tm, 50)
    _type(a, tm, 30, 8.0)
    check("typing beats being quiet", face(a), "ready_to_rock")

    # sensitivity
    for sens, per_s, want in (("slow", 6.0, False), ("slow", 10.0, True), ("normal", 5.0, False), ("fast", 4.5, True)):
        a, tm = _app(sensitivity=sens)
        _type(a, tm, int(per_s * 4), per_s)
        check("sensitivity %s at %s keys/s" % (sens, per_s), face(a) == "ready_to_rock", want)
    a, tm = _app(sensitivity="slow")
    _wait(a, tm, 50)
    check("slow: 50 s quiet is not enough", face(a), "smug")
    _wait(a, tm, 30)
    check("slow: 80 s quiet", face(a), "chilled_out")
    a, tm = _app(sensitivity="fast")
    _wait(a, tm, 32)
    check("fast: 32 s quiet already chilled", face(a), "chilled_out")

    # faces change at most every 2 s unless the reason is urgent
    a, tm = _app()
    a.last_hello = ""
    changes, last = [], (face(a), tm())
    rng = random.Random(9)
    for step in range(2400):                                   # 20 minutes in half seconds of random typing habits
        tm.t += 0.5
        if step % 240 == 0:
            mood = rng.choice(("fast", "slow", "bs", "none", "none"))
        if mood == "fast" and rng.random() < 0.9:
            a.press(1, tm())
        elif mood == "slow" and rng.random() < 0.3:
            a.press(1, tm())
        elif mood == "bs" and rng.random() < 0.7:
            a.press(2 if rng.random() < 0.6 else 1, tm())
        a.snapshot()
        if face(a) != last[0]:
            changes.append((tm() - last[1], a.urgent))
            last = (face(a), tm())
    check("no rapid flicker: only urgent faces change within 2 s", [c for c in changes if c[0] < DWELL_S and not c[1]], [])
    check("faces do change in a long session", len(changes) >= 6, True)
    check("not more than one change in 2 s on average", len(changes) <= 600, True)
    a, tm = _app()
    _type(a, tm, 8, 1.0, bs=8)                                 # urgent STRESSED at once
    check("storm face is shown at once", face(a), "stressed")
    a, tm = _app()
    a.face, a.since, a.last_key = IDX["hello"], tm(), tm() - 50
    tm.t += 0.5; a.snapshot()
    check("a calmer face waits for the 2 s rule", face(a), "hello")
    tm.t += 1.6; a.snapshot()
    check("and arrives after it", face(a), "chilled_out")
    check("a change lights the ear pods", a.snapshot()["flash"], True)
    tm.t += FLASH_S + 0.1
    check("and they go dark again", a.snapshot()["flash"], False)

    # MANUAL
    a, tm = _app(mode="manual")
    a.on_key("F9")
    check("MANUAL: INS goes to the next face", (a.cur, face(a)), (1, "chilled_out"))
    a.on_key("RIGHT"); a.on_key("LEFT"); a.on_key("LEFT")
    check("MANUAL: INS+RIGHT, INS+LEFT, INS+LEFT", face(a), "ready_to_rock")
    a.on_key("LEFT")
    check("MANUAL: previous wraps round", face(a), "cat")
    for _ in range(N):
        a.on_key("F9")
    check("MANUAL: a full circle comes back", face(a), "cat")
    a.cur = IDX["lucky"]; a.snapshot()
    a.on_key("UP")
    check("MANUAL: INS+UP is the next group", face(a), "focused")
    a.on_key("DOWN"); a.on_key("DOWN")
    check("MANUAL: INS+DOWN is the previous group, first face", face(a), "in_love")
    a.on_key("DOWN"); a.on_key("DOWN")
    a.cur = 0
    for _ in range(len(GROUPS)):
        a.on_key("UP")
    check("MANUAL: 7 groups on is the same group", MOODS[a.cur][3], 0)
    seq1, seq2 = [], []
    for seq in (seq1, seq2):
        b, _ = _app(mode="manual", seed=77)
        for _ in range(12):
            before = b.cur
            b.on_key("SPACE")
            seq.append(b.cur)
            check("random is never the same face", b.cur != before, True)
    check("random is repeatable with a seed and varies", (seq1 == seq2, len(set(seq1)) > 4), (True, True))
    a, tm = _app(mode="manual")
    _type(a, tm, 40, 8.0, bs=12)
    _wait(a, tm, 300)
    check("MANUAL ignores typing and quiet", face(a), "ready_to_rock")
    a.on_key("ENTER")
    check("INS+ENTER: back to AUTO", (a.mode, a.snapshot()["msg"]), ("auto", "AUTO"))
    a.on_key("ENTER")
    check("INS+ENTER: MANUAL again, from the face on screen", (a.mode, a.cur == a.face), ("manual", True))
    a, tm = _app()
    a.on_key("F9")
    check("AUTO: INS looks at the next face for a while", (face(a), a.mode), ("brave", "auto"))
    _wait(a, tm, PEEK_S + 4)
    check("and AUTO takes over again", face(a), "smug")
    a, tm = _app()
    a.on_key("F10")
    check("spare F10 is INS+ENTER", a.mode, "manual")
    a.on_key("F8")
    check("spare F8 is INS+RIGHT", a.cur, 3)

    # the gallery
    a, tm = _app(mode="manual")
    a.cur = IDX["alien"]; a.snapshot()
    a.on_key("BACK")
    s = a.snapshot()
    check("INS+BACKSPACE opens the gallery at the current face", (s["view"], s["sel"], s["pin"]), ("gallery", 29, -1))
    shots.append(s)
    a.on_key("RIGHT"); a.on_key("RIGHT")
    check("gallery: INS+RIGHT selects", a.sel, 31)
    a.on_key("RIGHT")
    check("gallery: selection wraps and pages (6 per page)", (a.sel, a.sel // 6, (N + 5) // 6), (0, 0, 6))
    a.on_key("LEFT")
    check("gallery: INS+LEFT", a.sel, 31)
    a.sel = 7
    a.on_key("F9")
    s = a.snapshot()
    check("gallery: INS pins the chosen face and shows it", (s["view"], s["pinned"], s["face"], MOODS[s["face"]][0]),
          ("face", True, 7, "crush"))
    shots.append(s)
    _type(a, tm, 40, 8.0)
    _wait(a, tm, 300)
    check("pinned: typing and quiet change nothing", face(a), "crush")
    a.on_key("BACK")
    check("gallery opens on the pinned face", (a.gallery, a.sel), (True, 7))
    shots.append(a.snapshot())
    a.on_key("BACK")
    check("INS+BACKSPACE again leaves, the pin stays", (a.gallery, a.pin), (False, 7))
    a.on_key("BACK"); a.on_key("RIGHT"); a.on_key("F9")
    check("pinning another one moves the pin", (a.pin, face(a)), (8, "party_time"))
    a.on_key("BACK"); a.on_key("F9")
    check("INS on the pinned face unpins it (stays in the gallery)", (a.pin, a.gallery), (None, True))
    a.on_key("F9")
    a.on_key("BACK"); a.on_key("ENTER")
    check("INS+ENTER in the gallery unpins and leaves", (a.pin, a.gallery), (None, False))
    a, tm = _app()
    a.on_key("BACK"); a.sel = IDX["ghost"]; a.on_key("F9")
    check("pin in AUTO", (face(a), a.pin, a.mode), ("ghost", IDX["ghost"], "auto"))
    _type(a, tm, 40, 8.0)
    check("AUTO is paused while pinned", face(a), "ghost")
    a.on_key("RIGHT")
    check("stepping moves the pin", (face(a), a.pin), ("alien", IDX["alien"]))
    a.on_key("ENTER")
    check("INS+ENTER unpins first (mode stays AUTO)", (a.pin, a.mode), (None, "auto"))
    _type(a, tm, 40, 8.0)
    check("AUTO again", face(a), "ready_to_rock")
    a, tm = _app()
    a.on_key("BACK")
    tm.t += GAL_IDLE_S + 1
    check("an forgotten gallery closes", a.snapshot()["view"], "face")
    a, tm = _app()
    n0 = len(a.bs_times)
    watch_key(0x08); a.on_key("BACK")
    watch_key(0x20); a.on_key("SPACE")
    check("INS+BACKSPACE and INS+SPACE are not counted as typing", (len(a.bs_times), len(a.k_times)), (n0, 0))
    a, tm = _app()
    watch_key(0x41); watch_key(0x0D); a.on_key("ENTER")
    check("INS+ENTER drops its own mark only", len(a.k_times), 1)

    # options
    check("clean_opts keeps good values", clean_opts(dict(OPTS, mode="manual", sensitivity="fast", fun=False, fun_every=10,
                                                         pinned="cat")),
          dict(mode="manual", sensitivity="fast", fun=False, fun_every=10, pinned="cat"))
    check("clean_opts fixes bad values", clean_opts({"mode": 3, "sensitivity": "x", "fun": 1, "fun_every": 1000,
                                                     "pinned": "nobody"}), dict(OPTS, fun_every=10))
    check("clean_opts: odd minutes snap to a choice", [clean_opts({"fun_every": v})["fun_every"] for v in (-5, 0, 4, 7, 8.2)],
          [3, 3, 3, 5, 10])
    check("clean_opts on rubbish", (clean_opts(None), clean_opts([1]), clean_opts({"fun": None})), (OPTS,) * 3)
    a, tm = _app(pinned="hug")
    check("option pinned starts pinned", (a.pin, face(a)), (IDX["hug"], "hug"))
    a.set_opts(dict(OPTS, fun=False, pinned="none"), tm())
    check("option pinned back to none releases it", a.pin, None)
    a.set_opts(dict(OPTS, fun=False, mode="manual"), tm())
    check("option mode applies when it changes", a.mode, "manual")
    a.on_key("ENTER")
    a.set_opts(dict(OPTS, fun=False, mode="manual"), tm())
    check("a toggled mode stays until the option changes again", a.mode, "auto")
    a.set_opts(dict(OPTS, fun=False, mode="auto", sensitivity="slow"), tm())
    check("sensitivity applies live", a.f(), 1.5)
    a.opts["fun"] = True
    a.set_opts(dict(OPTS, fun_every=3), tm())
    check("fun_every reschedules", a.fun_next <= tm() + 180.5, True)

    # saving: only a date
    folder = tempfile.mkdtemp(prefix="azoth_omnimood_sim_")
    check("persist=False never reads the save", App(persist=False, opts=OPTS).last_hello, "")

    # whole snapshots render
    for sn in previews() + [(None, x) for x in shots]:
        render(sn[1])
    base = previews()[0][1]
    for sn in (dict(base, hint=True), dict(base, msg="MANUAL"), dict(base, pinned=True, mode="manual", flash=True)):
        render(sn)
    try:
        os.rmdir(folder)
    except OSError:
        pass
    typing_paused.clear()
    print("omnimood sim:", "ok" if ok else "FAILED")
    return ok
