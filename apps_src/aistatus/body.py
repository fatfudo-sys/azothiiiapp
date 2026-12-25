"""ROG AZOTH II AI Service Status.

A street of traffic lights, one for each AI service: green when its own status page says all is well, amber for a
minor incident or maintenance, red for a major outage, and dark with a question mark when the page cannot be read.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS next service   INS+LEFT previous   INS+ENTER details / board   INS+BACKSPACE check now   INS+ESC quit
  (F12 is not taken)
Data: the public status pages of the services (the Statuspage "/api/v2/summary.json" format; DeepSeek's page has no such
address, so its Atom feed of incidents is read). No key or account.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: re, unicodedata, xml.etree.ElementTree
# uses: net
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15", "INS+BACKSPACE": "F16"}
# name -> (status page, component to look at; "" = the page's overall state)
SERVICES = {
    "CLAUDE": ("https://status.claude.com", ""),
    "COPILOT": ("https://www.githubstatus.com", "copilot"),
    "CURSOR": ("https://status.cursor.com", ""),
    "DEEPSEEK": ("https://status.deepseek.com/feed.atom?lang=en", ""),
    "GROQ": ("https://groqstatus.com", ""),
    "OPENAI": ("https://status.openai.com", ""),
    "COHERE": ("https://status.cohere.com", ""),
    "ELEVENLABS": ("https://status.elevenlabs.io", ""),
}
DEFAULT = ("CLAUDE", "COHERE", "COPILOT", "DEEPSEEK", "GROQ", "OPENAI")
MAX_SERVICES = 18
PER_PAGE = 6
MANUAL_S = 30
FETCH_TIMEOUT = 8
SKY_TOP, SKY_LOW = (10, 14, 38), (58, 40, 74)
LAMPS = ((255, 66, 56), (255, 178, 24), (52, 224, 104))                # red, amber, green
RANK = {"major": 0, "minor": 1, "maint": 2, "unknown": 3, "ok": 4}
WORDS = {"ok": "OPERATIONAL", "minor": "MINOR ISSUE", "major": "MAJOR OUTAGE", "maint": "MAINTENANCE",
         "unknown": "NO ANSWER"}
TINT = {"ok": LAMPS[2], "minor": LAMPS[1], "major": LAMPS[0], "maint": LAMPS[1], "unknown": GRAY1}

# ---------------------------------------------------------------- what to watch
def plain(s, n=90):
    """Text from a status page or the settings, reduced to what the screen font can show."""
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", s).replace("\u2019", "'").replace("\u2013", "-").replace("\u2014", "-")
    s = s.replace("[", "(").replace("]", ")").replace('"', "'").replace(";", ",").upper()
    return " ".join("".join(c if c in GLYPHS else " " for c in s).split())[:n]

def page_url(base):
    """The address asked for a page: its summary, unless the address already names a summary or a feed."""
    return base if base.split("?")[0].endswith((".json", ".atom")) else base.rstrip("/") + "/api/v2/summary.json"

def watch_list(lines):
    """The services chosen in the settings -> [(label, summary url, component)]. A line is a built-in name or
    "NAME|https://status.host" for another page in the same format. Nothing usable = the default six."""
    out = []
    for no, line in enumerate(lines if isinstance(lines, list) else []):
        if not isinstance(line, str):
            continue
        name, sep, url = line.partition("|")
        label = plain(name, 12)
        if not sep:
            if label not in SERVICES:
                continue
            base, comp = SERVICES[label]
        else:
            base, comp = url.strip(), ""
            if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/-]*)?", base):
                continue
            label = label or "SITE %d" % (no + 1)               # a name the screen font cannot write (Chinese ...)
        if label not in [o[0] for o in out]:
            out.append((label, page_url(base), comp))
    if not out:
        out = [(n, page_url(SERVICES[n][0]), SERVICES[n][1]) for n in DEFAULT]
    return out[:MAX_SERVICES]

def dicts(v):
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []

def parse_summary(j, component=""):
    """A Statuspage summary -> {"state", "note"}. ValueError when the answer is something else."""
    if not isinstance(j, dict):
        raise ValueError("unexpected answer")
    incidents = dicts(j.get("incidents"))
    if component:
        comps = [c for c in dicts(j.get("components")) if component in str(c.get("name", "")).lower()]
        if not comps:
            raise ValueError("component not listed")
        table = {"operational": "ok", "degraded_performance": "minor", "partial_outage": "minor",
                 "major_outage": "major", "under_maintenance": "maint"}
        states = [table.get(c.get("status"), "unknown") for c in comps]
        state = min(states, key=lambda s: RANK[s])
        ids = {c.get("id") for c in comps}
        incidents = [i for i in incidents if component in str(i.get("name", "")).lower()
                     or ids & {c.get("id") for c in dicts(i.get("components"))}]
    else:
        status = j.get("status")
        if not isinstance(status, dict):
            raise ValueError("unexpected answer")
        table = {"none": "ok", "minor": "minor", "major": "major", "critical": "major", "maintenance": "maint"}
        state = table.get(status.get("indicator"), "unknown")
    note = next((plain(i.get("name")) for i in incidents if plain(i.get("name"))), "")
    return {"state": state, "note": note}

def parse_feed(data):
    """An Atom feed of incidents -> {"state", "note"}. Every entry states its status; only unfinished ones count, and an
    entry without a status means the format is not the one known here (never "all is well" then)."""
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("entities are not expected")
    try:
        root = xml.etree.ElementTree.fromstring(data)
    except xml.etree.ElementTree.ParseError:
        raise ValueError("not XML")
    atom = "{http://www.w3.org/2005/Atom}"
    if root.tag != atom + "feed":
        raise ValueError("unexpected answer")
    found = []
    for e in root.findall(atom + "entry"):
        m = re.search(r"Status:(?:</strong>)?\s*([A-Za-z]+)", e.findtext(atom + "summary") or "")
        if not m:
            raise ValueError("an incident without a status")
        status = m.group(1).lower()
        if status in ("resolved", "completed", "scheduled", "postmortem"):
            continue
        title = e.findtext(atom + "title") or ""
        english = re.search(r"[(\uff08]([ -~]+)[)\uff09]\s*$", title)        # "Chinese (English)": keep the English
        title = english.group(1) if english else title
        down = re.search(r"(?<!partially )(not |un)available|full outage", title, re.I)
        found.append(("maint" if status == "ongoing" else "major" if down else "minor", plain(title)))
    state, note = min(found, key=lambda f: RANK[f[0]]) if found else ("ok", "")
    return {"state": state, "note": note}

def fetch_one(url, component):
    if url.split("?")[0].endswith(".atom"):
        req = urllib.request.Request(url, headers={"User-Agent": "azoth-aistatus", "Accept": "application/atom+xml"})
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as r:
            data = r.read(3_000_001)
        if len(data) > 3_000_000:
            raise ValueError("response too large")
        return parse_feed(data)
    return parse_summary(http_json(url, FETCH_TIMEOUT, 3_000_000), component)

class Board:
    """The last known state of every service. A page that fails to answer keeps its old state for a while."""
    def __init__(self, fetch=fetch_one, now=time.time):
        self.fetch, self.now, self.known = fetch, now, {}
    def refresh(self, watch, keep_s):
        answered = 0
        for label, url, comp in watch:
            try:
                got = self.fetch(url, comp)
                self.known[label] = dict(got, at=self.now(), url=url)
                answered += 1
            except Exception as e:
                old = self.known.get(label)
                if not old or old["url"] != url or old["state"] == "unknown" or self.now() - old["at"] > keep_s:
                    self.known[label] = {"state": "unknown", "note": plain(type(e).__name__), "at": self.now(), "url": url}
        if not answered:
            raise OSError("no status page answered")
        return dict(self.known)

# ---------------------------------------------------------------- the app
OPTION_DEFAULTS = {"services": [], "every": 5, "beep": False}

class App:
    def __init__(self, now=time.time, fetch=fetch_one, options=None, persist=True):
        self.now, self.persist = now, persist
        self.opts = dict(OPTION_DEFAULTS, **(options or {}))
        self.watch = watch_list(self.opts["services"])
        self.board = Board(fetch, now)
        self.poller = Poller(self._fetch, self._every())
        self.view, self.sel, self.touched, self.before = "board", 0, -1e9, {}
        self.read_at = 0.0

    def _every(self):
        return 60 * (self.opts["every"] if self.opts["every"] in (3, 5, 10) else 5)

    def _reload(self):
        """Settings changed on the store page: a different list of services is asked about at once."""
        if not self.persist:
            return
        self.opts = load_options(OPTION_DEFAULTS)
        watch = watch_list(self.opts["services"])
        self.poller.every = self._every()
        if watch != self.watch:
            self.watch = watch
            self.poller.poke()

    def _fetch(self):
        got = self.board.refresh(self.watch, self._every() * 2 + 60)
        worse = any(RANK[v["state"]] < 3 and self.before.get(k) == "ok" for k, v in got.items())
        if worse and self.opts["beep"]:
            beep((660, 120), (440, 180))
        self.before = {k: v["state"] for k, v in got.items()}
        return got

    def start(self):
        self._reload()
        self.poller.start()

    def stop(self):
        pass

    def states(self):
        known = dict(self.board.known)                                   # also the failures when nothing answers
        data = self.poller.get()[0] or {}
        out = []
        for label, url, _ in self.watch:
            v = known.get(label) or data.get(label)
            out.append(v if v and v.get("url") == url else None)
        return out

    def chosen(self, states, now):
        """The highlighted light: the one picked with the keys, else the troubled ones in turn, else none."""
        if now - self.touched < MANUAL_S:
            return self.sel % len(self.watch)
        bad = [i for i, v in enumerate(states) if v and v["state"] != "ok"]
        if bad:
            return bad[int(now / 4) % len(bad)]
        return int(now / 4) % len(self.watch) if self.view == "detail" else -1

    def on_key(self, key):
        now = self.now()
        if key == "F16":
            self.poller.poke()
            return
        shown = self.chosen(self.states(), now)
        if key == "F15":
            self.view = "detail" if self.view == "board" else "board"
            self.sel = max(0, shown)
        elif shown < 0:
            self.sel = 0 if key == "F13" else len(self.watch) - 1
        else:
            self.sel = (shown + (1 if key == "F13" else -1)) % len(self.watch)
        self.touched = now

    def snapshot(self):
        now = self.now()
        if now - self.read_at >= 5:
            self.read_at = now
            self._reload()
        states = self.states()
        sel = self.chosen(states, now)
        page = max(0, sel) // PER_PAGE
        lights = [{"name": w[0], "state": v["state"] if v else "wait", "note": v["note"] if v else ""}
                  for w, v in zip(self.watch, states)]
        have = [v["at"] for v in states if v and v["state"] != "unknown"]
        stamp = time.strftime("%H:%M", time.localtime(max(have))) if have else ""
        troubled = [x["state"] for x in lights if x["state"] in ("major", "minor", "maint")]
        unknown = sum(x["state"] == "unknown" for x in lights)
        waiting = any(x["state"] == "wait" for x in lights)
        moving = troubled or waiting
        return {"view": self.view, "lights": lights[page * PER_PAGE:(page + 1) * PER_PAGE], "sel": sel - page * PER_PAGE
                if sel >= 0 else -1, "page": page, "pages": (len(lights) + PER_PAGE - 1) // PER_PAGE,
                "issues": len(troubled), "worst": min(troubled, key=lambda s: RANK[s]) if troubled else "",
                "unknown": unknown, "wait": waiting, "stamp": stamp,
                "old": bool(have) and now - max(have) > self._every() * 2 + 60,
                "t": int(now) if moving else int(now) // 4 % 2, "sample": getattr(self, "sample", False)}

# ---------------------------------------------------------------- drawing
def sky(cv):
    viz_h = 76
    for y in range(viz_h):
        f = y / (viz_h - 1.0)
        cv.rect(X0, y, X1 - X0 + 1, 1, tuple(int(a + (b - a) * f * f) for a, b in zip(SKY_TOP, SKY_LOW)))
    cv.rect(X0, viz_h, X1 - X0 + 1, H - viz_h, (14, 12, 20))
    cv.rect(X0, viz_h, X1 - X0 + 1, 1, (92, 76, 112))

def signal(cv, cx, cy, r, state, t, across=True, selected=False):
    """A three-lamp signal head centred on (cx, cy), lamps side by side (or one above the other); r = lamp radius."""
    step = r * 2 + 2
    long, short = int(step * 3 + 3), int(r * 2 + 5)
    w, h = (long, short) if across else (short, long)
    x, y = int(cx - w / 2.0 + 0.5), int(cy - h / 2.0 + 0.5)
    if selected:
        cv.rrect(x - 2, y - 2, w + 4, h + 4, short / 2.0 + 2, LABEL)
    cv.rrect(x, y, w, h, short / 2.0, (24, 24, 32))
    lit = {"major": 0, "minor": 1, "maint": 1, "ok": 2}.get(state)
    mx, my = x + w / 2.0, y + h / 2.0
    spots = [(mx + (i - 1) * step, my) if across else (mx, my + (i - 1) * step) for i in range(3)]
    for i, (lx, ly) in enumerate(spots):
        if i != lit:
            dark = tuple(v // 6 + 14 for v in LAMPS[i])
            cv.dot(lx, ly, r, (LABEL2 if t % 3 == i else (52, 52, 62)) if state == "wait" else dark)
    if lit is not None:
        lx, ly = spots[lit]
        cv.dot(lx, ly, r + 3.0, LAMPS[lit], 0.2 if state == "ok" or t % 2 == 0 else 0.4)
        cv.dot(lx, ly, r, LAMPS[lit])
        cv.dot(lx - r * 0.3, ly - r * 0.34, r * 0.28, LABEL, 0.75)
    if state == "unknown":
        csmooth(cv, "?", int(my - r - 0.5), int(r * 2 + 2), LABEL, 0.2, int(mx))

def row_labels(cv, names, y, colours):
    """The names under one gantry: centred on their lights when there is room, pushed apart when one is long, and only
    cut (the longest first) when the three together are wider than the screen."""
    sizes = [fit_size(n, 38, (7, 6), 0.15) for n in names]
    shown = list(names)
    wide = [smooth_width(n, z, 0.15) for n, z in zip(shown, sizes)]
    keep = [len(n) for n in names]
    while sum(wide) + 3 * (len(wide) - 1) > X1 - X0 - 1:
        i = wide.index(max(wide))
        keep[i] -= 1
        shown[i] = names[i][:keep[i]].rstrip() + ".."
        wide[i] = smooth_width(shown[i], sizes[i], 0.15)
    xs = [CX + (i - 1) * 38 - w / 2.0 for i, w in enumerate(wide)]
    for i in range(len(xs)):
        xs[i] = max(xs[i], xs[i - 1] + wide[i - 1] + 3 if i else X0 + 1)
    for i in reversed(range(len(xs))):
        xs[i] = min(xs[i], (xs[i + 1] - 3 if i + 1 < len(xs) else X1) - wide[i])
    for n, x, z, colour in zip(shown, xs, sizes, colours):
        draw_smooth(cv, n, x, y, z, colour, 0.15)

def headline(s):
    if s["wait"]:
        return "CHECKING", LABEL
    if s["old"]:
        return "OLD DATA", SYS_ORANGE
    if s["issues"]:
        return "%d ISSUE%s" % (s["issues"], "" if s["issues"] == 1 else "S"), TINT[s["worst"]]
    if s["unknown"]:
        return "%d NO ANSWER" % s["unknown"], GRAY1
    return "ALL CLEAR", LAMPS[2]

def render_detail(cv, s):
    i = max(0, s["sel"])
    x = s["lights"][i]
    cv.rect(33, 52, 3, 24, (74, 70, 92))
    signal(cv, 34.5, 34, 7, x["state"], s["t"], across=False)
    left = 50
    size = fit_size(x["name"], R - left, (11, 9, 7), 0.18)
    draw_smooth(cv, x["name"], left, 6, size, LABEL, 0.18)
    word = WORDS.get(x["state"], "CHECKING")
    cv.rrect(left, 21, smooth_width(word, 6, 0.19) + 8, 11, 5, TINT.get(x["state"], GRAY2))
    draw_smooth(cv, word, left + 4, 24, 6, (12, 10, 20), 0.19)
    note = x["note"] or {"ok": "NO INCIDENT IS REPORTED", "wait": "ASKING THE STATUS PAGE"}.get(
        x["state"], "SEE THE STATUS PAGE FOR MORE")
    if x["state"] == "unknown":                                  # the note is then an error's class name: not for reading
        note = "THE PAGE COULD NOT BE READ"
    lines = wrap_text(note, 14)
    if len(lines) > 4:
        lines = lines[:3] + [lines[3][:12] + ".."]
    for n, line in enumerate(lines):
        draw_text(cv, line, left, 37 + n * 9, 1, (222, 214, 240))
    if s["stamp"]:
        draw_smooth(cv, "SAMPLE DATA" if s.get("sample") else "AS OF " + s["stamp"], left, 79, 6, GRAY1, 0.17)

def render(s):
    cv = Canvas()
    sky(cv)
    if s["view"] == "detail":
        render_detail(cv, s)
        return cv
    text, colour = headline(s)
    draw_smooth(cv, text, L, 2, 8, colour, 0.19)
    if s["pages"] > 1:
        rsmooth(cv, "%d/%d" % (s["page"] + 1, s["pages"]), R, 2, 7, LABEL2, 0.16)
    else:
        rsmooth(cv, "SAMPLE" if s.get("sample") else s["stamp"] or "AI", R, 2, 7, LABEL2, 0.16)
    steel = (92, 86, 116)
    cv.rect(X0 + 1, 13, 2, 63, steel)                            # two gantries over the road, three signals on each
    cv.rect(X1 - 2, 13, 2, 63, steel)
    for row in range((len(s["lights"]) + 2) // 3):
        cv.rect(X0 + 1, 13 + row * 31, X1 - X0 - 1, 2, steel)
    for i, x in enumerate(s["lights"]):
        row, col = divmod(i, 3)
        cx, top = CX + (col - 1) * 38, 13 + row * 31
        cv.rect(cx - 9, top + 2, 1, 4, steel)
        cv.rect(cx + 9, top + 2, 1, 4, steel)
        signal(cv, cx, top + 12, 4.2, x["state"], s["t"], selected=i == s["sel"])
    for first in range(0, len(s["lights"]), 3):
        three = s["lights"][first:first + 3]
        row_labels(cv, [x["name"] for x in three], 13 + first // 3 * 31 + 22,
                   [LABEL if first + i == s["sel"] else (196, 190, 218) for i in range(len(three))])
    if s["sel"] >= 0:
        x = s["lights"][s["sel"]]
        word = WORDS.get(x["state"], "CHECKING")
        csmooth(cv, word, 79, 6, TINT.get(x["state"], LABEL2), 0.19)
    else:
        csmooth(cv, "PUBLIC STATUS PAGES", 79, 6, GRAY1, 0.17)
    return cv

# ---------------------------------------------------------------- samples, previews, demo, checks
def summary(indicator, incident="", parts=()):
    return {"page": {"name": "sample"}, "status": {"indicator": indicator, "description": "sample"},
            "components": [{"id": "c%d" % i, "name": n, "status": st} for i, (n, st) in enumerate(parts)],
            "incidents": [{"name": incident, "status": "investigating", "components": []}] if incident else []}

def sample_feed(*entries):
    """The shape of DeepSeek's feed (checked 2026-12-25) with invented incidents: (title, status) pairs."""
    body = "".join("<entry><title>%s</title><updated>2026-12-01T10:00:00+08:00</updated><id>urn:sample:%d</id><summary "
                   "type=\"html\">&lt;p&gt;&lt;strong&gt;Status:&lt;/strong&gt; %s&lt;/p&gt;&lt;p&gt;sample&lt;/p&gt;"
                   "</summary></entry>" % (title, i, status) for i, (title, status) in enumerate(entries))
    return ('<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Sample</title>'
            "%s</feed>" % body).encode("utf-8")

