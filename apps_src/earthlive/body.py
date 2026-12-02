"""ROG AZOTH II Live Earth.

Recent pictures of the whole Earth from space, refreshed by themselves: NASA's EPIC camera on DSCOVR (the sunlit side,
a dozen or so pictures a day, so you can watch the Earth turn), Japan's Himawari-9 over East Asia and Taiwan (every
10 minutes), and NOAA's GOES-19 and GOES-18 full disks over the Americas and the Pacific (every 10 minutes).
The corners name the source, the time the picture was taken (UTC) and how old it is.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next view   INS+RIGHT / LEFT next / previous EPIC picture of the day (other views: next / previous view)
  INS+ENTER play today's EPIC pictures one after another (and stop)   INS+ESC quit
  Spare keys: F9 next view   F11 next picture   F8 previous picture   F10 play / stop   F12 quit
Sources (free, no key): epic.gsfc.nasa.gov (NASA EPIC team, "natural colour" thumbnails), himawari8-dl.nict.go.jp
(NICT's real-time Himawari-9 true-colour pictures, data from the Japan Meteorological Agency), cdn.star.nesdis.noaa.gov
(NOAA/NESDIS STAR GeoColor). Only the view on show and the next one are fetched, each at most every 10 to 60 minutes
(store page option), at most 3 MB a picture; only the small scaled frames are kept.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, calendar, datetime, email.utils, re, urllib.error
# uses: net, image
KEYS = {0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F11", "INS+LEFT": "F8", "INS+ENTER": "F10", "INS+SPACE": "F10",
            "INS+BACKSPACE": None}
FW, FH = X1 - X0 + 1, H                # a picture covers the safe area, full height
ACCENT = SYS_CYAN
MAX_BYTES, TIMEOUT = 3000000, 20
MIN_GAP = 120                          # seconds: no source is asked more often than this, whatever happens
MAX_GAP = 1800                         # the longest wait after failures
EPIC_MIN = 30                          # EPIC publishes a few batches a day: its list is read at most every 30 min
FRAME_GAP = 1.0                        # seconds between two EPIC frame downloads (stepping / playing)
FRAME_RETRY = 600                      # a frame that failed is tried again after this
ANIM_S = 0.6                           # one EPIC picture per sent frame (about 1.8 frames a second)
ANIM_MAX_S = 600                       # playing stops by itself after 10 minutes
HINT_S, OVERLAY_S, OPTS_S = 6, 2.5, 10
EVERY = (10, 30, 60)
OPTION_DEFAULTS = {"views": [], "every": 30, "fit": "fit"}
EPIC_API = "https://epic.gsfc.nasa.gov/api/natural"
EPIC_IMG = "https://epic.gsfc.nasa.gov/archive/natural/%04d/%02d/%02d/%s/%s.%s"
HIMA_LATEST = "https://himawari8-dl.nict.go.jp/himawari8/img/D531106/latest.json"
# level 2d = the full disk as 2 x 2 tiles of 550 px; tile 0_0 (top left) is East Asia: China, Korea, Japan, Taiwan
HIMA_TILE = "https://himawari8-dl.nict.go.jp/himawari8/img/D531106/2d/550/%04d/%02d/%02d/%02d%02d%02d_0_0.png"
_STAR = "https://cdn.star.nesdis.noaa.gov/%s/ABI/FD/GEOCOLOR/"
# id, name in the corner, credit, kind, picture URLs (tried in order: the smallest that looks good first)
VIEWS = [
    ("epic", "EPIC", "NASA", "epic", ()),
    ("himawari", "HIMAWARI-9", "NICT/JMA", "himawari", ()),
    ("goes", "GOES-19", "NOAA", "plain", (_STAR % "GOES19" + "678x678.jpg", _STAR % "GOES19" + "1808x1808.jpg")),
    ("goeswest", "GOES-18", "NOAA", "plain", (_STAR % "GOES18" + "678x678.jpg", _STAR % "GOES18" + "1808x1808.jpg")),
]
VIEW_IDS = [v[0] for v in VIEWS]
NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,80}$")

def clean_options(raw):
    o = dict(OPTION_DEFAULTS)
    o.update({k: v for k, v in raw.items() if k in o})
    every = o["every"]
    o["every"] = int(every) if type(every) in (int, float) and int(every) in EVERY else OPTION_DEFAULTS["every"]
    o["fit"] = o["fit"] if o["fit"] in ("fill", "fit") else "fit"
    want = []
    for x in o["views"] if isinstance(o["views"], list) else []:
        k = str(x).strip().lower()
        if k in VIEW_IDS and k not in want:
            want.append(k)
    o["views"] = want or list(VIEW_IDS)
    return o

# ---------------------------------------------------------------- the sources' answers
def utc_epoch(text):
    """"2025-12-02 03:12:45" (UTC) -> epoch seconds, or None."""
    try:
        t = datetime.datetime.strptime(str(text).strip()[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None
    return calendar.timegm(t.timetuple())

def parse_epic(js):
    """EPIC's list of the latest day's pictures -> [(image name, epoch, longitude under the camera)], oldest first.
    Entries with an odd name or date are left out."""
    out = []
    for e in js if isinstance(js, list) else []:
        if not isinstance(e, dict):
            continue
        name, when = e.get("image"), utc_epoch(e.get("date"))
        if not isinstance(name, str) or not NAME_RE.match(name) or when is None:
            continue
        c = e.get("centroid_coordinates")
        lon = c.get("lon") if isinstance(c, dict) else None
        out.append((name, when, float(lon) if isinstance(lon, (int, float)) and not isinstance(lon, bool) else None))
    out.sort(key=lambda x: x[1])
    return out

def epic_url(name, when, kind="thumbs"):
    """The archive's address of one picture: "thumbs" (small JPEG), "jpg" (2048 px JPEG)."""
    t = time.gmtime(when)
    return EPIC_IMG % (t.tm_year, t.tm_mon, t.tm_mday, kind, name, "jpg")

