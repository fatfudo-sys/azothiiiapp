"""ROG AZOTH II World Live Views.

Still pictures from public webcams at famous places (national parks, volcanoes, Hong Kong's harbour, the Earth and
the Sun seen from orbit), one after another: a new place every few minutes, or at a tap of INS. A capsule at the
bottom names the place, the time of day there and how old the picture is. Each camera is fetched at most every
2 minutes, and only the one on show and the next two are fetched at all.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next place   INS+RIGHT next   INS+LEFT previous   INS+ENTER pause / go on switching   INS+ESC quit
  Spare keys: F9 next   F10 pause   F11 previous   F12 quit
Pictures belong to the webcams' owners (US National Park Service, USGS, Hong Kong Observatory, NOAA, NASA, ESA); the
credit is shown on screen. Sources may change their addresses or go offline: a camera that fails is skipped.
Store page options: which built-in cameras to show, your own picture links (NAME|https://...), minutes per place,
fill or fit. Pictures are read with GDI+ on Windows (the kit's image part), held only as the small scaled frame.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, datetime, email.utils, urllib.error, urllib.request
# uses: image
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F11", "INS+ENTER": "F10", "INS+SPACE": "F10",
            "INS+BACKSPACE": None}
FW, FH = X1 - X0 + 1, H                # a picture covers the safe area, full height
ACCENT = SYS_TEAL
MIN_GAP = 120                          # seconds: no camera is fetched more often than this
MAX_GAP = 1800                         # the longest wait after failures
MAX_BYTES, TIMEOUT = 3000000, 20
SKIP_S, OVERLAY_S, HINT_S, OPTS_S = 4, 2, 6, 10
OLD_S = 1800                           # a picture older than this has its age in orange
EVERY = (1, 2, 5, 10)                  # minutes per place
OPTION_DEFAULTS = {"cams": [], "extra": [], "every": 2, "fit": "fill"}
ALLOWED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:-+./%,'!?$=<>()#&_ ")
MAX_EXTRA = 10

# id, place, where, credit, picture URL, (hours from UTC, "us" when it keeps US daylight saving time); None: no time
_NPS = "https://www.nps.gov/featurecontent/ard/webcams/images/"
CAMS = [
    ("oldfaithful", "OLD FAITHFUL", "YELLOWSTONE, USA", "NPS", "https://www.nps.gov/webcams-yell/oldfaithvc.jpg", (-7, "us")),
    ("rainier", "MOUNT RAINIER", "WASHINGTON, USA", "NPS", "https://www.nps.gov/webcams-mora/mountain.jpg", (-8, "us")),
    ("grandcanyon", "GRAND CANYON", "ARIZONA, USA", "NPS", _NPS + "grcalarge.jpg", (-7, None)),
    ("yosemite", "YOSEMITE", "CALIFORNIA, USA", "NPS", _NPS + "yoselarge.jpg", (-8, "us")),
    ("smokies", "GREAT SMOKY MTNS", "TENNESSEE, USA", "NPS", _NPS + "grsmlarge.jpg", (-5, "us")),
    ("glacier", "GLACIER PARK", "MONTANA, USA", "NPS", _NPS + "glaclarge.jpg", (-7, "us")),
    ("acadia", "ACADIA", "MAINE, USA", "NPS", _NPS + "acadlarge.jpg", (-5, "us")),
    ("denali", "DENALI", "ALASKA, USA", "NPS", _NPS + "denalarge.jpg", (-9, "us")),
    ("kilauea", "KILAUEA", "HAWAII, USA", "USGS", "https://volcanoes.usgs.gov/cams/KWcam/images/M.jpg", (-10, None)),
    ("maunaloa", "MAUNA LOA", "HAWAII, USA", "USGS", "https://volcanoes.usgs.gov/cams/MLcam/images/M.jpg", (-10, None)),
    ("hkharbour", "VICTORIA HARBOUR", "HONG KONG", "HKO",
     "https://www.hko.gov.hk/wxinfo/aws/hko_mica/vpb/latest_VPB.jpg", (8, None)),
    ("hkcentral", "CENTRAL", "HONG KONG", "HKO", "https://www.hko.gov.hk/wxinfo/aws/hko_mica/cp1/latest_CP1.jpg", (8, None)),
    ("earthamericas", "EARTH: AMERICAS", "FROM GOES-19", "NOAA",
     "https://cdn.star.nesdis.noaa.gov/GOES19/ABI/FD/GEOCOLOR/1808x1808.jpg", (0, None)),
    ("earthpacific", "EARTH: PACIFIC", "FROM GOES-18", "NOAA",
     "https://cdn.star.nesdis.noaa.gov/GOES18/ABI/FD/GEOCOLOR/1808x1808.jpg", (0, None)),
    ("usafromspace", "USA FROM SPACE", "FROM GOES-19", "NOAA",
     "https://cdn.star.nesdis.noaa.gov/GOES19/ABI/CONUS/GEOCOLOR/1250x750.jpg", (0, None)),
    ("sun", "THE SUN", "FROM SDO", "NASA SDO", "https://sdo.gsfc.nasa.gov/assets/img/latest/latest_1024_0171.jpg", (0, None)),
    ("sunspots", "SUNSPOTS", "FROM SDO", "NASA SDO", "https://sdo.gsfc.nasa.gov/assets/img/latest/latest_1024_HMIIC.jpg",
     (0, None)),
    ("corona", "SUN'S CORONA", "FROM SOHO", "ESA/NASA", "https://soho.nascom.nasa.gov/data/realtime/c3/1024/latest.jpg",
     (0, None)),
]
CAM_IDS = [c[0] for c in CAMS]

def clean(s, n=24):
    """Text as the typeface can show it: capitals, the allowed signs, single spaces, at most n characters."""
    t = "".join(c if c in ALLOWED else " " for c in str(s).upper())
    return " ".join(t.split())[:n]

def good_url(u):
    """An https link without spaces or quotes, of sensible length."""
    return (isinstance(u, str) and u.lower().startswith("https://") and 12 <= len(u) <= 500
            and not any(c.isspace() or c in "\"'<>\\" for c in u) and "." in u.split("/")[2])

def cams_from(opts):
    """Options from the store page -> the list of cameras: (id, place, where, credit, url, tz) in order.
    Unknown ids are left out; no valid id means all built-ins. Own links follow, as NAME|https://..."""
    want = []
    for x in opts.get("cams") or []:
        k = str(x).strip().lower()
        if k in CAM_IDS and k not in want:
            want.append(k)
    out = [c for c in CAMS if c[0] in want] if want else list(CAMS)
    if want:                                                   # in the order the user listed them
        out.sort(key=lambda c: want.index(c[0]))
    n = 0
    for line in opts.get("extra") or []:
        name, sep, url = str(line).partition("|")
        if not sep:
            name, url = "", name
        url = url.strip()
        if not good_url(url) or n >= MAX_EXTRA:
            continue
        n += 1
        out.append(("extra%d" % n, clean(name) or "MY CAMERA %d" % n, "YOUR LINK", "", url, None))
    return out

