"""ROG AZOTH II follower count -- followers and subscribers of the accounts you list.

One account at a time: the platform, the handle, the follower count in large print, how much it changed since
yesterday and since this app first saw it, and a small chart of the last 14 days. A list view shows them all.
The accounts are set on the store page ("platform:handle", one per line); Bluesky, Mastodon, GitHub and Reddit
work without a key. YouTube needs a key for subscriber counts and is refused; Instagram, X, Facebook, TikTok and
Threads need a login or a paid key and are not supported.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS or INS+RIGHT next account   INS+LEFT previous   INS+ENTER list view / single view   INS+ESC quit
  Spare keys: F9 next   F10 previous   F11 list view   F12 quit
Data: public.api.bsky.app (Bluesky), the account's own Mastodon server, api.github.com (60 requests an hour without
a key) and www.reddit.com (subreddit subscribers). One request at a time, each account at most every 15 minutes
(GitHub every 30), and the app waits when a site answers "too many requests".
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: re, urllib.error, urllib.parse
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
OPTIONS = {"accounts": [], "every": 15}
EVERY_CHOICES = (15, 30, 60)                    # minutes, as offered on the store page
MAX_ACCOUNTS, KEEP_DAYS, CHART_DAYS = 20, 60, 14
TICK_S, RETRY_S, LIMIT_S, GONE_S = 20, 300, 900, 6 * 3600
MIN_EVERY = {"github": 1800}                    # 60 requests an hour per address without a key
UA = "azoth-followers/1.0 (keyboard screen widget; stdlib urllib)"
PLATFORMS = {"bsky": ("BLUESKY", SYS_BLUE, "FOLLOWERS"), "mastodon": ("MASTODON", SYS_INDIGO, "FOLLOWERS"),
             "github": ("GITHUB", SYS_PURPLE, "FOLLOWERS"), "reddit": ("REDDIT", SYS_ORANGE, "MEMBERS")}
ALIASES = {"bluesky": "bsky", "bsky": "bsky", "mastodon": "mastodon", "masto": "mastodon", "github": "github",
           "gh": "github", "reddit": "reddit", "youtube": "youtube", "yt": "youtube"}
LOGIN_ONLY = ("instagram", "ig", "x", "twitter", "facebook", "fb", "tiktok", "threads")
LOGIN_NAMES = {"ig": "instagram", "twitter": "x", "fb": "facebook"}

HOST_RX = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$")
GH_RX = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
SUB_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_]{1,20}$")
MASTO_USER_RX = re.compile(r"^[A-Za-z0-9_](?:[A-Za-z0-9_.-]{0,62}[A-Za-z0-9_])?$")

def parse_entry(line):
    """'platform:handle' -> dict(key, plat, handle, shown, url, err). `err` is set (and url empty) when the entry
    cannot be used: the screen shows why. Handles are checked character by character before any URL is built."""
    raw = line.strip() if isinstance(line, str) else ""
    plat, sep, handle = raw.partition(":")
    plat, handle = plat.strip().lower(), handle.strip()
    out = dict(key=raw.lower()[:120], plat=ALIASES.get(plat, plat), handle=handle, shown=handle.upper().replace("@", "")[:60],
               url="", err="")
    q = lambda s: urllib.parse.quote(s, safe="")
    if not sep or not plat or not handle:
        return dict(out, plat="?", shown=raw.upper()[:60], err="USE PLATFORM:HANDLE")
    if plat in LOGIN_ONLY:
        return dict(out, plat=LOGIN_NAMES.get(plat, plat), err="NOT SUPPORTED")
    p = out["plat"]
    if p == "youtube":
        return dict(out, err="NEEDS KEY")
    if p == "bsky":
        h = handle.lstrip("@").lower()
        if not HOST_RX.match(h):
            return dict(out, err="BAD HANDLE")
        return dict(out, key="bsky:" + h, handle=h, shown=h.upper(),
                    url="https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile?actor=" + q(h))
    if p == "mastodon":
        parts = handle.lstrip("@").split("@")
        if len(parts) != 2 or not MASTO_USER_RX.match(parts[0]) or not HOST_RX.match(parts[1].lower()):
            return dict(out, err="BAD ADDRESS")
        user, host = parts[0], parts[1].lower()
        return dict(out, key="mastodon:%s@%s" % (user.lower(), host), handle=user, shown="%s / %s" % (user.upper(),
                    host.upper()),
                    url="https://%s/api/v1/accounts/lookup?acct=%s" % (host, q(user)))
    if p == "github":
        h = handle.lstrip("@")
        if not GH_RX.match(h):
            return dict(out, err="BAD USER NAME")
        return dict(out, key="github:" + h.lower(), handle=h, shown=h.upper(), url="https://api.github.com/users/" + q(h))
    if p == "reddit":
        h = handle.strip("/")
        if h.lower().startswith(("u/", "user/")):
            return dict(out, err="SUBREDDITS ONLY")
        h = h[2:] if h.lower().startswith("r/") else h
        if not SUB_RX.match(h):
            return dict(out, err="BAD SUBREDDIT")
        return dict(out, key="reddit:" + h.lower(), handle=h, shown="R/" + h.upper(),
                    url="https://www.reddit.com/r/%s/about.json?raw_json=1" % q(h))
    return dict(out, plat="?", err="UNKNOWN PLATFORM")

def accounts_of(lines):
    """The store page's lines -> entries (blank lines and repeats left out), at most MAX_ACCOUNTS."""
    out, keys = [], set()
    for ln in lines if isinstance(lines, list) else []:
        if not isinstance(ln, str) or not ln.strip() or ln.strip().startswith("#"):
            continue
        e = parse_entry(ln)
        if e["key"] not in keys:
            keys.add(e["key"]); out.append(e)
    return out[:MAX_ACCOUNTS]

