"""ROG AZOTH II On This Day.

What happened on today's date in history: the year, large, and the event in a sentence. A handful of short events
are picked for the day and shown in turn, oldest first, a new one every 20 seconds.
Keys (only these are swallowed, normal typing is untouched; hold to browse quickly):
  F9 next event   F10 previous event   F12 quit
Events: Wikipedia's "On this day" feed (en.wikipedia.org REST API, text under CC BY-SA), fetched once a day
and again when the date changes.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, unicodedata
# uses: net
KEYS = {0x78: "F9", 0x79: "F10"}
REPEAT = (0x78, 0x79)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10"}
URL = "https://en.wikipedia.org/api/rest_v1/feed/onthisday/events/%02d/%02d"
POLL_S, ROTATE_S, KEEP = 86400, 20, 8
ACCENT = SYS_YELLOW
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
TYPE = (10, 9, 8, 7)                                     # sizes to try for the event, largest first
BOX_W, BOX_TOP, BOX_H = R - L + 1, 22, 52                # where the event's text goes

# characters the typeface lacks, turned into ones it has (everything else unknown is dropped)
SWAP = {chr(0x2013): "-", chr(0x2014): "-", chr(0x2018): "'", chr(0x2019): "'", chr(0x201C): "'", chr(0x201D): "'",
        '"': "'", chr(0xA0): " ", chr(0x2026): "...", ";": ",", "[": "(", "]": ")", chr(0xA3): "GBP ",
        chr(0x20AC): "EUR ", "\n": " ", "\t": " ", "|": "/"}
DRAWABLE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?$=<>()#&_")

def clean(s):
    """Any text -> upper case in the characters this screen can draw: accents folded away, the rest dropped."""
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", "".join(SWAP.get(ch, ch) for ch in s)).upper()
    return " ".join("".join(ch for ch in s if ch in DRAWABLE).split())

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
    """(size, lines, whole): the largest size at which the wrapped text fits the box. If none does, the smallest size
    with the text cut off and '...' at the end (whole is then False)."""
    for size in sizes:
        lines = wrap_px(text, width, size, weight)
        if lines is not None and len(lines) * pitch_of(size) - (pitch_of(size) - size) <= height:
            return size, lines, True
    size = sizes[-1]
    lines = wrap_px(text, width, size, weight, cut=True)
    rows = max(1, (height + pitch_of(size) - size) // pitch_of(size))
    if len(lines) <= rows:
        return size, lines, True
    lines = lines[:rows]
    last = lines[-1]
    while last and smooth_width(last + "...", size, weight) > width:
        last = last[:-1]
    lines[-1] = last.rstrip(" ,.:-") + "..."
    return size, lines, False

def clip(s, width, size, weight=0.15):
    """The text shortened until it is at most `width` pixels wide."""
    while s and smooth_width(s, size, weight) > width:
        s = s[:-1].rstrip()
    return s
def parse(j):
    """The feed's JSON -> [(year, text)] of every usable event (text cleaned for this screen)."""
    out, seen = [], set()
    events = j.get("events") if isinstance(j, dict) else None
    for e in events if isinstance(events, list) else ():
        if not isinstance(e, dict):
            continue
        year, text = e.get("year"), clean(e.get("text"))
        if type(year) is not int or not -9999 <= year <= 9999 or len(text) < 8 or (year, text) in seen:
            continue
        seen.add((year, text))
        out.append((year, text))
    return out

def fits(text):
    return fit_block(text, BOX_W, BOX_H, TYPE)[2]

