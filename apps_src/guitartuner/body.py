"""ROG AZOTH II Guitar Tuner.

Listens to the PC's default recording device (microphone or line-in) and shows the pitch of what you play: the nearest note
(AUTO, chromatic) or the target string of the chosen tuning (STRING), the frequency, how many cents sharp (+) or flat (-),
a needle on a gauge, a signal level capsule, and a green "in tune" state within the tolerance (default +-5 cents).
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS toggles AUTO / STRING   INS+LEFT / INS+RIGHT previous / next string (STRING mode; it then stays on that string)
  INS+UP / INS+DOWN previous / next tuning   INS+ESC quit
  Spare keys: F9 AUTO / STRING   F10 next string   F11 next tuning   F12 quit
  Previous string and previous tuning are the chord-only key names F13 and F14, so no other key is swallowed.
Audio: winmm waveIn* through ctypes (16-bit mono, 22050 Hz, four 0.1 s buffers, polled: no callback, no window) in a background
thread that keeps the last 0.2 s. About every 0.12 s the window is analysed in pure Python: it is low-passed and decimated by 4
(5512 Hz), a normalized square-difference function (McLeod pitch method) finds the period (35-800 Hz) and the lag is refined on
the full-rate signal over several periods with a parabola. Readings pass a median of the last five (three must agree within
80 cents) and note / string / in-tune hysteresis. Nothing is recorded or sent anywhere. Where winmm is missing (not Windows)
there is no capture and the screen says NO MICROPHONE.
Needs Windows + Python 3 (stdlib only), a microphone or line-in as the Windows default recording device, keyboard attached
to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: array, itertools, operator, random
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13", 0x7D: "F14"}      # F13 / F14: chord-only names (no such keys)
REPEAT = ()
# INS = mode, INS+LEFT/RIGHT = string, INS+UP/DOWN = tuning; the kit's other defaults are removed so nothing else is taken
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F13", "INS+DOWN": "F11", "INS+UP": "F14", "INS+ENTER": None,
            "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None}
ACCENT = SYS_TEAL
RATE, DEC = 22050, 4                      # capture rate and decimation for the coarse period search
WIN = 4410                                # analysis window: 0.2 s, 5 periods of the lowest bass string
HOP = 0.12                                # seconds between analyses
FMIN, FMAX = 35.0, 800.0                  # search range in Hz (bass low E is 41.2 Hz, guitar E5 is 659 Hz)
CLARITY, KEY_K, KMAX = 0.5, 0.9, 6        # min NSDF peak, MPM key-maximum factor, max periods spanned by the fine search
HIST, NEED, NEAR = 5, 3, 80.0             # median of the last HIST readings; NEED must agree within NEAR cents
NOTE_HYST, TARGET_HYST, TOL_HYST = 0.08, 0.25, 1.5     # semitones, semitones, cents
HOLD_S, STALE_S, QUIET_S = 2.5, 0.8, 1.5  # keep the last note this long, show it dimmed after STALE_S, NO SIGNAL after QUIET_S
RETRY_S, POLL_S, OPT_EVERY = 4.0, 0.03, 3.0
HINT_S, MSG_S = 6.0, 2.2
A4_MIN, A4_MAX = 415, 466
GATES = {"low": 0.02, "normal": 0.008, "high": 0.003}     # RMS gate as a share of full scale: low sensitivity = high gate
NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
# id, name on the screen, strings as MIDI note numbers in the order they are listed (low to high; ukulele is re-entrant)
TUNINGS = (("standard", "STANDARD", (40, 45, 50, 55, 59, 64)), ("dropd", "DROP D", (38, 45, 50, 55, 59, 64)),
           ("dadgad", "DADGAD", (38, 45, 50, 55, 57, 62)), ("openg", "OPEN G", (38, 43, 50, 55, 59, 62)),
           ("opend", "OPEN D", (38, 45, 50, 54, 57, 62)), ("halfdown", "HALF STEP DN", (39, 44, 49, 54, 58, 63)),
           ("fulldown", "FULL STEP DN", (38, 43, 48, 53, 57, 62)), ("bass", "BASS EADG", (28, 33, 38, 43)),
           ("ukulele", "UKULELE GCEA", (67, 60, 64, 69)))
TUNING_IDS = tuple(t[0] for t in TUNINGS)
DEFAULTS = {"tuning": "standard", "a4": 440, "mode": "auto", "sens": "normal", "tol": 5}
MODES = ("auto", "string")

# ---------------------------------------------------------------- pitch maths
def midi_of(freq, a4=440.0):
    """The (fractional) MIDI note number of a frequency; 69 is A4."""
    return 69.0 + 12.0 * math.log2(freq / a4)

def freq_of(midi, a4=440.0):
    return a4 * 2.0 ** ((midi - 69.0) / 12.0)

def note_name(n):
    """(name with '#', octave) of a MIDI note number: 69 -> ("A", 4)."""
    return NAMES[n % 12], n // 12 - 1

def level_of(rms):
    """RMS (16-bit units) -> 0..1 on a -60 dB .. -10 dB scale for the level capsule."""
    return max(0.0, min(1.0, (20.0 * math.log10(max(rms, 1e-9) / 32768.0) + 60.0) / 50.0))

def vertex(a, b, c):
    """Parabola through three samples at -1, 0, +1 around a maximum -> offset of the peak (-0.5..0.5) and its height."""
    den = a - 2.0 * b + c
    if den >= 0:
        return 0.0, b
    off = 0.5 * (a - c) / den
    return off, b - 0.25 * (a - c) * off

# ---------------------------------------------------------------- pitch detection (pure Python, ~15 ms per analysis)
def decimate(x):
    """Low-pass with two 4-sample box filters (a triangle, null at RATE/4) and keep every 4th sample."""
    c = list(itertools.accumulate(x, initial=0.0))
    b = [c[i + 4] - c[i] for i in range(len(x) - 3)]
    c = list(itertools.accumulate(b, initial=0.0))
    return [(c[i + 4] - c[i]) * 0.0625 for i in range(0, len(b) - 3, 4)]

def coarse(d):
    """McLeod pitch method on the decimated signal -> (lag in decimated samples, clarity) or (None, 0)."""
    m = len(d)
    cs = list(itertools.accumulate((v * v for v in d), initial=0.0))
    tmax = min(int(RATE / DEC / FMIN) + 2, m // 2)
    ns = [1.0]
    for t in range(1, tmax + 1):
        den = cs[m - t] + cs[m] - cs[t]
        ns.append(2.0 * sum(map(operator.mul, d, itertools.islice(d, t, None))) / den if den > 0 else 0.0)
    i, n = 1, len(ns)
    while i < n and ns[i] > 0:                         # the first lobe is the lag-0 peak
        i += 1
    peaks = []
    while i < n:
        while i < n and ns[i] <= 0:
            i += 1
        best = 0
        while i < n and ns[i] > 0:
            if not best or ns[i] > ns[best]:
                best = i
            i += 1
        if best >= RATE / DEC / FMAX and best + 1 < n:
            peaks.append(best)
    if not peaks:
        return None, 0.0
    # heights after parabolic interpolation: a narrow peak between two samples is otherwise too low to be a key maximum
    pk = [(p,) + vertex(ns[p - 1], ns[p], ns[p + 1]) for p in peaks]
    top = max(h for _, _, h in pk)
    p, off, h = next(q for q in pk if q[2] >= KEY_K * top)       # the first key maximum: the shortest period, not a multiple
    return p + off, h

def fine(x, cs, period):
    """Refine a period (full-rate samples) on the whole-rate signal: correlate at k periods and divide by k, so the error
    of the parabolic peak shrinks k times. -> frequency in Hz, or None when the peak is not inside the search range."""
    n = len(x)
    k = max(1, min(KMAX, int(0.4 * n / period)))
    centre, hw = int(round(k * period)), max(2, min(2 * k + 4, int(period / 2) - 1))
    lo, hi = max(2, centre - hw), min(n - 256, centre + hw)
    vals = []
    for t in range(lo, hi + 1):
        den = cs[n - t] + cs[n] - cs[t]
        vals.append(2.0 * sum(map(operator.mul, x, itertools.islice(x, t, None))) / den if den > 0 else 0.0)
    if len(vals) < 3:
        return None
    j = max(range(len(vals)), key=vals.__getitem__)
    if j == 0 or j == len(vals) - 1:
        return None
    return RATE * k / (lo + j + vertex(vals[j - 1], vals[j], vals[j + 1])[0])

def analyse(x, gate=0.0):
    """One analysis of the last window of 16-bit samples -> (frequency in Hz or None, rms, clarity 0..1)."""
    n = len(x)
    if n < 1024:
        return None, 0.0, 0.0
    mean = sum(x) / n
    x = [v - mean for v in x]
    cs = list(itertools.accumulate((v * v for v in x), initial=0.0))
    rms = math.sqrt(cs[n] / n)
    if rms < gate or rms < 1.0:
        return None, rms, 0.0
    tau, clar = coarse(decimate(x))
    if tau is None or clar < CLARITY:
        return None, rms, max(0.0, clar)
    f = fine(x, cs, tau * DEC) or RATE / (tau * DEC)
    if not FMIN * 0.95 <= f <= FMAX * 1.05:
        return None, rms, clar
    return f, rms, min(1.0, clar)

# ---------------------------------------------------------------- reading -> note, string, cents
class Tracker:
    """Turns a stream of readings (a frequency or None per analysis) into what is shown, with hysteresis everywhere:
    the median of the last HIST readings (NEED must agree within NEAR cents), the note changes only 8 cents beyond the
    boundary, the target string only when another one is 0.25 semitone closer, "in tune" is left 1.5 cents later."""
    def __init__(self):
        self.hist, self.freq, self.t_ok = [], None, -1e9
        self.note, self.target, self.ok = None, None, False
    def push(self, now, f):
        self.hist = (self.hist + [f])[-HIST:]
        v = sorted(x for x in self.hist if x)
        if len(v) >= NEED:
            med = v[len(v) // 2]
            near = [x for x in v if abs(1200.0 * math.log2(x / med)) <= NEAR]
            if len(near) >= NEED:
                mid = len(near) // 2
                self.freq = near[mid] if len(near) % 2 else math.sqrt(near[mid - 1] * near[mid])
                self.t_ok = now
    def clear(self):
        self.hist, self.freq, self.note, self.target, self.ok = [], None, None, None, False
    def rearm(self):
        self.note, self.target, self.ok = None, None, False
    def measure(self, a4, strings, pin, tol):
        """-> (MIDI note shown, cents, target string index or None), or None while there is no reading. `strings` is
        None in AUTO mode (cents against the nearest note) or a tuple of MIDI notes (cents against the target string)."""
        if self.freq is None:
            return None
        m = midi_of(self.freq, a4)
        if self.note is None or abs(m - self.note) >= 0.5 + NOTE_HYST:
            self.note = int(round(m))
        if strings is None:
            note, tgt, cents = self.note, None, (m - self.note) * 100.0
        else:
            d = [abs(m - s) for s in strings]
            best = min(range(len(d)), key=d.__getitem__)
            cur = self.target
            tgt = pin if pin is not None else best if cur is None or d[cur] - d[best] > TARGET_HYST else cur
            self.target = tgt
            note, cents = strings[tgt], (m - strings[tgt]) * 100.0
        self.ok = abs(cents) <= tol or (self.ok and abs(cents) <= tol + TOL_HYST)
        return note, cents, tgt

# ---------------------------------------------------------------- capture: winmm waveIn through ctypes
WAVE_MAPPER, CALLBACK_NULL, WAVE_FORMAT_PCM, WHDR_DONE = 0xFFFFFFFF, 0, 1, 1
CHUNK, NBUF = 2205, 4                      # 0.1 s per buffer

class WAVEFORMATEX(ctypes.Structure):
    _pack_ = 1                             # mmsystem.h packs it to 1 byte: 18 bytes
    _fields_ = [("wFormatTag", ctypes.c_ushort), ("nChannels", ctypes.c_ushort), ("nSamplesPerSec", ctypes.c_uint),
                ("nAvgBytesPerSec", ctypes.c_uint), ("nBlockAlign", ctypes.c_ushort), ("wBitsPerSample", ctypes.c_ushort),
                ("cbSize", ctypes.c_ushort)]

class WAVEHDR(ctypes.Structure):           # natural alignment: 48 bytes on 64-bit Windows, 32 on 32-bit
    pass
WAVEHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", ctypes.c_uint), ("dwBytesRecorded", ctypes.c_uint),
                    ("dwUser", ctypes.c_void_p), ("dwFlags", ctypes.c_uint), ("dwLoops", ctypes.c_uint),
                    ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_void_p)]

class WaveIn:
    """The default recording device (WAVE_MAPPER) as 16-bit mono at RATE Hz. open() / read() / close() are all called from
    the capture thread. read() returns the new samples (maybe an empty list) or None when the device failed."""
    def __init__(self):
        self.dll, self.h, self.hdrs, self.bufs, self.idx = None, None, [], [], 0
    def open(self):
        if self.h is not None:
            return True
        try:
            dll = ctypes.WinDLL("winmm")                  # not on other systems: AttributeError
            ptr, uint = ctypes.c_void_p, ctypes.c_uint
            dll.waveInGetNumDevs.restype = uint
            dll.waveInOpen.argtypes = [ctypes.POINTER(ptr), uint, ctypes.POINTER(WAVEFORMATEX), ctypes.c_size_t,
                                       ctypes.c_size_t, uint]
            dll.waveInOpen.restype = uint
            for name in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
                getattr(dll, name).argtypes = [ptr, ctypes.POINTER(WAVEHDR), uint]
                getattr(dll, name).restype = uint
            for name in ("waveInStart", "waveInStop", "waveInReset", "waveInClose"):
                getattr(dll, name).argtypes = [ptr]
                getattr(dll, name).restype = uint
        except (AttributeError, OSError):
            return False
        if not dll.waveInGetNumDevs():
            return False
        fmt = WAVEFORMATEX(WAVE_FORMAT_PCM, 1, RATE, RATE * 2, 2, 16, 0)
        h = ctypes.c_void_p()
        if dll.waveInOpen(ctypes.byref(h), WAVE_MAPPER, ctypes.byref(fmt), 0, 0, CALLBACK_NULL) != 0:
            return False
        self.dll, self.h, self.idx = dll, h, 0
        try:
            for _ in range(NBUF):
                buf = ctypes.create_string_buffer(CHUNK * 2)
                hdr = WAVEHDR(ctypes.addressof(buf), CHUNK * 2, 0, None, 0, 0, None, None)
                if dll.waveInPrepareHeader(h, ctypes.byref(hdr), ctypes.sizeof(hdr)) != 0:
                    raise OSError("waveInPrepareHeader")
                self.bufs.append(buf); self.hdrs.append(hdr)
                if dll.waveInAddBuffer(h, ctypes.byref(hdr), ctypes.sizeof(hdr)) != 0:
                    raise OSError("waveInAddBuffer")
            if dll.waveInStart(h) != 0:
                raise OSError("waveInStart")
        except Exception:
            self.close()
            return False
        return True
    def read(self):
        if self.h is None:
            return None
        out = []
        try:
            for _ in range(NBUF):
                hdr = self.hdrs[self.idx]
                if not hdr.dwFlags & WHDR_DONE:
                    break
                a = array.array("h")
                a.frombytes(ctypes.string_at(hdr.lpData, hdr.dwBytesRecorded // 2 * 2))
                out.extend(a)
                if self.dll.waveInAddBuffer(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr)) != 0:
                    return None
                self.idx = (self.idx + 1) % NBUF
        except Exception:
            return None
        return out
    def close(self):
        h, dll = self.h, self.dll
        self.h = None
        if h is not None and dll is not None:
            for call in (lambda: dll.waveInStop(h), lambda: dll.waveInReset(h)):
                try: call()
                except Exception: pass
            for hdr in self.hdrs:
                try: dll.waveInUnprepareHeader(h, ctypes.byref(hdr), ctypes.sizeof(hdr))
                except Exception: pass
            try: dll.waveInClose(h)
            except Exception: pass
        self.hdrs, self.bufs, self.dll = [], [], None

# ---------------------------------------------------------------- the app
def clean(o):
    """Options as the app can use them: unknown or out-of-range values fall back to the defaults (a4 is clamped)."""
    d = dict(DEFAULTS)
    d.update({k: v for k, v in o.items() if k in DEFAULTS})
    if d["tuning"] not in TUNING_IDS: d["tuning"] = DEFAULTS["tuning"]
    if d["mode"] not in MODES: d["mode"] = DEFAULTS["mode"]
    if d["sens"] not in GATES: d["sens"] = DEFAULTS["sens"]
    if d["tol"] not in (3, 5, 8): d["tol"] = DEFAULTS["tol"]
    try:
        d["a4"] = max(A4_MIN, min(A4_MAX, int(round(d["a4"]))))
    except (TypeError, ValueError, OverflowError):
        d["a4"] = DEFAULTS["a4"]
    return d

def tuning_of(tid):
    return next(t for t in TUNINGS if t[0] == tid)

class App:
    def __init__(self, clock=time.monotonic, source=None, options=None, persist=True):
        self.clock, self.persist = clock, persist
        self.source = source or WaveIn()
        self.get_options = options or (load_options if persist else dict)
        self.lock, self.halt, self.thread = threading.Lock(), threading.Event(), None
        self.opt = clean(self.get_options(DEFAULTS))
        saved = load_settings({"mode": "", "tuning": "", "pin": -1}) if persist else {"mode": "", "tuning": "", "pin": -1}
        self.mode = saved["mode"] if saved["mode"] in MODES else self.opt["mode"]
        self.tuning = saved["tuning"] if saved["tuning"] in TUNING_IDS else self.opt["tuning"]
        n = len(tuning_of(self.tuning)[2])
        self.pin = saved["pin"] if self.mode == "string" and 0 <= saved["pin"] < n else None
        self.trk, self.meas = Tracker(), None
        self.buf, self.last_an = [], -1e9
        self.live, self.open_t, self.loud_t, self.level, self.cpu = False, 0.0, -1e9, 0.0, 0.0
        self.t0 = clock()
        self.msg = ("", 0.0)
        self.next_opt = self.t0 + OPT_EVERY
    # ---- capture thread
    def start(self):
        self.t0 = self.clock()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
    def stop(self):
        self.halt.set()
        if self.thread:
            self.thread.join(2.0)
            if not self.thread.is_alive():
                self.source.close()
    def _loop(self):
        retry = 0.0
        try:
            while not self.halt.is_set():
                now = self.clock()
                if not self.live and now >= retry:
                    retry = now + RETRY_S
                    self.set_live(bool(self.source.open()), now)
                if self.live:
                    data = self.source.read()
                    if data is None:                      # the device went away: close it and try again later
                        self.source.close()
                        self.set_live(False, now)
                    else:
                        self.ingest(data, now)
                self.halt.wait(POLL_S)
        finally:
            self.source.close()
    def set_live(self, live, now):
        with self.lock:
            self.live = live
            self.buf = []
            self.trk.clear()
            self.meas, self.level = None, 0.0
            if live:
                self.open_t = now
    def ingest(self, data, now):
        """New samples in, and an analysis when one is due (the thread calls this; the sim calls it with a fake clock)."""
        self.buf.extend(data)
        if len(self.buf) > WIN:
            del self.buf[:-WIN]
        if len(self.buf) < WIN or now - self.last_an < HOP:
            return
        self.last_an = now
        gate = GATES[self.opt["sens"]] * 32768.0
        c0 = time.process_time()
        f, rms, _ = analyse(list(self.buf), gate)
        self.cpu = time.process_time() - c0
        with self.lock:
            self.level = level_of(rms)
            if rms >= gate:
                self.loud_t = now
            self.trk.push(now, f)
            self._measure()
    def _measure(self):
        """(lock held) The note, cents and target for the current reading with the current settings."""
        strings = tuning_of(self.tuning)[2] if self.mode == "string" else None
        self.meas = self.trk.measure(self.opt["a4"], strings, self.pin, self.opt["tol"])
    # ---- keys and options
    def _save(self):
        if self.persist:
            save_settings({"mode": self.mode, "tuning": self.tuning, "pin": -1 if self.pin is None else self.pin})
    def _say(self, text):
        self.msg = (text, self.clock() + MSG_S)
    def _current_string(self):
        if self.pin is not None:
            return self.pin
        return self.meas[2] if self.meas and self.meas[2] is not None else 0
    def on_key(self, key):
        strings = tuning_of(self.tuning)[2]
        with self.lock:
            if key == "F9":
                self.mode = "string" if self.mode == "auto" else "auto"
                self.pin = None
                self.trk.rearm()
                self._say("STRING MODE" if self.mode == "string" else "AUTO MODE")
            elif key in ("F10", "F13"):
                if self.mode != "string":
                    self._say("INS: STRING MODE")
                else:
                    self.pin = (self._current_string() + (1 if key == "F10" else -1)) % len(strings)
                    self.trk.rearm()
                    self._say("STRING %d: %s%d" % ((self.pin + 1,) + note_name(strings[self.pin])))
            elif key in ("F11", "F14"):
                i = (TUNING_IDS.index(self.tuning) + (1 if key == "F11" else -1)) % len(TUNINGS)
                self.tuning, self.pin = TUNING_IDS[i], None
                self.trk.rearm()
                self._say(TUNINGS[i][1])
            else:
                return
            self._measure()
        self._save()
    def _apply(self, new):
        old, self.opt = self.opt, new
        with self.lock:
            if new["tuning"] != old["tuning"]:
                self.tuning, self.pin = new["tuning"], None
            if new["mode"] != old["mode"]:
                self.mode, self.pin = new["mode"], None
            if (new["a4"], new["tuning"], new["mode"]) != (old["a4"], old["tuning"], old["mode"]):
                self.trk.rearm()
            self._measure()
        self._save()
    def snapshot(self):
        now = self.clock()
        if now >= self.next_opt:
            self.next_opt = now + OPT_EVERY
            new = clean(self.get_options(DEFAULTS))
            if new != self.opt:
                self._apply(new)
        tid, tname, strings = tuning_of(self.tuning)
        with self.lock:
            if self.trk.freq is not None and now - self.trk.t_ok > HOLD_S:
                self.trk.clear()
                self.meas = None
            live, meas, level, ok = self.live, self.meas, self.level, self.trk.ok
            freq, age, loud = self.trk.freq, now - self.trk.t_ok, self.loud_t
            mode, pin, opened = self.mode, self.pin, self.open_t
        if not live:
            state = "mic"
        elif meas is not None:
            state = "note"
        elif now - loud < QUIET_S or now - opened < QUIET_S:
            state = "listen"
        else:
            state = "nosig"
        name, octave, hz, cents, target = "", 0, 0.0, 0, -1
        if state == "note":
            name, octave = note_name(meas[0])
            hz, cents, target = round(freq, 1), int(round(meas[1])), -1 if meas[2] is None else meas[2]
        elif mode == "string" and pin is not None:
            target = pin
        text, until = self.msg
        hint = text if now < until else HINTS[int((now - self.t0) // 2) % len(HINTS)] if now - self.t0 < HINT_S else ""
        return dict(state=state, mode=mode, pinned=pin is not None, tuning=tname,
                    strings=tuple(note_name(m)[0] for m in strings), target=target, name=name, octave=octave, hz=hz,
                    cents=cents, ok=bool(ok and state == "note" and age <= STALE_S), stale=state == "note" and age > STALE_S,
                    level=int(level * 20 + 0.5) if live else 0, gate=int(level_of(GATES[self.opt["sens"]] * 32768) * 20 + 0.5),
                    tol=self.opt["tol"], a4=self.opt["a4"], hint=hint)

HINTS = ("INS  AUTO / STRING", "INS+< >  STRING", "INS+UP/DN  TUNING")

# ---------------------------------------------------------------- the screen
GW = R - L + 1                                  # the gauge spans the whole text width, +-50 cents
GMID = L + GW // 2

def cents_color(c, ok, stale):
    if stale:
        return GRAY1
    return SYS_GREEN if ok else SYS_YELLOW if abs(c) <= 15 else SYS_ORANGE if abs(c) <= 35 else SYS_RED

def signed(c):
    return "%+d" % c if c else "0"

def render(s):
    cv = Canvas()
    right = "AUTO" if s["mode"] == "auto" else "STRING LOCK" if s["pinned"] else "STRING"
    header(cv, "TUNER", ACCENT, right, LABEL2)
    note = s["state"] == "note"
    col = cents_color(s["cents"], s["ok"], s["stale"]) if note else GRAY2
    # level capsule with the gate mark
    bar(cv, L, 46, GW, 3, s["level"] / 20.0, SYS_TEAL if s["level"] > s["gate"] else GRAY2)
    cv.rect(L + int(GW * s["gate"] / 20.0), 45, 1, 5, GRAY1)
    # gauge: track, in-tune zone, ticks, needle
    cv.rrect(L, 53, GW, 6, 3, GRAY5)
    zone = int(s["tol"] * GW / 100.0)
    cv.rrect(GMID - zone, 53, 2 * zone + 1, 6, 3, tuple(v // 4 for v in SYS_GREEN))
    for c in (-50, -25, 0, 25, 50):
        cv.rect(GMID + int(c * (GW - 1) / 100.0), 60, 1, 3 if c else 2, GRAY2)
    if note:
        x = GMID + int(round(max(-50, min(50, s["cents"])) * (GW - 3) / 100.0))
        cv.rrect(x - 1, 50, 3, 13, 1.5, col)
        text = signed(s["cents"])
        # left: the note, big, with its octave
        draw_smooth(cv, s["name"], L, 13, 24, col, 0.17)
        nw = smooth_width(s["name"], 24, 0.17)
        draw_smooth(cv, str(s["octave"]), L + nw + 2, 26, 11, LABEL2 if not s["stale"] else GRAY2, 0.15)
        # right: frequency, cents, what to do
        hz = "%.1f HZ" % s["hz"]
        rsmooth(cv, hz, R, 13, fit_size(hz, 54, (8, 7)), LABEL2, 0.15)
        rsmooth(cv, text, R, 23, 14, col, 0.17)
        if s["stale"]:
            todo, tc = "", GRAY2
        elif s["ok"]:
            todo, tc = "IN TUNE", SYS_GREEN
        elif s["cents"] < 0:
            todo, tc = "\u25b2 TUNE UP", col
        else:
            todo, tc = "\u25bc TUNE DOWN", col
        rsmooth(cv, todo, R, 38, fit_size(todo, 56, (7,)), tc, 0.15)
    else:
        msg, sub = {"mic": ("NO MICROPHONE", "CHECK WINDOWS MIC"), "nosig": ("NO SIGNAL", "PLAY A STRING"),
                    "listen": ("LISTENING...", "HOLD ONE NOTE")}[s["state"]]
        csmooth(cv, msg, 17, fit_size(msg, GW, (14, 12, 10, 9), 0.17), SYS_ORANGE if s["state"] == "mic" else LABEL2, 0.17)
        csmooth(cv, sub, 35, fit_size(sub, GW, (7,)), GRAY1, 0.15)
    # bottom row: the strings of the tuning (STRING mode) or the direction captions (AUTO)
    if s["mode"] == "string":
        n = len(s["strings"])
        slot = GW // n
        x0 = L + (GW - slot * n) // 2
        for i, nm in enumerate(s["strings"]):
            hit = i == s["target"]
            fill = (SYS_GREEN if s["ok"] else ACCENT) if hit and not s["stale"] else GRAY3 if hit else GRAY5
            cv.rrect(x0 + i * slot + 1, 65, slot - 2, 11, 4, fill)
            csmooth(cv, nm, 67, 8, BLACK if hit else LABEL2, 0.17 if hit else 0.15, x0 + i * slot + slot // 2)
    else:
        draw_smooth(cv, "FLAT", L, 66, 7, GRAY1, 0.15)
        rsmooth(cv, "SHARP", R, 66, 7, GRAY1, 0.15)
    footer(cv, s["hint"] or "%s  A4=%d" % (s["tuning"], s["a4"]), LABEL2 if s["hint"] else GRAY2)
    return cv

def shot(**kw):
    """A snapshot made from fixed sample data (previews and render checks)."""
    d = dict(state="note", mode="auto", pinned=False, tuning="STANDARD", strings=("E", "A", "D", "G", "B", "E"), target=-1,
             name="E", octave=4, hz=329.6, cents=0, ok=False, stale=False, level=12, gate=7, tol=5, a4=440, hint="")
    d.update(kw)
    return d

def previews():
    return [("1_in_tune.png", shot(cents=-2, ok=True, level=13)),
            ("2_sharp_needle.png", shot(name="G", octave=3, hz=200.6, cents=23, level=15)),
            ("3_string_flat.png", shot(mode="string", name="D", octave=3, hz=144.1, cents=-18, target=2, level=10))]

# ---------------------------------------------------------------- tests
GUITAR = (0.3, 1.0, 0.5, 0.3, 0.15)          # a weak fundamental under a strong 2nd harmonic: the classic octave trap

def synth(f, n=WIN, amps=(1.0,), level=0.3, snr=None, decay=0.0, t0=0.0, rng=None):
    """n samples of a tone (harmonic amplitudes `amps`, peak about level * full scale, exponential decay per second),
    optionally with white noise at `snr` dB below the tone's RMS."""
    sp = level * 32767.0 / sum(amps)
    sd = sp * math.sqrt(sum(a * a for a in amps) / 2.0) / 10 ** (snr / 20.0) if snr is not None else 0.0
    w = 2 * math.pi * f / RATE
    out = []
    for i in range(n):
        t = t0 + i / RATE
        v = sum(a * math.sin(w * (h + 1) * (i + t0 * RATE)) for h, a in enumerate(amps)) * sp * math.exp(-decay * t)
        out.append(int(round(v + (rng.gauss(0, sd) if sd else 0.0))))
    return out