def _count(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v < 1e12 else None

def parse_count(plat, j):
    """A profile answer -> the follower / subscriber count; ValueError when the answer has none."""
    if not isinstance(j, dict):
        raise ValueError("not a profile")
    if plat == "reddit":
        j = j.get("data") if isinstance(j.get("data"), dict) else {}
    n = _count(j.get({"bsky": "followersCount", "mastodon": "followers_count", "github": "followers",
                      "reddit": "subscribers"}.get(plat, "")))
    if n is None:
        raise ValueError("no count")
    return n

def get_json(url, timeout=15, limit=500_000):
    """GET a JSON answer over https only, with a User-Agent that says what is asking (Reddit wants one)."""
    if not url.startswith("https://"):
        raise ValueError("https only")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too large")
    return json.loads(data.decode("utf-8"))

def limit_wait(e, now):
    """Seconds to stay away from a site after a 403/429: what it asks for, between one minute and one hour."""
    try:
        h = e.headers or {}
        wait = float(h.get("Retry-After") or 0) or float(h.get("X-RateLimit-Reset") or 0) - now
    except (TypeError, ValueError, AttributeError):
        wait = 0
    return min(3600.0, max(60.0, wait)) if wait > 0 else float(LIMIT_S)

def host_of(url):
    return urllib.parse.urlsplit(url).hostname or ""

class Feed:
    """Reads the accounts one request at a time, each when it is due, the one on screen first."""
    def __init__(self, fetch=None):
        self.fetch = fetch or get_json
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.accts, self.every, self.sel = [], 900, 0
        self.data, self.tried, self.gone, self.err, self.limited = {}, {}, {}, {}, {}
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def setup(self, accts, every, sel):
        with self.lock:
            self.accts, self.every, self.sel = list(accts), every, sel
    def target(self, now):
        """The account to read now, or None: never one whose site asked us to wait, failed lately or was not found."""
        def due(a):
            k = a["key"]
            if not a["url"] or now < self.limited.get(host_of(a["url"]), 0):
                return False
            if now - self.tried.get(k, -1e9) < RETRY_S or now - self.gone.get(k, -1e9) < GONE_S:
                return False
            return k not in self.data or now - self.data[k][1] >= max(self.every, MIN_EVERY.get(a["plat"], 0))
        todo = [a for a in self.accts if due(a)]
        if not todo:
            return None
        shown = self.accts[self.sel % len(self.accts)]
        if shown in todo and shown["key"] not in self.data:
            return shown
        return min(todo, key=lambda a: self.data[a["key"]][1] if a["key"] in self.data else 0.0)
    def step(self, now):
        """At most one request. Returns the account asked for, or None."""
        with self.lock:
            a = self.target(now)
        if a is None:
            return None
        k = a["key"]
        try:
            n = parse_count(a["plat"], self.fetch(a["url"]))
            with self.lock:
                self.data[k] = (n, now)
                self.err.pop(k, None); self.gone.pop(k, None)
        except urllib.error.HTTPError as e:
            with self.lock:
                if e.code in (403, 429):
                    self.limited[host_of(a["url"])] = now + limit_wait(e, now)
                    self.err[k] = "RATE"
                elif e.code in (404, 410):
                    self.gone[k], self.err[k] = now, "NOT FOUND"
                else:
                    self.tried[k], self.err[k] = now, "HTTP %d" % e.code
        except Exception as e:
            with self.lock:
                self.tried[k], self.err[k] = now, type(e).__name__
        return a
    def _run(self):
        while True:
            self.wake.clear()
            try:
                self.step(time.time())
            except Exception:
                pass
            self.wake.wait(TICK_S)
    def get(self):
        with self.lock:
            return dict(data=dict(self.data), err=dict(self.err), limited=dict(self.limited))

def day_of(ts):
    """The local calendar day of a time, as 'YYYY-MM-DD' (the key of the daily history)."""
    return time.strftime("%Y-%m-%d", time.localtime(ts))

def record(hist, first, key, n, now):
    """Note a count: the day's entry keeps the latest count of that day, `first` the first count ever seen.
    Days beyond KEEP_DAYS are dropped. Returns True when something changed (worth saving)."""
    h = hist.setdefault(key, {})
    day = day_of(now)
    changed = h.get(day) != n
    h[day] = n
    for old in sorted(h)[:-KEEP_DAYS]:
        del h[old]
    if key not in first:
        first[key] = [day, n]; changed = True
    return changed

def changes(hist, first, key, now):
    """(change since yesterday, change since first seen, the last CHART_DAYS daily counts oldest first).
    'Since yesterday' compares with the last count of the most recent earlier day that has one; None without one."""
    h = hist.get(key) or {}
    today = day_of(now)
    if today not in h:
        return None, None, []
    n = h[today]
    before = [d for d in sorted(h) if d < today]
    d1 = n - h[before[-1]] if before else None
    f = first.get(key)
    d0 = n - f[1] if isinstance(f, list) and len(f) == 2 and _count(f[1]) is not None else None
    return d1, d0, [h[d] for d in sorted(h)[-CHART_DAYS:]]

def compact(n):
    """1234 -> 1,234; 12345 -> 12.3K; 1234567 -> 1.23M; None -> --."""
    if n is None: return "--"
    n = int(n)
    if n < 0: return "-" + compact(-n)
    if n < 10000: return "{:,}".format(n)
    if n < 999950: return "%.1fK" % (n / 1e3)
    if n < 9995000: return "%.2fM" % (n / 1e6)
    if n < 999500000: return "%.1fM" % (n / 1e6) if n < 99950000 else "%dM" % round(n / 1e6)
    return "%.1fB" % (n / 1e9)

def signed(n):
    return "--" if n is None else "+0" if n == 0 else ("+" if n > 0 else "-") + compact(abs(n))

def clean_hist(v):
    """The saved history, keeping only well-formed days and counts."""
    out = {}
    for k, h in (v.items() if isinstance(v, dict) else ()):
        if isinstance(k, str) and isinstance(h, dict):
            days = {d: n for d, n in h.items() if isinstance(d, str) and re.match(r"^\d{4}-\d\d-\d\d$", d)
                    and _count(n) is not None}
            if days:
                out[k] = dict(sorted(days.items())[-KEEP_DAYS:])
    return out

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None, options=None):
        self.persist, self.now, self.mono = persist, now, mono
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        d = {"hist": {}, "first": {}, "sel": 0, "list": False}
        self.s = load_settings(d) if persist else d
        self.s["hist"] = clean_hist(self.s["hist"])
        self.s["first"] = {k: v for k, v in self.s["first"].items() if isinstance(v, list) and len(v) == 2}
        self.feed = Feed(fetch)
        self.accts, self.every, self.opt_at, self.seen_ver = [], 900, -1e9, {}
        self.reload(mono())
        self.hint_until = mono() + 8
    def reload(self, m):
        """Read the store page's settings (every few seconds, so a change applies while the app runs)."""
        self.opt_at = m
        o = self.options()
        self.accts = accounts_of(o.get("accounts"))
        ev = o.get("every")
        self.every = 60 * (int(ev) if isinstance(ev, (int, float)) and int(ev) in EVERY_CHOICES else OPTIONS["every"])
        if not 0 <= self.s["sel"] < max(1, len(self.accts)):
            self.s["sel"] = 0
        self.feed.setup(self.accts, self.every, self.s["sel"])
    def start(self):
        self.feed.start()
    def stop(self): pass
    def save(self):
        if self.persist:
            save_settings(self.s)
    def on_key(self, key):
        self.hint_until = self.mono() + 5
        n = len(self.accts)
        if key in ("F9", "F10") and n:
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % n
            self.feed.setup(self.accts, self.every, self.s["sel"])
            self.feed.wake.set()
        elif key == "F11":
            self.s["list"] = not self.s["list"]
        else:
            return
        self.save()
    def card(self, a, st, now):
        """What one account shows: its count and changes, or why there is none."""
        k = a["key"]
        name, col, unit = PLATFORMS.get(a["plat"], (a["plat"].upper()[:10] or "?", LABEL2, ""))
        c = dict(plat=name, color=col, unit=unit, handle=a["shown"], short=a["shown"].split(" / ")[0].replace(
            ".BSKY.SOCIAL", ""), count=None, d1=None, d0=None, chart=[],
                 note="", old=False)
        if a["err"]:
            return dict(c, note=a["err"])
        got = st["data"].get(k)
        if got:
            n, at = got
            if record(self.s["hist"], self.s["first"], k, n, now):
                self.save()
            d1, d0, chart = changes(self.s["hist"], self.s["first"], k, now)
            c.update(count=n, d1=d1, d0=d0, chart=chart, old=now - at > 3 * max(self.every, MIN_EVERY.get(a["plat"], 0)))
        err = st["err"].get(k, "")
        left = st["limited"].get(host_of(a["url"]), 0) - now
        if not got:
            c["note"] = "WAIT %dM" % -(-left // 60) if left > 0 else err or "LOADING"
        elif err and err != "RATE":
            c["note"] = err
        return c
    def view(self, st, now, mono):
        """The snapshot for the given feed state (kept separate so previews and checks can call it)."""
        if mono - self.opt_at >= 5:
            self.reload(mono)
        base = dict(hint=mono < self.hint_until, hint2=0 < self.hint_until - mono < 2.5, n=len(self.accts))
        if not self.accts:
            return dict(base, mode="empty")
        cards = [self.card(a, st, now) for a in self.accts]
        sel = self.s["sel"] % len(cards)
        if self.s["list"]:
            return dict(base, mode="list", sel=sel, rows=[(c["plat"], c["color"], c["short"], c["count"], c["note"])
                                                         for c in cards])
        return dict(base, mode="card", pos=sel + 1, **cards[sel])
    def snapshot(self):
        return self.view(self.feed.get(), self.now(), self.mono())

# ---------------------------------------------------------------- drawing
def clip(s, width, size, weight=0.15):
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
    """Left-aligned text at the largest of the sizes that fits (cut when even the smallest is too wide); y is its top
    at the largest size, smaller sizes sit on the same base line."""
    size = fit_size(s, width, sizes, weight)
    draw_smooth(cv, clip(s, width, size, weight), x, y + sizes[0] - size, size, color, weight)

def err_words(err):
    """'URLError' -> 'URL ERROR'; a long name loses its 'Error' ('ConnectionRefusedError' -> 'CONNECTION REFUSED')."""
    if len(err) > 14 and err.endswith("Error"):
        err = err[:-5]
    return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                   for i, c in enumerate(err)).upper()

