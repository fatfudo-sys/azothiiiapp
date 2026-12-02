"""ROG AZOTH II new post alerts -- the latest post of each creator you follow, and an alert when one posts.

One creator at a time: the platform, the name, how long ago they posted and the post's title or text. A post that
came after the one you last saw carries a NEW badge; when a creator posts while the app runs, an alert card fills
the screen with a short beep (any INS key closes it, and it closes by itself after a minute and a half).
The creators are set on the store page ("platform:handle", one per line): YouTube, Bluesky, Mastodon and Reddit
work without a key. Instagram, X, Facebook, TikTok and Threads need a login or a paid key and are not supported.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS or INS+RIGHT next creator   INS+LEFT previous   INS+ENTER mark all as seen   INS+ESC quit
  Spare keys: F9 next   F10 previous   F11 mark all as seen   F12 quit
Data: YouTube channel RSS feeds (www.youtube.com/feeds/videos.xml), public.api.bsky.app, the creator's own Mastodon
server and www.reddit.com listings, one request at a time, each creator every 5, 10 or 30 minutes.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar, html, re, unicodedata, urllib.error, urllib.parse, xml.etree.ElementTree
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
OPTIONS = {"creators": [], "every": 10}
EVERY_CHOICES = (5, 10, 30)                     # minutes, as offered on the store page
MAX_CREATORS = 20
TICK_S, RETRY_S, LIMIT_S, GONE_S = 15, 300, 900, 6 * 3600
ALERT_S, HINT_S = 90, 6
UA = "azoth-kolposts/1.0 (keyboard screen widget; stdlib urllib)"
ACCENT = SYS_PINK
PLATFORMS = {"youtube": ("YOUTUBE", SYS_RED), "bsky": ("BLUESKY", SYS_BLUE), "mastodon": ("MASTODON", SYS_INDIGO),
             "reddit": ("REDDIT", SYS_ORANGE)}
ALIASES = {"youtube": "youtube", "yt": "youtube", "bluesky": "bsky", "bsky": "bsky", "mastodon": "mastodon",
           "masto": "mastodon", "reddit": "reddit"}
LOGIN_ONLY = ("instagram", "ig", "x", "twitter", "facebook", "fb", "tiktok", "threads")
LOGIN_NAMES = {"ig": "instagram", "twitter": "x", "fb": "facebook"}

HOST_RX = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$")
YT_ID_RX = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
YT_HANDLE_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,29}$")
SUB_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_]{1,20}$")
RUSER_RX = re.compile(r"^[A-Za-z0-9_-]{3,20}$")
MASTO_USER_RX = re.compile(r"^[A-Za-z0-9_](?:[A-Za-z0-9_.-]{0,62}[A-Za-z0-9_])?$")
q = lambda s: urllib.parse.quote(s, safe="")

def parse_entry(line):
    """'platform:handle' -> dict(key, plat, kind, a, b, shown, err). `err` is set when the entry cannot be used (the
    screen shows why). Handles are checked character by character before any URL is built from them."""
    raw = line.strip() if isinstance(line, str) else ""
    plat, sep, handle = raw.partition(":")
    plat, handle = plat.strip().lower(), handle.strip()
    out = dict(key=raw.lower()[:120], plat=ALIASES.get(plat, "?"), kind="", a="", b="",
               shown=handle.upper().replace("@", "")[:60], err="")
    if not sep or not plat or not handle:
        return dict(out, shown=raw.upper().replace("@", "")[:60], err="USE PLATFORM:HANDLE")
    if plat in LOGIN_ONLY:
        return dict(out, plat=LOGIN_NAMES.get(plat, plat), err="NOT SUPPORTED")
    p = out["plat"]
    if p == "youtube":
        if YT_ID_RX.match(handle):
            return dict(out, key="youtube:" + handle, kind="id", a=handle, shown=handle.upper())
        h = handle[1:] if handle.startswith("@") else ""
        if YT_HANDLE_RX.match(h):
            return dict(out, key="youtube:@" + h.lower(), kind="handle", a=h, shown=h.upper())
        return dict(out, err="BAD CHANNEL")
    if p == "bsky":
        h = handle.lstrip("@").lower()
        if not HOST_RX.match(h):
            return dict(out, err="BAD HANDLE")
        return dict(out, key="bsky:" + h, kind="actor", a=h, shown=h.upper())
    if p == "mastodon":
        parts = handle.lstrip("@").split("@")
        if len(parts) != 2 or not MASTO_USER_RX.match(parts[0]) or not HOST_RX.match(parts[1].lower()):
            return dict(out, err="BAD ADDRESS")
        user, host = parts[0], parts[1].lower()
        return dict(out, key="mastodon:%s@%s" % (user.lower(), host), kind="acct", a=user, b=host,
                    shown="%s / %s" % (user.upper(), host.upper()))
    if p == "reddit":
        h = handle.strip("/")
        low = h.lower()
        for pre, kind, rx in (("u/", "user", RUSER_RX), ("user/", "user", RUSER_RX), ("r/", "sub", SUB_RX)):
            if low.startswith(pre):
                name = h[len(pre):]
                if not rx.match(name):
                    return dict(out, err="BAD NAME")
                tag = "U/" if kind == "user" else "R/"
                return dict(out, key="reddit:%s%s" % (tag.lower(), name.lower()), kind=kind, a=name, shown=tag + name.upper())
        return dict(out, err="USE U/NAME OR R/NAME")
    return dict(out, err="UNKNOWN PLATFORM")

def creators_of(lines):
    """The store page's lines -> entries (blank lines, comments and repeats left out), at most MAX_CREATORS."""
    out, keys = [], set()
    for ln in lines if isinstance(lines, list) else []:
        if not isinstance(ln, str) or not ln.strip() or ln.strip().startswith("#"):
            continue
        e = parse_entry(ln)
        if e["key"] not in keys:
            keys.add(e["key"]); out.append(e)
    return out[:MAX_CREATORS]

# ---------------------------------------------------------------- text
SWAP = {chr(0x2013): "-", chr(0x2014): "-", chr(0x2018): "'", chr(0x2019): "'", chr(0x201C): "'", chr(0x201D): "'",
        '"': "'", chr(0xA0): " ", chr(0x2026): "...", ";": ",", "[": "(", "]": ")", "|": "/", "@": "",
        chr(0xA3): "GBP ", chr(0x20AC): "EUR ", "*": "", "~": "-", "{": "(", "}": ")"}
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")
URL_RX = re.compile(r"https?://\S+|www\.\S+")

def clean(s, limit=300):
    """Any text -> upper case in the characters this screen can draw: links removed, accents folded, the rest dropped."""
    if not isinstance(s, str):
        return ""
    s = URL_RX.sub(" ", s[:limit * 3])
    s = unicodedata.normalize("NFKD", "".join(SWAP.get(ch, ch) for ch in s)).upper()
    return " ".join("".join(ch if ch in DRAWABLE else " " if ch.isspace() else "" for ch in s).split())[:limit]

