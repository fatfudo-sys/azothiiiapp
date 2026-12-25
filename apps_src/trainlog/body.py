"""ROG AZOTH II Training Progress (訓練進度).

Follows one log file of yours while a model trains and draws the run as a ski descent: the loss curve is the
slope, the skier is where the run is now, the flag on the right is the end. It reads loss, step, epoch and ETA
from the usual line shapes (Keras, tqdm, Hugging Face Trainer, "step 10/100 loss 0.5", JSON lines).
Keys (only these are swallowed, normal typing is untouched):
  INS slope view / numbers view   INS+ESC quit   (spare: F13)
The file is opened read-only on this PC; nothing is sent anywhere.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: re, stat
# uses: viz
KEYS = {0x7C: "F13"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None,
            "INS+LEFT": None, "INS+RIGHT": None, "INS+UP": None, "INS+DOWN": None}
DEFAULTS = {"path": "", "key": "", "smooth": 1, "stall": 5, "beep": False}
TICK_S, HEAD_BYTES, TAIL_BYTES, CHUNK = 2.0, 4, 2_000_000, 2_000_000
MAX_POINTS, DRAW_POINTS = 240, 80
SMOOTH = {0: 0.0, 1: 0.6, 2: 0.9}

# ---------------------------------------------------------------- reading numbers out of log lines
NUM = r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?|[-+]?(?:nan|inf)\b)"
SEP = r"""['"]?\s*[:=]?\s*(?:tensor\()?\s*"""
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
VAL_RX = re.compile(r"(?<![A-Za-z0-9])(?:val|valid|validation|eval|test)[_/ \-]?loss" + SEP + NUM, re.I)
LOSS_RX = re.compile(r"(?<![A-Za-z0-9_])(?:(?:train|training|total)[_/ ]?)?loss(?![A-Za-z_])" + SEP + NUM, re.I)
STEP_RX = re.compile(r"(?<![A-Za-z0-9./_])(?:(?:global|train|training|current|curr)[_ ])?(?:step|iteration|iter|batch)s?"
                     r"['\"]?\s*[\[:=#]?\s*(\d{1,12})(?![\d.])(?:\s*(?:/|of)\s*(\d{1,12}))?", re.I)
# settings and records that only look like progress: "max steps = 1000", "best_epoch: 1", "best loss 0.2"
NOT_NOW_RX = re.compile(r"(?<![A-Za-z])(?:(?:max|maximum|min|total|num|number of|save|saving|logging|log|eval|evaluation|"
                        r"warmup|optimization|accumulation|decay|best|start|every)[_ ]"
                        r"(?:steps?|iters?|iterations?|epochs?|batch(?:es)?)|(?:best|min)[_ ]loss)(?![A-Za-z])"
                        r"(?:[_ ]per[_ ]\w+)?\s*[:=]?\s*[-+]?[\d.]*(?:[eE][-+]?\d+)?", re.I)
FRAC_RX = re.compile("(?<![\\d./])(\\d{1,12})/(\\d{1,12})\\s*(?:\\[|\u2501|\\|)")
EPOCH_RX = re.compile(r"(?<![A-Za-z0-9])epoch['\"]?\s*[\[:=#]?\s*(\d{1,7}(?:\.\d+)?)(?![\d])(?:\s*(?:/|of)\s*(\d{1,7}))?", re.I)
ETA_RX = re.compile(r"(?<![A-Za-z0-9])eta['\"]?\s*[:=]?\s*"
                    r"((?:\d+\s*days?,?\s*)?\d+(?::\d\d){1,2}|(?:\d+\s*[dhms](?![a-z])\s*){1,4})", re.I)
TQDM_RX = re.compile(r"\[\s*\d+(?::\d\d){1,2}<(\d+(?::\d\d){1,2})")
LR_RX = re.compile(r"(?<![A-Za-z0-9])(?:lr|learning[_ ]rate)" + SEP + NUM, re.I)

def seconds(text):
    """'1:02:03', '02:03', '2 days, 1:00:00' or '1h 20m' -> seconds, or None."""
    t = text.strip().lower()
    days = 0
    m = re.match(r"(\d+)\s*days?,?\s*(.*)", t)
    if m:
        days, t = int(m.group(1)), m.group(2)
    if ":" in t:
        total = 0
        for part in t.split(":"):
            total = total * 60 + int(part)
    else:
        found = re.findall(r"(\d+)\s*([dhms])", t)
        if not found:
            return None
        total = sum(int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u] for n, u in found)
    total += days * 86400
    return total if total < 10 ** 8 else None                    # more than three years: nonsense, not a time left

