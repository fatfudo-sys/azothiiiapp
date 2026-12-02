"""ROG AZOTH II Typing / KPS -- type the word on the keyboard screen before the time bar runs out.

Endless: there is no game over, a word that runs out of time is skipped and the next one appears. The score,
KPS (keys per second over the last 3 s), the best KPS of the round and the accuracy are shown live; the best KPS
ever is saved. The screen lags your typing by about half a second, so every word's time limit includes 0.6 s.
Keys: INS start / pause / go on   INS+ENTER or INS+2 new round (score and KPS back to zero)   INS+ESC quit
  while a round runs, A-Z are swallowed (they do not type into other windows), Space starts a new round and Esc
  quits; paused, before the start, or after 30 s without a key, every key reaches other programs again
  spare keys: F9 start / pause   F10 new round   F12 quit   (keys pressed with Ctrl or Alt are never swallowed)
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x41 + i: chr(65 + i) for i in range(26)}
KEYS.update({0x20: "SPACE", 0x1B: "ESC", 0x78: "F9", 0x79: "F10"})
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+1": "F9", "INS+ENTER": "F10", "INS+2": "F10", "INS+BACKSPACE": None}
LAG = 0.6                 # seconds added to every word's limit to cover the display delay
WORDS = {
    3: "CAT DOG SUN SKY RUN FLY BOX KEY MAP CUP JAM FOX ICE LAB NET OWL PIG RED TOP WIN".split(),
    4: "GAME TYPE FAST KEYS JUMP FIRE WAVE BLUE MOON STAR WIND ROCK LION COOL DARK GOLD".split(),
    5: "ROBOT LASER SPEED POWER TYPED QUICK SHIFT ARMOR GHOST FLAME NINJA STORM CYBER PIXEL".split(),
    6: "KEYCAP SCREEN ATTACK DRAGON ZOMBIE ROCKET SHADOW FROZEN TURBOS".split(),
    7: "RAINBOW MONSTER CAPTAIN WARRIOR HUNTERS MACHINE PHANTOM".split(),
    8: "KEYBOARD OVERLORD GALACTIC DARKNESS".split(),
}
KPS_WINDOW = 3.0          # seconds of recent keystrokes used for the live KPS
FLASH_S = 0.8
IDLE_PAUSE_S = 30.0       # no key for this long while a round runs: pause, so the letters type again
HINT_S = 5.0

def pick_word(rng):
    return rng.choice(WORDS[rng.choice((3, 4, 4, 5, 5, 6))])

def time_limit(word):
    return 2.0 + 0.6 * len(word) + LAG

class Game:
    """One round, endless: a word that runs out of time is skipped (no points). Every method takes the game time."""
    def __init__(self, rng, now):
        self.rng = rng
        self.score, self.words, self.missed = 0, 0, 0
        self.presses, self.hits = 0, 0          # all letter keys / correct letters
        self.log = []                           # times of recent keystrokes
        self.t0 = None                          # first keystroke of this round
        self.max_kps = 0.0
        self.flash, self.flash_kind = -99.0, ""
        self._next_word(now)
    def _next_word(self, now):
        self.word, self.typed = pick_word(self.rng), 0
        self.limit = time_limit(self.word)
        self.deadline = now + self.limit
    def kps(self, now):
        self.log = [t for t in self.log if now - t <= KPS_WINDOW]
        if self.t0 is None or not self.log:
            return 0.0
        return len(self.log) / max(1.0, min(KPS_WINDOW, now - self.t0))
    def key(self, ch, now):
        self.tick(now)
        if self.t0 is None:
            self.t0 = now
        self.log.append(now)
        self.presses += 1
        if ch == self.word[self.typed]:
            self.hits += 1
            self.typed += 1
            if self.typed == len(self.word):
                self.score += len(self.word) * 10 + int(max(0, self.deadline - now) * 5)
                self.words += 1
                self.flash, self.flash_kind = now, "OK"
                self._next_word(now)
        if now - self.t0 >= 1.0:
            self.max_kps = max(self.max_kps, self.kps(now))
    def tick(self, now):
        if now >= self.deadline:
            self.missed += 1
            self.flash, self.flash_kind = now, "MISS"
            self._next_word(now)
    def acc(self):
        return int(100 * self.hits / self.presses) if self.presses else 100

class App:
    def __init__(self, clock=time.monotonic, rng=None, persist=True, load=None, save=None, quit=None):
        self.clock, self.persist, self.rng = clock, persist, rng or random.Random()
        self._load, self._save, self._quit = load or load_settings, save or save_settings, quit or quit_flag.set
        d = {"best_kps": 0.0}
        self.s = self._load(d) if persist else dict(d)
        self.s["best_kps"] = max(0.0, min(99.0, self.s["best_kps"]))
        self.state = "ready"                                   # ready, play, pause
        self.away = 0.0                                        # time spent paused: the game clock stands still
        self.paused_at = 0.0
        self.game = None
        self.last_key = self.hint_until = clock()
        self.hint_until += HINT_S
    def gtime(self):
        """The game's own clock: real time minus the time spent paused."""
        return (self.paused_at if self.state == "pause" else self.clock()) - self.away
    def start(self):
        typing_paused.set()                                    # nothing runs yet: every key types as usual
    def stop(self):
        typing_paused.clear()
        self._keep_best()
    def _keep_best(self):
        if self.game and self.game.max_kps > self.s["best_kps"] + 0.05:
            self.s["best_kps"] = round(self.game.max_kps, 1)
            if self.persist:
                self._save(self.s)
    def _new_round(self):
        self._keep_best()
        if self.state == "pause":
            self.away += self.clock() - self.paused_at
        self.state, self.last_key = "play", self.clock()
        self.game = Game(self.rng, self.gtime())
        typing_paused.clear()
        self.hint_until = self.clock() + HINT_S
    def _pause(self):
        self.paused_at, self.state = self.clock(), "pause"
        typing_paused.set()
        self._keep_best()
    def on_key(self, key):
        now = self.clock()
        if key == "F9":
            if self.state == "ready":
                self._new_round()
            elif self.state == "play":
                self._pause()
            else:
                self.away += now - self.paused_at
                self.state, self.last_key = "play", now
                typing_paused.clear()
        elif key == "F10" or (key == "SPACE" and self.state == "play"):
            self._new_round()
        elif self.state != "play":
            return
        elif key == "ESC":
            self._quit()
        elif len(key) == 1:
            self.last_key = now
            self.game.key(key, self.gtime())
    def snapshot(self):
        now = self.clock()
        if self.state == "play" and now - self.last_key > IDLE_PAUSE_S:
            self._pause()
        g, t = self.game, self.gtime()
        hint = now < self.hint_until
        if g is None:
            return dict(state=self.state, best=self.s["best_kps"], hint=hint)
        if self.state == "play":
            g.tick(t)
        return dict(state=self.state, best=max(self.s["best_kps"], round(g.max_kps, 1)), hint=hint, score=g.score,
                    word=g.word, typed=g.typed, frac=round(max(0.0, min(1.0, (g.deadline - t) / g.limit)), 2),
                    kps="%.1f" % g.kps(t), max_kps="%.1f" % g.max_kps, words=g.words, missed=g.missed, acc=g.acc(),
                    flash=g.flash_kind if t - g.flash < FLASH_S else "")