def hint_text(mode, second=False):
    """The key hint: next / back first, then (second half of the time it shows) how to switch the view."""
    a, b, c = ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS)
    word = "SINGLE VIEW" if mode == "list" else "LIST VIEW"
    if second:
        return "%s %s" % (c, word)
    for h in ("%s NEXT  %s %s" % (a, c, word), "%s NEXT %s %s" % (a, c, word), "%s NEXT  %s BACK" % (a, b), a + " NEXT"):
        if smooth_width(h, 7) <= R - L + 1:
            return h
    return a

def sparkline(cv, vals, x, y, w, h, color):
    """The daily counts as a smooth line over a faint base line; a single day is a dot."""
    cv.rect(x, y + h, w, 1, GRAY5)
    if not vals:
        return
    lo, hi = min(vals), max(vals)
    span = hi - lo
    def py(v):
        return y + h - 1 - ((v - lo) / span * (h - 2) if span else (h - 2) / 2.0)
    if len(vals) == 1:
        cv.dot(x + w - 2, py(vals[0]), 1.6, color)
        return
    step = (w - 3) / float(CHART_DAYS - 1)
    x0 = x + w - 2 - step * (len(vals) - 1)
    pts = [(x0 + i * step, py(v)) for i, v in enumerate(vals)]
    cv.polyline(pts, 1.5, color)
    cv.dot(pts[-1][0], pts[-1][1], 1.8, color)