def number(text):
    try:
        return float(text)
    except ValueError:
        return None

def parse_line(line, key=""):
    """One log line -> the numbers found in it: loss, val, step, steps, epoch, epochs, eta, lr (only what is there)."""
    # runs of blanks are closed up first: several \s* in a row would otherwise take minutes on a long padded line
    line = " ".join(ANSI.sub("", line)[:2000].split())
    out = {}
    m = VAL_RX.search(line)
    if m:
        out["val"] = number(m.group(1))
    rest = VAL_RX.sub(" ", line)                               # "val_loss" must not be taken for the training loss
    rest = NOT_NOW_RX.sub(" ", rest)
    rx = LOSS_RX
    if key:
        rx = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(key) + SEP + NUM, re.I)
        rest = line
    m = rx.search(rest)
    if m:
        out["loss"] = number(m.group(1))
    now_line = NOT_NOW_RX.sub(" ", line)
    m = EPOCH_RX.search(now_line)
    if m:
        out["epoch"] = float(m.group(1))
        if m.group(2):
            out["epochs"] = int(m.group(2))
    step, frac = STEP_RX.search(now_line), FRAC_RX.search(line)
    if step and step.group(2):
        out["step"], out["steps"] = int(step.group(1)), int(step.group(2))
    elif frac:
        out["step"], out["steps"] = int(frac.group(1)), int(frac.group(2))
    elif step:
        out["step"] = int(step.group(1))
    m = TQDM_RX.search(line) or ETA_RX.search(line)
    if m:
        sec = seconds(m.group(1))
        if sec is not None:
            out["eta"] = sec
    m = LR_RX.search(line)
    if m:
        out["lr"] = number(m.group(1))
    return out

class Run:
    """What is known about the run: the loss series (thinned as it grows) and the latest numbers."""
    def __init__(self):
        self.buckets, self.size, self.acc, self.n = [], 1, 0.0, 0
        self.d = {}                                            # loss val step steps epoch epochs eta lr
        self.best, self.bad, self.eta_at, self.watch = None, False, 0.0, []
        self.done_epoch = False                                # the epoch number came with a loss: that epoch is over
    def add_loss(self, v):
        if v is None or v != v or abs(v) > 1e30:               # nan, inf or blown up (sums would overflow)
            self.bad = True
            return
        self.bad = False
        self.d["loss"] = v
        self.best = v if self.best is None else min(self.best, v)
        self.acc += v
        self.n += 1
        if self.n >= self.size:
            self.buckets.append(self.acc / self.n)
            self.acc, self.n = 0.0, 0
            if len(self.buckets) >= MAX_POINTS:
                b = self.buckets
                self.buckets = [(b[i] + b[i + 1]) / 2.0 for i in range(0, len(b) - 1, 2)]
                self.size *= 2
    def feed(self, got, now):
        e = got.get("epoch")
        if e is not None and e <= 1 and self.d.get("epoch", 0) > 1.5:          # a new run appended to the same file
            self.__init__()
        side = got.get("steps")
        if side and "loss" not in got and self.best is not None and side < (self.d.get("steps") or 0):
            got = {k: v for k, v in got.items() if k not in ("step", "steps", "eta")}     # a shorter evaluation bar
        for k in ("val", "steps", "epochs", "lr", "step"):
            if got.get(k) is not None:
                self.d[k] = got[k]
        if e is not None:
            self.d["epoch"] = e
            self.done_epoch = "loss" in got and "step" not in got
        if "eta" in got:
            self.d["eta"], self.eta_at = got["eta"], now
        if "loss" in got:
            self.add_loss(got["loss"])
    def fraction(self):
        """How far the whole run is, 0..1, or None when the log does not tell."""
        d = self.d
        step, steps, epoch, epochs = (d.get(k) for k in ("step", "steps", "epoch", "epochs"))
        inside = min(1.0, step / steps) if step is not None and steps else None
        if epochs and epoch is not None:
            if epoch != int(epoch):
                f = epoch / epochs
            elif inside is not None:
                f = (max(0, epoch - 1) + inside) / epochs
            else:
                f = (epoch if self.done_epoch else max(0, epoch - 1)) / epochs
        else:
            f = inside
        return None if f is None else max(0.0, min(1.0, f))
    def mark(self, now):
        """Remember progress over time, for an estimate when the log prints no ETA of its own."""
        f = self.fraction()
        if f is None:
            return
        if self.watch and f < self.watch[-1][1]:
            self.watch = []
        if not self.watch or now - self.watch[-1][0] >= 10:
            self.watch = (self.watch + [(now, f)])[-60:]
    def eta(self, now):
        """(seconds left, True when it is this app's own estimate) or (None, False)."""
        if "eta" in self.d and now - self.eta_at < 600:
            return max(0.0, self.d["eta"] - (now - self.eta_at)), False
        f = self.fraction()
        if f is not None and self.watch and now - self.watch[0][0] >= 30 and f > self.watch[0][1]:
            rate = (f - self.watch[0][1]) / (now - self.watch[0][0])
            return (1.0 - f) / rate, True
        return None, False
    def series(self, smooth):
        pts = self.buckets + ([self.acc / self.n] if self.n else [])
        if smooth and pts:
            out, last = [], pts[0]
            for v in pts:
                last = last * smooth + v * (1 - smooth)
                out.append(last)
            out[-1] = (out[-1] + pts[-1]) / 2.0
            pts = out
        if len(pts) > DRAW_POINTS:
            k = (len(pts) - 1) / (DRAW_POINTS - 1.0)
            pts = [pts[int(round(i * k))] for i in range(DRAW_POINTS)]
        return pts

