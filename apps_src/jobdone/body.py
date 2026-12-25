"""ROG AZOTH II Job Done.

Put a long job on the track: name the programs to watch (a render, a build, an encoder, an installer) and a runner keeps
running while each is alive, with the time it has been going. When it ends, the keyboard screen celebrates.
It looks at the Windows process list (`tasklist`, run without a window) every 5 seconds, and asks Windows when a watched
process was started (GetProcessTimes, limited query access). Nothing else is read, nothing is stopped or changed. It can
tell that a program ended, not whether its job succeeded.
Keys: hold INS (only INS chords are taken, normal typing is untouched; F12 is not taken):
  INS close the celebration / next page   INS+BACKSPACE clear the finished marks   INS+ESC quit
  Ctrl+Alt+Q or the store's stop button quit too.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: csv
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14"}                     # chord-only names: the keyboard has no F13/F14, no real key is taken
REPEAT = ()
QUIT_KEY = False                                      # F12 stays with the other programs
INS_KEYS = {"INS": "F13", "INS+BACKSPACE": "F14"}
DEFAULTS = {"names": [], "min": 10, "beep": True}
MAX_JOBS = 6
LANES = 3
POLL_S = 5
PARTY_S = 14

# ---------------------------------------------------------------- the process list
def parse_tasklist(text):
    """`tasklist /FO CSV /NH` -> [(image name in lower case, pid)]."""
    out = []
    for row in csv.reader(text.splitlines()):
        if len(row) >= 2 and row[1].strip().isdigit():
            out.append((row[0].strip().lower(), int(row[1])))
    return out

def list_processes():
    exe = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "tasklist.exe")
    p = subprocess.run([exe, "/FO", "CSV", "/NH"], stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
                       creationflags=0x08000000 if os.name == "nt" else 0)          # CREATE_NO_WINDOW
    if p.returncode != 0:
        raise OSError("tasklist failed")
    try:
        text = p.stdout.decode("oem")                  # the console code page of this PC
    except (LookupError, UnicodeDecodeError):
        text = p.stdout.decode("utf-8", "replace")
    found = parse_tasklist(text)
    if not found:
        raise OSError("tasklist gave nothing")
    return found

def started_at(pid):
    """When a process was created (seconds since 1970), or None where Windows does not say."""
    try:
        k = ctypes.WinDLL("kernel32")
        k.OpenProcess.restype, k.OpenProcess.argtypes = wt.HANDLE, [wt.DWORD, wt.BOOL, wt.DWORD]
        k.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4
        k.CloseHandle.argtypes = [wt.HANDLE]
        h = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return None
        try:
            made, a, b, c = wt.FILETIME(), wt.FILETIME(), wt.FILETIME(), wt.FILETIME()
            if not k.GetProcessTimes(h, ctypes.byref(made), ctypes.byref(a), ctypes.byref(b), ctypes.byref(c)):
                return None
            return ((made.dwHighDateTime << 32) | made.dwLowDateTime) / 1e7 - 11644473600.0
        finally:
            k.CloseHandle(h)
    except (AttributeError, OSError):
        return None

def watch_list(value):
    """The names typed on the store page -> image names: "Blender" -> "blender.exe"."""
    out = []
    for s in value if isinstance(value, list) else []:
        s = str(s).strip().strip('"').lower()
        s = s.replace("/", "\\").split("\\")[-1]
        if s and not s.endswith((".exe", ".com", ".scr", ".bin", ".tmp")):    # "python3.11" has a dot, no ending
            s += ".exe"
        if s and s not in out:
            out.append(s)
    return out[:MAX_JOBS]

def title(image, i):
    """The name on a lane, in the letters the screen can draw."""
    base = image[:-4] if image.endswith(".exe") else image
    s = "".join(c for c in base.upper() if c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_.+")
    return s or "JOB %d" % (i + 1)

def clock(sec):
    sec = max(0, int(sec))
    if sec >= 3600:
        return "%d:%02d:%02d" % (sec // 3600, sec % 3600 // 60, sec % 60)
    return "%d:%02d" % (sec // 60, sec % 60)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, now=time.time, lister=list_processes, born=started_at, options=None, persist=True, sound=beep):
        self.now, self.lister, self.born, self.persist, self.fixed, self.sound = now, lister, born, persist, options, sound
        self.lock, self.quit, self.wake = threading.RLock(), threading.Event(), threading.Event()
        self.jobs, self.parties, self.party_until, self.page = {}, [], 0.0, 0
        self.err, self.polled, self.read_at = "", False, -1e9
        self.configure(dict(DEFAULTS, **(options or {})))

    def configure(self, opt):
        with self.lock:
            self.watch = watch_list(opt.get("names"))
            self.least = opt.get("min") if opt.get("min") in (0, 10, 60, 300) else 10
            self.beeps = bool(opt.get("beep", True))
            self.jobs = {n: self.jobs.get(n) or {"run": False, "since": 0.0, "exact": False, "count": 0, "last": None}
                         for n in self.watch}

    def options(self):
        if self.persist and self.fixed is None:
            o = load_options(DEFAULTS)
            if (watch_list(o["names"]), o["min"], o["beep"]) != (self.watch, self.least, self.beeps):
                self.configure(o)
                self.wake.set()

    def start(self):
        self.options()
        threading.Thread(target=self.run, daemon=True).start()

    def stop(self):
        self.quit.set()
        self.wake.set()

    def run(self):
        while not self.quit.is_set():
            self.wake.clear()
            if self.watch:
                self.poll()
            self.wake.wait(POLL_S)

    def poll(self):
        """One look at the process list. A list that could not be read changes nothing."""
        try:
            procs = self.lister()
        except Exception:
            self.err = "CANNOT LIST PROCESSES"
            return
        self.err, me, now = "", os.getpid(), self.now()
        with self.lock:
            for i, image in enumerate(self.watch):
                job = self.jobs[image]
                pids = [p for n, p in procs if n == image and p != me]
                if pids:
                    if not job["run"]:
                        times = [t for t in (self.born(p) for p in pids) if t is not None and 0 < t <= now + 5]
                        job.update(run=True, since=min(times) if times else now, exact=bool(times), last=None)
                    job["count"] = len(pids)
                elif job["run"]:
                    took = now - job["since"]
                    job.update(run=False, count=0, last=None)
                    if took >= self.least:
                        job["last"] = ("" if job["exact"] else ">") + clock(took)
                        self.parties.append((title(image, i), job["last"]))
                        if self.beeps:
                            self.sound((660, 110), (880, 110), (1320, 220))
            self.polled = True

    def on_key(self, key):
        if key == "F13":
            if self.parties:
                self.parties.pop(0)
                self.party_until = 0.0
            else:
                self.page = (self.page + 1) % self.pages()
        elif key == "F14":
            with self.lock:
                self.parties, self.party_until = [], 0.0
                for job in self.jobs.values():
                    job["last"] = None

    def pages(self):
        return max(1, (len(self.watch) + LANES - 1) // LANES)

    def snapshot(self):
        now = self.now()
        if not 0 <= now - self.read_at < 3:
            self.read_at = now
            self.options()
        with self.lock:
            if self.parties:
                if not self.party_until:
                    self.party_until = now + PARTY_S
                if now >= self.party_until:
                    self.parties.pop(0)
                    self.party_until = now + PARTY_S if self.parties else 0.0
            if self.parties:
                name, took = self.parties[0]
                return {"kind": "win", "name": name, "time": took, "t": int(now), "more": len(self.parties) - 1}
            if not self.watch:
                return {"kind": "empty", "t": int(now)}
            self.page %= self.pages()
            jobs, moving = [], False
            for i in range(self.page * LANES, min(len(self.watch), (self.page + 1) * LANES)):
                image = self.watch[i]
                job = self.jobs[image]
                state = "run" if job["run"] else "done" if job["last"] else "idle"
                took = ("" if job["exact"] else ">") + clock(now - job["since"]) if job["run"] else job["last"] or ""
                moving |= job["run"]
                jobs.append({"no": i + 1, "name": title(image, i), "state": state, "time": took, "count": job["count"]})
            return {"kind": "lanes", "jobs": jobs, "page": self.page, "pages": self.pages(), "err": self.err,
                    "wait": not self.polled, "running": sum(j["run"] for j in self.jobs.values()),
                    "t": int(now) if moving else 0}

# ---------------------------------------------------------------- drawing
RUN_A = (".......hh..", "......hhhh.", ".......hh..", "....sssss..", "...s.sss.h.", "..h..sss...", ".....pp....",
         "....pppp...", "..ppp..pp..", ".pp.....p..", "wp......p..", "w.......ww.")
RUN_B = (".......hh..", "......hhhh.", ".......hh..", ".....sss...", "....ssss...", "....ssshh..", ".....pp....",
         ".....ppp...", "....pp.p...", "....wwpp...", "......p....", "......ww...")
CHEER = ("h...hh...h.", "h..hhhh..h.", ".s..hh..s..", "..sssssss..", "....sss....", "....sss....", "....ppp....",
         "...pp.pp...", "...p...p...", "...p...p...", "..ww...ww..")
REST = ("...........", "...........", "....hh.....", "...hhhh....", "....hh.....", "...sss.....", "..sssss....",
        "..sssshh...", "..pppppp...", "......pp...", "......p....", ".....www...")
SHIRTS = ((255, 214, 10), (100, 230, 255), (255, 130, 200), (170, 255, 120), (255, 255, 255), (200, 160, 255))
TRACK, LINE, EDGE = (178, 72, 48), (250, 236, 224), (255, 120, 90)

def ink(shirt):
    return {"h": (255, 206, 160), "s": shirt, "p": (34, 40, 84), "w": (255, 255, 255)}

def runner(cv, x, y, shirt, pose, sc=2):
    cv.sprite(pose, x, y, ink(shirt), sc)

def checker(cv, x, y, w, h, t=0):
    for j in range(h // 3):
        for i in range(w // 3):
            cv.rect(x + i * 3, y + j * 3, 3, 3, (250, 250, 250) if (i + j + t) % 2 == 0 else (16, 16, 20))

def streaks(cv, x, y, t):
    for i in range(3):
        cv.rect(x + (i * 2 - t * 4) % 7, y + 6 + i * 5, 6, 1, (255, 190, 160))

def lane(cv, y, job, t):
    state = job["state"]
    base = TRACK if state == "run" else (26, 116, 66) if state == "done" else (58, 60, 72)
    cv.rect(X0, y, 119, 24, base)
    cv.rect(X0, y, 119, 1, LINE)
    shirt = SHIRTS[(job["no"] - 1) % len(SHIRTS)]
    if state == "run":
        streaks(cv, 22, y, t + job["no"])
        runner(cv, 29, y + 1 - (t + job["no"]) % 2, shirt, RUN_A if (t + job["no"]) % 2 else RUN_B)
        for k in range(0, 8):                          # the track's dashes pass under the feet
            x = X0 + (k * 17 - t * 6) % 119
            cv.rect(x, y + 23, min(7, X1 + 1 - x), 1, (240, 180, 160))
    elif state == "done":
        runner(cv, 29, y + 2, shirt, CHEER)
        checker(cv, 24, y + 2, 3, 21)
    else:
        runner(cv, 29, y + 1, (150, 154, 170), REST)
    name = job["name"]
    while name and smooth_width(name, 8, 0.17) > (72 if job["count"] < 2 else 56):
        name = name[:-1]
    draw_smooth(cv, name, 55, y + 4, 8, LABEL, 0.17)
    if job["count"] > 1:
        rsmooth(cv, "X%d" % min(job["count"], 99), 136, y + 4, 7, (255, 224, 200), 0.16)
    if state == "idle":
        draw_smooth(cv, "NOT RUNNING", 55, y + 15, 7, (170, 174, 190), 0.16)
    else:
        draw_smooth(cv, job["time"], 55, y + 14, 8, (255, 236, 120) if state == "run" else LABEL, 0.19)
        if state == "done":
            rsmooth(cv, "DONE", 136, y + 15, 7, (190, 255, 210), 0.18)

def solo(cv, job, t):
    """A single watched program gets the whole stadium."""
    state = job["state"]
    name = job["name"]
    while name and smooth_width(name, 9, 0.18) > 113:
        name = name[:-1]
    csmooth(cv, name, 3, 9, LABEL, 0.18)
    if state == "idle":
        csmooth(cv, "NOT RUNNING", 19, 10, GRAY1, 0.17)
    else:
        size = fit_size(job["time"], 112, (19, 16, 14), 0.18)
        csmooth(cv, job["time"], 17, size, (255, 222, 60) if state == "run" else (120, 240, 160), 0.18)
    cv.rect(X0, 74, 119, 12, TRACK if state != "idle" else (58, 60, 72))
    cv.rect(X0, 74, 119, 1, LINE)
    cv.rect(X0, 81, 119, 1, LINE)
    shirt = SHIRTS[0]
    if state == "run":
        x = 64 + (0, 2, 3, 1)[t % 4]
        for i in range(3):
            cv.rect(x - 16 - (t * 5 + i * 3) % 9, 50 + i * 8, 11, 1, (190, 190, 210))
        runner(cv, x, 41 - t % 2 * 2, shirt, RUN_A if t % 2 else RUN_B, 3)
        for k in range(0, 8):
            x = X0 + (k * 17 - t * 9) % 119
            cv.rect(x, 77, min(8, X1 + 1 - x), 2, (240, 180, 160))
    elif state == "done":
        runner(cv, 64, 41, shirt, CHEER, 3)
        checker(cv, 112, 44, 12, 30)
    else:
        runner(cv, 64, 40, (150, 154, 170), REST, 3)
    if job["count"] > 1:
        rsmooth(cv, "X%d" % min(job["count"], 99), R, 42, 8, LABEL2, 0.17)

def render(s):
    cv = Canvas()
    t = s["t"]
    if s["kind"] == "win":
        cv.rect(X0, 0, 119, H, (18, 16, 46))
        viz_confetti(cv, t * 0.9, 60)
        cv.rrect(27, 3, 107, 31, 8, (10, 8, 30), 0.88)
        csmooth(cv, "FINISHED!", 6, 12, (255, 222, 60), 0.19)
        name = s["name"]
        while name and smooth_width(name, 8, 0.17) > 100:
            name = name[:-1]
        csmooth(cv, name, 23, 8, LABEL, 0.17)
        hop = t % 2 * 3
        runner(cv, 64, 36 - hop, SHIRTS[1], CHEER, 3)
        cv.rrect(50, 69, 60, 17, 3, (232, 186, 66))   # the winner's block
        csmooth(cv, s["time"], 73, fit_size(s["time"], 54, (10, 9, 8), 0.19), (40, 26, 0), 0.19, 80)
        if s["more"]:
            draw_text(cv, "+%d" % s["more"], 117, 75, 1, LABEL)
    elif s["kind"] == "empty":
        cv.rect(X0, 74, 119, 12, TRACK)
        cv.rect(X0, 74, 119, 1, LINE)
        runner(cv, 30, 40, (150, 154, 170), REST, 3)
        csmooth(cv, "JOB DONE", 6, 11, (255, 222, 60), 0.19)
        csmooth(cv, "ADD NAMES ON", 24, 8, LABEL, 0.17)
        csmooth(cv, "THE STORE PAGE", 36, 8, LABEL, 0.17)
        for i in range(1 + t % 3):
            draw_smooth(cv, "Z", 70 + i * 10, 62 - i * 6, 7 + i, LABEL2, 0.17)
    else:
        jobs = s["jobs"]
        if len(jobs) == 1 and s["pages"] == 1:
            solo(cv, jobs[0], t)
        else:
            draw_smooth(cv, "JOB DONE", L, 2, 8, (255, 222, 60), 0.19)
            right = "%d/%d" % (s["page"] + 1, s["pages"]) if s["pages"] > 1 else "%d ON" % s["running"]
            rsmooth(cv, right, R, 3, 7, LABEL2, 0.16)
            top = 12 if len(jobs) == 3 else 24
            for k, job in enumerate(jobs):
                lane(cv, top + k * 25, job, t)
        if s["err"] or s["wait"]:
            cv.rrect(27, 34, 107, 18, 6, (0, 0, 0), 0.92)
            csmooth(cv, "NO PROCESS LIST" if s["err"] else "LOOKING...", 39, 8, EDGE if s["err"] else LABEL2, 0.18)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- previews, demo, checks
def sample_app(now, names, procs, least=10):
    """An app on an invented process list; `procs` is {image: (pid, started)} and may be changed afterwards."""
    a = App(now=lambda: now[0], lister=lambda: [("explorer.exe", 4)] + [(n, v[0]) for n, v in procs.items()],
            born=lambda pid: next((v[1] for v in procs.values() if v[0] == pid), None),
            options={"names": names, "min": least, "beep": False}, persist=False, sound=lambda *x: None)
    a.poll()
    return a

def previews():
    now = [10000.0]
    procs = {"ffmpeg.exe": (11, 10000.0 - 754), "blender.exe": (12, 10000.0 - 5025)}
    a = sample_app(now, ["ffmpeg", "blender", "msbuild"], procs)
    track = a.snapshot()
    one = sample_app(now, ["ffmpeg"], dict(procs)).snapshot()
    del procs["ffmpeg.exe"]
    now[0] += 4
    a.poll()
    return [("1_track.png", track), ("2_finished.png", a.snapshot()), ("3_solo.png", one)]

def demo():
    now = [10000.0]
    procs = {"ffmpeg.exe": (11, 10000.0 - 751), "blender.exe": (12, 10000.0 - 5021)}
    a = sample_app(now, ["ffmpeg", "blender", "msbuild"], procs)
    frames = []
    for i in range(22):
        if i == 4:
            procs["msbuild.exe"] = (13, now[0])        # a build starts
        if i == 9:
            del procs["ffmpeg.exe"]                    # the encode ends
        if i == 15:
            a.on_key("F13")                            # close the celebration
        if i == 19:
            del procs["msbuild.exe"]
        a.poll()
        frames.append(a.snapshot())
        now[0] += 1
    return frames

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("jobdone sim: %s: got %r, want %r" % (name, got, want))
    text = '"System Idle Process","0","Services","0","8 K"\r\n"Blender.exe","4120","Console","1","1,024 K"\r\nINFO: x\r\n'
    check("tasklist", parse_tasklist(text), [("system idle process", 0), ("blender.exe", 4120)])
    check("names", watch_list([' "C:\\Tools\\FFmpeg.exe" ', "Blender", "", "blender.exe", "make"]),
          ["ffmpeg.exe", "blender.exe", "make.exe"])
    check("a dot is not an ending", watch_list(["python3.11", "setup.tmp"]), ["python3.11.exe", "setup.tmp"])
    check("six at most", len(watch_list([str(i) for i in range(20)])), MAX_JOBS)
    check("title", (title("my_render.exe", 0), title("\u8f49\u6a94.exe", 2)), ("MY_RENDER", "JOB 3"))
    check("clock", (clock(5), clock(754), clock(5025)), ("0:05", "12:34", "1:23:45"))
    now = [1000.0]
    procs = {"a.exe": (1, 940.0), "b.exe": (2, None)}
    a = sample_app(now, ["a", "b", "c", "d"], procs)
    shots = [a.snapshot()]
    check("running", [(j["state"], j["time"]) for j in shots[0]["jobs"]],
          [("run", "1:00"), ("run", ">0:00"), ("idle", "")])
    check("two pages", a.pages(), 2)
    a.on_key("F13")
    shots.append(a.snapshot())
    check("next page", [j["no"] for j in shots[-1]["jobs"]], [4])
    a.on_key("F13")
    good, a.lister = a.lister, lambda: (_ for _ in ()).throw(OSError("no"))
    a.poll()
    shots.append(a.snapshot())
    check("a failed list ends nothing", (shots[-1]["err"] != "", shots[-1]["running"], a.parties), (True, 2, []))
    a.lister = good
    del procs["a.exe"]
    now[0] = 1010.0
    a.poll()
    shots.append(a.snapshot())
    check("celebrates", (shots[-1]["kind"], shots[-1]["name"], shots[-1]["time"]), ("win", "A", "1:10"))
    now[0] += PARTY_S + 1
    shots.append(a.snapshot())
    check("celebration ends by itself", (shots[-1]["kind"], shots[-1]["jobs"][0]["state"]), ("lanes", "done"))
    a.on_key("F14")
    check("cleared", a.snapshot()["jobs"][0]["state"], "idle")
    del procs["b.exe"]
    a.poll()
    check("unknown start is marked", a.snapshot()["time"][0], ">")
    a.on_key("F13")
    check("dismissed", a.snapshot()["kind"], "lanes")
    procs["c.exe"] = (3, now[0])
    a.poll()
    del procs["c.exe"]
    now[0] += 3
    a.poll()
    check("too short to celebrate", (a.parties, a.jobs["c.exe"]["last"]), ([], None))
    me = {"python.exe": (os.getpid(), 0.0)}
    check("never watches itself", sample_app(now, ["python"], me).snapshot()["jobs"][0]["state"], "idle")
    one = sample_app(now, ["x"], {"x.exe": (9, now[0] - 40000)})
    shots.append(one.snapshot())
    shots.append(sample_app(now, ["x"], {}).snapshot())
    shots.append(App(now=lambda: 0.0, options={}, persist=False).snapshot())
    check("empty", shots[-1]["kind"], "empty")
    for s in shots:
        cv = render(s)
        side = any(cv.px[(y * W + x) * 3 + c] for y in range(H) for x in list(range(X0)) + list(range(X1 + 1, W))
                   for c in range(3))
        check("inside the safe area", side, False)
    check("chord-only keys", (set(KEYS) <= {0x7C, 0x7D, 0x7E, 0x7F}, QUIT_KEY), (True, False))
    if ok:
        print("jobdone sim: ok")
    return ok
