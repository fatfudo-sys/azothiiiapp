"""ROG AZOTH II free games -- games and DLC that are free for a limited time on Steam, iPhone or Android.

How many giveaways are live, then one at a time: its name, what it normally costs, whether it is a game, DLC or
in-game loot, how long it stays free and where to get it. Giveaways that appeared since the last run carry a NEW
badge (with a short beep); the ones marked as seen are skipped and only counted. Which store the app follows comes
from its id: freesteam = Steam, freeios = iPhone / iPad, freeandroid = Android (one body serves all three apps).
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS or INS+RIGHT next   INS+LEFT previous   INS+ENTER mark as seen (when all are seen: show them again)
  INS+ESC quit   Spare keys: F9 next   F10 previous   F11 mark as seen   F12 quit
Data: the GamerPower giveaway API (www.gamerpower.com/api/giveaways?platform=...), free and without a key, read
every 30 minutes. It lists free GAMES, DLC and loot, not every free app. The keyboard cannot open links: the
screen names the store's domain so the giveaway can be found on the PC. Data by GamerPower.com.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: calendar, unicodedata, urllib.parse
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
# app id -> (GamerPower platform, title on screen, accent, the store's domain)
STORES = {"freesteam": ("steam", "STEAM", SYS_BLUE, "STEAMPOWERED.COM"),
          "freeios": ("ios", "IPHONE", SYS_TEAL, "APPS.APPLE.COM"),
          "freeandroid": ("android", "ANDROID", SYS_GREEN, "PLAY.GOOGLE.COM")}
PLATFORM, STORE_NAME, ACCENT, STORE_DOMAIN = STORES.get(APP, STORES["freesteam"])
API = "https://www.gamerpower.com/api/giveaways?platform=%s"
POLL_S, RETRY_S = 1800, 300
MAX_ITEMS, MAX_IDS = 60, 400                   # giveaways kept from one answer; ids remembered in the save file
HINT_S = 6
# where a giveaway can be had, by a word in its "platforms" text (first match wins)
DOMAINS = (("EPIC", "EPICGAMES.COM"), ("GOG", "GOG.COM"), ("ITCH", "ITCH.IO"), ("STEAM", "STEAMPOWERED.COM"),
           ("IOS", "APPS.APPLE.COM"), ("ANDROID", "PLAY.GOOGLE.COM"), ("UBISOFT", "UBISOFT.COM"),
           ("XBOX", "XBOX.COM"), ("PLAYSTATION", "PLAYSTATION.COM"), ("BATTLE.NET", "BATTLE.NET"))
TYPES = {"GAME": ("GAME", SYS_GREEN), "DLC": ("DLC", SYS_PURPLE), "LOOT": ("LOOT", SYS_ORANGE),
         "EARLY ACCESS": ("EARLY ACCESS", SYS_YELLOW), "BETA": ("BETA", SYS_YELLOW)}

SWAP = {chr(0x2013): "-", chr(0x2014): "-", chr(0x2018): "'", chr(0x2019): "'", chr(0x201C): "'", chr(0x201D): "'",
        '"': "'", chr(0xA0): " ", chr(0x2026): "...", ";": ",", "[": "(", "]": ")", chr(0xAE): "", chr(0x2122): "",
        "\n": " ", "\t": " ", "|": "/", "@": " AT ", chr(0xA3): "GBP ", chr(0x20AC): "EUR "}
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def clean(s, limit=200):
    """Any text -> upper case in the characters this screen can draw: accents folded away, the rest dropped."""
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", "".join(SWAP.get(ch, ch) for ch in s[:limit * 2])).upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())[:limit]

def short_title(s):
    """'Rogue Legacy (Steam) Giveaway' -> 'ROGUE LEGACY': the word GIVEAWAY and a store in brackets at the end go."""
    t = clean(s)
    for tail in (" KEY GIVEAWAY", " GIVEAWAY", " GIVEAWAYS"):
        if t.endswith(tail):
            t = t[:-len(tail)].rstrip(" -:")
    while t.endswith(")") and "(" in t and len(t) - t.rfind("(") <= 24 and t.rfind("(") > 0:
        t = t[:t.rfind("(")].rstrip(" -:")
    return t or clean(s) or "?"

def utc_time(s):
    """'2026-12-04 23:59:00' (GamerPower's form, taken as UTC) -> seconds since 1970; None for 'N/A' and junk."""
    try:
        return float(calendar.timegm(time.strptime(str(s).strip()[:19], "%Y-%m-%d %H:%M:%S")))
    except (ValueError, OverflowError):
        return None

def price(worth):
    """'$19.99' -> '$19.99'; 'N/A', '$0.00', empty and junk -> '' (nothing to strike through)."""
    w = clean(worth, 12)
    return w if any(c in "123456789" for c in w) else ""

def domain_of(platforms, url):
    """The domain to name on screen: the store from the platforms text, else the host of the giveaway's link."""
    p = clean(platforms, 120)
    for word, dom in DOMAINS:
        if word in p:
            return dom
    try:
        host = urllib.parse.urlsplit(url if isinstance(url, str) else "").hostname or ""
    except ValueError:
        host = ""
    host = clean(host[4:] if host.startswith("www.") else host, 30)
    return host or "GAMERPOWER.COM"

def parse(j):
    """GamerPower's answer -> [dict(id, title, worth, kind, ends, pub, domain)], newest first.
    A list of giveaways, or {"status": 0, ...} when there are none (that is an empty list, not an error)."""
    if isinstance(j, dict) and j.get("status") in (0, "0"):
        return []
    if not isinstance(j, list):
        raise ValueError("not a giveaway list")
    out, ids = [], set()
    for g in j:
        if not isinstance(g, dict):
            continue
        gid = g.get("id")
        if isinstance(gid, str) and gid.isdigit():
            gid = int(gid)
        if not isinstance(gid, int) or isinstance(gid, bool) or gid in ids:
            continue
        status = g.get("status")
        if isinstance(status, str) and status.strip().lower() not in ("active", ""):
            continue
        kind = clean(g.get("type"), 20)
        out.append(dict(id=gid, title=short_title(g.get("title")), worth=price(g.get("worth")),
                        kind=kind if kind in TYPES else (kind or "GAME"), ends=utc_time(g.get("end_date")),
                        pub=utc_time(g.get("published_date")) or 0.0,
                        domain=domain_of(g.get("platforms"), g.get("open_giveaway_url"))))
        ids.add(gid)
    out.sort(key=lambda d: -d["pub"])
    return out[:MAX_ITEMS]

def time_left(ends, now):
    """'ENDS IN 2D 4H', 'ENDS IN 5H 12M', 'ENDS IN 9M'; 'NO END DATE' when none is known; 'ENDED' after it."""
    if ends is None:
        return "NO END DATE"
    left = int(ends - now)
    if left <= 0:
        return "ENDED"
    d, h, m = left // 86400, left % 86400 // 3600, left % 3600 // 60
    if d:
        return "ENDS IN %dD %dH" % (d, h)
    if h:
        return "ENDS IN %dH %dM" % (h, m)
    return "ENDS IN %dM" % max(1, m)

def ids_of(v):
    """A saved list of ids, keeping only whole numbers (newest last), at most MAX_IDS."""
    return [x for x in v if isinstance(x, int) and not isinstance(x, bool)][-MAX_IDS:] if isinstance(v, list) else []

class App:
    def __init__(self, persist=True, now=time.time, mono=time.monotonic, fetch=None, sound=beep):
        self.persist, self.now, self.mono, self.sound = persist, now, mono, sound
        d = {"seen": [], "known": [], "fresh": [], "primed": False, "cur": 0}
        self.s = load_settings(d) if persist else d
        for k in ("seen", "known", "fresh"):
            self.s[k] = ids_of(self.s[k])
        self.poller = Poller(fetch or (lambda: parse(http_json(API % PLATFORM))), POLL_S, RETRY_S)
        self.ver, self.items, self.shown = -1, [], []
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def save(self):
        if self.persist:
            save_settings(self.s)
    def take(self, items):
        """A new answer: note the giveaways that appeared since the last one (NEW, with one beep for all of them)."""
        known = set(self.s["known"])
        ids = [g["id"] for g in items]
        new = [i for i in ids if i not in known] if self.s["primed"] else []      # the first answer ever sets the base
        self.s["fresh"] = [i for i in self.s["fresh"] if i in ids] + [i for i in new if i not in self.s["fresh"]]
        self.s["known"] = ids_of(ids)
        self.s["seen"] = [i for i in self.s["seen"] if i in ids]                   # ended ones are forgotten
        self.s["primed"] = True
        self.items = items
        self.save()
        if new:
            self.sound((880, 90), (1320, 140))
        return new
    def live(self, now):
        """(giveaways still running and not seen, how many are hidden as seen)."""
        run = [g for g in self.items if g["ends"] is None or g["ends"] > now]
        seen = set(self.s["seen"])
        return [g for g in run if g["id"] not in seen], sum(1 for g in run if g["id"] in seen)
    def pos(self):
        """Index of the giveaway on screen in the last list shown (the first one if it is gone)."""
        ids = [g["id"] for g in self.shown]
        return ids.index(self.s["cur"]) if self.s["cur"] in ids else 0
    def on_key(self, key):
        self.hint_until = self.mono() + HINT_S
        if key not in ("F9", "F10", "F11"):
            return
        if not self.shown:
            if key == "F11" and self.s["seen"]:                                   # all seen: bring them back
                self.s["seen"] = []
                self.save()
            return
        i = self.pos()
        here = self.shown[i]["id"]
        if here in self.s["fresh"]:                                               # looked at: no longer NEW
            self.s["fresh"].remove(here)
        if key == "F11":
            self.s["seen"] = ids_of(self.s["seen"] + [here])
            rest = self.shown[:i] + self.shown[i + 1:]
            self.s["cur"] = rest[i % len(rest)]["id"] if rest else 0
        else:
            self.s["cur"] = self.shown[(i + (1 if key == "F9" else -1)) % len(self.shown)]["id"]
        self.save()
    def view(self, data, at, err, ver, now, mono):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        if data is not None and ver != self.ver:
            self.ver = ver
            self.take(data)
        hint = mono < self.hint_until
        base = dict(hint=hint, hint2=hint and int(self.hint_until - mono) < HINT_S // 2)
        if data is None and not self.items:
            return dict(base, state="wait", err=err)
        self.shown, hidden = self.live(now)
        if not self.shown:
            return dict(base, state="none", hidden=hidden, old=now - at > 3 * POLL_S if at else False)
        i = self.pos()
        g = self.shown[i]
        self.s["cur"] = g["id"]
        return dict(base, state="card", i=i + 1, n=len(self.shown), hidden=hidden, title=g["title"], worth=g["worth"],
                    kind=g["kind"], left=time_left(g["ends"], now // 60 * 60), domain=g["domain"],
                    new=g["id"] in self.s["fresh"], soon=g["ends"] is not None and g["ends"] - now < 86400,
                    fresh=sum(1 for x in self.shown if x["id"] in self.s["fresh"]),
                    old=bool(at) and now - at > 3 * POLL_S, err=bool(err))
    def snapshot(self):
        data, at, err, ver = self.poller.get()
        return self.view(data, at, err, ver, self.now(), self.mono())

# ---------------------------------------------------------------- drawing
TYPE = (11, 10, 9, 8, 7)
BOX_TOP, BOX_H, BOX_W = 26, 25, R - L + 1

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

def tag(cv, text, x, y, color):
    """A small capsule with black text; returns its width."""
    w = smooth_width(text, 7) + 8
    cv.rrect(x, y, w, 11, 5.5, color)
    draw_smooth(cv, text, x + 4, y + 2, 7, BLACK, 0.16)
    return w

def hint_text(second):
    if second:
        return "%s MARK SEEN" % ins_label("F11", INS_KEYS)
    return "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

def err_words(err):
    """'URLError' -> 'URL ERROR'; a long name loses its 'Error' ('ConnectionRefusedError' -> 'CONNECTION REFUSED')."""
    if len(err) > 14 and err.endswith("Error"):
        err = err[:-5]
    return "".join((" " if i and c.isupper() and (err[i - 1].islower() or err[i + 1:i + 2].islower()) else "") + c
                   for i, c in enumerate(err)).upper()

def render(s):
    cv = Canvas()
    title = STORE_NAME + " FREE"
    if s["state"] == "wait":
        header(cv, title, ACCENT)
        csmooth(cv, "NO DATA" if s["err"] else "LOADING", 26, 12, SYS_ORANGE if s["err"] else LABEL2, 0.17)
        if s["err"]:
            csmooth(cv, clip(err_words(s["err"]), R - L + 1, 7), 46, 7, LABEL2)
            csmooth(cv, "RETRYING", 57, 7, GRAY2)
        else:
            csmooth(cv, "GAMERPOWER.COM", 46, 7, GRAY2)
        footer(cv, hint_text(s["hint2"]) if s["hint"] else "FREE GAMES AND DLC", GRAY1)
        return cv
    if s["state"] == "none":
        header(cv, title, ACCENT, "OLD" if s["old"] else "0 LIVE", SYS_ORANGE if s["old"] else LABEL2)
        if s["hidden"]:
            csmooth(cv, "ALL SEEN", 22, 14, LABEL, 0.17)
            csmooth(cv, "%d HIDDEN AS SEEN" % s["hidden"], 44, 7, LABEL2)
            csmooth(cv, clip("%s SHOWS THEM" % ins_label("F11", INS_KEYS), R - L + 1, 7), 55, 7, ACCENT)
        else:
            csmooth(cv, "NOTHING FREE", 22, 12, LABEL, 0.17)
            csmooth(cv, "NO LIVE GIVEAWAYS", 44, 7, LABEL2)
            csmooth(cv, "CHECKED EVERY 30 MIN", 55, 7, GRAY2)
        footer(cv, hint_text(s["hint2"]) if s["hint"] else "GAMERPOWER.COM", GRAY1)
        return cv
    warn = s["old"] or s["err"]
    right = "OLD" if s["old"] else "%d/%d LIVE" % (s["i"], s["n"])
    if smooth_width(title, 8, 0.17) + smooth_width(right, 8, 0.14) + 6 > R - L + 1:
        right = right.replace(" LIVE", "")
    header(cv, title, ACCENT, right, SYS_ORANGE if warn else LABEL2)
    name, col = TYPES.get(s["kind"], (s["kind"][:12], LABEL2))
    x = L + tag(cv, name, L, 13, col) + 3
    if s["new"]:
        x += tag(cv, "NEW", x, 13, SYS_RED) + 3
    if s["hidden"]:
        rsmooth(cv, clip("%d SEEN" % s["hidden"], R - x - 2, 7), R, 15, 7, GRAY2)
    size, lines = fit_block(s["title"], BOX_W, BOX_H, TYPE, 0.16)
    pitch = pitch_of(size)
    y = BOX_TOP + (BOX_H - (len(lines) * pitch - (pitch - size))) // 2
    for ln in lines:
        draw_smooth(cv, ln, L, y, size, LABEL, 0.16)
        y += pitch
    # was $19.99 (struck through), now FREE; then how long it stays free
    x = L
    if s["worth"]:
        w = smooth_width(s["worth"], 9)
        draw_smooth(cv, s["worth"], x, 54, 9, GRAY1)
        cv.polyline([(x - 1, 59), (x + w + 1, 58)], 1.4, SYS_RED)
        x += w + 6
    draw_smooth(cv, "FREE", x, 53, 11, ACCENT, 0.19)
    draw_smooth(cv, s["left"], L, 67, 8, SYS_ORANGE if s["soon"] else GRAY2 if s["left"] == "NO END DATE" else LABEL2)
    footer(cv, hint_text(s["hint2"]) if s["hint"] else clip(s["domain"], R - L + 1, 7))
    return cv

# ---------------------------------------------------------------- samples and checks
T0 = 1796198400.0                              # 2026-12-02 08:00 UTC

def _when(secs):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(T0 + secs))

def _g(gid, title, worth="$19.99", kind="Game", ends=2 * 86400 + 4 * 3600 + 600, pub=-3600, platforms="PC, Steam",
       url="https://www.gamerpower.com/open/x", status="Active"):
    """One giveaway in GamerPower's documented shape (fields the app does not read are left out)."""
    return {"id": gid, "title": title, "worth": worth, "type": kind, "platforms": platforms, "status": status,
            "end_date": _when(ends) if isinstance(ends, (int, float)) else ends, "published_date": _when(pub),
            "open_giveaway_url": url, "instructions": "1. Click the button. 2. Log in."}

SAMPLES = {
    "steam": [_g(3101, "Hollow Station: Director's Cut (Steam) Giveaway", "$24.99"),
              _g(3099, "Starlight Racer DLC Pack Giveaway", "$4.99", "DLC", "N/A", -7200, "PC, Steam"),
              _g(3090, "Fortress Siege Starter Bundle Key Giveaway", "N/A", "Loot", 5 * 3600, -86400)],
    "ios": [_g(5101, "Pocket Dungeon Crawler (iOS) Giveaway", "$2.99", platforms="iOS"),
            _g(5099, "Tiny Tower Tactics Giveaway", "$0.99", "Game", "N/A", -7200, "iOS"),
            _g(5090, "Puzzle Palace Gem Pack Giveaway", "N/A", "Loot", 5 * 3600, -86400, "iOS")],
    "android": [_g(6101, "Pocket Dungeon Crawler (Android) Giveaway", "$2.49", platforms="Android"),
                _g(6099, "Tiny Tower Tactics Giveaway", "$1.99", "Game", "N/A", -7200, "Android"),
                _g(6090, "Puzzle Palace Gem Pack Giveaway", "N/A", "Loot", 5 * 3600, -86400, "Android")],
}
SAMPLE = SAMPLES.get(PLATFORM, SAMPLES["steam"])

class FakeTime:
    def __init__(self, t=T0):
        self.t, self.m = float(t), 1000.0
    def now(self): return self.t
    def mono(self): return self.m
    def go(self, secs):
        self.t += secs; self.m += secs

def _app(**kw):
    f, beeps = FakeTime(), []
    a = App(persist=False, now=f.now, mono=f.mono, fetch=lambda: [], sound=lambda *t: beeps.append(t))
    a.s.update(kw)
    a.hint_until = 0
    return a, f, beeps

def _feed(a, f, items, ver=[0]):
    """Hand an answer to the app as the poller would, and return the snapshot."""
    ver[0] += 1
    return a.view(items, f.now(), "", ver[0], f.now(), f.mono())

def previews():
    items = parse(SAMPLE)
    a, f, _ = _app(primed=True, known=[g["id"] for g in items[1:]])
    one = _feed(a, f, items)
    b, f, _ = _app(primed=True, known=[g["id"] for g in items], seen=[items[0]["id"]], cur=items[1]["id"])
    two = _feed(b, f, items)
    c, f, _ = _app(primed=True, known=[g["id"] for g in items], seen=[g["id"] for g in items])
    three = _feed(c, f, items)
    return [("1_new.png", one), ("2_no_end.png", two), ("3_all_seen.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("store from the app id", (PLATFORM, STORE_NAME) in [(v[0], v[1]) for v in STORES.values()], True)
    check("url", API % PLATFORM, "https://www.gamerpower.com/api/giveaways?platform=" + PLATFORM)
    st = parse(SAMPLES["steam"])
    check("parse", [(g["id"], g["title"], g["worth"], g["kind"], g["domain"]) for g in st],
          [(3101, "HOLLOW STATION: DIRECTOR'S CUT", "$24.99", "GAME", "STEAMPOWERED.COM"),
           (3099, "STARLIGHT RACER DLC PACK", "$4.99", "DLC", "STEAMPOWERED.COM"),
           (3090, "FORTRESS SIEGE STARTER BUNDLE", "", "LOOT", "STEAMPOWERED.COM")])
    check("dates", (st[0]["ends"], st[1]["ends"], st[0]["pub"]), (T0 + 2 * 86400 + 4 * 3600 + 600, None, T0 - 3600))
    check("no giveaways is an empty list", (parse({"status": 0, "status_message": "No active giveaways"}), parse([])),
          ([], []))
    for bad in ({"status": 1}, None, "x", 5):
        try:
            parse(bad); check("junk raises", bad, "ValueError")
        except ValueError:
            pass
    odd = parse([{"id": "77", "title": None}, {"id": True}, {"title": "no id"}, "x", {"id": 77, "title": "dup"},
                 {"id": 78, "title": "Ended (Steam) Giveaway", "status": "Expired"},
                 {"id": 79, "title": "Épique – “Race” ™ \U0001F3AE Giveaway", "worth": 5,
                  "type": "Early Access", "end_date": "soon", "published_date": None, "platforms": ["x"],
                  "open_giveaway_url": "https://www.indiegala.com/giveaways/x"}])
    check("odd and missing fields", [(g["id"], g["title"], g["worth"], g["kind"], g["ends"], g["domain"]) for g in odd],
          [(77, "?", "", "GAME", None, "GAMERPOWER.COM"), (79, "EPIQUE - 'RACE'", "", "EARLY ACCESS", None, "INDIEGALA.COM")])
    check("prices", [price(w) for w in ("$19.99", "N/A", "$0.00", "", None, "19.99 EUR", "free")],
          ["$19.99", "", "", "", "", "19.99 EUR", ""])
    check("domains", [domain_of(p, "") for p in ("PC, Epic Games Store", "PC, GOG", "iOS", "Android", "PC, Steam",
                                                    "PC, Itch.io", "PC")],
          ["EPICGAMES.COM", "GOG.COM", "APPS.APPLE.COM", "PLAY.GOOGLE.COM", "STEAMPOWERED.COM", "ITCH.IO",
           "GAMERPOWER.COM"])
    check("domain from a bad link", domain_of("", "http://[bad"), "GAMERPOWER.COM")
    check("time left", [time_left(e, 0) for e in (None, -5, 0, 30, 9 * 60, 5 * 3600 + 12 * 60, 2 * 86400 + 4 * 3600 + 59)],
          ["NO END DATE", "ENDED", "ENDED", "ENDS IN 1M", "ENDS IN 9M", "ENDS IN 5H 12M", "ENDS IN 2D 4H"])
    check("short titles", [short_title(t) for t in ("A (Steam) Giveaway", "B Key Giveaway", "(Steam) Giveaway",
                                                    "C (Epic Games) (Steam)", "D - Giveaway", "")],
          ["A", "B", "(STEAM)", "C", "D", "?"])
    # NEW only for giveaways that came after the first answer ever; one beep per answer that brings any
    a, f, beeps = _app()
    s = _feed(a, f, st[1:])
    check("first answer: nothing is new", (s["state"], s["n"], s["new"], s["fresh"], beeps), ("card", 2, False, 0, []))
    s = _feed(a, f, st)
    check("a new one", (s["title"], s["new"], s["fresh"], s["i"], len(beeps)), ("STARLIGHT RACER DLC PACK", False, 1, 2, 1))
    s = _feed(a, f, st)
    check("same answer again: no beep", len(beeps), 1)
    a.on_key("F10"); s = a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    check("previous shows the new one", (s["i"], s["new"], s["left"], s["worth"]), (1, True, "ENDS IN 2D 4H", "$24.99"))
    a.on_key("F9"); s = a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    check("looked at: no longer new", (s["i"], s["fresh"], a.s["fresh"]), (2, 0, []))
    check("hint after a key", (s["hint"], s["hint2"]), (True, False))
    f.go(4); check("second hint line", a.view(st, f.now(), "", a.ver, f.now(), f.mono())["hint2"], True)
    f.go(3); check("hint gone", a.view(st, f.now(), "", a.ver, f.now(), f.mono())["hint"], False)
    # seen: skipped and counted; when all are seen INS+ENTER brings them back
    a.on_key("F11"); s = a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    check("marked seen", (s["n"], s["hidden"], s["title"], a.s["seen"]), (2, 1, "FORTRESS SIEGE STARTER BUNDLE", [3099]))
    a.on_key("F9"); a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    a.on_key("F11"); a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    a.on_key("F11"); s = a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    check("all seen", (s["state"], s["hidden"]), ("none", 3))
    a.on_key("F9"); check("next does nothing then", a.view(st, f.now(), "", a.ver, f.now(), f.mono())["state"], "none")
    a.on_key("F11"); s = a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    check("shown again", (s["state"], s["n"], s["hidden"]), ("card", 3, 0))
    # ended giveaways drop out by themselves; seen ids of ended giveaways are forgotten at the next answer
    a.on_key("F11"); a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    f.go(6 * 3600); s = a.view(st, f.now(), "", a.ver, f.now(), f.mono())
    check("ended one dropped", s["n"] + s["hidden"], 2)
    s = _feed(a, f, st[:2])
    check("seen list trimmed", all(i in (3101, 3099) for i in a.s["seen"]), True)
    # waiting, offline, empty, old
    w, f, _ = _app()
    check("loading", w.view(None, 0, "", 0, f.now(), f.mono())["state"], "wait")
    check("offline", w.view(None, 0, "URLError", 1, f.now(), f.mono())["err"], "URLError")
    s = _feed(w, f, [])
    check("nothing free", (s["state"], s["hidden"]), ("none", 0))
    w.on_key("F11"); w.on_key("F9"); check("keys on an empty list", w.s["seen"], [])
    s = _feed(w, f, st)
    f.go(4 * POLL_S); o = w.view(st, f.now() - 4 * POLL_S, "URLError", w.ver, f.now(), f.mono())
    check("old data stays", (o["state"], o["old"], o["err"]), ("card", True, True))
    check("saved ids are checked", ids_of([1, "2", True, 3.0, 4]), [1, 4])
    check("save list bounded", len(ids_of(list(range(1000)))), MAX_IDS)
    lng = parse([_g(1, "The Extraordinarily Long Name Of A Game With Many Words In It: Remastered Edition Giveaway")])
    a2, f, _ = _app(); sl = _feed(a2, f, lng)
    for sn in [x[1] for x in previews()] + [s, o, sl, dict(sl, hint=True), dict(sl, hint=True, hint2=True),
                                           dict(sl, kind="SOMETHING ELSE", new=True, hidden=12, soon=True),
                                           w.view(None, 0, "", 0, 0, 0), w.view(None, 0, "ConnectionResetError", 1, 0, 0),
                                           dict(s, state="none", hidden=0, old=True)]:
        render(sn)
    print(APP, "sim:", "ok" if ok else "FAILED")
    return ok