# ---------------------------------------------------------------- following the file
class Tail:
    """New lines of a growing text file (also \\r progress bars and the UTF-16 of Windows PowerShell's ">")."""
    def __init__(self, path):
        self.path, self.pos, self.ident, self.buf, self.enc, self.quiet = path, 0, None, "", "utf-8", 0
    def read(self):
        """(lines, started over). Raises OSError when the file cannot be read."""
        st = os.stat(self.path)
        if not stat.S_ISREG(st.st_mode):
            raise OSError("not a file")
        fresh = self.ident != st.st_ino or st.st_size < self.pos
        lines = []
        with open(self.path, "rb") as f:
            if fresh or not self.pos:                          # a file first seen empty may turn out to be UTF-16
                self.enc = "utf-16-le" if f.read(HEAD_BYTES)[:2] == b"\xff\xfe" else "utf-8"
            if fresh:
                self.ident, self.buf = st.st_ino, ""
                self.pos = max(0, st.st_size - TAIL_BYTES)
                self.pos -= self.pos % 2
                skip = self.pos > 0
            f.seek(self.pos)
            data = f.read(CHUNK)
        if self.enc == "utf-16-le":
            data = data[:len(data) - len(data) % 2]
        self.pos += len(data)
        if not data:
            self.quiet += 1
            if self.quiet == 2 and self.buf:                   # a last line without a newline
                lines, self.buf = [self.buf], ""
            return lines, fresh
        self.quiet = 0
        parts = re.split(r"[\r\n]+", self.buf + data.decode(self.enc, "replace").replace("\ufeff", ""))
        self.buf = parts.pop()[-4000:]
        if fresh and skip and parts:
            parts.pop(0)                                       # the first piece starts in the middle of a line
        return [p for p in parts if p.strip()], fresh

def clean_path(p):
    p = str(p or "").strip().strip('"').strip("'").strip()
    return os.path.expandvars(os.path.expanduser(p)) if p else ""