def strip_html(s):
    """Mastodon's HTML content -> plain text: line breaks and paragraphs become spaces, entities are decoded."""
    if not isinstance(s, str):
        return ""
    s = re.sub(r"(?i)<br\s*/?>|</p>", " ", s)
    s = re.sub(r"(?s)<[^>]*>", "", s)
    return html.unescape(s)

def iso_ts(s):
    """'2026-12-02T07:48:10.123Z' / '...+08:00' -> seconds since 1970; None when it is not such a text."""
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)(?:\.\d+)?(Z|[+-]\d\d:?\d\d)?$", str(s).strip())
    if not m:
        return None
    try:
        t = calendar.timegm(tuple(int(x) for x in m.groups()[:6]) + (0, 0, 0))
    except (ValueError, OverflowError):
        return None
    z = m.group(7) or "Z"
    if z != "Z":
        sign = -1 if z[0] == "+" else 1
        t += sign * (int(z[1:3]) * 3600 + int(z[-2:]) * 60)
    return float(t)

# ---------------------------------------------------------------- the sources
def urls(e, known=""):
    """The URL to ask for an entry's posts, or (None, the URL that finds its id) when an id is needed first."""
    if e["plat"] == "youtube":
        cid = e["a"] if e["kind"] == "id" else known
        if not cid:
            return None, "https://www.youtube.com/@" + q(e["a"])
        return "https://www.youtube.com/feeds/videos.xml?channel_id=" + q(cid), None
    if e["plat"] == "bsky":
        return ("https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?actor=%s&limit=5&filter=posts_no_replies"
                % q(e["a"])), None
    if e["plat"] == "mastodon":
        if not known:
            return None, "https://%s/api/v1/accounts/lookup?acct=%s" % (e["b"], q(e["a"]))
        return ("https://%s/api/v1/accounts/%s/statuses?limit=5&exclude_replies=true&exclude_reblogs=true"
                % (e["b"], q(known))), None
    if e["kind"] == "user":
        return "https://www.reddit.com/user/%s/submitted.json?limit=5&raw_json=1" % q(e["a"]), None
    return "https://www.reddit.com/r/%s/new.json?limit=5&raw_json=1" % q(e["a"]), None

class NoChannel(Exception):
    """A YouTube @handle whose page did not name a channel id."""

def find_channel_id(page):
    """The channel id in a YouTube channel page (the canonical link first: other ids appear on the page too)."""
    text = page.decode("utf-8", "replace") if isinstance(page, bytes) else str(page)
    for rx in (r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[A-Za-z0-9_-]{22})"',
               r'"externalId":"(UC[A-Za-z0-9_-]{22})"',
               r'<meta itemprop="(?:channelId|identifier)" content="(UC[A-Za-z0-9_-]{22})"',
               r'"browseId":"(UC[A-Za-z0-9_-]{22})"'):
        m = re.search(rx, text)
        if m:
            return m.group(1)
    raise NoChannel("no channel id")

def masto_id(j):
    v = j.get("id") if isinstance(j, dict) else None
    if not (isinstance(v, str) and v.isdigit() and len(v) < 30):
        raise ValueError("no account id")
    return v

def post(pid, ts, text, who):
    return dict(id=str(pid)[:200], ts=ts, text=clean(text) or "(NO TEXT)", who=clean(who, 60))

def parse_youtube(data):
    """A channel's Atom feed -> its newest video, or None when it has none."""
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    root = xml.etree.ElementTree.fromstring(data)
    who = root.findtext("a:author/a:name", "", ns) or root.findtext("a:title", "", ns)
    best = None
    for en in root.findall("a:entry", ns):
        vid = en.findtext("yt:videoId", "", ns) or en.findtext("a:id", "", ns)
        ts = iso_ts(en.findtext("a:published", "", ns))
        if vid and ts is not None and (best is None or ts > best["ts"]):
            best = post(vid, ts, en.findtext("a:title", "", ns), en.findtext("a:author/a:name", "", ns) or who)
    if best is None and root.tag != "{http://www.w3.org/2005/Atom}feed":
        raise ValueError("not a feed")
    return best

def parse_bsky(j):
    """getAuthorFeed -> the newest own post (reposts and pinned posts are skipped), or None."""
    if not isinstance(j, dict) or not isinstance(j.get("feed"), list):
        raise ValueError("not a feed")
    best = None
    for it in j["feed"]:
        p = it.get("post") if isinstance(it, dict) else None
        if not isinstance(p, dict) or it.get("reason"):
            continue
        rec = p.get("record") if isinstance(p.get("record"), dict) else {}
        ts = iso_ts(rec.get("createdAt")) or iso_ts(p.get("indexedAt"))
        au = p.get("author") if isinstance(p.get("author"), dict) else {}
        if p.get("uri") and ts is not None and (best is None or ts > best["ts"]):
            best = post(p["uri"], ts, rec.get("text"), au.get("displayName") or au.get("handle"))
    return best

def parse_mastodon(j):
    """An account's statuses -> the newest one that is not a boost, or None."""
    if not isinstance(j, list):
        raise ValueError("not a status list")
    best = None
    for st in j:
        if not isinstance(st, dict) or st.get("reblog"):
            continue
        ts = iso_ts(st.get("created_at"))
        acc = st.get("account") if isinstance(st.get("account"), dict) else {}
        text = strip_html(st.get("content"))
        if st.get("spoiler_text"):
            text = "CW: " + str(st["spoiler_text"])
        if not clean(text) and st.get("media_attachments"):
            text = "(MEDIA)"
        if st.get("id") and ts is not None and (best is None or ts > best["ts"]):
            best = post(st["id"], ts, text, acc.get("display_name") or acc.get("username"))
    return best

def parse_reddit(j, sub=False):
    """A listing -> the newest post (pinned ones skipped in a subreddit), or None."""
    d = j.get("data") if isinstance(j, dict) else None
    kids = d.get("children") if isinstance(d, dict) else None
    if not isinstance(kids, list):
        raise ValueError("not a listing")
    best = None
    for k in kids:
        d = k.get("data") if isinstance(k, dict) else None
        if not isinstance(d, dict) or (sub and d.get("stickied")):
            continue
        ts = d.get("created_utc")
        if isinstance(ts, (int, float)) and not isinstance(ts, bool) and d.get("name") and \
                (best is None or ts > best["ts"]):
            who = ("R/" + str(d.get("subreddit") or "")) if not sub else ("U/" + str(d.get("author") or ""))
            best = post(d["name"], float(ts), d.get("title"), who)
    return best