def clean_options(raw):
    o = dict(OPTION_DEFAULTS)
    o.update({k: v for k, v in raw.items() if k in o})
    every = o["every"]
    o["every"] = int(every) if type(every) in (int, float) and int(every) in EVERY else OPTION_DEFAULTS["every"]
    o["fit"] = o["fit"] if o["fit"] in ("fill", "fit") else "fill"
    o["cams"] = o["cams"] if isinstance(o["cams"], list) else []
    o["extra"] = o["extra"] if isinstance(o["extra"], list) else []
    return o

# ---------------------------------------------------------------- time at the place
def _nth_sunday(year, month, n):
    d = datetime.date(year, month, 1)
    first = d + datetime.timedelta(days=(6 - d.weekday()) % 7)
    return first + datetime.timedelta(days=7 * (n - 1))

def utc_offset(epoch, tz):
    """Hours from UTC at the place at a moment (epoch seconds). US rule: from 2:00 on the second Sunday of March to
    2:00 on the first Sunday of November."""
    hours, rule = tz
    if rule != "us":
        return hours
    t = datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=epoch)
    y = t.year
    start = datetime.datetime.combine(_nth_sunday(y, 3, 2), datetime.time(2)) - datetime.timedelta(hours=hours)
    end = datetime.datetime.combine(_nth_sunday(y, 11, 1), datetime.time(2)) - datetime.timedelta(hours=hours + 1)
    return hours + 1 if start <= t < end else hours

def local_hhmm(epoch, tz):
    """"14:05" at the place, "14:05 UTC" for pictures from orbit, "" when the place's time is unknown."""
    if tz is None:
        return ""
    t = datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=epoch + utc_offset(epoch, tz) * 3600)
    return "%02d:%02d" % (t.hour, t.minute) + (" UTC" if tz == (0, None) else "")