# ---------------------------------------------------------------- drawing
ACCENT = SYS_CYAN

def time_color(f):
    return SYS_GREEN if f > 0.5 else SYS_YELLOW if f > 0.25 else SYS_RED

def render(s):
    cv = Canvas()
    st = s["state"]
    if "word" not in s:                                        # before the first round
        csmooth(cv, "TYPING", 12, 18, ACCENT, 0.17)
        csmooth(cv, "KPS", 36, 12, ACCENT, 0.17)
        if s["best"] > 0:
            csmooth(cv, "BEST %.1f KPS" % s["best"], 56, 8, LABEL2)
        footer(cv, "INS START", SYS_YELLOW)
        return cv
    draw_smooth(cv, "SCORE", L, 2, 7, LABEL2)
    rsmooth(cv, "KPS", R, 2, 7, LABEL2)
    draw_smooth(cv, "%d" % s["score"], L, 11, fit_size("%d" % s["score"], 40, (11, 9, 8, 7), 0.17), SYS_YELLOW, 0.17)
    rsmooth(cv, s["kps"], R, 11, 11, ACCENT, 0.17)
    if s["flash"]:
        csmooth(cv, s["flash"], 12, 8, SYS_GREEN if s["flash"] == "OK" else SYS_RED, 0.17)
    word, t = s["word"], s["typed"]
    size = fit_size(word, R - L + 1, (16, 14, 12), 0.17)
    x = CX - smooth_width(word, size, 0.17) / 2.0
    for i, ch in enumerate(word):
        col = SYS_GREEN if i < t else SYS_YELLOW if i == t else LABEL
        if st == "pause":
            col = GRAY2
        draw_smooth(cv, ch, x, 30, size, col, 0.17)
        adv = _glyph(ch, size, 0.17)[0]
        if i == t and st == "play":                            # the cursor: a short bar under the next letter
            mid = x + smooth_width(ch, size, 0.17) / 2.0
            cv.rrect(int(mid - 4), 32 + size, 8, 2, 1, SYS_YELLOW)
        x += adv
    f = s["frac"]
    bar(cv, L, 55, R - L + 1, 5, f, time_color(f) if st == "play" else GRAY3)
    draw_smooth(cv, "MAX", L, 65, 7, LABEL2)
    draw_smooth(cv, s["max_kps"], L + smooth_width("MAX", 7) + 4, 65, 7, LABEL, 0.17)
    acc = "%d%%" % s["acc"]
    rsmooth(cv, acc, R, 65, 7, LABEL, 0.17)
    rsmooth(cv, "ACC", R - smooth_width(acc, 7, 0.17) - 4, 65, 7, LABEL2)
    if st == "pause":
        cv.rrect(X0 + 12, 24, X1 - X0 - 23, 28, 6, GRAY5, 0.94)
        csmooth(cv, "PAUSED", 28, 10, LABEL, 0.17)
        csmooth(cv, "KEYS ARE FREE", 42, 7, LABEL2)
        footer(cv, "INS GO ON  INS+2 RESET")
    elif s["hint"]:
        footer(cv, "INS PAUSE  INS+2 RESET")
    else:
        footer(cv, "WORDS %d  MISSED %d" % (s["words"], s["missed"]), LABEL2)
    return cv

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