NOTE_HELP = {"NEEDS KEY": "API KEY REQUIRED", "NOT SUPPORTED": "LOGIN OR PAID KEY",
             "SUBREDDITS ONLY": "USE REDDIT:R/NAME", "NOT FOUND": "CHECK THE NAME", "LOADING": "",
             "BAD ADDRESS": "USER AND SERVER", "RATE": "TOO MANY REQUESTS"}
INPUT_ERRORS = ("USE PLATFORM:HANDLE", "BAD HANDLE", "BAD USER NAME", "BAD SUBREDDIT", "UNKNOWN PLATFORM")

def render(s):
    cv = Canvas()
    if s["mode"] == "empty":
        header(cv, "FOLLOWERS", SYS_BLUE)
        for i, ln in enumerate(("ADD ACCOUNTS", "ON THE STORE PAGE")):
            csmooth(cv, ln, 16 + i * 13, 9, LABEL, 0.16)
        for i, ln in enumerate(("BSKY:NAME.BSKY.SOCIAL", "GITHUB:NAME", "REDDIT:R/NAME")):
            csmooth(cv, ln, 44 + i * 10, 7, LABEL2)
        footer(cv, "MASTODON TOO", GRAY2)
        return cv
    if s["mode"] == "list":
        header(cv, "FOLLOWERS", SYS_BLUE, "%d/%d" % (s["sel"] + 1, s["n"]))
        rows = s["rows"]
        top = max(0, min(s["sel"] - 2, len(rows) - 5))
        for i, (plat, col, handle, count, note) in enumerate(rows[top:top + 5]):
            y = 13 + i * 12
            if top + i == s["sel"]:
                cv.rrect(X0 + 1, y - 1, X1 - X0 - 1, 12, 4, GRAY6)
            cv.dot(L + 3, y + 5, 2.5, col)
            val = compact(count) if count is not None else (note or "--")
            vcol = LABEL if count is not None else SYS_ORANGE if note not in ("", "LOADING") else GRAY2
            vsize = 8 if count is not None else 7
            vw = smooth_width(clip(val, 52, vsize), vsize, 0.15)
            rsmooth(cv, clip(val, 52, vsize), R - 1, y + 2 + (8 - vsize), vsize, vcol)
            draw_smooth(cv, clip(handle, R - 1 - vw - 6 - (L + 9), 7), L + 9, y + 3, 7,
                        LABEL if top + i == s["sel"] else LABEL2)
        footer(cv, hint_text("list", s["hint2"]) if s["hint"] else "%d ACCOUNTS" % s["n"], GRAY1)
        return cv
    col = s["color"]
    header(cv, s["plat"], col, "OLD" if s["old"] else "%d/%d" % (s["pos"], s["n"]), SYS_ORANGE if s["old"] else LABEL2)
    fitted(cv, s["handle"], L, 13, R - L + 1, (9, 8, 7), LABEL2)
    if s["count"] is None:
        note = s["note"]
        good = note in ("LOADING",) or note.startswith("WAIT")
        size = fit_size(err_words(note), R - L + 1, (14, 12, 10, 9, 8, 7), 0.17)
        csmooth(cv, clip(err_words(note), R - L + 1, size, 0.17), 34, size, LABEL2 if good else SYS_ORANGE, 0.17)
        sub = NOTE_HELP.get(note, "TOO MANY REQUESTS" if note.startswith("WAIT") else
                            "CHECK THE STORE PAGE" if note in INPUT_ERRORS else "RETRYING")
        if sub:
            csmooth(cv, clip(sub, R - L + 1, 7), 54, 7, GRAY1)
        footer(cv, hint_text("card", s["hint2"]) if s["hint"] else s["unit"] or "FOLLOWERS", GRAY1)
        return cv
    big = compact(s["count"])
    size = fit_size(big, R - L + 1, range(22, 11, -1), 0.17)
    draw_smooth(cv, big, L, 25 + 22 - size, size, LABEL, 0.17)
    # change since yesterday on the left, since the first count on the right
    t1, t0 = signed(s["d1"]), signed(s["d0"])
    room = R - L + 1 - smooth_width("1D", 7) - smooth_width("ALL", 7) - 16
    dsize = next((z for z in (9, 8, 7) if smooth_width(t1 + t0, z, 0.16) <= room), 7)
    for val, txt, cap, right in ((s["d1"], t1, "1D", False), (s["d0"], t0, "ALL", True)):
        c2 = GRAY2 if not val else SYS_GREEN if val > 0 else SYS_RED
        if right:
            rsmooth(cv, cap, R, 53, 7, GRAY1)
            rsmooth(cv, txt, R - smooth_width(cap, 7) - 4, 51 + 9 - dsize, dsize, c2, 0.16)
        else:
            draw_smooth(cv, txt, L, 51 + 9 - dsize, dsize, c2, 0.16)
            draw_smooth(cv, cap, L + smooth_width(txt, dsize, 0.16) + 4, 53, 7, GRAY1)
    sparkline(cv, s["chart"], L, 63, R - L + 1, 10, col)
    if s["hint"]:
        footer(cv, hint_text("card", s["hint2"]))
    else:
        foot = s["unit"] + ("  " + err_words(s["note"]) if s["note"] else "")
        footer(cv, clip(foot, R - L + 1, 7), SYS_ORANGE if s["note"] else GRAY1)
    return cv