def get_bytes(url, timeout=15, limit=600_000):
    """GET over https only, with a User-Agent that says what is asking (Reddit wants one)."""
    if not url.startswith("https://"):
        raise ValueError("https only")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response too large")
    return data

def fetch_latest(e, known, get=get_bytes):
    """(newest post or None, the resolved id to remember). At most two requests (the id lookup, then the posts)."""
    url, find = urls(e, known)
    if find:
        if e["plat"] == "youtube":
            known = find_channel_id(get(find, limit=3_000_000))
        else:
            known = masto_id(json.loads(get(find).decode("utf-8")))
        url, _ = urls(e, known)
    data = get(url)
    if e["plat"] == "youtube":
        return parse_youtube(data), known
    j = json.loads(data.decode("utf-8"))
    if e["plat"] == "bsky":
        return parse_bsky(j), known
    if e["plat"] == "mastodon":
        return parse_mastodon(j), known
    return parse_reddit(j, e["kind"] == "sub"), known

def limit_wait(e, now):
    """Seconds to stay away from a site after a 403/429: what it asks for, between one minute and one hour."""
    try:
        h = e.headers or {}
        wait = float(h.get("Retry-After") or 0) or float(h.get("X-RateLimit-Reset") or 0) - now
    except (TypeError, ValueError, AttributeError):
        wait = 0
    return min(3600.0, max(60.0, wait)) if wait > 0 else float(LIMIT_S)

def site(e):
    return {"youtube": "www.youtube.com", "bsky": "public.api.bsky.app", "reddit": "www.reddit.com"}.get(e["plat"], e["b"])

class Feed:
    """Reads the creators one at a time, each when it is due, the one on screen first."""
    def __init__(self, get=None):
        self.get_url = get or get_bytes
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.ents, self.every, self.sel = [], 600, 0
        self.data, self.tried, self.gone, self.err, self.limited, self.ids = {}, {}, {}, {}, {}, {}
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
    def setup(self, ents, every, sel):
        with self.lock:
            self.ents, self.every, self.sel = list(ents), every, sel
    def target(self, now):
        def due(e):
            k = e["key"]
            if e["err"] or now < self.limited.get(site(e), 0):
                return False
            if now - self.tried.get(k, -1e9) < RETRY_S or now - self.gone.get(k, -1e9) < GONE_S:
                return False
            return k not in self.data or now - self.data[k][1] >= self.every
        todo = [e for e in self.ents if due(e)]
        if not todo:
            return None
        shown = self.ents[self.sel % len(self.ents)]
        if shown in todo and shown["key"] not in self.data:
            return shown
        return min(todo, key=lambda e: self.data[e["key"]][1] if e["key"] in self.data else 0.0)
    def step(self, now):
        """One creator's turn (one request, two when an id must be found first). Returns the entry or None."""
        with self.lock:
            e = self.target(now)
            known = self.ids.get(e["key"], "") if e else ""
        if e is None:
            return None
        k = e["key"]
        try:
            p, rid = fetch_latest(e, known, self.get_url)
            with self.lock:
                self.data[k] = (p, now)
                if rid:
                    self.ids[k] = rid
                self.err.pop(k, None); self.gone.pop(k, None)
        except urllib.error.HTTPError as x:
            with self.lock:
                if x.code in (403, 429):
                    self.limited[site(e)] = now + limit_wait(x, now)
                    self.err[k] = "RATE"
                elif x.code in (404, 410):
                    self.gone[k], self.err[k] = now, "NOT FOUND"
                    self.ids.pop(k, None)
                else:
                    self.tried[k], self.err[k] = now, "HTTP %d" % x.code
        except NoChannel:
            with self.lock:
                self.gone[k], self.err[k] = now, "USE CHANNEL ID"
        except Exception as x:
            with self.lock:
                self.tried[k], self.err[k] = now, type(x).__name__
        return e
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
            return dict(data=dict(self.data), err=dict(self.err), limited=dict(self.limited), ids=dict(self.ids))