def _typist(a, c, n, dt=0.12, wrong=0):
    """Type the next n letters correctly, one every dt seconds (plus some wrong ones)."""
    for i in range(n):
        c.t += dt
        a.on_key(a.game.word[a.game.typed])
        if i < wrong:
            a.on_key("Q" if a.game.word[a.game.typed] != "Q" else "Z")

def previews():
    c = FakeClock()
    a = App(c, random.Random(4), persist=False)
    a.s["best_kps"] = 9.7
    one = a.snapshot()
    a.on_key("F9")
    _typist(a, c, 15, 0.11, 1)
    c.t += 0.2
    a.hint_until = 0
    two = a.snapshot()
    _typist(a, c, 2, 0.15)
    c.t += 1.0
    a.on_key("F9")
    return [("1_ready.png", one), ("2_play.png", two), ("3_paused.png", a.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("time limit", [round(time_limit(w), 2) for w in ("CAT", "KEYBOARD")], [4.4, 7.4])
    check("word list is clean", [w for n, ws in WORDS.items() for w in ws if len(w) != n or not w.isalpha()], [])
    g = Game(random.Random(1), 0.0)
    g.word, g.typed, g.limit, g.deadline = "CAT", 0, time_limit("CAT"), time_limit("CAT")
    g.key("C", 0.5); g.key("X", 0.7)
    check("right letter advances, wrong one only counts", (g.typed, g.presses, g.hits, g.acc()), (1, 2, 1, 50))
    g.key("A", 0.9); g.key("T", 1.0)
    check("a finished word scores 10 per letter + 5 per second left", (g.score, g.words, g.flash_kind),
          (30 + int((time_limit("CAT") - 1.0) * 5), 1, "OK"))
    check("kps over the last 3 s (at least 1 s)", round(g.kps(1.0), 2), 4.0)
    check("max kps only after the first second", g.max_kps, 0.0)
    g.key(g.word[0], 1.6)
    check("then it counts", round(g.max_kps, 2), round(5 / 1.1, 2))
    check("kps after 2.5 s", round(g.kps(2.5), 2), 2.5)
    check("old keys leave the window", g.kps(5.0), 0.0)
    before = g.score
    g.tick(1.0 + g.limit)
    check("a word that runs out is skipped", (g.missed, g.flash_kind, g.score, g.typed), (1, "MISS", before, 0))
    # the app: start, pause, new round, idle pause, quit, saved best
    disk, quits = {}, []
    c = FakeClock()
    a = App(c, random.Random(2), load=lambda d: dict(d, **disk), save=lambda d: disk.update(d), quit=lambda: quits.append(1))
    a.start()
    s = a.snapshot()
    check("starts ready with the keys free", (s["state"], typing_paused.is_set(), "word" in s), ("ready", True, False))
    a.on_key("A"); a.on_key("ESC"); a.on_key("SPACE")
    check("letters, Space and Esc do nothing before the start", (a.state, quits), ("ready", []))
    a.on_key("F9")
    check("INS starts a round and takes the letters", (a.state, typing_paused.is_set()), ("play", False))
    _typist(a, c, 12, 0.1, 2)
    s = a.snapshot()
    check("typing scores", (s["score"] > 0, s["words"] >= 2, s["acc"] < 100, float(s["kps"]) > 5), (True, True, True, True))
    a.game.deadline = a.gtime() + 3.0
    a.on_key("F9")
    c.t += 100
    s = a.snapshot()
    check("paused: time stands still, keys free", (s["state"], typing_paused.is_set(), s["missed"]), ("pause", True, 0))
    typed = a.game.typed
    a.on_key(a.game.word[typed])
    check("paused: letters are ignored", a.game.typed, typed)
    a.on_key("F9")
    check("INS goes on, the word still has its time", (a.state, round(a.game.deadline - a.gtime(), 2), typing_paused.is_set()),
          ("play", 3.0, False))
    c.t += 3.1
    check("then it runs out", a.snapshot()["missed"], 1)
    best = a.game.max_kps
    a.on_key("SPACE")
    check("Space starts a new round (as before)", (a.game.score, a.game.words, a.state), (0, 0, "play"))
    check("the best KPS is saved", disk.get("best_kps"), round(best, 1))
    a.on_key("F10")
    check("INS+2 starts a new round too", (a.game.presses, a.state), (0, "play"))
    c.t += IDLE_PAUSE_S + 1
    s = a.snapshot()
    check("30 s without a key: paused, keys free", (s["state"], typing_paused.is_set()), ("pause", True))
    a.on_key("F10")
    check("new round from pause", (a.state, typing_paused.is_set()), ("play", False))
    a.on_key("ESC")
    check("Esc quits while a round runs", quits, [1])
    b = App(c, random.Random(2), load=lambda d: dict(d, **disk), save=lambda d: None)
    check("best KPS is read back", b.snapshot()["best"], round(best, 1))
    bad = App(c, load=lambda d: dict(d, best_kps=1e9), save=lambda d: None)
    check("a silly best is capped", bad.s["best_kps"], 99.0)
    check("no save file of the old version (it kept nothing): starts at 0", App(c, load=lambda d: d).s["best_kps"], 0.0)
    t = ins_table(KEYS, INS_KEYS)
    check("INS chords", [t.get(k) for k in ("INS", "INS+1", "INS+ENTER", "INS+2", "INS+ESC", "INS+A", "INS+BACKSPACE")],
          ["F9", "F9", "F10", "F10", "QUIT", None, None])
    layer = InsLayer(t)
    layer.key_down(INS_VK)
    check("INS+letter is taken but means nothing", layer.key_down(0x41), (True, None, True))
    a.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    for st in ("play", "pause"):
        for hint in (True, False):
            for word, typed in (("CAT", 0), ("DARKNESS", 7), ("OVERLORD", 3)):
                render(dict(a.snapshot(), state=st, hint=hint, word=word, typed=typed, flash=["", "OK", "MISS"][typed % 3],
                            score=123456, kps="12.3", max_kps="15.0", acc=7, frac=0.1))
    render(dict(state="ready", best=0.0, hint=True))
    for _, sn in previews():
        render(sn)
    print("typing sim:", "ok" if ok else "FAILED")
    return ok