def pick(events, keep=KEEP):
    """A handful for the day, oldest first: events short enough to be shown whole, spread over the years; if there
    are too few of those, the shortest of the others fill up (they are shown cut off)."""
    good = sorted(e for e in events if fits(e[1]))
    if len(good) > keep:                                 # evenly spaced through history, always with both ends
        good = [good[i * (len(good) - 1) // (keep - 1)] for i in range(keep)] if keep > 1 else good[:1]
    rest = sorted((e for e in events if e not in good and not fits(e[1])), key=lambda e: (len(e[1]), e))
    return sorted(good + rest[:max(0, keep - len(good))])

def year_text(year):
    return "%d BC" % -year if year < 0 else str(year)

def ago_text(years):
    return "THIS YEAR" if years <= 0 else "1 YEAR AGO" if years == 1 else "%d YEARS AGO" % years

class App:
    def __init__(self, today=datetime.date.today, now=time.time, mono=time.monotonic, persist=True):
        self.today, self.now, self.mono, self.persist = today, now, mono, persist     # no settings: nothing is saved
        self.poller = Poller(self._fetch, POLL_S, 300)
        self.idx, self.next_at, self.n = 0, mono() + ROTATE_S, 0
        self.asked, self.ver = None, -1
        self.hint_until = mono() + 8
    def start(self):
        d = self.today()
        self.asked = (d.month, d.day)                    # the poller's first fetch is for this date
        self.poller.start()
    def stop(self): pass
    def _fetch(self):
        d = self.today()
        events = pick(parse(http_json(URL % (d.month, d.day), limit=4_000_000)))
        if not events:
            raise ValueError("no events")
        return dict(md=(d.month, d.day), events=events)
    def on_key(self, key):
        m, n = self.mono(), self.n or 1
        if key == "F9":
            self.idx = (self.idx + 1) % n
        elif key == "F10":
            self.idx = (self.idx - 1) % n
        self.next_at = m + ROTATE_S                      # the event just chosen stays for a full turn
        self.hint_until = m + 5
    def due(self):
        """True once for each new date: the day has changed, so the events must be fetched again."""
        d = self.today()
        md = (d.month, d.day)
        if self.asked is None or md == self.asked:
            return False
        self.asked = md
        return True
    def view(self, data, at, err, ver=0):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        m, d = self.mono(), self.today()
        hint = m < self.hint_until
        if not data or not data.get("events"):
            return dict(wait=True, err=err, hint=hint, date="%02d %s" % (d.day, MONTHS[d.month - 1]))
        events = data["events"]
        n = self.n = len(events)
        if ver != self.ver:                              # another day's list starts at its first event
            self.ver, self.idx, self.next_at = ver, 0, m + ROTATE_S
        if m >= self.next_at:
            steps = int((m - self.next_at) // ROTATE_S) + 1
            self.idx += steps; self.next_at += steps * ROTATE_S
        self.idx %= n
        year, text = events[self.idx]
        mo, day = data["md"]
        return dict(wait=False, err=bool(err), hint=hint, year=year_text(year), ago=ago_text(d.year - year), text=text,
                    i=self.idx + 1, n=n, date="%02d %s" % (day, MONTHS[mo - 1]), old=(mo, day) != (d.month, d.day))
    def snapshot(self):
        if self.due():
            self.poller.poke()
        data, at, err, ver = self.poller.get()
        return self.view(data, at, err, ver)

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "ON THIS DAY", 10, 12, ACCENT, 0.17)
        csmooth(cv, s["date"], 32, 12, LABEL)
        note = clip("NO DATA: " + s["err"].upper(), R - L, 7) if s["err"] else "LOADING"
        csmooth(cv, note, 52, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, "EN.WIKIPEDIA.ORG", GRAY2)
        return cv
    # top line: the year large on the left; the page's name and the date, small, on the right
    side = smooth_width("ON THIS DAY", 7, 0.15)
    ysize = fit_size(s["year"], R - L - side - 5, (15, 13, 11, 9), 0.17)
    draw_smooth(cv, s["year"], L, 2 + (15 - ysize) // 2, ysize, ACCENT, 0.17)
    rsmooth(cv, "ON THIS DAY", R, 2, 7, LABEL2, 0.15)
    warn = s["old"] or s["err"]
    rsmooth(cv, "%s  %d/%d" % (s["date"], s["i"], s["n"]), R, 11, 7, SYS_ORANGE if warn else GRAY1, 0.15)
    size, lines, _ = fit_block(s["text"], BOX_W, BOX_H, TYPE)
    pitch = pitch_of(size)
    y = BOX_TOP + min(4, (BOX_H - (len(lines) * pitch - (pitch - size))) // 2)
    for ln in lines:
        draw_smooth(cv, ln, L, y, size, LABEL, 0.15)
        y += pitch
    hint = "%s NEXT  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))
    footer(cv, hint if s["hint"] else s["ago"], GRAY1)
    return cv

# part of a real answer for 2 December (each event trimmed to the fields that are read), plus entries that test the parser
SAMPLE = {"events": [
    {"text": "Cannabis is removed from the list of most dangerous drugs of the international drug control treaty by "
             "the UN Commission on Narcotic Drugs.", "year": 2020, "pages": []},
    {"text": "Enron files for Chapter 11 bankruptcy.", "year": 2001},
    {"text": "Colombian drug lord Pablo Escobar is shot and killed by police in Medellín.", "year": 1993},
    {"text": "Space Shuttle Columbia is launched on STS-35, carrying the ASTRO-1 spacelab observatory.", "year": 1990},
    {"text": "Fidel Castro becomes President of Cuba, replacing Osvaldo Dorticós Torrado.", "year": 1976},
    {"text": "Abu Dhabi, Ajman, Fujairah, Sharjah, Dubai, and Umm al-Quwain form the United Arab Emirates.", "year": 1971},
    {"text": "The United States Environmental Protection Agency begins operations.", "year": 1970},
    {"text": "In a nationally broadcast speech, Cuban leader Fidel Castro declares that he is a Marxist–Leninist "
             "and that Cuba will adopt Communism.", "year": 1961},
    {"text": "New York City's LaGuardia Airport opens.", "year": 1939},
    {"text": "Puyi becomes Emperor of China at the age of two.", "year": 1908},
    {"text": "Louis-Napoléon Bonaparte becomes Emperor of the French as Napoleon III.", "year": 1852},
    {"text": "Franz Joseph I becomes Emperor of Austria.", "year": 1848},
    {"text": "At Notre Dame Cathedral in Paris, Napoleon Bonaparte crowns himself Emperor of the French.", "year": 1804},
    {"text": "The University of Leipzig opens.", "year": 1409},
    {"text": "Pope Innocent IV arrives at Lyon for the First Council of Lyon.", "year": 1244},
    {"text": "Enron files for Chapter 11 bankruptcy.", "year": 2001},
    {"text": "No year here.", "year": None}, {"text": "A year as text.", "year": "1900"}, {"year": 1950},
    {"text": "日本", "year": 1700}, "not an event", None]}

class FakeClock:
    def __init__(self, day=datetime.date(2026, 12, 2)):
        self.t, self.day = 1000.0, day
    def mono(self): return self.t
    def today(self): return self.day

def _app():
    c = FakeClock()
    a = App(today=c.today, now=c.mono, mono=c.mono, persist=False)
    a.hint_until = 0
    return a, c

def previews():
    data = dict(md=(12, 2), events=pick(parse(SAMPLE)))
    a, c = _app()
    one = a.view(data, 0.0, "", 1)
    a.idx = max(range(len(data["events"])), key=lambda i: len(data["events"][i][1]))      # the longest of them
    two = a.view(data, 0.0, "", 1)
    a.idx = 2
    a.on_key("F9")
    three = a.view(data, 0.0, "", 1)
    return [("1_event.png", one), ("2_long.png", two), ("3_keys.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    ev = parse(SAMPLE)
    check("usable events: no repeats, no bad years, no empty text", (len(ev), ev[1], ev[2]),
          (15, (2001, "ENRON FILES FOR CHAPTER 11 BANKRUPTCY."),
           (1993, "COLOMBIAN DRUG LORD PABLO ESCOBAR IS SHOT AND KILLED BY POLICE IN MEDELLIN.")))
    check("odd answers give no events", [parse(x) for x in ({}, [], None, {"events": None}, {"events": "x"}, {"events": [1]})],
          [[]] * 6)
    chosen = pick(ev)
    check("a handful, oldest first, from both ends of history", (len(chosen), chosen[0][0], chosen[-1][0],
                                                               chosen == sorted(chosen)), (KEEP, 1244, 2001, True))
    check("all of them can be shown whole", all(fits(t) for _, t in chosen), True)
    long1, long2 = (1500, "LONG " * 40 + "END"), (1600, "LONG " * 30 + "END")
    few = pick([ev[1], long1, long2, ev[9]], 3)
    check("too few short ones: the shortest long one fills up", few, [long2, ev[9], ev[1]])
    check("fewer events than wanted", (pick(ev[1:3]), pick([]), pick(ev, 1)),
          (sorted(ev[1:3]), [], [min(e for e in ev if fits(e[1]))]))
    check("clean()", clean("Marxist–Leninist “x”  café;"), "MARXIST-LENINIST 'X' CAFE,")
    check("years", [year_text(y) for y in (1961, 800, -44)], ["1961", "800", "44 BC"])
    check("ago", [ago_text(y) for y in (65, 1, 0, -2, 2070)],
          ["65 YEARS AGO", "1 YEAR AGO", "THIS YEAR", "THIS YEAR", "2070 YEARS AGO"])
    for text in [t for _, t in ev] + [long1[1], "A" * 90, "X"]:
        size, lines, whole = fit_block(text, BOX_W, BOX_H, TYPE)
        check("block fits the box: " + text[:16],
              (all(smooth_width(ln, size) <= BOX_W for ln in lines),
               len(lines) * pitch_of(size) - (pitch_of(size) - size) <= BOX_H, bool(lines)), (True, True, True))
    check("a long one is cut with dots", fit_block(long1[1], BOX_W, BOX_H, TYPE)[1][-1][-3:], "...")
    a, c = _app()
    v = a.view(None, 0.0, "URLError")
    check("nothing yet", (v["wait"], v["err"], v["date"]), (True, "URLError", "02 DEC"))
    data = dict(md=(12, 2), events=chosen)
    v = a.view(data, 0.0, "", 1)
    check("first event", (v["year"], v["ago"], v["i"], v["n"], v["date"], v["old"]),
          ("1244", "782 YEARS AGO", 1, KEEP, "02 DEC", False))
    c.t += ROTATE_S - 1
    check("stays for its turn", a.view(data, 0.0, "", 1)["i"], 1)
    c.t += 1
    check("then the next", a.view(data, 0.0, "", 1)["i"], 2)
    c.t += ROTATE_S * (KEEP + 1)
    check("round the end after a long gap", a.view(data, 0.0, "", 1)["i"], 3)
    a.on_key("F10"); a.on_key("F10"); a.on_key("F10")
    check("F10 goes back round the start", a.view(data, 0.0, "", 1)["i"], KEEP)
    a.on_key("F9"); c.t += ROTATE_S - 1
    v = a.view(data, 0.0, "", 1)
    check("F9 goes on; the chosen one gets a full turn; the hint has ended", (v["i"], v["hint"]), (1, False))
    a.on_key("F11")
    check("F11 is not this page's key", (a.view(data, 0.0, "", 1)["i"], 0x7A in KEYS), (1, False))
    # the date changes
    a.asked = (12, 2)
    check("same day: nothing to fetch", a.due(), False)
    c.day = datetime.date(2026, 12, 3)
    check("a new day asks once", (a.due(), a.due()), (True, False))
    v = a.view(data, 0.0, "", 1)
    check("yesterday's list is marked until the new one arrives", (v["old"], v["date"]), (True, "02 DEC"))
    a.on_key("F9")
    v = a.view(dict(md=(12, 3), events=chosen[:3]), 0.0, "", 2)
    check("the new list starts at its first event", (v["old"], v["date"], v["i"], v["n"]), (False, "03 DEC", 1, 3))
    b, c = _app()
    check("before start nothing is asked", b.due(), False)
    b.on_key("F9"); b.on_key("F10")
    check("keys before any data do no harm", (b.idx, b.view({}, 0.0, "")["wait"]), (0, True))
    for _, sn in previews() + [("", v), ("", a.view(None, 0.0, "")), ("", a.view(None, 0.0, "HTTPError")),
                               ("", dict(v, old=True, year="1200 BC", text="A" * 300, hint=True))]:
        render(sn)
    print("onthisday sim:", "ok" if ok else "FAILED")
    return ok