def ago(secs):
    """How long ago, in the shortest form: JUST NOW, 12M AGO, 3H AGO, 2D AGO."""
    secs = max(0, int(secs))
    if secs < 60: return "JUST NOW"
    if secs < 3600: return "%dM AGO" % (secs // 60)
    if secs < 86400: return "%dH AGO" % (secs // 3600)
    if secs < 365 * 86400: return "%dD AGO" % (secs // 86400)
    return "%dY AGO" % (secs // (365 * 86400))

def good_post(p):
    return isinstance(p, dict) and isinstance(p.get("id"), str) and isinstance(p.get("ts"), (int, float)) and \
        isinstance(p.get("text"), str) and isinstance(p.get("who"), str)

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, get=None, options=None, sound=beep):
        self.persist, self.now, self.mono, self.sound = persist, now, mono, sound
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        d = {"seen": {}, "latest": {}, "ids": {}, "sel": 0}
        self.s = load_settings(d) if persist else d
        self.s["seen"] = {k: v for k, v in self.s["seen"].items() if isinstance(v, list) and len(v) == 2
                          and isinstance(v[0], str) and isinstance(v[1], (int, float))}
        self.s["latest"] = {k: v for k, v in self.s["latest"].items() if good_post(v)}
        self.s["ids"] = {k: v for k, v in self.s["ids"].items() if isinstance(v, str) and len(v) < 40}
        self.feed = Feed(get)
        self.feed.ids = dict(self.s["ids"])
        self.ents, self.every, self.opt_at, self.at = [], 600, -1e9, {}
        self.alert, self.alert_until = [], 0.0
        self.reload(mono())
        self.hint_until = mono() + 8
    def reload(self, m):
        """Read the store page's settings (every few seconds, so a change applies while the app runs)."""
        self.opt_at = m
        o = self.options()
        self.ents = creators_of(o.get("creators"))
        ev = o.get("every")
        self.every = 60 * (int(ev) if isinstance(ev, (int, float)) and int(ev) in EVERY_CHOICES else OPTIONS["every"])
        if not 0 <= self.s["sel"] < max(1, len(self.ents)):
            self.s["sel"] = 0
        self.feed.setup(self.ents, self.every, self.s["sel"])
    def start(self):
        self.feed.start()
    def stop(self): pass
    def save(self):
        if self.persist:
            save_settings(self.s)
    def is_new(self, k):
        p, seen = self.s["latest"].get(k), self.s["seen"].get(k)
        return bool(p and seen and p["id"] != seen[0] and p["ts"] >= seen[1])
    def take(self, k, p):
        """A creator's newest post from the feed: remember it; note it as NEW (and alert) when it came after the one
        last seen. The first post ever seen of a creator is the base line, not news."""
        old = self.s["latest"].get(k)
        if p is None or (old and old["id"] == p["id"] and old["text"] == p["text"]):
            return False
        self.s["latest"][k] = p
        seen = self.s["seen"].get(k)
        if seen is None or p["ts"] < seen[1]:                  # first sight, or the newer one was deleted
            self.s["seen"][k] = [p["id"], p["ts"]]
        elif p["id"] != seen[0] and (old is None or old["id"] != p["id"]):
            if k in self.alert:
                self.alert.remove(k)
            self.alert.insert(0, k)
            del self.alert[5:]
            self.alert_until = self.mono() + ALERT_S
            self.sound((988, 80), (1319, 160))
        return True
    def mark(self, k):
        p = self.s["latest"].get(k)
        if p:
            self.s["seen"][k] = [p["id"], p["ts"]]
    def on_key(self, key):
        m = self.mono()
        self.hint_until = m + HINT_S
        if self.alert and m < self.alert_until:                # any INS key closes the alert, on its creator
            keys = [e["key"] for e in self.ents]
            if self.alert[0] in keys:
                self.s["sel"] = keys.index(self.alert[0])
                self.feed.setup(self.ents, self.every, self.s["sel"])
            self.alert = []
            self.save()
            return
        n = len(self.ents)
        if key in ("F9", "F10") and n:
            self.mark(self.ents[self.s["sel"] % n]["key"])     # looked at: no longer NEW
            self.s["sel"] = (self.s["sel"] + (1 if key == "F9" else -1)) % n
            self.feed.setup(self.ents, self.every, self.s["sel"])
            self.feed.wake.set()
        elif key == "F11":
            for e in self.ents:
                self.mark(e["key"])
        else:
            return
        self.save()
    def view(self, st, now, mono):
        """The snapshot for the given feed state (kept separate so previews and checks can call it)."""
        if mono - self.opt_at >= 5:
            self.reload(mono)
        changed = False
        for e in self.ents:
            got = st["data"].get(e["key"])
            if got and self.at.get(e["key"]) != got[1]:
                self.at[e["key"]] = got[1]
                changed = self.take(e["key"], got[0]) or changed
        if st["ids"] != self.s["ids"]:
            self.s["ids"] = dict(st["ids"]); changed = True
        if changed:
            self.save()
        hint = mono < self.hint_until
        base = dict(hint=hint, hint2=hint and self.hint_until - mono < HINT_S / 2.0, n=len(self.ents),
                    fresh=sum(1 for e in self.ents if self.is_new(e["key"])))
        if not self.ents:
            return dict(base, mode="empty")
        keys = [e["key"] for e in self.ents]
        self.alert = [k for k in self.alert if k in keys]
        if self.alert and mono < self.alert_until:
            k = self.alert[0]
            e, p = self.ents[keys.index(k)], self.s["latest"][k]
            return dict(base, mode="alert", plat=PLATFORMS[e["plat"]][0], color=PLATFORMS[e["plat"]][1],
                        who=p["who"] or e["shown"], text=p["text"], more=len(self.alert) - 1)
        self.alert = []
        sel = self.s["sel"] % len(self.ents)
        e = self.ents[sel]
        k = e["key"]
        name, col = PLATFORMS.get(e["plat"], (e["plat"].upper()[:10] if e["plat"] != "?" else "?", LABEL2))
        c = dict(base, mode="card", pos=sel + 1, plat=name, color=col, handle=e["shown"], note="", old=False,
                 who="", age="", text="", new=False)
        if e["err"]:
            return dict(c, note=e["err"])
        got, p = st["data"].get(k), self.s["latest"].get(k)
        err = st["err"].get(k, "")
        if p:
            c.update(who=p["who"] or e["shown"], age=ago(now // 60 * 60 - p["ts"] // 60 * 60), text=p["text"],
                     new=self.is_new(k), old=(not got and bool(err)) or bool(got and now - got[1] > 3 * self.every))
            if err and err != "RATE":
                c["note"] = err
            return c
        left = st["limited"].get(site(e), 0) - now
        if got:
            return dict(c, note="NO POSTS YET")
        return dict(c, note="WAIT %dM" % -(-left // 60) if left > 0 else err or "LOADING")
    def snapshot(self):
        return self.view(self.feed.get(), self.now(), self.mono())

# ---------------------------------------------------------------- drawing
TYPE = (11, 10, 9, 8, 7)
BOX_TOP, BOX_H, BOX_W = 26, 47, R - L + 1

def wrap_px(text, width, size, weight=0.15, cut=False):
    """Words wrapped into lines of at most `width` pixels. A word wider than a line: None, or cut in pieces if `cut`."""
    lines, cur = [], ""
    for word in text.split():
        while smooth_width(word, size, weight) > width:
            if not cut:
                return None
            n = len(word) - 1
            while n > 1 and smooth_width(word[:n], size, weight) > width:
                n -= 1
            if cur:
                lines.append(cur); cur = ""
            lines.append(word[:n]); word = word[n:]
        if cur and smooth_width(cur + " " + word, size, weight) > width:
            lines.append(cur); cur = word
        else:
            cur = cur + " " + word if cur else word
    return lines + [cur] if cur else lines

def pitch_of(size):
    return size + max(2, int(size * 0.3 + 0.5))

def fit_block(text, width, height, sizes, weight=0.15):
    """(size, lines): the largest size at which the wrapped text fits the box, else the smallest size cut with '...'."""
    for size in sizes:
        lines = wrap_px(text, width, size, weight)
        if lines is not None and len(lines) * pitch_of(size) - (pitch_of(size) - size) <= height:
            return size, lines
    size = sizes[-1]
    lines = wrap_px(text, width, size, weight, cut=True) or [""]
    rows = max(1, (height + pitch_of(size) - size) // pitch_of(size))
    if len(lines) > rows:
        lines = lines[:rows]
        last = lines[-1]
        while last and smooth_width(last + "...", size, weight) > width:
            last = last[:-1]
        lines[-1] = last.rstrip(" ,.:-") + "..."
    return size, lines

def clip(s, width, size, weight=0.15):
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s

def fitted(cv, s, x, y, width, sizes, color, weight=0.15):
    size = fit_size(s, width, sizes, weight)
    draw_smooth(cv, clip(s, width, size, weight), x, y + sizes[0] - size, size, color, weight)

def err_words(err):
    """'URLError' -> 'URL ERROR'; a long name loses its 'Error' ('ConnectionRefusedError' -> 'CONNECTION REFUSED')."""
    if len(err) > 14 and err.endswith("Error"):
        err = err[:-5]
    return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                   for i, c in enumerate(err)).upper()

def hint_text(second):
    if second:
        return "%s ALL SEEN" % ins_label("F11", INS_KEYS)
    return "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

NOTE_HELP = {"NOT SUPPORTED": "LOGIN OR PAID KEY", "USE CHANNEL ID": "YOUTUBE:UC... WORKS", "NOT FOUND": "CHECK THE NAME",
             "BAD ADDRESS": "USER AND SERVER", "LOADING": "", "NO POSTS YET": "", "RATE": "TOO MANY REQUESTS"}
INPUT_ERRORS = ("USE PLATFORM:HANDLE", "BAD CHANNEL", "BAD HANDLE", "BAD NAME", "USE U/NAME OR R/NAME",
                "UNKNOWN PLATFORM")

def render(s):
    cv = Canvas()
    if s["mode"] == "empty":
        header(cv, "NEW POSTS", ACCENT)
        for i, ln in enumerate(("ADD ACCOUNTS", "ON THE STORE PAGE")):
            csmooth(cv, ln, 16 + i * 13, 9, LABEL, 0.16)
        for i, ln in enumerate(("YOUTUBE:UC...", "BSKY:NAME.BSKY.SOCIAL", "REDDIT:U/NAME  R/NAME")):
            csmooth(cv, ln, 44 + i * 10, 7, LABEL2)
        footer(cv, "MASTODON TOO", GRAY2)
        return cv
    if s["mode"] == "alert":
        col = s["color"]
        cv.rrect(X0, 0, X1 - X0 + 1, H, 8, col)
        csmooth(cv, "NEW POST", 5, 8, BLACK, 0.19)
        size = fit_size(s["who"], R - L - 3, (12, 11, 10, 9, 8), 0.18)
        csmooth(cv, clip(s["who"], R - L - 3, size, 0.18), 17 + 12 - size, size, BLACK, 0.18)
        tsize, lines = fit_block(s["text"], R - L - 3, 38, (9, 8, 7), 0.16)
        y, pitch = 34, pitch_of(tsize)
        for ln in lines:
            csmooth(cv, ln, y, tsize, BLACK, 0.16)
            y += pitch
        csmooth(cv, ("+%d MORE  " % s["more"] if s["more"] else "") + "INS CLOSES", 76, 7, BLACK, 0.17)
        return cv
    col = s["color"]
    header(cv, s["plat"], col, "OLD" if s["old"] else "%d/%d" % (s["pos"], s["n"]), SYS_ORANGE if s["old"] else LABEL2)
    if s["new"]:
        x = L + smooth_width(s["plat"], 8, 0.17) + 5
        cv.rrect(x, 1, smooth_width("NEW", 7) + 8, 11, 5.5, SYS_RED)
        draw_smooth(cv, "NEW", x + 4, 3, 7, BLACK, 0.16)
    if not s["text"]:
        fitted(cv, s["handle"], L, 13, R - L + 1, (9, 8, 7), LABEL2)
        note = s["note"]
        good = note in ("LOADING", "NO POSTS YET") or note.startswith("WAIT")
        size = fit_size(err_words(note), R - L + 1, (14, 12, 10, 9, 8, 7), 0.17)
        csmooth(cv, clip(err_words(note), R - L + 1, size, 0.17), 34, size, LABEL2 if good else SYS_ORANGE, 0.17)
        sub = NOTE_HELP.get(note, "TOO MANY REQUESTS" if note.startswith("WAIT") else
                            "CHECK THE STORE PAGE" if note in INPUT_ERRORS else "RETRYING")
        if sub:
            csmooth(cv, clip(sub, R - L + 1, 7), 54, 7, GRAY1)
        footer(cv, hint_text(s["hint2"]) if s["hint"] else "%d NEW POSTS" % s["fresh"] if s["fresh"] else "",
               GRAY1 if s["hint"] else ACCENT)
        return cv
    aw = smooth_width(s["age"], 7)
    fitted(cv, s["who"], L, 13, R - L + 1 - aw - 5, (9, 8, 7), LABEL, 0.16)
    rsmooth(cv, s["age"], R, 15, 7, SYS_ORANGE if s["new"] else LABEL2)
    size, lines = fit_block(s["text"], BOX_W, BOX_H, TYPE, 0.15)
    pitch = pitch_of(size)
    y = BOX_TOP + (BOX_H - (len(lines) * pitch - (pitch - size))) // 2 if len(lines) < 3 else BOX_TOP
    for ln in lines:
        draw_smooth(cv, ln, L, y, size, LABEL2 if not s["new"] else LABEL, 0.15)
        y += pitch
    if s["hint"]:
        footer(cv, hint_text(s["hint2"]))
    elif s["note"]:
        footer(cv, clip(err_words(s["note"]), R - L + 1, 7), SYS_ORANGE)
    elif s["fresh"]:
        footer(cv, "%d NEW POST%s" % (s["fresh"], "" if s["fresh"] == 1 else "S"), ACCENT)
    return cv

# ---------------------------------------------------------------- samples and checks
T0 = 1796198400.0                              # 2026-12-02 08:00 UTC

def _iso(secs):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(T0 + secs)) + ".000Z"

def _yt(videos, who="Pixel Lab"):
    """A channel feed in YouTube's Atom shape: videos = [(video id, title, seconds from T0)]."""
    ents = "".join('<entry><id>yt:video:%s</id><yt:videoId>%s</yt:videoId><title>%s</title>'
                   '<author><name>%s</name></author><published>%s</published></entry>'
                   % (v, v, html.escape(t), who, time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(T0 + s)))
                   for v, t, s in videos)
    return ('<?xml version="1.0" encoding="UTF-8"?><feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" '
            'xmlns="http://www.w3.org/2005/Atom"><title>%s</title><author><name>%s</name></author>%s</feed>'
            % (who, who, ents)).encode()

def _bsky(posts, who="Pixel Fox"):
    """posts = [(rkey, text, seconds from T0, reason or None)]."""
    return {"feed": [dict({"post": {"uri": "at://did:plc:abc/app.bsky.feed.post/" + r, "cid": "c",
                                    "author": {"did": "did:plc:abc", "handle": "pixelfox.bsky.social", "displayName": who},
                                    "record": {"$type": "app.bsky.feed.post", "text": t, "createdAt": _iso(s)},
                                    "indexedAt": _iso(s)}}, **({"reason": {"$type": rs}} if rs else {}))
                      for r, t, s, rs in posts], "cursor": "x"}

def _masto(statuses, who="Eugen"):
    """statuses = [(id, html, seconds from T0, boosted?)]."""
    return [{"id": i, "created_at": _iso(s), "content": c, "spoiler_text": "", "media_attachments": [],
             "reblog": {"id": "1"} if b else None, "account": {"id": "13179", "username": "Gargron", "display_name": who}}
            for i, c, s, b in statuses]

def _reddit(posts, sub="MechanicalKeyboards"):
    """posts = [(name, title, seconds from T0, author, stickied)]."""
    return {"kind": "Listing", "data": {"after": None, "children": [
        {"kind": "t3", "data": {"name": n, "id": n[3:], "title": t, "created_utc": T0 + s, "author": a,
                                "subreddit": sub, "stickied": st}} for n, t, s, a, st in posts]}}

YT_ID = "UC_x5XG1OV2P6uZZ5FSM9Ttw"
SAMPLE_LINES = ["youtube:@PixelLab", "bsky:pixelfox.bsky.social", "mastodon:@Gargron\x40mastodon.social",
                "reddit:r/MechanicalKeyboards", "instagram:someone"]

def _web(over=None):
    """A stand-in for the network: URL -> bytes (or an exception to raise), and the list of URLs asked."""
    pages = {
        "https://www.youtube.com/@PixelLab": ('<html><link rel="canonical" href="https://www.youtube.com/channel/%s">'
                                              '"channelId":"UCzzzzzzzzzzzzzzzzzzzzzz"</html>' % YT_ID).encode(),
        "https://www.youtube.com/feeds/videos.xml?channel_id=" + YT_ID:
            _yt([("vid002", "I built a split keyboard from scratch (it took 3 months)", -12 * 60),
                 ("vid001", "Lubing switches: what actually matters", -3 * 86400)]),
        urls(parse_entry("bsky:pixelfox.bsky.social"))[0]:
            json.dumps(_bsky([("p9", "Pinned: welcome!", -40 * 86400, "app.bsky.feed.defs#reasonPin"),
                              ("p3", "New keycaps arrived \U0001F389 the purple is even better in person", -3 * 3600, None),
                              ("p1", "old", -5 * 86400, None)])).encode(),
        "https://mastodon.social/api/v1/accounts/lookup?acct=Gargron": b'{"id": "13179", "username": "Gargron"}',
        urls(parse_entry("mastodon:@Gargron\x40mastodon.social"), "13179")[0]:
            json.dumps(_masto([("1135", "<p>Boosted</p>", -60, True),
                               ("1134", "<p>We just shipped 4.5 &amp; it is <a href=\"https://x\">great</a>.</p>"
                                        "<p>Thanks all!</p>", -2 * 86400, False)])).encode(),
        urls(parse_entry("reddit:r/MechanicalKeyboards"))[0]:
            json.dumps(_reddit([("t3_aaa", "Weekly help thread", -90 * 86400, "AutoModerator", True),
                                ("t3_bbb", "My first build: 65% with brass plate", -25 * 60, "keebfan", False)])).encode(),
    }
    pages.update(over or {})
    asked = []
    def get(url, timeout=15, limit=600_000):
        asked.append(url)
        v = pages.get(url)
        if v is None:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        if isinstance(v, Exception):
            raise v
        return v
    return get, asked, pages

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(lines=SAMPLE_LINES, every=10, over=None, **kw):
    f, beeps = FakeTime(), []
    get, asked, pages = _web(over)
    opts = {"creators": list(lines), "every": every}
    a = App(persist=False, now=f.now, mono=f.mono, get=get, options=lambda: opts, sound=lambda *t: beeps.append(t))
    a.s.update(kw)
    a.hint_until = 0
    a.reload(f.mono())
    return a, f, asked, pages, opts, beeps

def _steps(a, f, n, gap=TICK_S):
    for _ in range(n):
        a.feed.step(f.now()); f.go(gap)
        a.snapshot()

def previews():
    a, f, _, pages, _, _ = _app(seen={"youtube:@pixellab": ["vid001", T0 - 3 * 86400]})
    _steps(a, f, 4, 1)
    a.alert = []                                     # the alert card is the second screenshot
    one = a.snapshot()
    b, f, _, pages, _, _ = _app(lines=SAMPLE_LINES[1:2])
    _steps(b, f, 1, 1)
    pages[urls(parse_entry("bsky:pixelfox.bsky.social"))[0]] = json.dumps(
        _bsky([("p4", "Giveaway time! Reply with your dream layout, winner picked Friday", 300, None)])).encode()
    f.go(600)
    _steps(b, f, 1, 1)
    two = b.snapshot()
    c, f, _, _, _, _ = _app(sel=3)
    _steps(c, f, 5, 1)
    three = c.snapshot()
    return [("1_new_video.png", one), ("2_alert.png", two), ("3_reddit.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # input checking and URLs
    e = [parse_entry(x) for x in ("youtube:" + YT_ID, "youtube:@Pixel.Lab", "bsky:@PixelFox.bsky.social",
                                  "mastodon:Gargron\x40Mastodon.Social", "reddit:u/keebfan", "reddit:r/MechanicalKeyboards",
                                  "reddit:/user/keeb_fan/")]
    check("urls", [urls(x, "42") for x in e],
          [("https://www.youtube.com/feeds/videos.xml?channel_id=" + YT_ID, None),
           ("https://www.youtube.com/feeds/videos.xml?channel_id=42", None),
           ("https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?actor=pixelfox.bsky.social&limit=5"
            "&filter=posts_no_replies", None),
           ("https://mastodon.social/api/v1/accounts/42/statuses?limit=5&exclude_replies=true&exclude_reblogs=true", None),
           ("https://www.reddit.com/user/keebfan/submitted.json?limit=5&raw_json=1", None),
           ("https://www.reddit.com/r/MechanicalKeyboards/new.json?limit=5&raw_json=1", None),
           ("https://www.reddit.com/user/keeb_fan/submitted.json?limit=5&raw_json=1", None)])
    check("lookups first", [urls(e[1])[1], urls(e[3])[1]],
          ["https://www.youtube.com/@Pixel.Lab", "https://mastodon.social/api/v1/accounts/lookup?acct=Gargron"])
    check("keys", [x["key"] for x in e], ["youtube:" + YT_ID, "youtube:@pixel.lab", "bsky:pixelfox.bsky.social",
                                          "mastodon:gargron\x40mastodon.social", "reddit:u/keebfan",
                                          "reddit:r/mechanicalkeyboards", "reddit:u/keeb_fan"])
    bad = {"youtube:PixelLab": "BAD CHANNEL", "youtube:@a/b": "BAD CHANNEL", "youtube:UCshort": "BAD CHANNEL",
           "youtube:@ab": "BAD CHANNEL", "instagram:x": "NOT SUPPORTED", "x:y": "NOT SUPPORTED",
           "twitter:y": "NOT SUPPORTED", "threads:y": "NOT SUPPORTED", "tiktok:y": "NOT SUPPORTED",
           "facebook:y": "NOT SUPPORTED", "myspace:y": "UNKNOWN PLATFORM", "pixellab": "USE PLATFORM:HANDLE",
           "bsky:a.b/../c": "BAD HANDLE", "bsky:nodot": "BAD HANDLE", "mastodon:@a@localhost": "BAD ADDRESS",
           "mastodon:@a\x40b.com:443": "BAD ADDRESS", "mastodon:@a\x40b.com/x": "BAD ADDRESS",
           "reddit:keebfan": "USE U/NAME OR R/NAME",
           "reddit:u/ab": "BAD NAME", "reddit:u/a b c": "BAD NAME", "reddit:r/a?b": "BAD NAME", "reddit:r/x": "BAD NAME"}
    check("refused entries", {k: parse_entry(k)["err"] for k in bad}, bad)
    check("creator list", [x["key"] for x in creators_of(["bsky:a.bc", "", "# x", "BSKY:A.BC", None, "reddit:r/xyz"])],
          ["bsky:a.bc", "reddit:r/xyz"])
    check("creator list bounded", (len(creators_of(["reddit:r/s%d" % i for i in range(40)])), creators_of("x")),
          (MAX_CREATORS, []))
    # text and times
    check("clean", clean("Café “new” drop \U0001F389 see https://t.co/x?y=1 @bob\nok; [1]"),
          "CAFE 'NEW' DROP SEE BOB OK, (1)")
    check("strip html", clean(strip_html("<p>A &amp; B<br/>C</p><p>D <a href='x'>link</a></p>")), "A & B C D LINK")
    check("iso", [iso_ts(x) for x in ("1970-01-01T00:01:00Z", "1970-01-01T00:01:00.123Z", "1970-01-01T08:01:00+08:00",
                                      "1970-01-01T00:01:00-0100", "1970-01-01 00:01:00", "junk", None, "2026-13-01T00:00:00Z")],
          [60.0, 60.0, 60.0, 3660.0, 60.0, None, None, None])
    check("ago", [ago(x) for x in (-5, 59, 60, 12 * 60 + 59, 3600, 86399, 86400, 400 * 86400)],
          ["JUST NOW", "JUST NOW", "1M AGO", "12M AGO", "1H AGO", "23H AGO", "1D AGO", "1Y AGO"])
    # parsing, with odd and missing fields
    get, _, pages = _web()
    p = parse_youtube(pages["https://www.youtube.com/feeds/videos.xml?channel_id=" + YT_ID])
    check("youtube", (p["id"], p["who"], p["text"], p["ts"]),
          ("vid002", "PIXEL LAB", "I BUILT A SPLIT KEYBOARD FROM SCRATCH (IT TOOK 3 MONTHS)", T0 - 720))
    check("youtube without videos", parse_youtube(_yt([])), None)
    for junk in (b"<rss/>", b"not xml"):
        try:
            parse_youtube(junk); check("bad feed raises", junk, "error")
        except (ValueError, xml.etree.ElementTree.ParseError):
            pass
    p = parse_bsky(json.loads(pages[urls(parse_entry("bsky:pixelfox.bsky.social"))[0]]))
    check("bluesky skips pinned and reposts", (p["id"][-2:], p["who"], p["text"][:20]),
          ("p3", "PIXEL FOX", "NEW KEYCAPS ARRIVED "))
    odd = {"feed": [None, {"post": 5}, {"post": {"uri": "x"}}, {"post": {"uri": "u", "indexedAt": _iso(0)}}]}
    check("bluesky odd", (parse_bsky({"feed": []}), parse_bsky(odd)["text"]),
          (None, "(NO TEXT)"))
    p = parse_mastodon(_masto([("9", "<p>Boost</p>", 0, True), ("8", "<p>Hi &lt;3</p>", -60, False),
                               ("7", "<p>x</p>", -999, False)]))
    check("mastodon skips boosts", (p["id"], p["text"], p["who"]), ("8", "HI <3", "EUGEN"))
    cw = _masto([("5", "<p>secret</p>", 0, False)]); cw[0]["spoiler_text"] = "Spoilers"
    md = _masto([("6", "", 0, False)]); md[0]["media_attachments"] = [{"type": "image"}]
    check("mastodon cw and media", (parse_mastodon(cw)["text"], parse_mastodon(md)["text"], parse_mastodon([])),
          ("CW: SPOILERS", "(MEDIA)", None))
    p = parse_reddit(json.loads(pages[urls(parse_entry("reddit:r/MechanicalKeyboards"))[0]]), True)
    check("reddit skips pinned", (p["id"], p["who"], p["text"]),
          ("t3_bbb", "U/KEEBFAN", "MY FIRST BUILD: 65% WITH BRASS PLATE"))
    check("reddit user", parse_reddit(_reddit([("t3_c", "Hi", 0, "me", True)]))["who"], "R/MECHANICALKEYBOARDS")
    check("reddit odd", (parse_reddit({"data": {"children": [None, {"data": {"name": "x", "created_utc": "1"}}]}}),
                         parse_reddit({"data": {"children": []}})), (None, None))
    for f_, junk in ((parse_bsky, []), (parse_bsky, {"x": 1}), (parse_mastodon, {}), (parse_reddit, {"data": 5}),
                     (parse_reddit, None), (masto_id, {"id": 5}), (masto_id, {"id": "1/../2"})):
        try:
            f_(junk); check("junk raises", (f_.__name__, junk), "ValueError")
        except ValueError:
            pass
    check("channel id", (find_channel_id(pages["https://www.youtube.com/@PixelLab"]),
                         find_channel_id(b'..."externalId":"' + YT_ID.encode() + b'"...')), (YT_ID, YT_ID))
    try:
        find_channel_id(b"<html>consent page</html>"); check("no channel id raises", 1, 0)
    except NoChannel:
        pass
    try:
        get_bytes("http://example.org/"); check("plain http refused", 1, 0)
    except ValueError:
        pass
    # the feed: one creator per tick, the one on screen first, ids resolved once and remembered
    a, f, asked, pages, opts, beeps = _app(sel=1)
    w = a.snapshot()
    check("nothing yet", (w["mode"], w["note"], w["plat"], w["handle"], w["pos"], w["n"]),
          ("card", "LOADING", "BLUESKY", "PIXELFOX.BSKY.SOCIAL", 2, 5))
    _steps(a, f, 6)
    check("on-screen first, one creator per tick, instagram never", [u.split("/")[2] for u in asked],
          ["public.api.bsky.app", "www.youtube.com", "www.youtube.com", "mastodon.social", "mastodon.social",
           "www.reddit.com"])
    check("ids remembered", a.s["ids"], {"youtube:@pixellab": YT_ID, "mastodon:gargron\x40mastodon.social": "13179"})
    check("first sight is not news", (a.snapshot()["fresh"], beeps, a.snapshot()["mode"]), (0, [], "card"))
    v = a.snapshot()
    check("card", (v["who"], v["age"], v["new"], v["text"][:11]), ("PIXEL FOX", "3H AGO", False, "NEW KEYCAPS"))
    n = len(asked)
    f.go(600 - 6 * TICK_S - 1); _steps(a, f, 1, 0)
    check("not before the refresh time", len(asked), n)
    _steps(a, f, 8)
    check("again, without the id lookups", [u.split("/")[2] for u in asked[n:]],
          ["public.api.bsky.app", "www.youtube.com", "mastodon.social", "www.reddit.com"])
    # a new post: NEW badge, one alert card with a beep, any key closes it on that creator
    pages["https://www.youtube.com/feeds/videos.xml?channel_id=" + YT_ID] = _yt(
        [("vid003", "Live: building a keyboard", 1500), ("vid002", "x", -720)])
    f.go(600); _steps(a, f, 4)
    al = a.snapshot()
    check("alert", (al["mode"], al["plat"], al["who"], al["more"], len(beeps)), ("alert", "YOUTUBE", "PIXEL LAB", 0, 1))
    a.on_key("F9"); c1 = a.snapshot()
    check("a key closes it, on that creator", (c1["mode"], c1["pos"], c1["new"], c1["fresh"]), ("card", 1, True, 1))
    a.on_key("F9"); c2 = a.snapshot()
    check("moving on marks it seen", (c2["pos"], c2["fresh"], a.is_new("youtube:@pixellab")), (2, 0, False))
    # two creators post: one card that says +1 MORE, gone by itself after ALERT_S
    pages[urls(parse_entry("bsky:pixelfox.bsky.social"))[0]] = json.dumps(_bsky([("p5", "Hello", 2000, None)])).encode()
    pages[urls(parse_entry("reddit:r/MechanicalKeyboards"))[0]] = json.dumps(
        _reddit([("t3_ccc", "Look at this", 2100, "x", False)])).encode()
    f.go(600); _steps(a, f, 4)
    al = a.snapshot()
    check("two alerts", (al["mode"], al["more"], len(beeps)), ("alert", 1, 3))
    f.go(ALERT_S); s2 = a.snapshot()
    check("the alert ends by itself", (s2["mode"], s2["fresh"]), ("card", 2))
    bk = "bsky:pixelfox.bsky.social"
    check("the same post does not alert twice", (a.take(bk, a.s["latest"][bk]),
                                                 len(beeps)), (False, 3))
    a.on_key("F11"); check("all seen", a.snapshot()["fresh"], 0)
    # a deleted newest post: the older one comes back without any alert
    pages[urls(parse_entry("reddit:r/MechanicalKeyboards"))[0]] = json.dumps(
        _reddit([("t3_bbb", "My first build", -25 * 60, "keebfan", False)])).encode()
    f.go(600); _steps(a, f, 4)
    rk = "reddit:r/mechanicalkeyboards"
    check("older post: quiet", (a.snapshot()["mode"], a.snapshot()["fresh"], len(beeps), a.s["seen"][rk][0]),
          ("card", 0, 3, "t3_bbb"))
    # alerts are bounded
    for i in range(9):
        a.s["seen"]["k%d" % i] = ["old", T0]
        a.take("k%d" % i, post("v%d" % i, T0 + 5000 + i, "x", "y"))
    check("alert list bounded", (len(a.alert), a.alert[0], len(beeps)), (5, "k8", 12))
    check("alerts of unknown creators dropped", (a.snapshot()["mode"], a.alert), ("card", []))
    check("refresh option", (opts.update(every=30), f.go(5), a.snapshot(), a.feed.every)[3], 1800)
    check("odd refresh option", (opts.update(every="5"), f.go(5), a.snapshot(), a.feed.every)[3], 600)
    # keys
    a.on_key("F10"); a.on_key("F10"); check("previous wraps", a.snapshot()["pos"], 5)
    ig = a.snapshot()
    check("instagram refused", (ig["note"], ig["plat"], ig["text"]), ("NOT SUPPORTED", "INSTAGRAM", ""))
    check("hint", (ig["hint"], ig["hint2"]), (True, False))
    f.go(4); check("second hint", a.snapshot()["hint2"], True)
    f.go(3); check("hint goes", a.snapshot()["hint"], False)
    a.on_key("F7"); check("other keys change nothing", a.snapshot()["pos"], 5)
    opts["creators"] = []; f.go(5); check("empty", a.snapshot()["mode"], "empty")
    a.on_key("F9"); a.on_key("F11"); check("keys on empty", a.snapshot()["mode"], "empty")
    # failures
    b, f, asked, pages, opts, beeps = _app(lines=["youtube:@NoSuchOne", "youtube:@Consent", "bsky:a.bc", "reddit:u/xyz"],
                                           over={"https://www.youtube.com/@Consent": b"<html>before you continue</html>",
                                                 urls(parse_entry("bsky:a.bc"))[0]: OSError("down"),
                                                 urls(parse_entry("reddit:u/xyz"))[0]: urllib.error.HTTPError(
                                                     "u", 429, "x", {"Retry-After": "600"}, None)})
    _steps(b, f, 4)
    notes = []
    for _ in range(4):
        notes.append(b.snapshot()["note"]); b.on_key("F9")
    check("failures", notes, ["NOT FOUND", "USE CHANNEL ID", "OSError", "WAIT 10M"])
    n = len(asked); _steps(b, f, 5)
    check("nothing asked again soon", len(asked), n)
    c, f, asked, pages, opts, beeps = _app(lines=["reddit:u/quiet"], over={
        urls(parse_entry("reddit:u/quiet"))[0]: json.dumps(_reddit([])).encode()})
    _steps(c, f, 1)
    check("no posts yet", c.snapshot()["note"], "NO POSTS YET")
    d, f, asked, pages, opts, beeps = _app(lines=SAMPLE_LINES[1:2])
    _steps(d, f, 1)
    pages[urls(parse_entry("bsky:pixelfox.bsky.social"))[0]] = urllib.error.HTTPError("u", 500, "x", {}, None)
    f.go(600); _steps(d, f, 1)
    o = d.snapshot()
    check("old post stays with a note", (o["text"][:3], o["note"], o["old"]), ("NEW", "HTTP 500", False))
    f.go(1800); check("and turns old", d.snapshot()["old"], True)
    longp = dict(v, who="A VERY LONG DISPLAY NAME THAT GOES ON", text="WORD " * 80, new=True, age="12M AGO")
    for sn in [x[1] for x in previews()] + [w, v, c1, c2, s2, ig, o, longp, dict(longp, hint=True),
                                           dict(longp, hint=True, hint2=True), dict(al, more=4, text="X " * 90),
                                           dict(w, note="ConnectionResetError"), dict(w, note="WAIT 12M", fresh=3),
                                           dict(w, note="USE U/NAME OR R/NAME", hint=True), b.snapshot(), c.snapshot()]:
        render(sn)
    print("kolposts sim:", "ok" if ok else "FAILED")
    return ok