def cents_between(a, b):
    return 1200.0 * math.log2(a / b)

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

class FakeSource:
    """A capture device that plays one tone in real time: new samples for the time that has passed since the last read."""
    def __init__(self, f=196.0, fail_open=False, fail_read_after=None):
        self.f, self.fail_open, self.fail_read_after = f, fail_open, fail_read_after
        self.opens, self.closes, self.reads, self.is_open, self.last, self.n = 0, 0, 0, False, 0.0, 0
    def open(self):
        if self.fail_open:
            return False
        self.opens += 1; self.is_open = True; self.last = time.monotonic()
        return True
    def read(self):
        self.reads += 1
        if self.fail_read_after is not None and self.reads > self.fail_read_after:
            return None
        now = time.monotonic()
        k = int((now - self.last) * RATE)
        self.last += k / RATE
        out = [int(9000 * math.sin(2 * math.pi * self.f * (self.n + i) / RATE)) for i in range(k)]
        self.n += k
        return out
    def close(self):
        if self.is_open:
            self.closes += 1
        self.is_open = False

def drive(app, clk, x, step=441):
    """Feed samples to the app in 0.02 s pieces with a fake clock running along."""
    for i in range(0, len(x), step):
        clk.t += step / RATE
        app.ingest(x[i:i + step], clk.t)