def short_name(path):
    name = re.split(r"[\\/]", path)[-1].upper()
    return "".join(c for c in name if c in GLYPHS)[:18]

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, now=time.time, options=None):
        self.persist, self.now = persist, now
        self.options = options or ((lambda: load_options(DEFAULTS)) if persist else (lambda: dict(DEFAULTS)))
        self.lock, self.stopping, self.wake = threading.Lock(), threading.Event(), threading.Event()
        self.opt = dict(DEFAULTS)
        self.path, self.key, self.tail, self.run = "", "", None, Run()
        self.err, self.changed, self.was = "setup", 0.0, ""
        self.stats = bool((load_settings({"stats": False}) if persist else {"stats": False})["stats"])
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
                self.err = "read"
            self.wake.wait(TICK_S)
            self.wake.clear()
    def tick(self):
        opt = self.options()
        path, key = clean_path(opt.get("path")), str(opt.get("key") or "").strip()[:40]
        now = self.now()
        with self.lock:
            self.opt = opt
            if path != self.path or key != self.key:
                self.path, self.key = path, key
                self.tail, self.run, self.was = Tail(path) if path else None, Run(), ""
                self.err = "" if path else "setup"
        if not self.tail:
            return
        try:
            mtime = os.stat(path).st_mtime
            lines, fresh = self.tail.read()
        except OSError:
            with self.lock:
                self.err = "missing"
            return
        found = [parse_line(ln, key) for ln in lines]          # outside the lock: the screen does not wait for it
        with self.lock:
            if fresh:
                self.run, self.was = Run(), ""
                self.changed = min(now, mtime)
            elif lines:
                self.changed = now
            self.err = ""
            for got in found:
                self.run.feed(got, now)
            if not fresh:
                self.run.mark(now)
            state = self.state(now)
        if self.was and state != self.was and state in ("done", "nan") and opt.get("beep"):
            beep((880, 120), (1320, 180)) if state == "done" else beep((300, 300), (240, 300))
        self.was = state
    def state(self, now):
        if self.err:
            return self.err
        r = self.run
        if r.bad:
            return "nan"
        if r.best is None:
            return "waiting"
        f = r.fraction()
        if f is not None and f >= 0.9995:
            return "done"
        stall = self.opt.get("stall")
        stall = stall if type(stall) in (int, float) and 1 <= stall <= 600 else 5
        return "stalled" if now - self.changed > stall * 60 else "run"
    def on_key(self, key):
        if key == "F13":
            self.stats = not self.stats
            if self.persist:
                save_settings({"stats": self.stats})
    def snapshot(self):
        now = self.now()
        with self.lock:
            r, state = self.run, self.state(now)
            smooth = SMOOTH.get(self.opt.get("smooth"), SMOOTH[1])
            f = r.fraction()
            eta, est = r.eta(now) if state == "run" else (None, False)
            d = r.d
            s = dict(state=state, stats=self.stats, file=short_name(self.path), t=int(now),
                     frac=None if f is None else round(f, 3), loss=fmt_loss(d.get("loss")), best=fmt_loss(r.best),
                     val=fmt_loss(d.get("val")), lr="%.1E" % d["lr"] if d.get("lr") is not None else "",
                     pts=tuple(round(v, 5) for v in r.series(smooth)),
                     epoch=fmt_pair(d.get("epoch"), d.get("epochs")), step=fmt_pair(d.get("step"), d.get("steps")),
                     eta="" if eta is None else fmt_eta(eta), est=est,
                     idle=int((now - self.changed) // 60) if state == "stalled" else 0)     # minutes
        if state not in ("run", "nan"):
            s["t"] = 0 if state != "done" else int(now) % 60    # nothing moves once it stops
        return s

def fmt_loss(v):
    if v is None:
        return ""
    a = abs(v)
    if v != v:
        return "NAN"
    if a >= 1000 or (a and a < 0.001):
        return "%.1E" % v
    return "%.4f" % v if a < 1 else "%.3f" % v if a < 100 else "%.1f" % v

def short_int(n):
    n = int(n)
    return str(n) if n < 10000 else "%.1fK" % (n / 1e3) if n < 999950 else "%.1fM" % (n / 1e6)

def fmt_pair(a, b):
    if a is None:
        return ""
    one = "%.1f" % a if a != int(a) else short_int(a)
    return one + "/" + short_int(b) if b else one

def fmt_idle(minutes):
    return "%dM" % minutes if minutes < 60 else "%dH" % (minutes // 60) if minutes < 1440 else "%dD" % (minutes // 1440)

def fmt_eta(sec):
    sec = int(sec)
    if sec < 3600:
        return "%d:%02d" % (sec // 60, sec % 60) if sec < 600 else "%dM" % (sec // 60)
    if sec < 100 * 3600:
        return "%dH%02dM" % (sec // 3600, sec % 3600 // 60)
    return "%dD" % (sec // 86400)

# ---------------------------------------------------------------- drawing: the run is a ski slope
SKY = ((6, 10, 30), (26, 40, 86), (60, 76, 128))
SNOW, SNOW_LO, INK = (188, 206, 238), (150, 172, 214), (12, 22, 48)
TOP_Y, LOW_Y = 31, 64                          # the slope lives here: text above, snow text below

def sky(cv, t):
    viz_vgrad(cv, SKY)
    for i in range(22):
        x, y = X0 + int(viz_rand(i, 3) * 118), int(viz_rand(i, 4) * 30)
        cv.blend(x, y, LABEL, 0.25 + 0.5 * viz_rand(i + int(t), 5))
    viz_poly(cv, [(21, 70), (21, 52), (42, 30), (58, 50), (78, 34), (104, 62), (122, 42), (140, 58), (140, 70)],
             (44, 58, 104), 0.8)

def scale_points(pts, frac):
    """The loss series as screen points: x follows the progress of the run, y the loss (log scale for wide ranges)."""
    width = 110 if frac is None else max(26, int(110 * frac))
    lo, hi = min(pts), max(pts)
    if lo > 0 and hi / lo > 25:
        pts, lo, hi = [math.log(v) for v in pts], math.log(lo), math.log(hi)
    span = (hi - lo) or 1.0
    n = max(1, len(pts) - 1)
    return [(21 + width * i / n, LOW_Y - (LOW_Y - TOP_Y) * (v - lo) / span if hi > lo else 48.0)
            for i, v in enumerate(pts)]

def y_at(line, x):
    for (x0, y0), (x1, y1) in zip(line, line[1:]):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / max(1e-6, x1 - x0)
    return line[-1][1]

SKIER = ("...ww....", "...ww....", "..rr.....", ".rrrr....", "..rrrk...", "..bb..k..", ".bb......", "yyyyyyyy.")
SKIER_DOWN = (".........", ".........", ".........", ".y.......", "..y..ww..", "bbrrrww..", ".y.......", "yyyyy....")

def flag(cv, x, y, col, t, size=1):
    cv.rect(int(x), int(y) - 11 * size, 1, 11 * size, (226, 232, 244))
    wave = int(t * 2) % 2
    viz_poly(cv, [(x + 1, y - 11 * size), (x + 7 * size, y - 9 * size + wave), (x + 1, y - 6 * size)], col)

def snow_field(cv, line):
    end = line[-1]
    top = line + [(X1 + 1, end[1])]
    viz_poly(cv, top + [(X1 + 1, H), (X0, H)], SNOW)
    viz_vgrad(cv, (SNOW, SNOW_LO), 68, 18)
    cv.polyline(line, 2.0, LABEL)

def slope_view(cv, s):
    state, t = s["state"], s["t"]
    sky(cv, t)
    line = scale_points(s["pts"], s["frac"]) if len(s["pts"]) > 1 else [(21, 40.0), (50, 48.0)]
    snow_field(cv, line)
    ex, ey = line[-1]
    if ex < 126:                                               # the part still ahead: a dashed piste
        viz_dash(cv, int(ex) + 4, int(ey) + 3, 128, int(min(66, ey + 6)), (100, 122, 170), 3, 3)
    flag(cv, 130, min(66, ey + 7) if ex < 126 else ey, SYS_GREEN if state == "done" else SYS_RED, t)
    sx = int(max(21, min(ex, 124) - 11))
    sy = int(y_at(line, sx + 9)) - 15                         # skis on the snow under the middle of the figure
    if state == "done":
        sx, sy = 112, int(ey) - 15
    viz_sprite(cv, SKIER_DOWN if state == "nan" else SKIER, sx, sy,
               {"w": (255, 224, 196), "r": SYS_ORANGE, "k": (40, 40, 60), "b": (30, 60, 140), "y": SYS_YELLOW}, 2)
    if state == "run":
        for i in range(9):                                     # spray behind the skis
            k = (viz_rand(i, 9) + t * 0.7 + i / 9.0) % 1.0
            px, py = sx - 2 - k * 15, sy + 13 - k * 9 + 5 * viz_rand(i, 2)
            cv.dot(max(22.0, px), py, 1.3 - 0.6 * k, LABEL, 1.0 - k * 0.6)
        viz_snow(cv, t, 14, seed=7, area=(21, 0, 119, 66), ground=False)
    if state == "done":
        viz_confetti(cv, t * 0.5 + 1.0, 26, 4, area=(21, 26, 119, 44))
    draw_smooth(cv, "LOSS", L, 2, 7, SYS_CYAN, 0.17)
    if s["epoch"]:
        rsmooth(cv, "EPOCH " + s["epoch"], R, 2, 7, LABEL2, 0.16)
    pill = {"run": None, "done": ("FINISH!", SYS_GREEN), "stalled": ("STALLED " + fmt_idle(s["idle"]), SYS_ORANGE),
            "nan": ("LOSS NAN", SYS_RED)}.get(state)
    room = R - L - 3 - (smooth_width(pill[0], 7, 0.17) + 8 if pill else 34 if s["frac"] is not None else 0)
    size = fit_size(s["loss"] or "--", room, (15, 13, 11, 9, 8, 7), 0.17)
    draw_smooth(cv, s["loss"] or "--", L, 12, size, SYS_RED if state == "nan" else LABEL, 0.17)
    if pill:
        w = smooth_width(pill[0], 7, 0.17) + 8
        cv.rrect(R - w + 1, 12, w, 12, 6, pill[1])
        draw_smooth(cv, pill[0], R - w + 5, 14, 7, BLACK, 0.17)
    elif s["frac"] is not None:
        rsmooth(cv, "%d%%" % int(s["frac"] * 100), R, 12, 11, SYS_YELLOW, 0.17)
    left = "STEP " + s["step"] if s["step"] else s["file"]
    right = ("%s %s" % ("EST" if s["est"] else "ETA", s["eta"])) if s["eta"] else ""
    room = R - L - 5 - smooth_width(right, 7, 0.17)
    for short in (s["step"].split("/")[0], ""):                # long numbers: drop the total, then the left side
        if smooth_width(left, 7, 0.17) <= room:
            break
        left = short
    size = 8 if smooth_width(left, 8, 0.17) + smooth_width(right, 8, 0.17) <= R - L - 5 else 7
    draw_smooth(cv, left, L, 75, size, INK, 0.17)
    if right:
        rsmooth(cv, right, R, 75, size, INK, 0.17)

def numbers_view(cv, s):
    """The second page: a cable car climbs with the progress; the numbers below."""
    t = s["t"]
    viz_vgrad(cv, ((10, 14, 36), (34, 46, 90)))
    viz_poly(cv, [(21, 86), (21, 46), (38, 30), (52, 44), (66, 36), (88, 56), (116, 28), (140, 46), (140, 86)], (30, 42, 78))
    if s["state"] == "run":
        viz_snow(cv, t, 16, seed=8, area=(21, 0, 119, 86), ground=False)
    f = s["frac"]
    a, b = (24.0, 30.0), (136.0, 12.0)
    cv.polyline([a, b], 1.2, (170, 182, 214))
    for x, y in (a, b):
        cv.rect(int(x) - 1, int(y), 3, 8, (170, 182, 214))
    k = 0.0 if f is None else f
    gx, gy = a[0] + (b[0] - a[0]) * (0.04 + 0.92 * k), a[1] + (b[1] - a[1]) * (0.04 + 0.92 * k)
    sway = math.sin(t * 2.2) * (1.0 if s["state"] == "run" else 0.0)
    cv.polyline([(gx, gy), (gx + sway, gy + 5)], 1.0, LABEL2)
    cv.rrect(int(gx + sway) - 8, int(gy) + 5, 16, 11, 4, SYS_RED)
    cv.rect(int(gx + sway) - 5, int(gy) + 8, 4, 4, (255, 236, 170))
    cv.rect(int(gx + sway) + 1, int(gy) + 8, 4, 4, (255, 236, 170))
    draw_smooth(cv, "%d%%" % int(k * 100) if f is not None else "--%", L, 4, 13, SYS_YELLOW, 0.17)
    rows = [("BEST", s["best"] or "--", SYS_GREEN), ("VAL", s["val"] or "--", SYS_PINK),
            ("EPOCH", s["epoch"] or "--", LABEL),
            ("EST" if s["est"] else "ETA", s["eta"] or ("DONE" if s["state"] == "done" else "--"), SYS_CYAN)]
    for i, (name, value, col) in enumerate(rows):
        x, y = 23 + i % 2 * 60, 40 + i // 2 * 23
        cv.rrect(x, y, 56, 21, 4, (8, 12, 32), 0.85)
        draw_smooth(cv, name, x + 4, y + 2, 7, LABEL2, 0.15)
        draw_smooth(cv, value, x + 4, y + 11, fit_size(value, 49, (8, 7), 0.17), col, 0.17)

def empty_view(cv, s):
    sky(cv, 0)
    line = [(21, 50.0), (60, 58.0), (100, 62.0), (139, 66.0)]
    snow_field(cv, line)
    viz_sprite(cv, SKIER, 34, 37, {"w": (255, 224, 196), "r": SYS_ORANGE, "k": (40, 40, 60), "b": (30, 60, 140),
                                   "y": SYS_YELLOW}, 2)
    flag(cv, 126, 64, SYS_RED, 0)
    title, sub = {"setup": ("SET A LOG FILE", "IN THE STORE SETTINGS"), "missing": ("FILE NOT FOUND", s["file"]),
                  "read": ("CANNOT READ", s["file"]), "waiting": ("WAITING FOR LOSS", s["file"])}[s["state"]]
    csmooth(cv, title, 6, fit_size(title, R - L, (10, 9, 8), 0.17), SYS_CYAN, 0.17)
    csmooth(cv, sub, 21, fit_size(sub, R - L, (7,)), LABEL, 0.16)
    csmooth(cv, "TRAINING PROGRESS", 75, 7, INK, 0.17)

def render(s):
    cv = Canvas()
    if s["state"] in ("setup", "missing", "read", "waiting"):
        empty_view(cv, s)
    elif s["stats"]:
        numbers_view(cv, s)
    else:
        slope_view(cv, s)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample screens
def sample(frac, state="run", stats=False, t=0, n=60):
    """A made-up run for the screenshots and the animation."""
    k = max(2, int(n * frac))
    pts = tuple(round(0.21 + 2.4 * math.exp(-i / (n * 0.17)) + 0.09 * (viz_rand(i, 21) - 0.5) * math.exp(-i / n), 5)
                for i in range(k))
    total, per = 10, 938
    done = frac * total
    ep = min(total, int(done) + 1)
    return dict(state=state, stats=stats, file="TRAIN.LOG", t=t, frac=round(frac, 3), loss=fmt_loss(pts[-1]),
                best=fmt_loss(min(pts)), val=fmt_loss(pts[-1] * 1.12), lr="3.0E-05", pts=pts,
                epoch="%d/%d" % (ep, total), step="%s/%d" % (max(1, min(per, int((done - ep + 1) * per))), per),
                eta=fmt_eta((1 - frac) * 2400) if state == "run" else "", est=False, idle=6 if state == "stalled" else 0)

def previews():
    nan = sample(0.45, "nan")
    nan["loss"] = "NAN"
    return [("1_slope.png", sample(0.62, t=3)), ("2_numbers.png", sample(0.62, stats=True, t=3)),
            ("3_finish.png", sample(1.0, "done", t=4))]

def demo():
    out = []
    for i in range(12):
        out.append(sample(0.12 + i * 0.068, t=i * 0.5 + 0.5))
    for i in range(5):
        out.append(sample(0.86 + i * 0.022, stats=True, t=i * 0.5 + 0.3))
    for i in range(6):
        out.append(sample(1.0, "done", t=i * 0.5))
    return out

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL %s: got %r want %r" % (name, got, want))
    p = parse_line
    check("plain", p("step 120/1000 loss 0.5231 lr 1e-4"), {"loss": 0.5231, "step": 120, "steps": 1000, "lr": 0.0001})
    check("keras", p("100/938 [==>....] - ETA: 3:20 - loss: 0.5012 - accuracy: 0.8 - val_loss: 0.61"),
          {"loss": 0.5012, "val": 0.61, "step": 100, "steps": 938, "eta": 200})
    check("keras3", p("938/938 \u2501\u2501\u2501 3s 3ms/step - accuracy: 0.9 - loss: 0.1234"),
          {"loss": 0.1234, "step": 938, "steps": 938})
    check("keras epoch", p("Epoch 3/10"), {"epoch": 3.0, "epochs": 10})
    check("torch", p("Epoch [2/5], Step [100/600], Loss: 1.5e-1"),
          {"loss": 0.15, "epoch": 2.0, "epochs": 5, "step": 100, "steps": 600})
    check("tqdm", p(" 45%|\u2588\u2588 | 450/1000 [01:23<01:41, 5.40it/s, loss=0.234]"),
          {"loss": 0.234, "step": 450, "steps": 1000, "eta": 101})
    check("hf", p("{'loss': 0.4321, 'grad_norm': 1.2, 'learning_rate': 2e-05, 'epoch': 1.5}"),
          {"loss": 0.4321, "lr": 2e-05, "epoch": 1.5})
    check("json", p('{"step": 40, "train_loss": 0.7, "eval_loss": 0.9}'), {"loss": 0.7, "val": 0.9, "step": 40})
    check("val words", p("Validation Loss: 0.6"), {"val": 0.6})
    check("detectron", p("eta: 1 day, 2:00:00  iter: 100  total_loss: 0.5"), {"loss": 0.5, "step": 100, "eta": 93600})
    check("other loss names are left", p("box_loss 1.2 cls_loss 0.3 batch size: 32"), {})
    check("own key", p("box_loss=1.2 cls_loss=0.3", "cls_loss"), {"loss": 0.3})
    check("tensor", p("loss=tensor(0.25, device='cuda:0')")["loss"], 0.25)
    check("nan", p("step 5 loss nan")["loss"] != p("step 5 loss nan")["loss"], True)
    check("noise", p("Downloading model.bin from the hub, 100%"), {})
    check("seconds", (seconds("02:03"), seconds("1h 20m"), seconds("45s")), (123, 4800, 45))
    check("settings are not progress", [p(x) for x in ("max_steps: 1000", "save_steps: 500, logging_steps: 10",
                                                       "Total optimization steps = 1000", "best_epoch: 1")], [{}] * 4)
    check("global step", p("global_step=40"), {"step": 40})
    check("a record is not the loss", p("loss 0.4 best_loss: 0.2"), {"loss": 0.4})
    start = time.perf_counter()
    check("padded line", p("loss" + " " * 1990 + "x"), {})
    check("padded line is quick", time.perf_counter() - start < 0.5, True)
    check("absurd eta", p("loss 1 eta " + "9" * 400 + "d"), {"loss": 1.0})
    r = Run()
    for x in ("loss 1e308", "loss 1e308"):
        r.feed(parse_line(x), 0)
    check("blown up", (r.bad, r.best), (True, None))
    r = Run()
    for x in ("10%|# | 100/1000 [00:10<01:30]", "{'loss': 0.5, 'epoch': 0.1}", "100%|##| 50/50 [00:05<00:00]"):
        r.feed(parse_line(x), 0)
    check("an evaluation bar does not finish the run", (r.d["step"], r.d["steps"], r.d["eta"]), (100, 1000, 90))
    r = Run()
    for i in range(1000):
        r.feed(parse_line("step %d/1000 loss %f" % (i + 1, 2.0 / (1 + i * 0.01))), 100.0)
    check("thinned", len(r.buckets) < MAX_POINTS, True)
    check("series", len(r.series(0.6)) <= DRAW_POINTS, True)
    check("fraction", r.fraction(), 1.0)
    r = Run()
    r.feed(parse_line("Epoch 3/10"), 0)
    check("epoch start", r.fraction(), 0.2)
    r.feed(parse_line("50/100 [=====>] - loss: 0.5"), 1)
    check("in epoch", r.fraction(), 0.25)
    r.feed(parse_line("Epoch 1/10"), 2)
    check("new run", (r.best, r.d["epoch"]), (None, 1.0))
    r = Run()
    r.feed(parse_line("step 100/1000 loss 1.0"), 0)
    r.mark(0)
    r.feed(parse_line("step 200/1000 loss 0.9"), 100)
    check("own estimate", (round(r.eta(100)[0]), r.eta(100)[1]), (800, True))
    r.feed(parse_line("loss nan"), 101)
    check("bad", r.bad, True)
    # the file follower: growth, \r bars, a line cut in two, truncation, UTF-16
    tmp = tempfile.mkdtemp(prefix="azoth_train_")
    path = os.path.join(tmp, "t.log")
    with open(path, "wb") as f:
        f.write(b"step 1/10 loss 1.0\nstep 2/10 lo")
    clock = {"t": 1000.0}
    a = App(persist=False, now=lambda: clock["t"], options=lambda: dict(DEFAULTS, path='"%s"' % path))
    a.tick()
    os.utime(path, (1000, 1000))
    check("first read", (a.snapshot()["step"], a.state(1000.0)), ("1/10", "run"))
    with open(path, "ab") as f:
        f.write(b"ss 0.8\r 30%|##| 3/10 [00:01<00:07, loss=0.7]\r")
    clock["t"] = 1002.0
    a.tick()
    check("grown", (a.snapshot()["step"], a.snapshot()["loss"]), ("3/10", "0.7000"))
    clock["t"] = 1002.0 + 400
    a.tick()
    check("stalled", a.snapshot()["state"], "stalled")
    with open(path, "wb") as f:
        f.write("step 9/9 loss 0.5\n".encode("utf-16"))
    a.tick()
    check("replaced and utf-16", (a.snapshot()["state"], a.snapshot()["step"]), ("done", "9/9"))
    open(path, "wb").close()
    late = Tail(path)
    late.read()
    with open(path, "ab") as f:
        f.write("step 1/2 loss 0.5\n".encode("utf-16"))
    check("utf-16 written after an empty first look", late.read()[0], ["step 1/2 loss 0.5"])
    os.remove(path)
    a.tick()
    check("missing", a.snapshot()["state"], "missing")
    os.rmdir(tmp)
    check("setup", App(persist=False).snapshot()["state"], "setup")
    a.on_key("F13")
    check("toggle", a.stats, True)
    check("keys", sorted(KEYS), [0x7C])
    check("quit key", QUIT_KEY, False)
    check("fmt", (fmt_eta(95), fmt_eta(4000), fmt_loss(3e-6), short_int(123456)), ("1:35", "1H06M", "3.0E-06", "123.5K"))
    shots = [s for _, s in previews()] + demo()
    for st in ("setup", "missing", "read", "waiting"):
        shots.append(dict(App(persist=False).snapshot(), state=st, file="TRAIN.LOG"))
    shots += [sample(0.02), sample(0.3, "stalled"), sample(0.3, "nan"), dict(sample(0.5), frac=None, step="", epoch=""),
              dict(sample(0.5), step="123.5K/1.0M", eta="12H34M", est=True),
              dict(sample(0.5, "stalled"), idle=14400, loss="-1.2E+300")]
    start = time.perf_counter()
    for s in shots:
        cv = render(s)
        check("safe area", any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)
                               for k in range(3)), False)
    check("fast", (time.perf_counter() - start) / len(shots) < 0.1, True)
    print("trainlog sim:", "ok" if ok else "FAILED")
    return ok