def sample_app(states, t=1_800_000_000.0, **options):
    """An app whose status pages answer from `states`: {label: (indicator, incident)}; a missing label fails."""
    clock = [t]

    def fetch(url, comp):
        for label, (base, part) in SERVICES.items():
            if url.startswith(base) and comp == part:
                if label not in states:
                    raise OSError("unreachable")
                ind, inc = states[label]
                if comp:
                    st = {"none": "operational", "minor": "degraded_performance", "major": "major_outage"}[ind]
                    return parse_summary(summary("none", inc and inc + " COPILOT", [("Copilot", st)]), comp)
                return parse_summary(summary(ind, inc))
        raise OSError("unknown page")
    a = App(now=lambda: clock[0], fetch=fetch, options=options, persist=False)
    a.sample = True                                            # the screen says so: the incidents here are invented

    def refresh():
        try:
            a.poller.data = a._fetch()
        except OSError:
            pass
    return a, clock, refresh

ALL_GOOD = {n: ("none", "") for n in DEFAULT}
ONE_DOWN = dict(ALL_GOOD, COHERE=("minor", "Delayed responses for some requests"))
TWO_DOWN = dict(ONE_DOWN, GROQ=("major", "Elevated error rates on the API"))

def previews():
    a, clock, refresh = sample_app(ALL_GOOD)
    refresh()
    good = a.snapshot()
    b, clock, refresh = sample_app(TWO_DOWN)
    refresh()
    bad = b.snapshot()
    b.on_key("F15")
    detail = b.snapshot()
    return [("1_clear.png", good), ("2_issues.png", bad), ("3_detail.png", detail)]