def parse_himawari(js):
    """NICT's latest.json ({"date": "2025-12-02 03:20:00", "file": ...}) -> epoch of the newest picture, or None."""
    return utc_epoch(js.get("date")) if isinstance(js, dict) else None

def himawari_url(when):
    t = time.gmtime(when)
    return HIMA_TILE % (t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec)

def hhmm(when):
    t = time.gmtime(when)
    return "%02d:%02d UTC" % (t.tm_hour, t.tm_min)

def age_text(seconds):
    s = max(0, int(seconds))
    if s < 90:
        return "NOW"
    if s < 3600:
        return "%dM AGO" % (s // 60)
    if s < 86400 * 2:
        return "%dH AGO" % (s // 3600)
    return "%dD AGO" % min(999, s // 86400)

def lon_text(lon):
    if lon is None:
        return ""
    lon = (lon + 180) % 360 - 180
    return "%d°%s" % (abs(round(lon)), "E" if lon >= 0 else "W")

# ---------------------------------------------------------------- fetching
def http_date(value):
    try:
        d = email.utils.parsedate_to_datetime(value)
        return d.timestamp() if d.tzinfo else None
    except (TypeError, ValueError, IndexError, OverflowError):
        return None

def fetch_image(url, since=None, limit=MAX_BYTES, timeout=TIMEOUT):
    """(bytes, Last-Modified epoch or None). With `since`, asks If-Modified-Since: (None, since) when unchanged."""
    headers = {"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP, "Accept": "image/*"}
    if since:
        headers["If-Modified-Since"] = email.utils.formatdate(since, usegmt=True)
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(limit + 1)
            modified = r.headers.get("Last-Modified") if r.headers else None
    except urllib.error.HTTPError as e:
        if e.code == 304 and since:
            return None, since
        raise
    if len(data) > limit:
        raise ValueError("too large")
    return data, http_date(modified) if modified else None

def error_kind(e):
    """"net" when the internet could not be reached, "bad" when the source answered with nothing usable."""
    if isinstance(e, urllib.error.HTTPError):
        return "bad"
    if isinstance(e, (urllib.error.URLError, OSError)):
        return "net"
    return "bad"

class Feed:
    """What is known about one view: its picture(s), when it was taken, and when to ask again."""
    def __init__(self):
        self.frame, self.taken, self.fails, self.next_try, self.err = None, 0.0, 0, 0.0, ""
        self.url, self.modified = "", None
        self.items, self.frames, self.idx, self.lost = [], {}, -1, {}   # EPIC: the day's pictures
    def due(self, now):
        return now >= self.next_try
    def ok(self, now, every_s):
        self.fails, self.err = 0, ""
        self.next_try = now + max(MIN_GAP, every_s)
    def fail(self, now, kind):
        self.fails += 1
        self.err = kind
        self.next_try = now + min(MAX_GAP, MIN_GAP * 2 ** (self.fails - 1))
    def failed(self):
        return self.frame is None and not self.frames and self.fails > 0

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, clock=time.time, fetch=fetch_image, fetch_json=None, decode=None, options=None):
        """clock: wall time in seconds; fetch(url, since) -> (bytes or None, time or None); fetch_json(url) -> data;
        decode(bytes, fit) -> frame or None; options() -> the store page's options (for the checks)."""
        self.clock, self.fetch = clock, fetch
        self.fetch_json = fetch_json or http_json
        self.decode = decode or (lambda data, fit: load_frame(data, FW, FH, fit))
        self.options = options or ((lambda: load_options(OPTION_DEFAULTS)) if persist else (lambda: dict(OPTION_DEFAULTS)))
        self.lock, self.stopping, self.thread = threading.Lock(), threading.Event(), None
        self.views, self.feeds, self.pos = [], {}, 0
        self.every, self.fit, self.net_fails = 30, "fit", 0
        self.anim, self.anim_at, self.next_frame_at = False, 0.0, 0.0
        now = clock()
        self.next_opts, self.hint_until, self.overlay_until = 0.0, now + HINT_S, 0.0
        self._configure(now)
    def _configure(self, now):
        """Take the store page's options (again): read every few seconds, so a change works without a restart."""
        self.next_opts = now + OPTS_S
        try:
            o = clean_options(self.options())
        except Exception:
            o = clean_options({})
        with self.lock:
            if o["fit"] != self.fit:
                self.feeds = {}                                # frames were made for the other way of fitting
            self.every, self.fit = o["every"], o["fit"]
            views = [v for v in VIEWS if v[0] in o["views"]]
            views.sort(key=lambda v: o["views"].index(v[0]))
            if [v[0] for v in views] != [v[0] for v in self.views]:
                cur = self.views[self.pos][0] if self.views else None
                self.views = views
                ids = [v[0] for v in views]
                self.pos = ids.index(cur) if cur in ids else 0
                self.anim = self.anim and cur in ids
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
            self.stopping.wait(0.2 if busy else 1.0)
    def every_s(self, view):
        return max(self.every, EPIC_MIN) * 60 if view[3] == "epic" else self.every * 60
    def wanted(self):
        """The views worth fetching now: the one on show and the next."""
        with self.lock:
            n = len(self.views)
            return [self.views[(self.pos + k) % n] for k in range(min(2, n))]
    def work(self):
        """One piece of background work (at most one or two requests). False when there was nothing to do."""
        now = self.clock()
        if now >= self.next_opts:
            self._configure(now)
        for view in self.wanted():
            with self.lock:
                feed = self.feeds.setdefault(view[0], Feed())
                if not feed.due(now):
                    continue
                feed.next_try = now + MIN_GAP                  # also while this fetch runs: never twice at once
                fit = self.fit
            try:
                self.refresh(view, feed, fit)
                kind = ""
            except Exception as e:
                kind = error_kind(e)
            done = self.clock()
            with self.lock:
                if self.feeds.get(view[0]) is not feed:
                    return True                                # the options changed meanwhile
                if kind:
                    feed.fail(done, kind)
                    self.net_fails = self.net_fails + 1 if kind == "net" else 0
                else:
                    feed.ok(done, self.every_s(view))
                    self.net_fails = 0
            return True
        return self.epic_frame_work(now)
    def picture(self, urls, since, fit):
        """The first of the URLs that gives a picture -> (frame or None when unchanged, its time or None)."""
        err = None
        for url in urls:
            try:
                data, taken = self.fetch(url, since)
                if data is None:
                    return None, taken
                frame = self.decode(data, fit)
                if frame is not None:
                    return frame, taken
                err = ValueError("unreadable picture")
            except Exception as e:
                err = e
        raise err or ValueError("no picture")
    def refresh(self, view, feed, fit):
        """Ask one source for news. Raises on failure (the caller backs off)."""
        now = self.clock()
        kind = view[3]
        if kind == "epic":
            items = parse_epic(self.fetch_json(EPIC_API))
            if not items:
                raise ValueError("no pictures listed")
            name, when, _ = items[-1]
            have = name in feed.frames
            frame = None if have else self.picture([epic_url(name, when), epic_url(name, when, "jpg")], None, fit)[0]
            with self.lock:
                names = {i[0] for i in items}
                shown = feed.items[feed.idx][0] if 0 <= feed.idx < len(feed.items) else None
                follow = shown is None or (feed.items and shown == feed.items[-1][0])   # was on the newest
                feed.frames = {k: v for k, v in feed.frames.items() if k in names}
                if frame is not None:
                    feed.frames[name] = frame
                feed.items = items
                ids = [i[0] for i in items]
                feed.idx = len(items) - 1 if follow or shown not in ids else ids.index(shown)
                feed.lost = {k: v for k, v in feed.lost.items() if k in names}
                feed.taken = when
            return
        if kind == "himawari":
            when = parse_himawari(self.fetch_json(HIMA_LATEST))
            if when is None or not (now - 7 * 86400 <= when <= now + 3600):
                raise ValueError("no usable time")
            if feed.frame is not None and when == feed.taken:
                return                                         # nothing new: no picture is fetched
            frame, _ = self.picture([himawari_url(when)], None, fit)
            with self.lock:
                feed.frame, feed.taken = frame, when
            return
        since = feed.modified if feed.frame is not None else None
        frame, modified = self.picture(view[4], since, fit)
        if frame is None:
            return                                             # 304: the same picture as before
        with self.lock:
            feed.frame, feed.modified = frame, modified
            feed.taken = modified if modified and now - 7 * 86400 <= modified <= now + 60 else now
    def missing_frame(self, feed, now):
        """The EPIC picture to download next: the one on show, then (while playing) the others in order."""
        n = len(feed.items)
        order = [feed.idx] + ([(feed.idx + k) % n for k in range(1, n)] if self.anim else [])
        for i in order:
            if 0 <= i < n:
                name = feed.items[i][0]
                if name not in feed.frames and now >= feed.lost.get(name, 0):
                    return feed.items[i]
        return None
    def epic_frame_work(self, now):
        with self.lock:
            if not self.views or self.views[self.pos][3] != "epic" or now < self.next_frame_at:
                return False
            feed = self.feeds.get(self.views[self.pos][0])
            item = self.missing_frame(feed, now) if feed else None
            if item is None:
                return False
            self.next_frame_at = now + FRAME_GAP
            fit = self.fit
        name, when, _ = item
        try:
            frame = self.picture([epic_url(name, when), epic_url(name, when, "jpg")], None, fit)[0]
        except Exception:
            frame = None
        with self.lock:
            if self.feeds.get(self.views[self.pos][0]) is feed:
                if frame is not None:
                    feed.frames[name] = frame
                else:
                    feed.lost[name] = self.clock() + FRAME_RETRY
        return True
    # ---- keys
    def _view(self, k):
        n = len(self.views)
        if n:
            self.pos = (self.pos + k) % n
        self.anim = False
    def _frame(self, k):
        """Step through the day's EPIC pictures; on other views, step through the views."""
        feed = self.feeds.get(self.views[self.pos][0]) if self.views else None
        if self.views and self.views[self.pos][3] == "epic" and feed and feed.items:
            feed.idx = (feed.idx + k) % len(feed.items)
            self.anim = False
        else:
            self._view(k)
    def on_key(self, key):
        now = self.clock()
        with self.lock:
            if key == "F9":
                self._view(1)
            elif key == "F11":
                self._frame(1)
            elif key == "F8":
                self._frame(-1)
            elif key == "F10":
                if self.anim:
                    self.anim = False
                else:
                    if self.views and self.views[self.pos][3] != "epic":    # play is about EPIC: go there
                        ids = [v[3] for v in self.views]
                        if "epic" in ids:
                            self.pos = ids.index("epic")
                    feed = self.feeds.get(self.views[self.pos][0]) if self.views else None
                    self.anim = bool(feed and self.views[self.pos][3] == "epic")
                    self.anim_at, self.next_frame_at = now, 0.0
            self.overlay_until, self.hint_until = now + OVERLAY_S, 0.0
    # ---- what to show
    def snapshot(self):
        now = self.clock()
        if self.thread is None:                                # no background thread (checks): one step per look
            self.work()
        with self.lock:
            if not self.views:
                return dict(state="loading", frame=None, name="", credit="", time="", age="", old=False, pos="", lon="",
                            anim=False, overlay=False, hint=now < self.hint_until, view=0, views=0, phase=0)
            view = self.views[self.pos]
            feed = self.feeds.get(view[0]) or Feed()
            frame, taken, pos, lon = feed.frame, feed.taken, "", ""
            if view[3] == "epic" and feed.items:
                n = len(feed.items)
                if self.anim:
                    if now - self.anim_at > ANIM_MAX_S:
                        self.anim = False
                    else:                                      # on to the next picture that is here already
                        steps = int((now - self.anim_at) / ANIM_S)
                        if steps:
                            self.anim_at += steps * ANIM_S
                            for k in range(1, n + 1):
                                if feed.items[(feed.idx + k) % n][0] in feed.frames:
                                    steps -= 1
                                    if steps <= 0:
                                        feed.idx = (feed.idx + k) % n
                                        break
                item = feed.items[feed.idx]
                frame, taken, pos, lon = feed.frames.get(item[0]), item[1], "%d/%d" % (feed.idx + 1, n), lon_text(item[2])
            if frame is not None:
                state = "show"
            elif feed.items and not feed.failed() and feed.idx >= 0:
                state = "loading"
            elif self.net_fails >= 2:
                state = "offline"
            elif feed.failed():
                state = "failed"
            else:
                state = "loading"
            old = frame is not None and now - taken > (2 * 86400 if view[3] == "epic" else 3 * self.every_s(view))
            return dict(state=state, frame=frame, name=view[1], credit=view[2],
                        time=hhmm(taken) if frame is not None else "", age=age_text(now - taken) if frame is not None else "",
                        old=old, pos=pos, lon=lon, anim=self.anim, overlay=now < self.overlay_until,
                        hint=now < self.hint_until, view=self.pos + 1, views=len(self.views),
                        phase=int(now) // 3 % 2 if now < self.hint_until else 0)

# ---------------------------------------------------------------- drawing
VEIL = 0.6

def keys_hint(phase=0):
    if phase:
        return "%s PLAY EPIC" % ins_label("F10", INS_KEYS)
    return "%s VIEW  %s %s STEP" % (ins_label("F9", INS_KEYS), ins_label("F8", INS_KEYS), ins_label("F11", INS_KEYS)[4:])

def pill(cv, text, x, y, colour, right=False):
    """Small text on a dark rounded veil, anchored at its left (or right) edge."""
    w = int(smooth_width(text, 7, 0.16)) + 8
    x = x - w if right else x
    cv.rrect(x, y, w, 11, 5.5, BLACK, VEIL)
    draw_smooth(cv, text, x + 4, y + 2, 7, colour, 0.16)
    return w

def globe(cv, cx, cy, r, c):
    """A small globe: a circle, the equator and two meridians."""
    cv.ring(cx, cy, r, 1.6, c)
    cv.polyline([(cx - r, cy), (cx + r, cy)], 1.2, c)
    cv.polyline(_arc(cx, cy, r * 0.45, r, -90, 90, 10), 1.2, c)
    cv.polyline(_arc(cx, cy, r * 0.45, r, 90, 270, 10), 1.2, c)

def render(s):
    cv = Canvas()
    if s["frame"] is None:
        colour, title, line = {"loading": (ACCENT, "LOADING", "FROM SPACE..."),
                               "failed": (SYS_ORANGE, "NO PICTURE", "TRYING AGAIN LATER"),
                               "offline": (SYS_RED, "OFFLINE", "TRYING AGAIN SOON")}.get(s["state"], (ACCENT, "", ""))
        header(cv, "LIVE EARTH", ACCENT, "%d/%d" % (s["view"], s["views"]) if s["views"] else "")
        globe(cv, L + 14, 33, 12, colour)
        draw_smooth(cv, title, L + 33, 22, fit_size(title, R - L - 33, (9, 8, 7)), colour, 0.17)
        draw_smooth(cv, s["name"], L + 33, 36, fit_size(s["name"], R - L - 33, (8, 7)), LABEL, 0.15)
        csmooth(cv, line, 57, 7, LABEL2, 0.15)
        footer(cv, keys_hint(s["phase"]) if s["hint"] or s["overlay"] else s["credit"], GRAY1)
        return cv
    f, n = s["frame"], FW * 3
    for y in range(FH):
        i = (y * W + X0) * 3
        cv.px[i:i + n] = f[y * n:(y + 1) * n]
    pill(cv, s["name"], X0 + 1, 1, LABEL)
    if s["anim"]:                                              # playing: a play sign and which picture
        w = pill(cv, "  " + s["pos"], X1, 1, LABEL, True)
        x0 = X1 - w + 4
        for r in range(7):
            k = max(1, int(5 * (1 - abs((r + 0.5) / 7 * 2 - 1)) + 0.5))
            cv.rect(x0, 3 + r, k, 1, ACCENT)
    elif s["overlay"] and s["pos"]:
        pill(cv, s["pos"], X1, 1, LABEL, True)
    elif s["overlay"]:
        pill(cv, "%d/%d" % (s["view"], s["views"]), X1, 1, LABEL, True)
    elif s["lon"]:
        pill(cv, s["lon"], X1, 1, LABEL2, True)
    else:
        pill(cv, s["credit"], X1, 1, LABEL2, True)
    if s["hint"]:
        text = keys_hint(s["phase"])
        w = int(smooth_width(text, 7, 0.16)) + 8
        cv.rrect(int(CX - w / 2), 74, w, 11, 5.5, BLACK, VEIL)
        csmooth(cv, text, 76, 7, SYS_YELLOW, 0.16)
    else:
        pill(cv, s["time"], X0 + 1, 74, ACCENT)
        pill(cv, s["age"], X1, 74, SYS_ORANGE if s["old"] else LABEL2, True)
    return cv

# ---------------------------------------------------------------- sample pictures and checks
def mix(a, b, f):
    f = max(0.0, min(1.0, f))
    return tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))

# land of the Earth on a 1-degree grid (Natural Earth 1:110m, public domain): 180 rows from 90N, 360 bits
# a row from 180W, zlib, base64; only for the sample pictures
LAND = (
    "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"
    "v2y5fSI="
)
_LAND_BITS = {}

def is_land(lat, lon):
    """True on land, from the 1-degree grid (decoded once)."""
    if "b" not in _LAND_BITS:
        _LAND_BITS["b"] = zlib.decompress(base64.b64decode("".join(LAND)))
    b = _LAND_BITS["b"]
    row, col = min(179, max(0, int(90 - lat))), int(lon + 180) % 360
    return b[row * 45 + col // 8] >> (7 - col % 8) & 1 == 1

def earth(nx, ny, lon0, lat0=0.0):
    """The colour of the Earth seen from far away (orthographic, centred on lat0, lon0) at (nx, ny) on a disk of
    radius 1, y downwards; None off the disk. Land from the grid, made-up clouds: only for the sample pictures."""
    d2 = nx * nx + ny * ny
    if d2 >= 1:
        return None
    rho, x, y = math.sqrt(d2), nx, -ny
    p0 = math.radians(lat0)
    if rho < 1e-9:
        lat, lon = p0, math.radians(lon0)
    else:
        c = math.asin(rho)
        lat = math.asin(math.cos(c) * math.sin(p0) + y * math.sin(c) * math.cos(p0) / rho)
        lon = math.radians(lon0) + math.atan2(x * math.sin(c),
                                              rho * math.cos(c) * math.cos(p0) - y * math.sin(c) * math.sin(p0))
    dlat, dlon = math.degrees(lat), (math.degrees(lon) + 180) % 360 - 180
    if dlat < -62 or (dlat > 60 and -60 < dlon < -18):
        col = (232, 236, 242)                                  # Antarctica, Greenland
    elif is_land(dlat, dlon):
        dry = max(0.0, 1 - abs(abs(dlat) - 24) / 12.0)
        col = mix((58, 96, 46), (192, 160, 112), dry + 0.15 * math.sin(dlon * 0.4))
        if abs(dlat) > 55:
            col = mix(col, (120, 116, 104), (abs(dlat) - 55) / 15.0)
    else:
        col = mix((10, 36, 96), (22, 70, 140), 0.5 + 0.4 * math.sin(lat * 5 + lon * 2))
    w = lon + 0.5 * math.sin(lat * 6)
    cloud = (math.sin(4 * w + 3 * math.sin(3 * lat)) * math.cos(7 * lat + math.sin(5 * w))
             + 0.5 * math.sin(13 * lat + 6 * w) + (0.6 if abs(dlat) < 8 else 0.0)
             + (0.45 if 40 < abs(dlat) < 62 else -0.2))
    col = mix(col, (240, 243, 248), (cloud - 0.45) * 1.4)
    col = mix(col, (120, 170, 235), max(0.0, d2 - 0.75) * 2.4)    # the blue edge of the atmosphere
    return mix(col, (0, 0, 0), max(0.0, d2 - 0.92) * 5)

def painted_disk(lon0, lat0=0.0):
    """A frame as the decoder makes it with fit="fit": the disk, 86 px, in the middle of black bars."""
    out = bytearray()
    for y in range(FH):
        for x in range(FW):
            c = earth((x + 0.5 - FW / 2.0) / 42.5, (y + 0.5 - FH / 2.0) / 42.5, lon0, lat0) or (0, 0, 0)
            out += bytes((c[2], c[1], c[0]))
    return bytes(out)

def painted_quadrant():
    """Himawari's top-left tile with fill: the disk's north-west quarter, its edge arc against black space."""
    out = bytearray()
    for y in range(FH):
        for x in range(FW):
            u, v = (x + 0.5) / FW, 0.5 + (y + 0.5 - FH / 2.0) / FW
            c = earth((u * 0.5 - 0.5) / 0.49, (v * 0.5 - 0.5) / 0.49, 140.7) or (0, 0, 0)
            out += bytes((c[2], c[1], c[0]))
    return bytes(out)

T0 = 1796184000.0                       # 2026-12-02 04:00 UTC
EPIC_SAMPLE = [{"identifier": "20261201%02d%02d00" % (h, m), "image": "epic_1b_20261201%02d%02d00" % (h, m),
                "caption": "This image was taken by NASA's EPIC camera onboard the NOAA DSCOVR spacecraft",
                "version": "03", "date": "2026-12-01 %02d:%02d:00" % (h, m),
                "centroid_coordinates": {"lat": -20.1, "lon": 180.0 - h * 15 - m / 4.0}}
               for h, m in ((0, 31), (1, 50), (3, 9), (4, 28), (5, 46), (7, 5), (8, 24), (9, 42), (11, 1), (12, 20),
                            (13, 38), (14, 57), (16, 16), (17, 34), (18, 53), (20, 12))]

class FakeClock:
    def __init__(self, t=T0): self.t = t
    def __call__(self): return self.t

def sample_app(c, views=None, json_answers=None, frames=None, **kw):
    """An app that answers from the samples: no network."""
    answers = json_answers or {EPIC_API: EPIC_SAMPLE, HIMA_LATEST: {"date": "2026-12-02 03:40:00", "file": "x.png"}}
    frames = frames or {}
    def fetch(url, since=None):
        return url.encode(), c.t - 900
    def decode(data, fit):
        u = data.decode()
        return frames.get("himawari") if "himawari" in u else frames.get("disk")
    def fetch_json(url):
        return answers[url]
    return App(persist=False, clock=c, fetch=fetch, fetch_json=fetch_json, decode=decode,
               options=lambda: dict(OPTION_DEFAULTS, views=views or [], **kw))

def previews():
    c = FakeClock()
    disk = painted_disk(-123.0, -20.0)                   # where the newest sample picture looks
    a = sample_app(c, ["epic"], frames={"disk": disk})
    a.snapshot(); a.hint_until = 0
    one = a.snapshot()
    b = sample_app(c, ["himawari"], frames={"himawari": painted_quadrant()}, fit="fill")
    b.snapshot(); b.hint_until = 0
    two = b.snapshot()
    d = sample_app(c, ["epic"], frames={"disk": painted_disk(113.0, -20.0)})
    d.snapshot()
    d.on_key("F10")
    for _ in range(6):
        d.next_frame_at = 0; d.work()
    c.t += ANIM_S * 4
    three = dict(d.snapshot(), hint=True)
    return [("1_epic.png", one), ("2_himawari.png", two), ("3_epic_play.png", three)]

def png_bytes(w, h, rows):
    """A PNG made in memory: rows of (red, green, blue)."""
    raw = b"".join(b"\x00" + b"".join(bytes(p) for p in r) for r in rows)
    def chunk(kind, d):
        return struct.pack(">I", len(d)) + kind + d + struct.pack(">I", zlib.crc32(kind + d) & 0xFFFFFFFF)
    return (PNG_MAGIC + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # answers
    items = parse_epic(EPIC_SAMPLE[::-1] + [{"image": "../x", "date": "2026-12-01 00:00:00"}, {"image": "a", "date": "x"},
                                            "junk", {"date": "2026-12-01 00:00:00"}])
    check("EPIC list: 16 good, oldest first", (len(items), items[0][0], items[-1][0], items[0][1]),
          (16, "epic_1b_20261201003100", "epic_1b_20261201201200", 1796085060))
    check("EPIC bad answers", [parse_epic(x) for x in (None, {}, "x", [1, 2])], [[]] * 4)
    check("EPIC thumbnail address", epic_url(items[0][0], items[0][1]),
          "https://epic.gsfc.nasa.gov/archive/natural/2026/12/01/thumbs/epic_1b_20261201003100.jpg")
    check("EPIC full address", epic_url("abc", 1796085060, "jpg"),
          "https://epic.gsfc.nasa.gov/archive/natural/2026/12/01/jpg/abc.jpg")
    when = parse_himawari({"date": "2026-12-02 03:40:00", "file": "PI_H09_20261202_0340_TRC_FLDK_R10_PGPFD.png"})
    check("Himawari time and tile", (when, himawari_url(when)), (1796182800, "https://himawari8-dl.nict.go.jp/himawari8/img/"
                                                                 "D531106/2d/550/2026/12/02/034000_0_0.png"))
    check("Himawari bad answers", [parse_himawari(x) for x in (None, [], {"date": 5}, {"date": "soon"})], [None] * 4)
    check("times", (hhmm(1796182800), age_text(30), age_text(1500), age_text(18000), age_text(9e6)),
          ("03:40 UTC", "NOW", "25M AGO", "5H AGO", "104D AGO"))
    check("longitudes", [lon_text(x) for x in (None, 121.4, -75.2, 190, 0)], ["", "121°E", "75°W", "170°W", "0°E"])
    o = clean_options({"views": [" GOES ", "nope", "epic", "goes"], "every": 15, "fit": "zoom"})
    check("options: bad values fall back", (o["views"], o["every"], o["fit"]), (["goes", "epic"], 30, "fit"))
    check("options: no view means all", clean_options({"views": "x"})["views"], VIEW_IDS)
    # the image part: a PNG made here, decoded and scaled for the screen
    quad = [[(230, 30, 30) if x < 4 else (30, 200, 40) for x in range(8)] for y in range(8)]
    img = load_image(png_bytes(8, 8, quad), 4, 4)
    check("PNG decoded and scaled", (len(img), img[0][0], img[0][3]), (4, (230, 30, 30), (30, 200, 40)))
    fr = load_frame(png_bytes(8, 8, quad), FW, FH, "fit")
    check("fit: a square in black bars", (len(fr), fr[:3], fr[(43 * FW + 50) * 3 + 2]), (FW * FH * 3, b"\0\0\0", 230))
    check("unreadable pictures give None", [load_frame(x, FW, FH) for x in (b"", b"<html>", None)], [None] * 3)
    # fetching: what is asked, how often, and what is shown
    c = FakeClock()
    asked = []
    disk = painted_disk(100.0, 10.0)
    frames = {"disk": disk, "himawari": painted_quadrant()}
    a = sample_app(c, ["epic", "himawari"], frames=frames)
    real_fetch, real_json = a.fetch, a.fetch_json
    a.fetch = lambda url, since=None: asked.append(url) or real_fetch(url, since)
    a.fetch_json = lambda url: asked.append(url) or real_json(url)
    s = a.snapshot()
    check("first look: EPIC list + newest thumbnail", (asked, s["state"], s["name"], s["pos"], s["time"], s["lon"]),
          ([EPIC_API, epic_url(items[-1][0], items[-1][1])], "show", "EPIC", "16/16", "20:12 UTC", "123°W"))
    del asked[:]
    a.snapshot()
    check("then the next view is fetched ahead", asked, [HIMA_LATEST, himawari_url(when)])
    del asked[:]
    for _ in range(5):
        a.snapshot()
    check("then nothing for a while", asked, [])
    c.t += 30 * 60 + 1
    a.snapshot(); a.snapshot()
    check("after 30 min: Himawari unchanged -> no picture again", asked.count(HIMA_LATEST), 1)
    check("... and no new tile", asked.count(himawari_url(when)), 0)
    # stepping through EPIC pictures downloads only the one on show
    del asked[:]
    a.on_key("F8")
    s = a.snapshot()
    check("previous EPIC picture: loading, then fetched", (s["pos"], s["state"], len(asked)), ("15/16", "show", 1))
    a.on_key("F11"); a.on_key("F11")
    check("wraps around", a.snapshot()["pos"], "1/16")
    # playing
    del asked[:]
    c.t += 5
    a.on_key("F10")
    for _ in range(20):
        a.next_frame_at = 0
        a.work()
    check("play: the day's other pictures are fetched one by one", (len(asked), len(a.feeds["epic"].frames)), (14, 16))
    i0 = a.feeds["epic"].idx
    c.t += ANIM_S * 3 + 0.01
    check("and shown in turn", (a.snapshot()["anim"], (a.feeds["epic"].idx - i0) % 16), (True, 3))
    a.on_key("F10")
    check("stop", a.snapshot()["anim"], False)
    a.on_key("F10"); c.t += ANIM_MAX_S + 1
    check("playing stops by itself", a.snapshot()["anim"], False)
    # views
    a.on_key("F9")
    s = a.snapshot()
    check("next view", (s["name"], s["credit"], s["time"], s["pos"], s["view"], s["views"]),
          ("HIMAWARI-9", "NICT/JMA", "03:40 UTC", "", 2, 2))
    a.on_key("F11")
    check("next on a still view = next view", a.snapshot()["name"], "EPIC")
    a.on_key("F9"); a.on_key("F10")
    check("play from another view goes to EPIC", (a.snapshot()["name"], a.snapshot()["anim"]), ("EPIC", True))
    # GOES: Last-Modified, If-Modified-Since, 304, a size that does not decode falls back to the next address
    c2 = FakeClock()
    calls = []
    def fetch(url, since=None):
        calls.append((url.rsplit("/", 1)[-1], since))
        if since:
            return None, since
        return (b"bad" if "678" in url else b"good"), c2.t - 600
    g = App(persist=False, clock=c2, fetch=fetch, fetch_json=lambda u: 1 / 0,
            decode=lambda d, f: disk if d == b"good" else None, options=lambda: dict(OPTION_DEFAULTS, views=["goes"]))
    s = g.snapshot()
    check("GOES: the small size fails to decode, the next works", (calls, s["state"], s["age"]),
          ([("678x678.jpg", None), ("1808x1808.jpg", None)], "show", "10M AGO"))
    c2.t += 1801
    g.snapshot()
    check("then asks only whether it changed", calls[2:], [("678x678.jpg", c2.t - 1801 - 600)])
    check("unchanged: the same picture", (g.snapshot()["state"], g.snapshot()["age"]), ("show", "40M AGO"))
    # failures back off and say so
    c3 = FakeClock()
    def down(url, since=None):
        raise urllib.error.URLError("no route")
    def no_json(url):
        raise urllib.error.URLError("no route")
    f = App(persist=False, clock=c3, fetch=down, fetch_json=no_json, decode=lambda d, x: None,
            options=lambda: dict(OPTION_DEFAULTS, views=["himawari", "goes"]))
    f.snapshot(); f.snapshot()
    check("both down: offline", (f.snapshot()["state"], f.net_fails), ("offline", 2))
    waits = []
    for _ in range(6):
        fd = f.feeds["himawari"]
        c3.t = fd.next_try
        f.snapshot(); waits.append(fd.next_try - c3.t)
    check("waits grow and stop at 30 min", waits, [240, 480, 960, 1800, 1800, 1800])
    h = App(persist=False, clock=c3, fetch=lambda u, s=None: 1 / 0, fetch_json=lambda u: {"date": "garbage"},
            decode=lambda d, x: None, options=lambda: dict(OPTION_DEFAULTS, views=["himawari"]))
    check("a source that answers nonsense: no picture", h.snapshot()["state"], "failed")
    e = sample_app(FakeClock(), ["epic"], json_answers={EPIC_API: []})
    check("an empty EPIC list", e.snapshot()["state"], "failed")
    lost = sample_app(FakeClock(), ["epic"], frames={})
    check("EPIC listed but its picture unreadable", lost.snapshot()["state"], "failed")
    # options change while running
    opts = dict(OPTION_DEFAULTS, views=["epic", "goes"])
    c4 = FakeClock()
    k = sample_app(c4, frames={"disk": disk})
    k.options = lambda: opts
    c4.t += OPTS_S + 1
    k.snapshot()
    check("new options take effect", [v[0] for v in k.views], ["epic", "goes"])
    opts["fit"] = "fill"
    k._configure(c4.t)
    check("another fit: frames are made again", list(k.feeds), [])
    check("fetch_image refuses too large", _too_large(), True)
    check("INS keys", ({kk: v for kk, v in INS_KEYS.items() if v}, keys_hint()),
          ({"INS": "F9", "INS+RIGHT": "F11", "INS+LEFT": "F8", "INS+ENTER": "F10", "INS+SPACE": "F10"},
           "INS VIEW  INS+< > STEP"))
    check("hints fit", [smooth_width(keys_hint(p), 7, 0.16) + 8 <= FW for p in (0, 1)], [True, True])
    # drawing
    shots = previews()
    check("sample screens", [(sn["state"], sn["name"], sn["anim"]) for _, sn in shots],
          [("show", "EPIC", False), ("show", "HIMAWARI-9", False), ("show", "EPIC", True)])
    one = shots[0][1]
    extra = [dict(one, state="loading", frame=None), dict(one, state="failed", frame=None, hint=True),
             dict(one, state="offline", frame=None), dict(one, overlay=True), dict(one, old=True, age="999D AGO"),
             dict(shots[1][1], overlay=True), dict(one, lon="", credit="NICT/JMA", name="HIMAWARI-9"),
             dict(one, state="loading", frame=None, views=0, name="")]
    for _, sn in shots + [("", x) for x in extra]:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area", (sn["state"], sn["name"], y), True)
                break
    print("earthlive sim:", "ok" if ok else "FAILED")
    return ok

def _too_large():
    tmp = tempfile.mkdtemp(prefix="azoth_earthlive_")
    try:
        big = os.path.join(tmp, "big.bin")
        with open(big, "wb") as f:
            f.write(bytes(MAX_BYTES + 10))
        try:
            fetch_image("file:" + big.replace(os.sep, "/"))
            return False
        except ValueError:
            return True
    finally:
        for name in os.listdir(tmp):
            os.remove(os.path.join(tmp, name))
        os.rmdir(tmp)
