"""ROG AZOTH II Piano Metronome.

A metronome that ticks with a synthesized piano tone: a high C on the first beat of the bar, a lower C on the others and
a softer one for the subdivision. The screen shows the BPM in big numbers, the tempo word (LARGO ... PRESTO), the time
signature, one dot per beat and a small piano keyboard whose keys light with the beats.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS start / stop   INS+LEFT / INS+RIGHT slower / faster by 1 BPM (hold: it speeds up)   INS+ESC quit
  Spare keys: F9 start / stop   F10 slower   F11 faster   F12 quit
Sound: three tones are rendered once as 16-bit mono WAV files in memory (stdlib wave / struct / math) and played with
winsound.PlaySound(SND_MEMORY | SND_ASYNC), so nothing blocks. Beats are scheduled on absolute times of a monotonic
clock, so the tempo does not drift. The screen refreshes only ~1.8x/s: the beat dots flash once per beat and skip beats
at high tempos; the sound is the reference. Time signature, subdivision, volume, timbre and default BPM are options on
the store page and apply within a few seconds. Where winsound is missing (not Windows) the screen runs silently.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: io, wave
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x79, 0x7A)
# INS alone starts / stops, INS+LEFT / RIGHT change the tempo; nothing else is taken (the kit's other defaults are removed)
INS_KEYS = {"INS": "F9", "INS+LEFT": "F10", "INS+RIGHT": "F11", "INS+ENTER": None, "INS+BACKSPACE": None,
            "INS+1": None, "INS+2": None, "INS+3": None, "INS+UP": None, "INS+DOWN": None}
BPM_MIN, BPM_MAX, BPM_DEFAULT = 20, 300, 100
SIGS = {"2/4": 2, "3/4": 3, "4/4": 4, "5/4": 5, "6/8": 6, "7/8": 7}
SUBS = {"none": 1, "eighth": 2, "triplet": 3, "sixteenth": 4}
SUB_LABEL = {"none": "", "eighth": "EIGHTHS", "triplet": "TRIPLETS", "sixteenth": "16THS"}
RATE = 44100
START_LEAD = 0.05                 # seconds between the key press and the first beat
OPT_EVERY = 3.0                   # the store page's options are read again this often
REPEAT_GAP = 0.6                  # presses closer together than this count as one held key (the first repeat comes ~0.5 s)
ACCENT_C = SYS_ORANGE
# timbre -> (frequency factor, [(harmonic, amplitude, decay per second)], seconds, attack seconds)
TIMBRES = {
    "piano": (1.0, [(1, 1.0, 5.0), (2, 0.5, 8.0), (3, 0.25, 11.0), (4, 0.12, 14.0)], 0.5, 0.003),
    "wood": (1.5, [(1, 1.0, 30.0), (2, 0.35, 45.0), (3, 0.15, 60.0)], 0.14, 0.001),
    "clave": (2.0, [(1, 1.0, 45.0), (2, 0.2, 70.0)], 0.09, 0.0005),
}
C5, C6 = 523.25, 1046.5
# kind -> (frequency, loudness 0..1)
TONES = {"accent": (C6, 1.0), "normal": (C5, 0.8), "sub": (C5, 0.4)}
DEFAULTS = {"sig": "4/4", "sub": "none", "bpm": BPM_DEFAULT, "vol": 70, "timbre": "piano", "autostart": False,
            "accent": True}

def make_wav(freq, level, timbre="piano", volume=70):
    """One tone as the bytes of a 16-bit mono WAV file: the fundamental plus harmonics, each with its own exponential
    decay, a very short attack and a short fade at the end. The peak never exceeds level * volume% * 0.9 of full scale."""
    fac, parts, dur, attack = TIMBRES.get(timbre, TIMBRES["piano"])
    f0 = freq * fac
    n = int(dur * RATE)
    norm = sum(a for _, a, _ in parts)
    gain = 0.9 * 32767.0 * max(0.0, min(1.0, level)) * max(0, min(100, volume)) / 100.0 / norm
    fade = int(0.006 * RATE)
    frames = bytearray()
    for i in range(n):
        t = i / RATE
        v = 0.0
        for h, a, dec in parts:
            v += a * math.exp(-dec * t) * math.sin(2 * math.pi * f0 * h * t)
        v *= min(1.0, t / attack) if attack > 0 else 1.0
        if i >= n - fade:
            v *= (n - 1 - i) / fade
        frames += struct.pack("<h", int(round(v * gain)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes(bytes(frames))
    return buf.getvalue()

def make_tones(timbre, volume):
    return {k: make_wav(f, lv, timbre, volume) for k, (f, lv) in TONES.items()}

class Player:
    """Plays the pre-rendered tones with winsound; silent (and harmless) where winsound does not exist."""
    def __init__(self):
        self.tones, self.key, self.snd = {}, None, None
    def prepare(self, timbre, volume):
        if (timbre, volume) != self.key:
            self.key = (timbre, volume)
            self.tones = make_tones(timbre, volume) if volume > 0 else {}
    def play(self, kind):
        data = self.tones.get(kind)
        if not data or self.snd is False:
            return
        try:
            if self.snd is None:
                import winsound
                self.snd = winsound
            self.snd.PlaySound(data, self.snd.SND_MEMORY | self.snd.SND_ASYNC)
        except Exception:
            self.snd = False                                   # no winsound or it failed: stay silent, keep running

class Engine:
    """The beat schedule, with no clock of its own. Tick n happens at t0 + n * step, an absolute time, so a late wake-up
    never moves the following ticks. A tempo change starts a new schedule at the next tick, so it never interrupts."""
    def __init__(self, bpm=BPM_DEFAULT, num=4, div=1, accent=True):
        self.bpm, self.num, self.div, self.accent = bpm, num, div, accent
        self.running, self.t0, self.n, self.beat, self.sub = False, 0.0, 0, 0, 0
    def step(self):
        return 60.0 / self.bpm / self.div
    def next_time(self):
        return self.t0 + self.n * self.step()
    def start(self, now, lead=START_LEAD):
        self.running, self.t0, self.n, self.beat, self.sub = True, now + lead, 0, 0, 0
    def stop(self):
        self.running = False
    def set(self, bpm=None, num=None, div=None, accent=None):
        if self.running and ((bpm is not None and bpm != self.bpm) or (div is not None and div != self.div)):
            self.t0, self.n = self.next_time(), 0              # new schedule from the next tick, timed with the old step
        if bpm is not None:
            self.bpm = max(BPM_MIN, min(BPM_MAX, int(bpm)))
        if div is not None and div != self.div:
            self.div = div
            if self.sub:                                        # in the middle of a beat: go on with the next beat
                self.sub, self.beat = 0, (self.beat + 1) % self.num
        if num is not None and num != self.num:
            self.num = num
            if self.beat >= num:
                self.beat, self.sub = 0, 0
        if accent is not None:
            self.accent = accent
    def due(self, now):
        """Every tick whose time has come, as (scheduled time, kind, beat, sub). A long stall is skipped, not caught up."""
        out = []
        if not self.running:
            return out
        if now - self.next_time() > max(0.3, 2 * self.step()):
            self.t0, self.n = now, 0
        while self.next_time() <= now + 1e-9 and len(out) < 64:
            kind = "sub" if self.sub else "accent" if self.beat == 0 and self.accent else "normal"
            out.append((self.next_time(), kind, self.beat, self.sub))
            self.n += 1
            self.sub += 1
            if self.sub >= self.div:
                self.sub, self.beat = 0, (self.beat + 1) % self.num
        return out

def clean(o):
    """Options as the app can use them: unknown or out-of-range values fall back to the defaults."""
    d = dict(DEFAULTS)
    d.update({k: v for k, v in o.items() if k in DEFAULTS})
    if d["sig"] not in SIGS: d["sig"] = DEFAULTS["sig"]
    if d["sub"] not in SUBS: d["sub"] = DEFAULTS["sub"]
    if d["timbre"] not in TIMBRES: d["timbre"] = DEFAULTS["timbre"]
    d["bpm"] = max(BPM_MIN, min(BPM_MAX, int(d["bpm"])))
    d["vol"] = max(0, min(100, int(d["vol"])))
    d["autostart"], d["accent"] = bool(d["autostart"]), bool(d["accent"])
    return d

class App:
    def __init__(self, clock=time.monotonic, player=None, options=None, persist=True):
        self.clock, self.persist = clock, persist
        self.player = player or Player()
        self.get_options = options or (load_options if persist else dict)
        self.lock, self.halt, self.wake = threading.Lock(), threading.Event(), threading.Event()
        self.thread = None
        self.opt = clean(self.get_options(DEFAULTS))
        self.s = load_settings({"bpm": 0, "run": False}) if persist else {"bpm": 0, "run": False}
        bpm = self.s["bpm"] if BPM_MIN <= self.s["bpm"] <= BPM_MAX else self.opt["bpm"]   # a remembered tempo wins at start
        self.eng = Engine(bpm, SIGS[self.opt["sig"]], SUBS[self.opt["sub"]], self.opt["accent"])
        self.lit = -1                      # the beat that sounded last, -1 while stopped
        self.next_opt = clock() + OPT_EVERY
        self.press = (None, 0.0, 0)        # last tempo key, when, how many presses in a row
        self.autostart = bool(self.opt["autostart"] or (persist and self.s["run"]))
    def start(self):
        self.player.prepare(self.opt["timbre"], self.opt["vol"])
        if self.autostart:
            self._go()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
    def stop(self):
        self.halt.set(); self.wake.set()
        if self.thread:
            self.thread.join(1.0)
    def _go(self):
        with self.lock:
            self.eng.start(self.clock())
        self.wake.set()
    def _loop(self):
        """The timer thread: sleep until just before the next tick, then wait out the last few milliseconds."""
        while not self.halt.is_set():
            with self.lock:
                nt = self.eng.next_time() if self.eng.running else None
            if nt is None:
                self.wake.wait(0.25); self.wake.clear(); continue
            d = nt - self.clock()
            if d > 0.004:
                self.wake.wait(min(d - 0.003, 0.25)); self.wake.clear(); continue
            while self.clock() < nt and not self.halt.is_set():
                time.sleep(0)
            self.pump()
    def pump(self):
        """Play every tick that is due now (the timer thread calls this; the sim calls it with a fake clock)."""
        with self.lock:
            evs = self.eng.due(self.clock())
            if evs:
                _, kind, beat, sub = evs[-1]
                if not sub:
                    self.lit = beat
        if evs:
            self.player.play(evs[-1][1])               # after a stall only the last tick sounds, never a burst
        return evs
    def _apply(self, new):
        old = self.opt
        self.opt = new
        with self.lock:
            if new["bpm"] != old["bpm"]:
                self.eng.set(bpm=new["bpm"])
                self._save()
            self.eng.set(num=SIGS[new["sig"]], div=SUBS[new["sub"]], accent=new["accent"])
            if self.lit >= self.eng.num:
                self.lit = -1
        if (new["timbre"], new["vol"]) != (old["timbre"], old["vol"]):
            self.player.prepare(new["timbre"], new["vol"])
    def _save(self):
        if self.persist:
            save_settings({"bpm": self.eng.bpm, "run": self.eng.running})
    def on_key(self, key):
        now = self.clock()
        if key == "F9":
            if self.eng.running:
                with self.lock:
                    self.eng.stop(); self.lit = -1
            else:
                self._go()
            self._save()
        elif key in ("F10", "F11"):
            k, t, n = self.press
            n = n + 1 if k == key and now - t < REPEAT_GAP else 1
            self.press = (key, now, n)
            step = 1 if n < 8 else 2 if n < 20 else 4          # holding the key speeds it up
            with self.lock:
                self.eng.set(bpm=self.eng.bpm + (step if key == "F11" else -step))
            self._save()
            self.wake.set()
    def snapshot(self):
        now = self.clock()
        if now >= self.next_opt:
            self.next_opt = now + OPT_EVERY
            new = clean(self.get_options(DEFAULTS))
            if new != self.opt:
                self._apply(new)
        e = self.eng
        return dict(bpm=e.bpm, sig="%d/%d" % (e.num, 8 if e.num in (6, 7) else 4), num=e.num, sub=SUB_LABEL[self.opt["sub"]],
                    running=e.running, beat=self.lit if e.running else -1, accent=e.accent, vol=self.opt["vol"])

TEMPO = ((60, "LARGO"), (66, "LARGHETTO"), (76, "ADAGIO"), (108, "ANDANTE"), (120, "MODERATO"), (168, "ALLEGRO"),
         (200, "VIVACE"), (10 ** 6, "PRESTO"))

def tempo_word(bpm):
    return next(w for lim, w in TEMPO if bpm < lim)

WHITE_ORDER = (0, 2, 4, 6, 5, 3, 1)      # which white key (C D E F G A B = 0..6) the beats light: C, E, G, B, A, F, D
BLACK_AFTER = (0, 1, 3, 4, 5)            # a black key sits between white keys 0|1, 1|2, 3|4, 4|5, 5|6

def render(s):
    cv = Canvas()
    run = s["running"]
    header(cv, "METRONOME", ACCENT_C, "RUN" if run else "PAUSED", LABEL2 if run else SYS_ORANGE)
    # big tempo number, then the tempo word under it
    txt = str(s["bpm"])
    size = fit_size(txt, 54, (28, 26, 24, 22, 20), 0.17)
    draw_smooth(cv, txt, L, 13, size, LABEL if run else LABEL2, 0.17)
    nw = smooth_width(txt, size, 0.17)
    draw_smooth(cv, "BPM", L + nw + 3, 13 + size - 7, 7, LABEL3, 0.15)
    draw_smooth(cv, tempo_word(s["bpm"]), L, 13 + size + 4, fit_size(tempo_word(s["bpm"]), 56, (8, 7), 0.15), LABEL2, 0.15)
    # beat dots, right side; the one that just sounded is lit, the downbeat in the accent colour
    n = s["num"]
    for i in range(n):
        cx = R - 3 - (n - 1 - i) * 8
        if i == s["beat"]:
            cv.dot(cx, 19, 3.4, ACCENT_C if i == 0 and s["accent"] else LABEL)
        else:
            cv.dot(cx, 19, 2.4, GRAY3)
    rsmooth(cv, s["sig"], R, 29, 12, LABEL, 0.17)
    if s["sub"]:
        rsmooth(cv, s["sub"], R, 44, 7, LABEL2, 0.15)
    # the keyboard strip: seven white keys, five black ones; the key of the current beat lights
    lit = WHITE_ORDER[s["beat"] % 7] if s["beat"] >= 0 else -1
    col = ACCENT_C if s["beat"] == 0 and s["accent"] else SYS_CYAN
    ky, kh, pitch = 54, 20, 17
    for i in range(7):
        cv.rrect(X0 + i * pitch, ky, pitch - 1, kh, 2, col if i == lit else GRAY2)
    for i in BLACK_AFTER:
        cv.rrect(X0 + (i + 1) * pitch - 5, ky, 8, 12, 1.5, BLACK)
    footer(cv, "INS " + ("STOP" if run else "GO") + "  INS+< > TEMPO", GRAY2)
    return cv

class FakeClock:
    def __init__(self): self.t = 5000.0
    def __call__(self): return self.t

class FakePlayer:
    def __init__(self): self.log, self.prepared = [], []
    def prepare(self, timbre, volume): self.prepared.append((timbre, volume))
    def play(self, kind): self.log.append(kind)

def sample(bpm, sig, sub, running, beat, clock=None):
    o = dict(DEFAULTS, sig=sig, sub=sub, bpm=bpm)
    a = App(clock or FakeClock(), FakePlayer(), options=lambda d: dict(o), persist=False)
    a.eng.running, a.lit = running, beat
    return a.snapshot()

def previews():
    return [("1_downbeat.png", sample(120, "4/4", "none", True, 0)),
            ("2_compound.png", sample(72, "6/8", "triplet", True, 3)),
            ("3_paused.png", sample(88, "3/4", "none", False, -1))]

def dft_peak(samples, lo, hi, step, rate=RATE):
    """The frequency (Hz) with the most energy between lo and hi: Goertzel on a Hann-windowed block."""
    n = len(samples)
    x = [samples[i] * (0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1))) for i in range(n)]
    best, bf = -1.0, 0
    for f in range(lo, hi, step):
        w = 2 * math.cos(2 * math.pi * f / rate)
        s1 = s2 = 0.0
        for v in x:
            s1, s2 = v + w * s1 - s2, s1
        p = s1 * s1 + s2 * s2 - w * s1 * s2
        if p > best:
            best, bf = p, f
    return bf, best

def goertzel_power(samples, f, rate=RATE):
    n = len(samples)
    x = [samples[i] * (0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1))) for i in range(n)]
    w = 2 * math.cos(2 * math.pi * f / rate)
    s1 = s2 = 0.0
    for v in x:
        s1, s2 = v + w * s1 - s2, s1
    return s1 * s1 + s2 * s2 - w * s1 * s2

def read_wav(data):
    with wave.open(io.BytesIO(data), "rb") as w:
        ch, sw, fr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    return ch, sw, fr, n, list(struct.unpack("<%dh" % n, raw))

def poll(e, t0, t1):
    """Ask an engine for due ticks every 5 ms from t0 to t1, like a timer thread would."""
    out, t = [], t0
    while t <= t1:
        out += e.due(t); t += 0.005
    return out

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # --- WAV validity, volume, spectrum
    for tb in TIMBRES:
        for kind, (f, lv) in TONES.items():
            ch, sw, fr, n, smp = read_wav(make_wav(f, lv, tb, 100))
            fac, parts, dur, _ = TIMBRES[tb]
            check("wav format %s %s" % (tb, kind), (ch, sw, fr, n), (1, 2, RATE, int(dur * RATE)))
            peak = max(abs(v) for v in smp)
            check("peak in range %s %s" % (tb, kind), 0 < peak <= 32767 and peak <= 0.9 * 32767 * lv + 2, True)
            want = f * fac
            got, _ = dft_peak(smp[:2048], 200, 4400, 8)
            check("dominant frequency %s %s (%.0f Hz)" % (tb, kind, want), abs(got - want) < 26, True)
    s0 = read_wav(make_wav(C5, 1.0, "piano", 0))[4]
    check("volume 0 is silent", max(abs(v) for v in s0), 0)
    p100 = max(abs(v) for v in read_wav(make_wav(C5, 1.0, "piano", 100))[4])
    p50 = max(abs(v) for v in read_wav(make_wav(C5, 1.0, "piano", 50))[4])
    check("volume scales the peak", abs(p50 * 2 - p100) <= 2, True)
    p_sub = max(abs(v) for v in read_wav(make_wav(*TONES["sub"], "piano", 100))[4])
    p_acc = max(abs(v) for v in read_wav(make_wav(*TONES["accent"], "piano", 100))[4])
    check("subdivision is softer than the accent", p_sub < p_acc, True)
    smp = read_wav(make_wav(C5, 1.0, "piano", 100))[4][:4096]
    h1, h2 = goertzel_power(smp, C5), goertzel_power(smp, 2 * C5)
    check("piano has a 2nd harmonic", 0.001 < h2 / h1 < 0.5, True)
    # --- schedule: no drift over 10 minutes, with a late wake-up on every tick
    for bpm, div in ((120, 1), (97, 3), (300, 4), (20, 2)):
        e = Engine(bpm, 4, div)
        e.start(100.0, 0.0)
        step, worst, cnt, now = 60.0 / bpm / div, 0.0, 0, 100.0
        while now < 700.0:
            now = e.next_time() + (cnt * 37 % 9) * 1e-4        # wakes up 0..0.8 ms late, varying
            for t, *_ in e.due(now):
                worst = max(worst, abs(t - (100.0 + cnt * step)))
                cnt += 1
        check("no drift %d bpm /%d" % (bpm, div), (worst < 1e-3, cnt >= int(600 / step)), (True, True))
    # --- accent / normal / subdivision sequences
    names = {"accent": "A", "normal": "n", "sub": "s"}
    for sig, num in SIGS.items():
        for sub, div in SUBS.items():
            e = Engine(120, num, div)
            e.start(0.0, 0.0)
            got = "".join(names[k] for _, k, _, _ in poll(e, 0.0, (2 * num * div - 0.5) * 0.5 / div))
            want = ("A" + "s" * (div - 1) + ("n" + "s" * (div - 1)) * (num - 1)) * 2
            check("sequence %s %s" % (sig, sub), got, want)
    e = Engine(120, 3, 1, accent=False); e.start(0.0, 0.0)
    check("accent off", "".join(names[k] for _, k, _, _ in poll(e, 0.0, 1.4)), "nnn")
    e = Engine(60, 4, 1); e.start(0.0, 0.0)
    check("a stall is skipped, not caught up", len(e.due(500.0)), 1)
    check("stopped engine has nothing due", (e.stop(), e.due(900.0))[1], [])
    # --- a tempo change does not interrupt: the next tick keeps its time
    e = Engine(120, 4, 1); e.start(0.0, 0.0)
    poll(e, 0.0, 0.52)                                  # ticks at 0 and 0.5 are played
    e.set(bpm=60)
    check("next tick keeps its time after a change", e.next_time(), 1.0)
    check("then the new step", [round(t, 3) for t, *_ in poll(e, 0.52, 3.1)], [1.0, 2.0, 3.0])
    # --- the app: keys, bounds, repeat, options, start / stop
    c, pl = FakeClock(), FakePlayer()
    opts = {"sig": "4/4", "sub": "none", "bpm": 100, "vol": 70, "timbre": "piano", "autostart": False, "accent": True}
    a = App(c, pl, options=lambda d: dict(opts), persist=False)
    check("starts stopped", (a.snapshot()["running"], a.snapshot()["bpm"], a.snapshot()["beat"]), (False, 100, -1))
    a.on_key("F9")
    check("start", a.snapshot()["running"], True)
    c.t += START_LEAD; a.pump()
    check("first beat is the accent", (pl.log, a.snapshot()["beat"]), (["accent"], 0))
    c.t += 0.6; a.pump(); c.t += 0.6; a.pump(); c.t += 0.6; a.pump(); c.t += 0.6; a.pump()
    check("four-four bar", pl.log, ["accent", "normal", "normal", "normal", "accent"])
    a.on_key("F9")
    check("stop", (a.snapshot()["running"], a.snapshot()["beat"]), (False, -1))
    c.t += 5; n = len(pl.log); a.pump()
    check("no sound while stopped", len(pl.log), n)
    for _ in range(400): a.on_key("F11")
    check("upper bound", a.snapshot()["bpm"], BPM_MAX)
    for _ in range(900): a.on_key("F10")
    check("lower bound", a.snapshot()["bpm"], BPM_MIN)
    c.t += 10
    a.on_key("F11")
    check("one tap is one BPM", a.snapshot()["bpm"], 21)
    c.t += 10
    for _ in range(30):                                         # a held key: ~30 repeats a second
        c.t += 0.033; a.on_key("F11")
    check("holding accelerates", a.snapshot()["bpm"] > 21 + 30, True)
    c.t += 10; b0 = a.snapshot()["bpm"]; a.on_key("F10")
    check("accel restarts after a pause", a.snapshot()["bpm"], b0 - 1)
    # live option changes
    c.t += OPT_EVERY + 0.1
    opts.update(sig="6/8", sub="triplet", vol=30, timbre="wood", accent=False)
    s = a.snapshot()
    check("signature live", (s["num"], s["sig"], s["sub"]), (6, "6/8", "TRIPLETS"))
    check("timbre and volume live", pl.prepared[-1], ("wood", 30))
    check("bpm kept when the bpm option is unchanged", s["bpm"], b0 - 1)
    c.t += OPT_EVERY + 0.1; opts["bpm"] = 140
    check("bpm option change applies", a.snapshot()["bpm"], 140)
    c.t += OPT_EVERY + 0.1; opts.update(sig="bogus", sub="bogus", vol=999, timbre="bogus", bpm=9999)
    s = a.snapshot()
    check("bad options are clamped", (s["num"], s["bpm"], pl.prepared[-1], a.opt["sub"]), (4, BPM_MAX, ("piano", 100), "none"))
    # autostart option
    opts.update(sig="4/4", sub="none", vol=70, timbre="piano", bpm=100, autostart=True)
    b = App(c, FakePlayer(), options=lambda d: dict(opts), persist=False)
    b.start()
    check("autostart", b.snapshot()["running"], True)
    b.stop()
    # the timer thread really runs (real clock, short): a few beats at 300 bpm
    pr = FakePlayer()
    r = App(time.monotonic, pr, options=lambda d: dict(DEFAULTS, bpm=300), persist=False)
    r.start(); r.on_key("F9"); time.sleep(1.0); r.stop()
    check("thread plays ~5 beats a second", 3 <= len(pr.log) <= 7, True)
    check("thread: bar starts with the accent", pr.log[:1], ["accent"])
    # no winsound: the real Player does not crash
    p = Player(); p.prepare("clave", 20)
    p.play("accent"); p.play("normal"); p.play("sub"); p.play("missing")
    check("real player without winsound", p.snd in (False, None) or hasattr(p.snd, "PlaySound"), True)
    # screens: every state renders and stays inside the safe area
    snaps = [x for _, x in previews()]
    for sig in SIGS:
        for beat in (-1, 0, 1, SIGS[sig] - 1):
            for run in (False, True):
                snaps.append(sample(20, sig, "sixteenth", run, beat if run else -1))
                snaps.append(sample(300, sig, "none", run, beat if run else -1))
    for sn in snaps:
        cv = render(sn)
        out = [(x, y) for y in range(H) for x in range(W)
               if (x < X0 or x > X1) and any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
        if out:
            check("inside the safe area", out[:3], [])
            break
    check("tempo words", [tempo_word(b) for b in (20, 60, 100, 119, 130, 180, 250)],
          ["LARGO", "LARGHETTO", "ANDANTE", "MODERATO", "ALLEGRO", "VIVACE", "PRESTO"])
    print("pianometro sim:", "ok" if ok else "FAILED")
    return ok