def demo():
    a, clock, refresh = sample_app(ALL_GOOD)
    frames = [a.snapshot()]
    clock[0] += 1
    frames.append(a.snapshot())
    refresh()
    states = {5: ONE_DOWN, 10: TWO_DOWN, 22: ONE_DOWN}
    for i in range(2, 26):
        clock[0] += 1
        if i in states:
            a.board.fetch = sample_app(states[i])[0].board.fetch
            refresh()
        if i in (16, 22):
            a.on_key("F15")
        frames.append(a.snapshot())
    return frames

def sim():
    ok = [True]
    def check(name, got, want):
        if got != want:
            ok[0] = False
            print("aistatus sim FAIL %s: got %r want %r" % (name, got, want))
    check("overall states", [parse_summary(summary(i))["state"] for i in ("none", "minor", "major", "critical", "x")],
          ["ok", "minor", "major", "major", "unknown"])
    check("incident name", parse_summary(summary("minor", "Slow [API] \u2013 it\u2019s us"))["note"], "SLOW (API) - IT'S US")
    j = summary("major", "Actions are delayed", [("Actions", "major_outage"), ("Copilot", "operational")])
    check("component only", parse_summary(j, "copilot"), {"state": "ok", "note": ""})
    j = summary("minor", "Copilot is slow", [("Copilot", "partial_outage"), ("Copilot AI Model Providers", "operational")])
    check("worst component", parse_summary(j, "copilot"), {"state": "minor", "note": "COPILOT IS SLOW"})
    # some live pages (checked 2026-12-25) send only these keys: no "incidents" at all
    check("a short summary", parse_summary({"page": {"name": "sample"}, "status": {"description": "All Systems Operational",
          "indicator": "none"}, "components": [{"id": "1", "name": "API", "status": "operational"}]}), {"state": "ok", "note": ""})
    for bad in ([], {"page": 1}, "x"):
        try:
            parse_summary(bad)
            check("rejects %r" % (bad,), "accepted", "ValueError")
        except ValueError:
            pass
    half = "\u670d\u52a1\uff08Sample API Partially Unavailable\uff09"
    check("feed: finished incidents", parse_feed(sample_feed((half, "Resolved"), ("Old work", "Completed"),
          ("Next week", "Scheduled"))), {"state": "ok", "note": ""})
    check("feed: an open incident", parse_feed(sample_feed((half, "Investigating"), ("Older", "Resolved"))),
          {"state": "minor", "note": "SAMPLE API PARTIALLY UNAVAILABLE"})
    check("feed: the worst counts", [parse_feed(sample_feed((half, "Monitoring"), (t, "Identified")))["state"]
          for t in ("Web Service is not available", "API Unavailable", "API Degraded Performance")],
          ["major", "major", "minor"])
    check("feed: maintenance and empty", [parse_feed(sample_feed(("Work", "Ongoing")))["state"],
          parse_feed(sample_feed())["state"]], ["maint", "ok"])
    for bad in (b"<html></html>", b"oops", b'<!DOCTYPE x [<!ENTITY a "b">]><feed/>',
                sample_feed(("x", "Resolved")).replace(b"Status:", b"State:")):
        try:
            parse_feed(bad)
            check("feed rejects %r" % bad[:30], "accepted", "ValueError")
        except ValueError:
            pass
    check("default list", [w[0] for w in watch_list([])], list(DEFAULT))
    check("DeepSeek is read from its feed", [w[1] for w in watch_list(["deepseek"])],
          ["https://status.deepseek.com/feed.atom?lang=en"])
    got = watch_list(["claude", "Nope", "My API|https://status.example.com/", "Plain|http://x.example.com", "claude"])
    check("own list", [(w[0], w[1]) for w in got],
          [("CLAUDE", "https://status.claude.com/api/v2/summary.json"),
           ("MY API", "https://status.example.com/api/v2/summary.json")])
    check("a Chinese name is kept", [w[0] for w in watch_list(["我的服務|https://status.example.com"])], ["SITE 1"])

    a, clock, refresh = sample_app(ALL_GOOD)
    check("waiting", (a.snapshot()["wait"], a.snapshot()["lights"][0]["state"]), (True, "wait"))
    refresh()
    s = a.snapshot()
    check("all clear", (headline(s)[0], s["sel"]), ("ALL CLEAR", -1))
    a.board.fetch = sample_app(TWO_DOWN)[0].board.fetch
    refresh()
    s = a.snapshot()
    check("two issues", (headline(s)[0], s["worst"], s["lights"][s["sel"]]["state"] != "ok"), ("2 ISSUES", "major", True))
    a.on_key("F13")
    first = a.snapshot()["sel"]
    a.on_key("F14")
    a.on_key("F14")
    check("keys move", a.snapshot()["sel"], (first - 2) % 6)
    a.on_key("F15")
    check("detail", a.snapshot()["view"], "detail")
    a.board.fetch = sample_app({})[0].board.fetch
    refresh()
    check("short outage of a page keeps the light", a.snapshot()["lights"][0]["state"], "ok")
    clock[0] += 3600
    refresh()
    check("then dark", a.snapshot()["lights"][0]["state"], "unknown")
    dead, _, again = sample_app({})
    again()
    s = dead.snapshot()
    check("never answered", (headline(s)[0], s["stamp"]), ("6 NO ANSWER", ""))
    many, _, again = sample_app(dict(ALL_GOOD, ELEVENLABS=("none", "")), services=list(DEFAULT) + ["ELEVENLABS"])
    again()
    check("second page", many.snapshot()["pages"], 2)
    many.on_key("F14")
    check("wraps to it", (many.snapshot()["page"], many.snapshot()["sel"]), (1, 0))
    check("keys are chords only", (all(0x7C <= k <= 0x7F for k in KEYS), QUIT_KEY), (True, False))
    wide = dict(previews()[0][1], lights=[{"name": n, "state": "ok", "note": ""}
                                          for n in ("ELEVENLABS", "DEEPSEEK", "WWWWWWWWWWWW")])
    snaps = [a.snapshot(), dead.snapshot(), many.snapshot(), wide] + [p[1] for p in previews()] + demo()
    dead.view = "detail"
    for snap in snaps + [dead.snapshot()]:
        cv = render(snap)
        for x in (0, X0 - 1, X1 + 1, W - 1):
            if any(cv.px[(y * W + x) * 3 + k] for y in range(H) for k in range(3)):
                check("safe area column %d" % x, "drawn", "black")
                break
    print("aistatus sim: %s" % ("ok" if ok[0] else "FAIL"))
    return ok[0]