# ---------------------------------------------------------------- samples and checks
T0 = 1796198400.0                              # 2026-12-02 08:00 UTC
DAY = 86400

def _answer(plat, n):
    """A trimmed answer in each site's documented shape."""
    if plat == "bsky":
        return {"did": "did:plc:abc", "handle": "x.bsky.social", "displayName": "X", "followersCount": n,
                "followsCount": 12, "postsCount": 345}
    if plat == "mastodon":
        return {"id": "109", "username": "x", "acct": "x", "followers_count": n, "following_count": 3}
    if plat == "github":
        return {"login": "x", "id": 1, "followers": n, "following": 0, "public_repos": 7}
    return {"kind": "t5", "data": {"display_name": "x", "subscribers": n, "active_user_count": 10}}

SAMPLE_LINES = ["bsky:pixelfox.bsky.social", "github:torvalds", "reddit:r/MechanicalKeyboards",
                "mastodon:@Gargron\x40mastodon.social", "youtube:@SomeChannel"]
SAMPLE_COUNTS = {"bsky:pixelfox.bsky.social": 12345, "github:torvalds": 231870, "reddit:mechanicalkeyboards": 1408211,
                 "mastodon:gargron\x40mastodon.social": 380122}

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(lines=SAMPLE_LINES, every=15, counts=None, **kw):
    """An app whose requests are answered from `counts` (account key -> number, or an exception to raise)."""
    f, asked = FakeTime(), []
    counts = dict(SAMPLE_COUNTS if counts is None else counts)
    by_url = {}
    def fetch(url):
        asked.append(url)
        a = by_url[url]
        v = counts.get(a["key"])
        if isinstance(v, Exception):
            raise v
        return _answer(a["plat"], v) if isinstance(v, int) else v
    opts = {"accounts": list(lines), "every": every}
    a = App(persist=False, now=f.now, mono=f.mono, fetch=fetch, options=lambda: opts)
    for e in a.accts:
        by_url[e["url"]] = e
    a.s.update(kw)
    a.hint_until = 0
    a.reload(f.mono())
    return a, f, asked, counts, opts