def make_app(**kw):
    clk = FakeClock()
    o = dict(DEFAULTS); o.update(kw.pop("opt", {}))
    a = App(clk, kw.pop("source", FakeSource()), options=lambda d: dict(o), persist=False)
    a.set_live(True, clk.t)
    return a, clk

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    rng = random.Random(7)
    # --- structure sanity of the winmm types (WAVEFORMATEX is packed to 1 byte, WAVEHDR is not)
    p = ctypes.sizeof(ctypes.c_void_p)
    fm = tuple(getattr(WAVEFORMATEX, n).offset for n, _ in WAVEFORMATEX._fields_)
    check("WAVEFORMATEX size / offsets", (ctypes.sizeof(WAVEFORMATEX), fm), (18, (0, 2, 4, 8, 12, 14, 16)))
    hd = tuple(getattr(WAVEHDR, n).offset for n, _ in WAVEHDR._fields_)
    want = {8: (48, (0, 8, 12, 16, 24, 28, 32, 40)), 4: (32, (0, 4, 8, 12, 16, 20, 24, 28))}[p]
    check("WAVEHDR size / offsets (%d-bit)" % (p * 8), (ctypes.sizeof(WAVEHDR), hd), want)
    check("WAVE_MAPPER is -1 as an unsigned int", WAVE_MAPPER, ctypes.c_uint(-1).value)
    fmt = WAVEFORMATEX(WAVE_FORMAT_PCM, 1, RATE, RATE * 2, 2, 16, 0)
    check("format block", (fmt.nAvgBytesPerSec, fmt.nBlockAlign, fmt.nSamplesPerSec), (RATE * 2, 2, RATE))
    # --- where winmm does not exist nothing is captured and nothing breaks
    if not hasattr(ctypes, "WinDLL"):
        w = WaveIn()
        check("no winmm: open fails, read is None", (w.open(), w.read()), (False, None))
        w.close(); w.close()
        a = App(persist=False, options=dict)
        a.start(); time.sleep(0.15)
        check("no winmm: NO MICROPHONE", a.snapshot()["state"], "mic")
        a.stop()
    # --- pitch maths
    check("A4 is 69", (note_name(69), note_name(40), note_name(28), note_name(61)), (("A", 4), ("E", 2), ("E", 1), ("C#", 4)))
    check("midi of 440 / 432 at a4 432", (round(midi_of(440.0), 6), round(midi_of(432.0, 432.0), 6)), (69.0, 69.0))
    check("reference shift 440 vs a4=432 is +31.8 cents", round(cents_between(440.0, 432.0), 1), 31.8)
    check("a4 415 puts A4 at 415 Hz", round(freq_of(69, 415.0), 6), 415.0)
    check("freq_of / midi_of round trip", abs(midi_of(freq_of(52.3, 447.0), 447.0) - 52.3) < 1e-9, True)
    for a4 in (415, 440, 466):
        check("E2 at a4=%d" % a4, round(freq_of(40, a4), 3), round(a4 * 2 ** (-29 / 12.0), 3))
    check("standard E2 is 82.41 Hz, bass E1 is 41.20 Hz", (round(freq_of(40), 2), round(freq_of(28), 2)), (82.41, 41.20))
    # --- accuracy: clean tones (1 cent), also detuned, every string of every tuning, the whole E2..E5 range
    notes = sorted({n for _, _, ss in TUNINGS for n in ss})
    worst, miss = {}, []
    for label, amps in (("sine", (1.0,)), ("guitar", GUITAR), ("plain", (1.0, 0.5, 0.3, 0.2))):
        for n in notes:
            for d in (0, 10, -10, 30, -30):
                f = freq_of(n) * 2 ** (d / 1200.0)
                r = analyse(synth(f, amps=amps))[0]
                if r is None:
                    miss.append((label, n, d)); continue
                worst[label] = max(worst.get(label, 0), abs(cents_between(r, f)))
    check("clean tones all found", miss, [])
    check("clean tones within 1 cent (worst %s)" % {k: round(v, 3) for k, v in worst.items()},
          all(v <= 1.0 for v in worst.values()), True)
    octave = []
    for n in range(40, 77):                                   # E2 .. E5
        for amps in ((1.0,), GUITAR):
            f = freq_of(n)
            r = analyse(synth(f, amps=amps, level=0.1))[0]
            if r is None or abs(cents_between(r, f)) > 1.0:
                octave.append((n, amps[0], r))
    check("no octave errors, E2..E5, sine and weak-fundamental", octave, [])
    for f in (41.0, 41.2, 82.4, 262.0):
        for amps in ((1.0,), GUITAR):
            r = analyse(synth(f, amps=amps))[0]
            check("%.1f Hz found within 1 cent" % f, r is not None and abs(cents_between(r, f)) <= 1.0, True)
    # --- accuracy: noisy (3 cents) and decaying plucks
    bad = []
    for n in (40, 45, 50, 55, 59, 64, 28, 33, 38, 43, 60, 67, 69):
        for amps, snr in ((GUITAR, 12), ((1.0,), 20), (GUITAR, 20)):
            f = freq_of(n) * 2 ** (rng.uniform(-30, 30) / 1200.0)
            r = analyse(synth(f, amps=amps, snr=snr, rng=rng))[0]
            if r is None or abs(cents_between(r, f)) > 3.0:
                bad.append((n, snr, None if r is None else round(cents_between(r, f), 1)))
    check("noisy tones within 3 cents (SNR 12 dB guitar-like, 20 dB)", bad, [])
    bad = []
    for n in (40, 45, 50, 55, 59, 64, 28):
        for dec in (3.0, 6.0):
            f = freq_of(n)
            r = analyse(synth(f, amps=GUITAR, decay=dec, t0=0.3))[0]
            if r is None or abs(cents_between(r, f)) > 1.5:
                bad.append((n, dec, r))
    check("decaying plucks within 1.5 cents", bad, [])
    # --- silence and noise are not notes
    g = GATES["normal"] * 32768.0
    check("digital silence", analyse([0] * WIN, g)[0], None)
    check("a constant (DC) is not a note", analyse([1234] * WIN, g)[0], None)
    check("a tone below the gate is ignored", analyse(synth(110.0, level=0.004), g)[0], None)
    check("the same tone above the gate is found", analyse(synth(110.0, level=0.05), g)[0] is not None, True)
    for lvl in (0.01, 0.05, 0.3):
        hits = sum(analyse([int(rng.gauss(0, lvl * 32767 / 3)) for _ in range(WIN)])[0] is not None for _ in range(12))
        check("white noise at %.2f is no note" % lvl, hits, 0)
    y = [rng.gauss(0, 3000) for _ in range(WIN + 8)]
    check("low-passed noise is no note", analyse([int(sum(y[i:i + 8]) / 2) for i in range(WIN)])[0], None)
    check("clicks are no note", analyse([20000 if i % 3000 == 0 else 0 for i in range(WIN)])[0], None)
    # --- measured cost of one analysis
    xs = [synth(freq_of(n), amps=GUITAR) for n in (40, 45, 52, 64, 28, 69)]
    c0 = time.process_time()
    for _ in range(5):
        for x in xs:
            analyse(x, g)
    cpu = (time.process_time() - c0) / 30
    print("guitartuner: CPU time per analysis %.1f ms (window %d samples = %.2f s, every %.2f s)"
          % (cpu * 1000, WIN, WIN / RATE, HOP))
    check("an analysis takes less than 60 ms", cpu < 0.06, True)
    # --- the tracker: needs three agreeing readings, no flicker, cents sign, no octave jump from one reading
    t = Tracker()
    t.push(0, 440.0); t.push(0, 440.0)
    check("two readings are not enough", t.freq, None)
    t.push(0, 440.0)
    check("three are", round(t.freq, 3), 440.0)
    t.push(1, None); t.push(1, 220.0); t.push(1, 440.0)
    check("one octave-wrong reading does not move the note", round(t.freq, 1), 440.0)
    t = Tracker()
    for f in (440.0, 220.0, 880.0, 440.0, 330.0):
        t.push(0, f)
    check("readings that disagree are not shown", t.freq, None)
    t = Tracker()
    for _ in range(3):
        t.push(0, freq_of(69.0) * 2 ** (10 / 1200.0))
    n, c, tg = t.measure(440.0, None, None, 5)
    check("10 cents sharp of A4 is +10", (n, round(c, 1), tg), (69, 10.0, None))
    t = Tracker()
    for _ in range(3):
        t.push(0, freq_of(69.0) * 2 ** (-23 / 1200.0))
    n, c, tg = t.measure(440.0, None, None, 5)
    check("23 cents flat of A4 is -23", (n, round(c, 1)), (69, -23.0))
    t = Tracker(); flips, last = 0, None
    for i in range(60):                                       # jitter of +-4 cents around the A4 / A#4 boundary
        t.push(i, freq_of(69.5 + rng.uniform(-0.04, 0.04)))
        r = t.measure(440.0, None, None, 5)
        if r:
            flips += r[0] != last and last is not None
            last = r[0]
    check("no flicker at the note boundary", flips <= 1, True)
    t = Tracker(); seq = []
    for m in [69.40 + 0.02 * i for i in range(20)] + [69.8 - 0.02 * i for i in range(26)]:   # up through 69.5 and back
        for _ in range(HIST):
            t.push(0, freq_of(m))
        seq.append((round(m, 2), t.measure(440.0, None, None, 5)[0]))
    up, back = [m for m, n in seq[:20] if n == 70][:1], [m for m, n in seq[20:] if n == 69][:1]
    check("up: switches only past +8 cents, back: only past -8 cents", (up, 69.40 <= back[0] <= 69.44), ([69.58], True))
    t = Tracker(); strings, flips, last = TUNINGS[0][2], 0, None
    for i in range(60):                                       # between the A and D strings (midpoint 47.5)
        t.push(i, freq_of(47.5 + rng.uniform(-0.1, 0.1)))
        r = t.measure(440.0, strings, None, 5)
        if r:
            flips += r[2] != last and last is not None
            last = r[2]
    check("no flicker between two strings", flips <= 1, True)
    t = Tracker(); oks = []
    for c in (4.0, 5.2, 6.0, 6.8, 5.5, 4.9, 3.0):
        t.push(0, 440.0 * 2 ** (c / 1200.0)); t.hist = [t.hist[-1]] * HIST; t.freq = 440.0 * 2 ** (c / 1200.0)
        t.measure(440.0, None, None, 5); oks.append(t.ok)
    check("in-tune state is left only past tol + 1.5 (6.5)", oks, [True, True, True, False, False, True, True])
    # --- string mode: the target of every tuning, and the nearest string
    for tid, tname, ss in TUNINGS:
        names = [note_name(m)[0] for m in ss]
        check("%s has 4 or 6 strings" % tid, len(ss) in (4, 6), True)
        for i, m in enumerate(ss):
            for d in (0.0, 0.2, -0.2):
                t = Tracker()
                for _ in range(3):
                    t.push(0, freq_of(m + d))
                n, c, tg = t.measure(440.0, ss, None, 5)
                check("%s string %d (%s) target at %+.1f" % (tid, i + 1, names[i], d),
                      (tg, n, round(c)), (i, m, round(d * 100)))
            t = Tracker()
            for _ in range(3):
                t.push(0, freq_of(m + 3.0))
            check("%s string %d pinned: cents against the pinned string" % (tid, i + 1),
                  round(t.measure(440.0, ss, i, 5)[1]), 300)
    check("standard tuning names", [note_name(m) for m in TUNINGS[0][2]],
          [("E", 2), ("A", 2), ("D", 3), ("G", 3), ("B", 3), ("E", 4)])
    check("ukulele is G C E A (re-entrant)", [note_name(m) for m in tuning_of("ukulele")[2]],
          [("G", 4), ("C", 4), ("E", 4), ("A", 4)])
    check("drop D, DADGAD, open G, open D",
          [[note_name(m)[0] for m in tuning_of(k)[2]] for k in ("dropd", "dadgad", "openg", "opend")],
          [list("DADGBE"), list("DADGAD"), list("DGDGBD"), ["D", "A", "D", "F#", "A", "D"]])
    check("half / full step down, bass",
          [[note_name(m)[0] for m in tuning_of(k)[2]] for k in ("halfdown", "fulldown", "bass")],
          [["D#", "G#", "C#", "F#", "A#", "D#"], list("DGCFAD"), list("EADG")])
    check("nine tunings", len(TUNINGS), 9)
    # --- the whole app through ingest(): states, AUTO and STRING readings
    a, clk = make_app()
    check("startup shows listening", a.snapshot()["state"], "listen")
    drive(a, clk, synth(110.0, n=RATE, amps=GUITAR, level=0.3))
    s = a.snapshot()
    check("A2 read in AUTO", (s["state"], s["name"], s["octave"], s["ok"], abs(s["cents"]) <= 1), ("note", "A", 2, True, True))
    check("frequency shown", abs(s["hz"] - 110.0) < 0.3, True)
    drive(a, clk, synth(110.0 * 2 ** (23 / 1200.0), n=RATE, amps=GUITAR, level=0.3))
    s = a.snapshot()
    check("23 cents sharp: not in tune, positive", (s["name"], s["cents"], s["ok"]), ("A", 23, False))
    clk.t += 1.0
    check("the note is dimmed after a moment", a.snapshot()["stale"], True)
    drive(a, clk, [0] * (3 * RATE))
    check("silence long enough: NO SIGNAL", a.snapshot()["state"], "nosig")
    drive(a, clk, [int(rng.gauss(0, 4000)) for _ in range(RATE)])
    check("loud noise: LISTENING", a.snapshot()["state"], "listen")
    a, clk = make_app(opt={"mode": "string"})
    drive(a, clk, synth(freq_of(50) * 2 ** (-18 / 1200.0), n=RATE, amps=GUITAR, level=0.3))
    s = a.snapshot()
    check("STRING mode: the D string, 18 cents flat", (s["mode"], s["target"], s["name"], s["octave"], s["cents"]),
          ("string", 2, "D", 3, -18))
    drive(a, clk, synth(freq_of(59), n=RATE, amps=GUITAR, level=0.3))
    check("the target follows to the B string", (a.snapshot()["target"], a.snapshot()["name"]), (4, "B"))
    a, clk = make_app(opt={"a4": 432})
    drive(a, clk, synth(432.0, n=RATE, amps=GUITAR, level=0.3))
    s = a.snapshot()
    check("A4 reference 432: 432 Hz is A4 in tune", (s["name"], s["octave"], s["cents"], s["ok"]), ("A", 4, 0, True))
    a, clk = make_app(opt={"a4": 432, "tol": 3})
    drive(a, clk, synth(440.0, n=RATE, amps=GUITAR, level=0.3))
    check("440 Hz against a4=432 is +32 cents", a.snapshot()["cents"], 32)
    a, clk = make_app(opt={"sens": "low"})
    drive(a, clk, synth(110.0, n=RATE, level=0.02))
    check("low sensitivity ignores a quiet tone", a.snapshot()["state"] != "note", True)
    a, clk = make_app(opt={"sens": "high"})
    drive(a, clk, synth(110.0, n=RATE, level=0.02))
    check("high sensitivity hears it", a.snapshot()["state"], "note")
    # --- keys
    a, clk = make_app()
    a.on_key("F10")
    check("string key in AUTO only explains", (a.mode, a.pin, a.snapshot()["hint"]), ("auto", None, "INS: STRING MODE"))
    a.on_key("F9")
    check("F9 switches to STRING, then back", (a.mode, (a.on_key("F9"), a.mode)[1]), ("string", "auto"))
    a.on_key("F9")
    seq = []
    for k in ("F10", "F10", "F10", "F10", "F10", "F10", "F13"):
        a.on_key(k); seq.append(a.pin)
    check("next string wraps (0 1 2 3 4 5 0 ...) and previous goes back", seq, [1, 2, 3, 4, 5, 0, 5])
    check("pinned shows LOCK and the target", (a.snapshot()["pinned"], a.snapshot()["target"]), (True, 5))
    a.on_key("F9"); a.on_key("F9")
    check("changing the mode releases the string", a.pin, None)
    seq = []
    for k in ("F11",) * 9 + ("F14",) * 2:
        a.on_key(k); seq.append(a.tuning)
    check("tuning cycles through nine and back", seq[:9], list(TUNING_IDS[1:]) + ["standard"])
    check("previous tuning wraps to ukulele", seq[9:], ["ukulele", "bass"])
    a.on_key("F14"); a.on_key("F14"); a.on_key("F14")
    check("... and keeps going down", a.tuning, TUNING_IDS[-5])
    a.tuning = "ukulele"
    for k in ("F10",) * 3:
        a.on_key(k)
    check("ukulele has four strings", (a.pin, a.mode), (3, "string"))
    a.on_key("F10")
    check("... and wraps after the fourth", a.pin, 0)
    a.on_key("F13"); a.on_key("F13")
    a.on_key("F12"); a.on_key("F99")
    check("unknown keys do nothing", (a.pin, a.tuning), (2, "ukulele"))
    check("the key table names only known keys", sorted(set(KEYS.values())), ["F10", "F11", "F13", "F14", "F9"])
    check("INS chords", {k: v for k, v in INS_KEYS.items() if v},
          {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F13", "INS+DOWN": "F11", "INS+UP": "F14"})
    check("persist=False writes nothing", os.path.exists(SAVE), False)
    # --- options
    check("clean defaults", clean({}), DEFAULTS)
    check("clean clamps a4", [clean({"a4": v})["a4"] for v in (300, 415, 440, 466, 900, 441.6)], [415, 415, 440, 466, 466, 442])
    check("clean rejects junk", clean({"tuning": "x", "mode": 3, "sens": "max", "tol": 4, "a4": None, "zzz": 1}), DEFAULTS)
    check("clean keeps valid", clean({"tuning": "bass", "mode": "string", "sens": "high", "tol": 8}),
          dict(DEFAULTS, tuning="bass", mode="string", sens="high", tol=8))
    o = {"v": dict(DEFAULTS)}
    clk = FakeClock()
    a = App(clk, FakeSource(), options=lambda d: dict(o["v"]), persist=False)
    a.on_key("F11")
    o["v"] = dict(DEFAULTS, tuning="dadgad", mode="string"); clk.t += OPT_EVERY + 0.1
    s = a.snapshot()
    check("a changed store option applies", (a.tuning, a.mode, s["tuning"]), ("dadgad", "string", "DADGAD"))
    # --- screens: every state inside the safe area
    snaps = [x for _, x in previews()]
    for st in ("mic", "nosig", "listen"):
        for mode in MODES:
            snaps.append(shot(state=st, mode=mode, level=0, gate=7, name="", hz=0.0, cents=0, target=-1))
    for tid, tname, ss in TUNINGS:
        names = tuple(note_name(m)[0] for m in ss)
        for mode in MODES:
            for tgt in range(len(ss)):
                for cents, okk in ((0, True), (-50, False), (49, False), (-250, False), (300, False), (-12, False)):
                    snaps.append(shot(mode=mode, tuning=tname, strings=names, target=tgt if mode == "string" else -1,
                                      name=names[tgt], octave=note_name(ss[tgt])[1], hz=freq_of(ss[tgt]), cents=cents,
                                      ok=okk, pinned=bool(tgt % 2), stale=cents == -12 and tgt % 2 == 0, level=20 * (tgt % 2)))
    snaps += [shot(name="A#", octave=4, hz=466.2, cents=-50, tol=8), shot(name="F#", octave=-1, hz=1000.0, cents=-9),
              shot(a4=466, hint="INS+UP/DN  TUNING"), shot(hint="HALF STEP DN"), shot(hint="STRING 6: E4", mode="string")]
    for h in HINTS:
        snaps.append(shot(hint=h))
        check("hint fits: " + h, smooth_width(h, 7, 0.15) <= GW, True)
    for msg in ("NO MICROPHONE", "CHECK WINDOWS MIC", "NO SIGNAL", "PLAY A STRING", "LISTENING...", "HOLD ONE NOTE"):
        check("message fits: " + msg, smooth_width(msg, 7, 0.15) <= GW, True)
    for tname in [t[1] for t in TUNINGS]:
        check("footer fits: " + tname, smooth_width(tname + "  A4=466", 7, 0.15) <= GW, True)
    for sn in snaps:
        cv = render(sn)
        out = [(x, y) for y in range(H) for x in range(W)
               if (x < X0 or x > X1) and any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
        if out:
            check("inside the safe area %s" % sn, out[:3], [])
            break
    # --- the capture thread with a fake device: starts, finds the note, stops, leaves nothing behind
    before = threading.active_count()
    src = FakeSource(196.0)
    a = App(source=src, options=dict, persist=False)
    a.start()
    s, t_end = a.snapshot(), time.monotonic() + 4.0
    while s["state"] != "note" and time.monotonic() < t_end:
        time.sleep(0.05); s = a.snapshot()
    check("thread: G3 found from the fake microphone", (s["state"], s["name"], s["octave"], abs(s["cents"]) <= 2),
          ("note", "G", 3, True))
    check("thread: opened once", (src.opens, src.is_open), (1, True))
    check("thread: analysis cost measured", 0 < a.cpu < 0.06, True)
    a.stop()
    check("thread: stopped, device closed once, nothing left", (a.thread.is_alive(), src.closes, src.is_open,
                                                               threading.active_count() == before), (False, 1, False, True))
    a.stop()
    check("thread: a second stop is harmless", src.closes, 1)
    src = FakeSource(fail_open=True)
    a = App(source=src, options=dict, persist=False)
    a.start(); time.sleep(0.2)
    check("thread: a microphone that cannot be opened -> NO MICROPHONE", a.snapshot()["state"], "mic")
    a.stop()
    src = FakeSource(fail_read_after=3)
    a = App(source=src, options=dict, persist=False)
    a.start(); time.sleep(0.4)
    check("thread: a device that fails while running is closed -> NO MICROPHONE", (a.snapshot()["state"], src.closes),
          ("mic", 1))
    a.stop()
    check("thread: no leak after the failures", threading.active_count() == before, True)
    print("guitartuner sim:", "ok" if ok else "FAILED")
    return ok