def age_text(seconds):
    s = max(0, int(seconds))
    if s < 90:
        return "NOW"
    if s < 3600:
        return "%dM AGO" % (s // 60)
    if s < 86400 * 2:
        return "%dH AGO" % (s // 3600)
    return "%dD AGO" % min(999, s // 86400)

# ---------------------------------------------------------------- fetching
def http_date(value):
    """An HTTP Last-Modified header -> epoch seconds, or None."""
    try:
        d = email.utils.parsedate_to_datetime(value)
        return d.timestamp() if d.tzinfo else None
    except (TypeError, ValueError, IndexError, OverflowError):
        return None

def fetch_image(url, limit=MAX_BYTES, timeout=TIMEOUT):
    """The bytes of a picture and its Last-Modified time (or None). Too large raises ValueError."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP, "Accept": "image/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
        modified = r.headers.get("Last-Modified") if r.headers else None
    if len(data) > limit:
        raise ValueError("too large")
    return data, http_date(modified) if modified else None

def error_kind(e):
    """"net" when the internet could not be reached, "bad" when the camera answered with nothing usable."""
    if isinstance(e, urllib.error.HTTPError):
        return "bad"
    if isinstance(e, (urllib.error.URLError, OSError)):
        return "net"
    return "bad"

class Cam:
    """What is known about one camera: its last good frame and when to try it next."""
    def __init__(self):
        self.frame, self.taken, self.fails, self.next_try, self.err = None, 0.0, 0, 0.0, ""
    def due(self, now):
        return now >= self.next_try
    def ok(self, now, frame, taken):
        self.frame, self.taken, self.fails, self.err = frame, taken, 0, ""
        self.next_try = now + MIN_GAP
    def fail(self, now, kind):
        self.fails += 1
        self.err = kind
        self.next_try = now + min(MAX_GAP, MIN_GAP * 2 ** (self.fails - 1))
    def failed(self):
        return self.frame is None and self.fails > 0

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, clock=time.time, fetch=fetch_image, decode=None, options=None):
        """clock: wall time in seconds; fetch(url) -> (bytes, time or None); decode(bytes, fit) -> frame or None;
        options() -> the store page's options (for the checks)."""
        self.clock, self.fetch = clock, fetch
        self.decode = decode or (lambda data, fit: load_frame(data, FW, FH, fit))
        self.options = options or ((lambda: load_options(OPTION_DEFAULTS)) if persist else (lambda: dict(OPTION_DEFAULTS)))
        self.lock, self.stopping, self.thread = threading.Lock(), threading.Event(), None
        self.cams, self.state, self.pos, self.paused = [], {}, 0, False
        self.every, self.fit, self.net_fails = 2, "fill", 0
        now = clock()
        self.switched, self.next_opts, self.hint_until, self.overlay_until = now, 0.0, now + HINT_S, 0.0
        self.shown_failed = None                               # since when the camera on show has been failed
        self._configure(now)
    def _configure(self, now):
        """Take the store page's options (again): read every few seconds, so a change works without a restart."""
        self.next_opts = now + OPTS_S
        try:
            o = clean_options(self.options())
        except Exception:
            o = dict(OPTION_DEFAULTS)
        cams = cams_from(o)
        with self.lock:
            if o["fit"] != self.fit:
                self.state = {}                                # frames were made for the other way of fitting
            self.every, self.fit = o["every"], o["fit"]
            if [c[0:5] for c in cams] != [c[0:5] for c in self.cams]:
                cur = self.cams[self.pos][0] if self.cams else None
                self.cams = cams
                ids = [c[0] for c in cams]
                self.pos = ids.index(cur) if cur in ids else min(self.pos, len(cams) - 1)
                self.state = {k: v for k, v in self.state.items() if k in ids}
    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
    def stop(self):
        self.stopping.set()
    def _run(self):
        while not self.stopping.is_set():
            try:
                busy = self.work()
            except Exception:
                busy = False
            if not busy:
                self.stopping.wait(1.0)
    def wanted(self):
        """The cameras worth fetching now: the one on show and the next two."""
        with self.lock:
            n = len(self.cams)
            return [self.cams[(self.pos + k) % n] for k in range(min(3, n))]
    def work(self):
        """One fetch for the background, if one is due. False when there was nothing to do."""
        now = self.clock()
        if now >= self.next_opts:
            self._configure(now)
        for cam in self.wanted():
            with self.lock:
                st = self.state.setdefault(cam[0], Cam())
                if not st.due(now):
                    continue
                st.next_try = now + MIN_GAP                    # also while this fetch runs: never twice at once
                fit = self.fit
            try:
                data, taken = self.fetch(cam[4])
                frame = self.decode(data, fit)
                kind = "" if frame is not None else "bad"
            except Exception as e:
                frame, taken, kind = None, None, error_kind(e)
            done = self.clock()
            with self.lock:
                st = self.state.get(cam[0])
                if st is None or fit != self.fit:
                    return True                                # the options changed meanwhile
                if frame is not None:
                    if taken is None or not (done - 7 * 86400 <= taken <= done + 60):
                        taken = done                           # no believable time from the camera: when it came
                    st.ok(done, frame, taken)
                    self.net_fails = 0
                else:
                    st.fail(done, kind)
                    self.net_fails = self.net_fails + 1 if kind == "net" else 0
            return True
        return False
    def _step(self, k, now):
        n = len(self.cams)
        if n:
            self.pos = (self.pos + k) % n
        self.switched, self.shown_failed = now, None
    def on_key(self, key):
        now = self.clock()
        with self.lock:
            if key == "F9":
                self._step(1, now)
            elif key == "F11":
                self._step(-1, now)
            elif key == "F10":
                self.paused = not self.paused
                self.switched = now                            # going on again: the full time on this place
            self.overlay_until, self.hint_until = now + OVERLAY_S, 0.0
    def snapshot(self):
        now = self.clock()
        if self.thread is None:                                # no background thread (checks): one step per look
            self.work()
        with self.lock:
            n = len(self.cams)
            cam = self.cams[self.pos]
            st = self.state.get(cam[0]) or Cam()
            if st.failed():                                    # a camera without a picture is skipped after a moment
                if self.shown_failed is None:
                    self.shown_failed = now
                elif now - self.shown_failed >= SKIP_S and n > 1 and self.net_fails < 2:
                    self._step(1, now)
                    cam = self.cams[self.pos]
                    st = self.state.get(cam[0]) or Cam()
            elif not self.paused and n > 1 and now - self.switched >= self.every * 60:
                for k in range(1, n):                          # on to the next place that has a picture ready
                    nxt = self.state.get(self.cams[(self.pos + k) % n][0])
                    if nxt is not None and nxt.frame is not None:
                        self._step(k, now)
                        cam, st = self.cams[self.pos], nxt
                        break
            if st.frame is not None:
                state = "show"
            elif self.net_fails >= 2:
                state = "offline"
            elif st.failed():
                state = "failed"
            else:
                state = "loading"
            return dict(state=state, frame=st.frame, place=cam[1], where=cam[2], credit=cam[3],
                        local=local_hhmm(now // 60 * 60, cam[5]), age=age_text(now - st.taken) if st.frame else "",
                        old=st.frame is not None and now - st.taken > OLD_S, pos=self.pos + 1, count=n,
                        paused=self.paused, overlay=now < self.overlay_until, hint=now < self.hint_until)

# ---------------------------------------------------------------- drawing
VEIL = 0.62

def globe(cv, cx, cy, r, c):
    """A small globe: a circle, the equator and two meridians."""
    cv.ring(cx, cy, r, 1.6, c)
    cv.polyline([(cx - r, cy), (cx + r, cy)], 1.2, c)
    cv.polyline(_arc(cx, cy, r * 0.45, r, -90, 90, 10), 1.2, c)
    cv.polyline(_arc(cx, cy, r * 0.45, r, 90, 270, 10), 1.2, c)

def trim(s, width, size, weight=0.15):
    """The text cut short (with ..) so that it is at most `width` pixels wide at that size."""
    if smooth_width(s, size, weight) <= width:
        return s
    while s and smooth_width(s + "..", size, weight) > width:
        s = s[:-1]
    return s.rstrip() + ".."

def keys_hint():
    return "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS))

def render(s):
    cv = Canvas()
    if s["frame"] is not None:
        f, n = s["frame"], FW * 3
        for y in range(FH):
            i = (y * W + X0) * 3
            cv.px[i:i + n] = f[y * n:(y + 1) * n]
    else:
        colour, title, line = {"loading": (ACCENT, "LOADING", s["where"]),
                               "failed": (SYS_ORANGE, "NO PICTURE", "SKIPPING..."),
                               "offline": (SYS_RED, "OFFLINE", "TRYING AGAIN SOON")}.get(s["state"], (ACCENT, "", ""))
        header(cv, "LIVE VIEWS", ACCENT, "%d/%d" % (s["pos"], s["count"]))
        globe(cv, L + 14, 32, 12, colour)
        draw_smooth(cv, title, L + 33, 21, fit_size(title, R - L - 33, (9, 8, 7)), colour, 0.17)
        size = fit_size(s["place"], R - L - 33, (8, 7))
        draw_smooth(cv, trim(s["place"], R - L - 33, size), L + 33, 35, size, LABEL, 0.15)
        csmooth(cv, trim(line, R - L, 7), 56, 7, LABEL2, 0.15)
        footer(cv, keys_hint() if s["hint"] or s["overlay"] else s["credit"] or "YOUR LINK", GRAY1)
        if s["paused"]:
            cv.rrect(X1 - 17, 66, 15, 9, 4.5, GRAY5)
            cv.rrect(X1 - 13, 68, 2, 5, 1, LABEL); cv.rrect(X1 - 8, 68, 2, 5, 1, LABEL)
        return cv
    # the capsule at the bottom: the place, then its time, the picture's age and whose camera it is
    cv.rrect(X0 + 2, 61, FW - 4, 23, 8, BLACK, VEIL)
    size = fit_size(s["place"], FW - 14, (8, 7), 0.16)
    draw_smooth(cv, trim(s["place"], FW - 14, size, 0.16), X0 + 7, 64, size, LABEL, 0.16)
    if s["hint"]:
        csmooth(cv, keys_hint(), 75, 7, SYS_YELLOW, 0.15)
    else:
        x = X0 + 7
        if s["local"]:
            draw_smooth(cv, s["local"], x, 75, 7, ACCENT, 0.15)
            x += smooth_width(s["local"], 7) + 6
        draw_smooth(cv, s["age"], x, 75, 7, SYS_ORANGE if s["old"] else LABEL2, 0.15)
        x += smooth_width(s["age"], 7) + 6
        credit = s["credit"]
        if credit and x + smooth_width(credit, 7) <= X1 - 6:
            rsmooth(cv, credit, X1 - 6, 75, 7, GRAY1, 0.15)
    if s["overlay"]:                                           # after a key: which place of how many
        text = "%d/%d" % (s["pos"], s["count"])
        w = int(smooth_width(text, 7, 0.16)) + 11
        cv.rrect(X0 + 3, 3, w, 11, 5.5, BLACK, VEIL)
        draw_smooth(cv, text, X0 + 8, 5, 7, LABEL, 0.16)
    if s["paused"]:
        cv.rrect(X1 - 17, 3, 15, 11, 5.5, BLACK, VEIL)
        cv.rrect(X1 - 13, 5, 2, 7, 1, LABEL); cv.rrect(X1 - 8, 5, 2, 7, 1, LABEL)
    return cv

# ---------------------------------------------------------------- sample pictures and checks
def mix(a, b, f):
    f = max(0.0, min(1.0, f))
    return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))

def painted(colour):
    """A frame made in code: colour(u, v) for every pixel, u and v from 0 to 1."""
    out = bytearray()
    for y in range(FH):
        for x in range(FW):
            r, g, b = colour(x / (FW - 1.0), y / (FH - 1.0))
            out += bytes((b, g, r))
    return bytes(out)

def mountain(u, v):
    """A snowy volcano over a still lake at dawn, with dark pines on the shore."""
    shore = 0.56 + 0.012 * math.sin(u * 13)
    if v > shore + 0.03:                                       # lake: the scene above, mirrored and darker
        m = mountain(u, 2 * (shore + 0.03) - v)
        return mix(m, (16, 30, 60), 0.35 + 0.12 * math.sin(v * 160 + u * 9))
    if v > shore - 0.05 - 0.05 * abs(math.sin(u * 47)):        # pines
        return (14, 40, 30)
    peak = 0.16 + abs(u - 0.55) * 1.25 + 0.02 * math.sin(u * 31)
    if v > peak:
        snow = v < peak + 0.08 + 0.04 * math.sin(u * 23) and v < 0.42
        side = (232, 224, 238) if snow else (84, 88, 116)
        return mix(side, (44, 46, 74), (u - 0.55) * 2.4) if u > 0.55 else side
    sky = mix((255, 170, 110), (64, 104, 186), (0.52 - v) / 0.52)
    glow = 1 - math.hypot((u - 0.18) * 1.4, v - 0.5) * 2.6
    return mix(sky, (255, 226, 170), glow)

def harbour(u, v):
    """A city harbour at night: towers with lit windows, a hill behind them, their reflections and a ferry."""
    water = 0.56
    if v >= water:                                             # reflections, broken up by small waves
        c = harbour(u + 0.012 * math.sin(v * 90), 2 * water - v)
        c = mix((8, 12, 34), c, 0.5 if int(v * 86) % 2 else 0.25)
        if 0.6 < u < 0.74 and water + 0.05 < v < water + 0.1:
            c = (236, 236, 224) if v < water + 0.075 else (200, 60, 40)
        return c
    k = int(u * 26)
    top = 0.12 + ((k * 37) % 13) / 30.0
    hill = 0.18 + 0.1 * math.cos((u - 0.3) * 4)
    if v < top or u * 26 - k < 0.12:
        if v > hill:
            return (18, 22, 40)
        star = (int(u * 997) * 7 + int(v * 86) * 13) % 97 == 0
        return (230, 230, 255) if star else mix((8, 12, 40), (70, 44, 96), v / 0.55)
    lit = int(u * 26 * 5) % 2 == 1 and int(v * 86) % 3 == 1 and (k * 7 + int(v * 86)) % 5
    return (255, 208, 128) if lit else (24, 28, 52)

class FakeClock:
    def __init__(self, t=1764666000.0): self.t = t        # 2025-12-02 09:00 UTC
    def __call__(self): return self.t

def previews():
    c = FakeClock()
    frames = {"rainier": painted(mountain), "hkharbour": painted(harbour)}
    def make(only, **kw):
        a = App(persist=False, clock=c, fetch=lambda url: (url.encode(), c.t - 240), decode=lambda d, f: None,
                options=lambda: dict(OPTION_DEFAULTS, cams=only))
        for k, f in frames.items():
            st = a.state.setdefault(k, Cam())
            st.ok(c.t, f, c.t - 240)
        a.hint_until = 0.0
        a.thread = 1                                           # sample screens: nothing is fetched
        for key, v in kw.items():
            setattr(a, key, v)
        return a
    one = make(["rainier", "hkharbour"]).snapshot()
    b = make(["rainier", "hkharbour", "sun"])
    b.on_key("F9"); b.on_key("F10")
    two = dict(b.snapshot(), overlay=True)
    d = make(["oldfaithful"])
    three = dict(d.snapshot(), hint=True)
    return [("1_mountain.png", one), ("2_harbour_paused.png", two), ("3_loading.png", three)]

# A real baseline JPEG of 32 x 32 (4:2:0, a restart marker after every block row, EXIF orientation 6 = turn right,
# DateTimeOriginal 2019:12:02 10:30:00): red | green over blue | white before it is turned upright.
JPEG_SAMPLE = ("/9j/4AAQSkZJRgABAQAAAQABAAD/4QBURXhpZgAATU0AKgAAAAgAAgESAAMAAAABAAYAAIdpAAQAAAABAAAAJgAAAAAAAZADAAIA"
               "AAAUAAAAOAAAAAAyMDE5OjEyOjAyIDEwOjMwOjAwAP/bAEMAAwICAwICAwMDAwQDAwQFCAUFBAQFCgcHBggMCgwMCwoLCw0OEhAN"
               "DhEOCwsQFhARExQVFRUMDxcYFhQYEhQVFP/bAEMBAwQEBQQFCQUFCRQNCw0UFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQU"
               "FBQUFBQUFBQUFBQUFBQUFBQUFP/AABEIACAAIAMBIgACEQEDEQH/xAAYAAEAAwEAAAAAAAAAAAAAAAAABAcICf/EABQQAQAAAAAA"
               "AAAAAAAAAAAAAAD/xAAXAQADAQAAAAAAAAAAAAAAAAAABwgJ/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/dAAQAAf/aAAwDAQACEQMR"
               "AD8ApoApGhb/0JACd0fv/9HMQC4y0f/S6igAP//Z")

def png_bytes(w, h, rows):
    """A PNG made in memory: rows of (red, green, blue)."""
    raw = b"".join(b"\x00" + b"".join(bytes(p) for p in r) for r in rows)
    def chunk(kind, d):
        return struct.pack(">I", len(d)) + kind + d + struct.pack(">I", zlib.crc32(kind + d) & 0xFFFFFFFF)
    return (PNG_MAGIC + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))

def bmp_bytes(w, h, rows):
    """A 24-bit bottom-up BMP made in memory: rows of (red, green, blue) from the top."""
    body = b""
    for r in rows[::-1]:
        line = b"".join(bytes((b, g, rr)) for rr, g, b in r)
        body += line + bytes(-len(line) % 4)
    return (b"BM" + struct.pack("<IHHI", 54 + len(body), 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(body), 2835, 2835, 0, 0) + body)

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    near = lambda a, b, d=14: all(abs(x - y) <= d for x, y in zip(a, b))
    # the image part: exact pixels through the standard-library readers (what runs away from Windows), and
    # load_image() for the plumbing (on Windows it goes through GDI+, which filters a little differently)
    pure = lambda d, w, h, fit="fill": img_rows(img_frame(d, w, h, fit), w, h)
    quad = [[(230, 30, 30) if x < 4 else (30, 200, 40) for x in range(8)] if y < 4 else
            [(30, 60, 220) if x < 4 else (250, 250, 250) for x in range(8)] for y in range(8)]
    for kind, data in (("PNG", png_bytes(8, 8, quad)), ("BMP", bmp_bytes(8, 8, quad))):
        img = pure(data, 4, 4, "fill")
        check(kind + " decoded and scaled", (len(img), len(img[0]), img[0][0], img[0][3], img[3][0], img[3][3]),
              (4, 4, (230, 30, 30), (30, 200, 40), (30, 60, 220), (250, 250, 250)))
    jpg = base64.b64decode(JPEG_SAMPLE)
    img = pure(jpg, 16, 16)
    check("JPEG turned upright by EXIF 6: blue red / white green",
          [near(img[y][x], c) for x, y, c in ((2, 2, (30, 60, 220)), (13, 2, (230, 30, 30)), (2, 13, (250, 250, 250)),
                                              (13, 13, (30, 200, 40)))], [True] * 4)
    check("EXIF read without decoding", read_exif(jpg[:200]), {"orientation": 6, "date": "2019:12:02 10:30:00"})
    i = jpg.index(b"\xff\xe1")
    plain = jpg[:i] + jpg[i + 2 + struct.unpack(">H", jpg[i + 2:i + 4])[0]:]
    img = pure(plain, 16, 16)
    check("the same JPEG without EXIF stays as it is", (near(img[2][2], (230, 30, 30)), near(img[13][2], (30, 60, 220))),
          (True, True))
    img = load_image(jpg, 16, 16)
    check("load_image: rows of the asked size, upright", (len(img), len(img[0]), near(img[2][2], (30, 60, 220))),
          (16, 16, True))
    def fails(d):
        try:
            img_frame(d, 8, 8)
        except Exception:
            return True
        return False
    check("damaged pictures cannot be read", [fails(d) for d in (
        jpg[:250], jpg[:2] + bytes(300), jpg.replace(bytes((255, 192)), bytes((255, 194))), b"GIF89a" + bytes(50), b"",
        png_bytes(8, 8, quad)[:60])], [True] * 6)
    check("load_image gives None, never raises", [load_image(d, 4, 4) for d in (b"", b"<html>", None, 3.5)], [None] * 4)
    tmp = tempfile.mkdtemp(prefix="azoth_worldcams_")
    try:
        path = os.path.join(tmp, "x.jpg")
        with open(path, "wb") as f:
            f.write(jpg)
        img = load_image(path, 119, 86, "fit")
        check("from a file, fit: a square with black bars", (near(img[40][0], (0, 0, 0)), near(img[10][30], (30, 60, 220)),
                                                              near(img[40][118], (0, 0, 0))), (True, True, True))
        check("a missing file", load_image(os.path.join(tmp, "none.jpg"), 4, 4), None)
        big = os.path.join(tmp, "big.bin")
        with open(big, "wb") as f:
            f.write(bytes(MAX_BYTES + 10))
        try:
            fetch_image("file:" + big.replace(os.sep, "/"))
            check("too large is refused", "fetched", "ValueError")
        except ValueError:
            pass
        check("a small local picture is fetched", fetch_image("file:" + path.replace(os.sep, "/"))[0], jpg)
    finally:
        for name in os.listdir(tmp):
            os.remove(os.path.join(tmp, name))
        os.rmdir(tmp)
    # options
    o = clean_options({"cams": [" Sun ", "nothing", "rainier", "sun"], "every": 7, "fit": "zoom", "extra": "x"})
    check("options: bad values fall back", (o["every"], o["fit"], o["extra"]), (2, "fill", []))
    check("chosen cameras in the order given", [c[0] for c in cams_from(o)], ["sun", "rainier"])
    check("no valid camera: all of them", len(cams_from(clean_options({"cams": ["zzz"]}))), len(CAMS))
    ex = cams_from({"cams": ["sun"], "extra": ["My roof|https://example.com/cam.jpg", "http://plain.example/x.jpg",
                                               "https://example.com/a b.jpg", "|https://example.org/c.jpg",
                                               "https://example.net/d.jpg", "Tokyo|ftp://x"]})
    check("own links: https only, cleaned names", [(c[1], c[4]) for c in ex[1:]],
          [("MY ROOF", "https://example.com/cam.jpg"), ("MY CAMERA 2", "https://example.org/c.jpg"),
           ("MY CAMERA 3", "https://example.net/d.jpg")])
    check("at most ten own links", len(cams_from({"cams": ["sun"], "extra": ["https://e.com/%d.jpg" % k for k in range(15)]})),
          1 + MAX_EXTRA)
    check("every built-in camera is sound", [c[0] for c in CAMS if not (good_url(c[4]) and clean(c[1]) == c[1]
                                                                        and clean(c[2]) == c[2] and len(c[1]) <= 18)], [])
    check("15 to 25 cameras, ids unique", (15 <= len(CAMS) <= 25, len(set(CAM_IDS)) == len(CAMS)), (True, True))
    check("every choice", [clean_options({"every": v})["every"] for v in (1, 5, 10, 10.0, "5", True, 3)],
          [1, 5, 10, 10, 2, 2, 2])
    # time at the place
    t = 1764666000                                             # 2025-12-02 09:00 UTC
    check("local time", [local_hhmm(t, c[5]) for c in CAMS if c[0] in ("rainier", "grandcanyon", "hkharbour", "sun")],
          ["01:00", "02:00", "17:00", "09:00 UTC"])
    summer = 1751360400                                        # 2025-07-01 09:00 UTC
    check("summer time in the US, not in Arizona or Hawaii", [local_hhmm(summer, tz) for tz in
                                                              ((-8, "us"), (-7, None), (-10, None), (-5, "us"))],
          ["02:00", "02:00", "23:00", "05:00"])
    check("US summer time starts 2025-03-09 07:00 UTC in New York",
          (utc_offset(1741503599, (-5, "us")), utc_offset(1741503600, (-5, "us"))), (-5, -4))
    check("and ends 2025-11-02 06:00 UTC", (utc_offset(1762063199, (-5, "us")), utc_offset(1762063200, (-5, "us"))), (-4, -5))
    check("own links have no place time", local_hhmm(t, None), "")
    check("age", [age_text(s) for s in (-5, 30, 150, 3599, 7200, 86400 * 3, 1e9)],
          ["NOW", "NOW", "2M AGO", "59M AGO", "2H AGO", "3D AGO", "999D AGO"])
    check("Last-Modified", (http_date("Tue, 02 Dec 2025 09:00:00 GMT"), http_date("yesterday"), http_date(None)),
          (1764666000.0, None, None))
    # fetching: politely, with back-off, skipping failed cameras
    c = FakeClock()
    calls, broken, times = [], set(), {}
    def fetch(url):
        calls.append(url)
        times.setdefault(url, []).append(c.t)
        if url in broken:
            raise urllib.error.HTTPError(url, 404, "gone", None, None)
        return url.encode(), c.t - 300
    def decode(data, fit):
        return None if data.endswith(b"bad") else bytes((len(data) % 256,)) * (FW * FH * 3)
    opts = {"cams": ["rainier", "sun", "corona", "denali"], "every": 1}
    url = {cc[0]: cc[4] for cc in CAMS}
    a = App(persist=False, clock=c, fetch=fetch, decode=decode, options=lambda: dict(opts))
    s = a.snapshot()
    check("first look: the camera on show is fetched", (calls, s["state"], s["place"], s["age"], s["local"]),
          ([url["rainier"]], "show", "MOUNT RAINIER", "5M AGO", "01:00"))
    while a.work():
        pass
    check("then the next two, and no more", calls, [url["rainier"], url["sun"], url["corona"]])
    c.t += 60
    check("nothing again within two minutes", a.work(), False)
    s = a.snapshot()
    check("after a minute: the next place", (s["place"], s["pos"], s["count"], s["credit"]), ("THE SUN", 2, 4, "NASA SDO"))
    while a.work():
        pass
    check("now the one after that is fetched too", calls[-1], url["denali"])
    c.t += 30
    a.on_key("F10")
    c.t += 600
    check("paused: it stays", (a.snapshot()["place"], a.snapshot()["paused"]), ("THE SUN", True))
    a.on_key("F10"); c.t += 59
    check("going on: the full minute again", a.snapshot()["place"], "THE SUN")
    n0 = len(calls)
    c.t += 1
    while a.work():
        pass
    check("each camera at most every two minutes", [u for u, ts in times.items() if any(
        b - a < MIN_GAP for a, b in zip(ts, ts[1:]))], [])
    check("and the three around the one on show were looked at again", len(calls) - n0 <= 3, True)
    a.on_key("F11"); a.on_key("F11")
    check("back, round the start", (a.snapshot()["place"], a.snapshot()["overlay"]), ("DENALI", True))
    # a camera that fails is skipped; its retries slow down
    c2 = FakeClock()
    broken.add(url["sun"])
    b = App(persist=False, clock=c2, fetch=fetch, decode=decode,
            options=lambda: {"cams": ["sun", "rainier"], "fit": "fit"})
    s = b.snapshot()
    check("a failed camera", (s["state"], s["place"]), ("failed", "THE SUN"))
    render(s)
    c2.t += SKIP_S
    s = b.snapshot()
    check("is skipped after a few seconds", (s["state"], s["place"]), ("show", "MOUNT RAINIER"))
    st = b.state["sun"]
    check("its next try waits two minutes", st.next_try - c2.t, MIN_GAP - SKIP_S)
    for _ in range(6):
        st.fail(c2.t, "bad")
    check("back-off grows to half an hour at most", st.next_try - c2.t, MAX_GAP)
    # a picture that cannot be decoded counts as a failure, not as being offline
    d = App(persist=False, clock=FakeClock(), fetch=lambda u: (b"bad", None), decode=decode, options=lambda: {})
    check("undecodable: failed, not offline", (d.snapshot()["state"], d.net_fails), ("failed", 0))
    # offline
    def nonet(u):
        raise urllib.error.URLError("no route")
    c3 = FakeClock()
    e = App(persist=False, clock=c3, fetch=nonet, decode=decode, options=lambda: {})
    e.snapshot(); e.work()
    s = e.snapshot()
    check("no internet: offline, and it does not race through the cameras", (s["state"], s["pos"]), ("offline", 1))
    c3.t += 600
    check("still offline later", (e.snapshot()["state"], e.snapshot()["pos"]), ("offline", 1))
    # the options change while it runs
    opts["cams"], opts["fit"] = ["denali"], "fit"
    c.t += OPTS_S
    a.snapshot()
    check("new options take effect", ([cc[0] for cc in a.cams], a.fit, a.snapshot()["place"]), (["denali"], "fit", "DENALI"))
    # keys and drawing
    check("INS keys", ({k: v for k, v in INS_KEYS.items() if v}, keys_hint()),
          ({"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F11", "INS+ENTER": "F10", "INS+SPACE": "F10"}, "INS NEXT  INS+< BACK"))
    shots = previews()
    check("sample screens", [(sn["state"], sn["place"], sn["paused"]) for _, sn in shots],
          [("show", "MOUNT RAINIER", False), ("show", "VICTORIA HARBOUR", True), ("loading", "OLD FAITHFUL", False)])
    extra = [dict(shots[0][1], hint=True), dict(shots[0][1], old=True, age="3H AGO"), dict(shots[2][1], state="failed"),
             dict(shots[2][1], state="offline", paused=True), dict(shots[0][1], local="", credit="", place="MY CAMERA 10"),
             dict(shots[0][1], place="X" * 40, local="23:59 UTC", age="999D AGO", credit="ESA/NASA")]
    for _, sn in shots + [("", x) for x in extra]:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", False, True)
                break
    print("worldcams sim:", "ok" if ok else "FAILED")
    return ok