def _history(a, key, vals, now=T0):
    """Fill `vals` as the counts of the days before today (oldest first)."""
    for i, v in enumerate(vals):
        record(a.s["hist"], a.s["first"], key, v, now - (len(vals) - i) * DAY)

def previews():
    a, f, _, _, _ = _app()
    _history(a, "bsky:pixelfox.bsky.social", [11020, 11102, 11180, 11290, 11420, 11515, 11600, 11702, 11850, 11990,
                                              12101, 12188, 12260])
    for _ in range(4):
        a.feed.step(f.now())
    one = a.snapshot()
    a.on_key("F11"); a.hint_until = 0
    two = a.snapshot()
    b, f, _, _, _ = _app(lines=[], every=30)
    three = b.snapshot()
    return [("1_account.png", one), ("2_list.png", two), ("3_empty.png", three)]

def _http(code, headers=None):
    return urllib.error.HTTPError("https://example.org/", code, "x", headers or {}, None)

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # input checking: allowed characters per platform, https only, quoted URLs
    e = [parse_entry(x) for x in ("bsky:@Pixel.Fox.bsky.social", "mastodon:@Gargron\x40Mastodon.Social",
                                  "github:torvalds", "reddit:r/Python", "reddit:python", " Bluesky : ab.cd ")]
    check("urls", [x["url"] for x in e],
          ["https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile?actor=pixel.fox.bsky.social",
           "https://mastodon.social/api/v1/accounts/lookup?acct=Gargron",
           "https://api.github.com/users/torvalds", "https://www.reddit.com/r/Python/about.json?raw_json=1",
           "https://www.reddit.com/r/python/about.json?raw_json=1",
           "https://public.api.bsky.app/xrpc/app.bsky.actor.getProfile?actor=ab.cd"])
    check("keys", [x["key"] for x in e], ["bsky:pixel.fox.bsky.social", "mastodon:gargron\x40mastodon.social",
                                          "github:torvalds", "reddit:python", "reddit:python", "bsky:ab.cd"])
    bad = {"youtube:@x": "NEEDS KEY", "instagram:x": "NOT SUPPORTED", "x:elon": "NOT SUPPORTED",
           "threads:a": "NOT SUPPORTED", "tiktok:a": "NOT SUPPORTED", "facebook:a": "NOT SUPPORTED",
           "myspace:a": "UNKNOWN PLATFORM", "torvalds": "USE PLATFORM:HANDLE", "github:": "USE PLATFORM:HANDLE",
           "github:-bad": "BAD USER NAME", "github:a--b/../x": "BAD USER NAME", "github:" + "a" * 40: "BAD USER NAME",
           "bsky:nodot": "BAD HANDLE", "bsky:a.b/../c": "BAD HANDLE", "bsky:a.b?x=1": "BAD HANDLE",
           "bsky:127.0.0.1": "BAD HANDLE", "mastodon:user": "BAD ADDRESS",
           "mastodon:@a@localhost": "BAD ADDRESS", "mastodon:@a\x40evil.com/x": "BAD ADDRESS",
           "mastodon:@a\x40b.com:8080": "BAD ADDRESS", "mastodon:@a b\x40c.com": "BAD ADDRESS",
           "mastodon:@a@b\x40c.com": "BAD ADDRESS", "reddit:u/spez": "SUBREDDITS ONLY",
           "reddit:r/a": "BAD SUBREDDIT", "reddit:r/a-b": "BAD SUBREDDIT", "reddit:r/" + "a" * 22: "BAD SUBREDDIT"}
    check("refused entries", {k: (parse_entry(k)["err"], parse_entry(k)["url"]) for k in bad},
          {k: (v, "") for k, v in bad.items()})
    check("account list", [x["key"] for x in accounts_of(["github:a", "", "  ", "# note", "GitHub:A", 5, "bsky:b.c"])],
          ["github:a", "bsky:b.c"])
    check("account list bounded", (len(accounts_of(["github:u%d" % i for i in range(50)])), accounts_of("github:a")),
          (MAX_ACCOUNTS, []))
    # parsing
    check("counts", [parse_count(p, _answer(p, 7)) for p in ("bsky", "mastodon", "github", "reddit")], [7, 7, 7, 7])
    for p, j in (("bsky", {}), ("github", {"message": "Not Found"}), ("reddit", {"data": None}), ("reddit", []),
                 ("mastodon", {"followers_count": "12"}), ("github", {"followers": -3}), ("bsky", {"followersCount": True}),
                 ("github", None)):
        try:
            parse_count(p, j); check("bad answer raises", (p, j), "ValueError")
        except ValueError:
            pass
    try:
        get_json("http://example.org/"); check("plain http refused", True, False)
    except ValueError:
        pass
    check("compact", [compact(n) for n in (None, 0, 999, 9999, 10000, 12345, 999949, 999950, 1234567, 12345678,
                                           123456789, 2345678901, -1500)],
          ["--", "0", "999", "9,999", "10.0K", "12.3K", "999.9K", "1.00M", "1.23M", "12.3M", "123M", "2.3B", "-1,500"])
    check("signed", [signed(n) for n in (None, 0, 5, -12, 15000)], ["--", "+0", "+5", "-12", "+15.0K"])
    # day-change maths: today's latest against the last count of the previous day that has one, and the first one
    h, first = {}, {}
    record(h, first, "k", 100, T0 - 3 * DAY)
    record(h, first, "k", 110, T0 - 2 * DAY)
    record(h, first, "k", 120, T0 - 2 * DAY + 600)
    check("no today yet", changes(h, first, "k", T0), (None, None, []))
    record(h, first, "k", 125, T0)
    check("changes", changes(h, first, "k", T0), (5, 25, [100, 120, 125]))
    record(h, first, "k", 118, T0 + 60)
    check("a loss", changes(h, first, "k", T0 + 60)[:2], (-2, 18))
    check("first day only", (record({}, {}, "n", 5, T0), changes({"n": {day_of(T0): 5}}, {"n": [day_of(T0), 5]}, "n", T0)),
          (True, (None, 0, [5])))
    for i in range(80):
        record(h, first, "k", 200 + i, T0 + i * DAY)
    check("history bounded, first kept", (len(h["k"]), first["k"][1], len(changes(h, first, "k", T0 + 79 * DAY)[2])),
          (KEEP_DAYS, 100, CHART_DAYS))
    check("saved history checked", clean_hist({"a": {"2026-12-01": 5, "bad": 3, "2026-12-02": "x"}, "b": 4, 5: {}}),
          {"a": {"2026-12-01": 5}})
    # the feed: one request per step, the account on screen first, then each one when it is due, staggered
    a, f, asked, counts, opts = _app(sel=2)
    w = a.snapshot()
    check("nothing yet", (w["mode"], w["count"], w["note"], w["handle"], w["pos"], w["n"]),
          ("card", None, "LOADING", "R/MECHANICALKEYBOARDS", 3, 5))
    for _ in range(6):
        a.feed.step(f.now()); f.go(TICK_S)
    check("on-screen first, one each, youtube never",
          [x.split("/")[2] for x in asked], ["www.reddit.com", "public.api.bsky.app", "api.github.com", "mastodon.social"])
    f.go(900 - 6 * TICK_S - 1); a.feed.step(f.now())
    check("not before 15 minutes", len(asked), 4)
    for _ in range(4):
        f.go(TICK_S); a.feed.step(f.now())
    check("then the others, github waits 30 minutes", [x.split("/")[2] for x in asked[4:]],
          ["www.reddit.com", "public.api.bsky.app", "mastodon.social"])
    asked[:] = []
    for _ in range(180):                                    # an hour
        f.go(TICK_S); a.feed.step(f.now())
    check("an hour: github twice, the others four times",
          sorted((h, [x.split("/")[2] for x in asked].count(h)) for h in set(x.split("/")[2] for x in asked)),
          [("api.github.com", 2), ("mastodon.social", 4), ("public.api.bsky.app", 4), ("www.reddit.com", 4)])
    v = a.snapshot()
    check("card", (v["count"], v["d1"], v["d0"], v["chart"], v["unit"], v["old"]),
          (1408211, None, 0, [1408211], "MEMBERS", False))
    counts["reddit:mechanicalkeyboards"] = 1408300
    f.go(DAY)
    for _ in range(50):
        a.feed.step(f.now()); f.go(TICK_S)
    v = a.snapshot()
    check("next day", (v["count"], v["d1"], v["d0"], len(v["chart"])), (1408300, 89, 89, 2))
    opts["every"] = 60; f.go(5); a.snapshot()
    check("refresh option", a.feed.every, 3600)
    opts["every"] = 7; f.go(5); a.snapshot()
    check("odd refresh option", a.feed.every, 900)
    # keys
    a.on_key("F9"); check("next", (a.s["sel"], a.feed.sel, a.snapshot()["pos"], a.snapshot()["hint"]), (3, 3, 4, True))
    a.on_key("F9"); a.on_key("F9"); check("wraps", a.s["sel"], 0)
    a.on_key("F10"); y = a.snapshot()
    check("previous: youtube refused", (y["pos"], y["note"], y["count"], y["plat"]), (5, "NEEDS KEY", None, "YOUTUBE"))
    tw = parse_entry("twitter:someone")
    check("unsupported platforms are named", (tw["plat"], tw["err"], tw["url"], parse_entry("ig:a")["plat"]),
          ("x", "NOT SUPPORTED", "", "instagram"))
    a.on_key("F11"); l = a.snapshot()
    check("list view", (l["mode"], l["sel"], [r[3] for r in l["rows"]][:3]), ("list", 4, [12345, 231870, 1408300]))
    a.on_key("F9"); a.on_key("F11"); check("list toggles back", (a.snapshot()["mode"], a.snapshot()["pos"]), ("card", 1))
    a.on_key("F7"); check("other keys change nothing", a.s["sel"], 0)
    f.go(3); check("second hint", (a.snapshot()["hint"], a.snapshot()["hint2"]), (True, True))
    f.go(3); check("hint goes", (a.snapshot()["hint"], a.snapshot()["hint2"]), (False, False))
    # accounts changed on the store page while running
    opts["accounts"] = ["github:torvalds"]; f.go(5); s1 = a.snapshot()
    check("fewer accounts", (s1["n"], s1["pos"], s1["handle"]), (1, 1, "TORVALDS"))
    opts["accounts"] = []; f.go(5)
    check("empty", a.snapshot()["mode"], "empty")
    a.on_key("F9"); a.on_key("F10"); a.on_key("F11"); a.on_key("F11")
    check("keys on empty", a.snapshot()["mode"], "empty")
    # rate limits and failures
    b, f, asked, counts, _ = _app(lines=["github:a", "github:b", "reddit:r/xx"],
                                  counts={"github:a": _http(403, {"X-RateLimit-Reset": str(int(T0 + 1200))}),
                                          "github:b": 5, "reddit:xx": _http(429, {"Retry-After": "600"})})
    b.feed.step(f.now()); r = b.snapshot()
    check("github limited", (r["count"], r["note"]), (None, "WAIT 20M"))
    for _ in range(10):
        f.go(TICK_S); b.feed.step(f.now())
    check("no github request while limited", [x.split("/")[2] for x in asked], ["api.github.com", "www.reddit.com"])
    f.go(1200); counts["github:a"] = 9; counts["reddit:xx"] = 77
    for _ in range(4):
        b.feed.step(f.now()); f.go(TICK_S)
    check("asks again later", b.snapshot()["count"], 9)
    check("waits", (limit_wait(_http(429, {"Retry-After": "30"}), T0), limit_wait(_http(403), T0),
                    limit_wait(_http(403, {"X-RateLimit-Reset": "junk"}), T0)), (60.0, 900.0, 900.0))
    c, f, asked, counts, _ = _app(lines=["bsky:gone.bsky.social", "bsky:down.example.com", "github:odd"],
                                  counts={"bsky:gone.bsky.social": _http(404), "bsky:down.example.com": OSError("x"),
                                          "github:odd": {"followers": None}})
    for _ in range(3):
        c.feed.step(f.now()); f.go(1)
    notes = []
    for _ in range(3):
        notes.append(c.snapshot()["note"]); c.on_key("F9")
    check("failures", notes, ["NOT FOUND", "OSError", "ValueError"])
    f.go(RETRY_S - 10); n0 = len(asked); c.feed.step(f.now())
    check("a failed one rests", len(asked), n0)
    counts["bsky:down.example.com"] = 3
    f.go(20); c.feed.step(f.now()); c.on_key("F9"); c.hint_until = 0
    check("recovers", c.snapshot()["count"], 3)
    counts["bsky:down.example.com"] = _http(500)
    f.go(901); c.feed.step(f.now()); c.feed.step(f.now()); o = c.snapshot()
    check("old count stays with a note", (o["count"], o["note"]), (3, "HTTP 500"))
    f.go(3 * 900); check("and turns old", c.snapshot()["old"], True)
    for sn in [x[1] for x in previews()] + [w, v, y, l, s1, r, o, dict(o, hint=True), dict(l, hint=True),
                                           dict(v, count=1234567890, d1=-123456, d0=98765432),
                                           dict(v, handle="@A-VERY-LONG-HANDLE-NAME.EXAMPLE.SOCIAL", count=7, d1=0)]:
        render(sn)
    for note in ("NEEDS KEY", "NOT SUPPORTED", "BAD ADDRESS", "WAIT 12M", "ConnectionRefusedError", "RATE"):
        render(dict(y, note=note))
    print("followers sim:", "ok" if ok else "FAILED")
    return ok
