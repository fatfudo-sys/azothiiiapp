"""ROG AZOTH II Public Holidays.

The next public holiday of a country: its name, the date and weekday, and how many days are left. Browse on
through the holidays of the coming twelve months. A holiday kept only in parts of the country is marked.
Keys (only these are swallowed, normal typing is untouched; hold F9/F10 to browse quickly):
  F9 next holiday   F10 previous holiday   F11 next country   F12 quit
Holidays: Nager.Date (date.nager.at, free, no key; only the country code is sent), fetched every 12 hours.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, unicodedata
# uses: net
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+DOWN": "F11", "INS+ENTER": "F11"}
URL = "https://date.nager.at/api/v3/NextPublicHolidays/%s"
POLL_S = 12 * 3600
ACCENT = SYS_PINK
COUNTRIES = (("US", "UNITED STATES"), ("GB", "UNITED KINGDOM"), ("CA", "CANADA"), ("AU", "AUSTRALIA"),
             ("NZ", "NEW ZEALAND"), ("IE", "IRELAND"), ("DE", "GERMANY"), ("FR", "FRANCE"), ("ES", "SPAIN"),
             ("IT", "ITALY"), ("NL", "NETHERLANDS"), ("SE", "SWEDEN"), ("PL", "POLAND"), ("JP", "JAPAN"),
             ("KR", "SOUTH KOREA"), ("CN", "CHINA"), ("HK", "HONG KONG"), ("SG", "SINGAPORE"), ("BR", "BRAZIL"),
             ("MX", "MEXICO"), ("ZA", "SOUTH AFRICA"))
CODES = [c for c, _ in COUNTRIES]
WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
TYPE = (14, 12, 11, 10, 9, 8, 7)                         # sizes to try for the holiday's name, largest first
BOX_W, BOX_TOP, BOX_H = R - L + 1, 13, 30                # where the name goes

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
def valid_code(cc):
    """A saved country code as it is sent: two letters A-Z in upper case, or US for anything else."""
    cc = cc.strip().upper() if isinstance(cc, str) else ""
    return cc if len(cc) == 2 and cc.isascii() and cc.isalpha() else "US"

def fetch(cc):
    """The answer for a country as parsed JSON; [] for a country the service does not know (it answers 204, empty)."""
    req = urllib.request.Request(URL % cc, headers={"User-Agent": "Mozilla/5.0 (azoth-%s)" % APP,
                                                    "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = r.read(1_000_001)
    if len(data) > 1_000_000:
        raise ValueError("response too large")
    return json.loads(data.decode("utf-8")) if data.strip() else []

def parse(j):
    """Nager.Date's list -> [(date as YYYY-MM-DD, name, True if only some regions keep it)], by date, no repeats."""
    out = set()
    for h in j if isinstance(j, list) else ():
        if not isinstance(h, dict):
            continue
        name = clean(h.get("name")) or clean(h.get("localName"))
        try:
            day = datetime.date.fromisoformat(h.get("date")).isoformat()
        except (TypeError, ValueError):
            continue
        if name:
            out.add((day, name, h.get("global") is False))
    return sorted(out)

def left_text(days):
    return "TODAY" if days <= 0 else "TOMORROW" if days == 1 else "IN %d DAYS" % days

class App:
    def __init__(self, today=datetime.date.today, now=time.time, mono=time.monotonic, persist=True):
        self.today, self.now, self.mono, self.persist = today, now, mono, persist
        d = {"country": "US"}
        self.s = load_settings(d) if persist else d
        self.s["country"] = valid_code(self.s["country"])
        self.poller = Poller(self._fetch, POLL_S, 300)
        self.idx, self.n = 0, 0
        self.hint_until = mono() + 8
    def start(self):
        self.poller.start()
    def stop(self): pass
    def _fetch(self):
        cc = self.s["country"]
        return dict(cc=cc, days=parse(fetch(cc)))
    def on_key(self, key):
        n = self.n or 1
        if key == "F9":
            self.idx = (self.idx + 1) % n
        elif key == "F10":
            self.idx = (self.idx - 1) % n
        elif key == "F11":                               # a code set by hand in the save file is left at the first key
            cc = self.s["country"]
            self.s["country"] = CODES[(CODES.index(cc) + 1) % len(CODES)] if cc in CODES else CODES[0]
            self.idx = 0
            if self.persist:
                save_settings(self.s)
            self.poller.poke()
        self.hint_until = self.mono() + 5
    def view(self, data, at, err):
        """The snapshot for the given poller state (kept separate so previews and checks can call it)."""
        cc, day = self.s["country"], self.today()
        base = dict(cc=cc, land=dict(COUNTRIES).get(cc, ""), hint=self.mono() < self.hint_until)
        if not data or data.get("cc") != cc:             # nothing yet for the chosen country
            self.n = 0
            return dict(base, wait=True, err=err)
        ahead = [h for h in data["days"] if h[0] >= day.isoformat()]      # what has passed since the fetch drops out
        n = self.n = len(ahead)
        base.update(wait=False, err=bool(err), old=self.now() - at > 3 * POLL_S, n=n)
        if not n:
            return dict(base, i=0)
        self.idx %= n
        iso, name, part = ahead[self.idx]
        d = datetime.date.fromisoformat(iso)
        return dict(base, i=self.idx + 1, name=name, part=part, left=(d - day).days,
                    date="%s %d %s %d" % (WDAYS[d.weekday()], d.day, MONTHS[d.month - 1], d.year))
    def snapshot(self):
        data, at, err, _ = self.poller.get()
        return self.view(data, at, err)

def fit_hint(*options):
    """The first of the hints that fits the footer line (the last one if none does)."""
    return next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1])

def hint_text():
    """The key hint, with the chords as they are pressed here (worked out when drawn: the kit's INS table comes later)."""
    nxt, back, land = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
    return fit_hint("%s> %s< %s COUNTRY" % (nxt, back, land), "%s> %s COUNTRY" % (nxt, land))

def render(s):
    cv = Canvas()
    if s["wait"]:
        csmooth(cv, "HOLIDAYS", 10, 12, ACCENT, 0.17)
        land = s["land"] or s["cc"]
        csmooth(cv, land, 32, fit_size(land, R - L, (12, 10, 8)), LABEL)
        note = clip("NO DATA: " + s["err"].upper(), R - L, 7) if s["err"] else "LOADING"
        csmooth(cv, note, 52, 7, SYS_ORANGE if s["err"] else LABEL2)
        footer(cv, hint_text() if s["hint"] else "DATE.NAGER.AT", GRAY1 if s["hint"] else GRAY2)
        return cv
    warn = s["old"] or s["err"]
    right = "OLD" if s["old"] else "%s %d/%d" % (s["cc"], s["i"], s["n"]) if s["n"] else s["cc"]
    header(cv, "HOLIDAYS", ACCENT, right, SYS_ORANGE if warn else LABEL2)
    if not s["n"]:                                       # a country the service has nothing for
        csmooth(cv, "NO HOLIDAYS", 26, 11, LABEL)
        csmooth(cv, "LISTED FOR " + s["cc"], 44, 8, LABEL2)
        footer(cv, hint_text() if s["hint"] else ins_label("F11", INS_KEYS) + " NEXT COUNTRY")
        return cv
    size, lines, _ = fit_block(s["name"], BOX_W, BOX_H, TYPE, 0.16)
    pitch = pitch_of(size)
    y = BOX_TOP + (BOX_H - (len(lines) * pitch - (pitch - size))) // 2
    for ln in lines:
        csmooth(cv, ln, y, size, LABEL, 0.16)
        y += pitch
    csmooth(cv, s["date"], 47, 8, LABEL2, 0.15)
    left = left_text(s["left"])
    if s["left"] <= 0:                                   # the day itself: a pill in the accent
        w = smooth_width(left, 11, 0.17) + 16
        cv.rrect(CX - w // 2, 58, w, 17, 8.5, ACCENT)
        csmooth(cv, left, 61, 11, BLACK, 0.17)
    else:
        csmooth(cv, left, 60, 11, ACCENT, 0.17)
    if s["hint"]:
        footer(cv, hint_text())
    elif s["left"] > 0 or s["part"]:
        footer(cv, "IN PARTS OF " + s["cc"] if s["part"] else s["land"], GRAY1 if s["part"] else GRAY2)
    return cv

# a real answer for US (trimmed to the fields that are read, the long lists of states shortened)
SAMPLE = [
    {"date": "2026-12-25", "localName": "Christmas Day", "name": "Christmas Day", "countryCode": "US", "global": True,
     "counties": None, "types": ["Public", "Bank"]},
    {"date": "2027-01-01", "localName": "New Year's Day", "name": "New Year's Day", "countryCode": "US", "global": True},
    {"date": "2027-01-18", "localName": "Martin Luther King, Jr. Day", "name": "Martin Luther King, Jr. Day", "global": True},
    {"date": "2027-02-15", "localName": "Presidents Day", "name": "Presidents Day", "global": True, "counties": None},
    {"date": "2027-03-26", "localName": "Good Friday", "name": "Good Friday", "global": False, "counties": ["US-CT", "US-DE"]},
    {"date": "2027-05-31", "localName": "Memorial Day", "name": "Memorial Day", "global": True},
    {"date": "2027-06-18", "localName": "Juneteenth National Independence Day", "name": "Juneteenth National Independence Day",
     "global": True},
    {"date": "2027-07-05", "localName": "Independence Day", "name": "Independence Day", "global": True},
    {"date": "2027-09-06", "localName": "Labour Day", "name": "Labour Day", "global": True},
    {"date": "2027-10-11", "localName": "Columbus Day", "name": "Columbus Day", "global": False, "counties": ["US-AL"]},
    {"date": "2027-10-11", "localName": "Indigenous Peoples' Day", "name": "Indigenous Peoples' Day", "global": False},
    {"date": "2027-11-11", "localName": "Veterans Day", "name": "Veterans Day", "global": True},
    {"date": "2027-11-25", "localName": "Thanksgiving Day", "name": "Thanksgiving Day", "global": True}]

class FakeClock:
    def __init__(self, day=datetime.date(2026, 12, 2)):
        self.t, self.day = 1000.0, day
    def mono(self): return self.t
    def today(self): return self.day

def _app(cc="US"):
    c = FakeClock()
    a = App(today=c.today, now=c.mono, mono=c.mono, persist=False)
    a.s["country"] = cc
    a.hint_until = 0
    return a, c

def previews():
    data = dict(cc="US", days=parse(SAMPLE))
    a, c = _app()
    one = a.view(data, 1000.0, "")
    a.idx = 6
    two = a.view(data, 1000.0, "")
    b, c = _app("JP")
    c.day = datetime.date(2027, 1, 1)
    jp = [{"date": "2027-01-01", "localName": "元日", "name": "New Year's Day", "global": True},
          {"date": "2027-01-11", "localName": "成人の日", "name": "Coming of Age Day", "global": True}]
    three = b.view(dict(cc="JP", days=parse(jp)), 1000.0, "")
    return [("1_next.png", one), ("2_browse.png", two), ("3_today.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    days = parse(SAMPLE)
    check("all thirteen, by date", (len(days), days[0], days[2]),
          (13, ("2026-12-25", "CHRISTMAS DAY", False), ("2027-01-18", "MARTIN LUTHER KING, JR. DAY", False)))
    check("regional ones are marked; two on one day both stay", [h for h in days if h[2]],
          [("2027-03-26", "GOOD FRIDAY", True), ("2027-10-11", "COLUMBUS DAY", True),
           ("2027-10-11", "INDIGENOUS PEOPLES' DAY", True)])
    odd = [{"date": "2027-02-30", "name": "No such day"}, {"date": None, "name": "No date"}, {"name": "Nothing"},
           {"date": "2027-05-01", "name": "", "localName": "Fête du Travail"}, {"date": "2027-05-01", "name": None},
           {"date": "2027-01-01", "name": "New Year"}, {"date": "2027-01-01", "name": "New Year"}, "x", None, 7,
           {"date": "2027-08-15", "name": "光復節", "localName": "光復節"}]
    check("odd entries: skipped, repeats merged, the local name as a fallback", parse(odd),
          [("2027-01-01", "NEW YEAR", False), ("2027-05-01", "FETE DU TRAVAIL", False)])
    check("odd answers", [parse(x) for x in (None, {}, "", [], {"status": 404})], [[]] * 5)
    check("country codes", [valid_code(x) for x in ("de", " gb ", "USA", "", "1x", None, "日本", "TW")],
          ["DE", "GB", "US", "US", "US", "US", "US", "TW"])
    check("every built-in country is a valid code with a drawable name",
          all(valid_code(c) == c and clean(n) == n for c, n in COUNTRIES) and len(set(CODES)) == len(CODES), True)
    check("left_text", [left_text(n) for n in (-1, 0, 1, 2, 23, 365)],
          ["TODAY", "TODAY", "TOMORROW", "IN 2 DAYS", "IN 23 DAYS", "IN 365 DAYS"])
    check("the hint fits the line", smooth_width(hint_text(), 7) <= R - L + 1, True)
    a, c = _app()
    v = a.view(None, 0.0, "URLError")
    check("nothing yet", (v["wait"], v["err"], v["cc"], v["land"]), (True, "URLError", "US", "UNITED STATES"))
    data = dict(cc="US", days=days)
    v = a.view(data, 1000.0, "")
    check("the next holiday", (v["i"], v["n"], v["name"], v["date"], v["left"], v["part"], v["old"]),
          (1, 13, "CHRISTMAS DAY", "FRI 25 DEC 2026", 23, False, False))
    a.on_key("F10")
    v = a.view(data, 1000.0, "")
    check("F10 goes back round the start", (v["i"], v["name"], v["left"]), (13, "THANKSGIVING DAY", 358))
    a.on_key("F9"); a.on_key("F9")
    v = a.view(data, 1000.0, "")
    check("F9 goes on", (v["i"], v["date"], v["left"], v["hint"]), (2, "FRI 1 JAN 2027", 30, True))
    c.day = datetime.date(2027, 1, 1); a.idx = 0
    v = a.view(data, 1000.0, "")
    check("days that have passed drop out without a new fetch", (v["n"], v["name"], v["left"]), (12, "NEW YEAR'S DAY", 0))
    c.day = datetime.date(2027, 11, 25); a.idx = 5
    v = a.view(data, 1000.0, "")
    check("the cursor stays inside a list that got shorter", (v["i"], v["n"], v["name"]), (1, 1, "THANKSGIVING DAY"))
    c.day = datetime.date(2027, 11, 26)
    v = a.view(data, 1000.0, "")
    check("all passed: nothing listed", (v["n"], v["i"], v["wait"]), (0, 0, False))
    a.on_key("F9"); a.on_key("F10")
    check("keys on an empty list do no harm", a.idx, 0)
    c.day = datetime.date(2026, 12, 2)
    c.t += 3 * POLL_S + 1
    v = a.view(data, 1000.0, "URLError")
    check("old data is flagged", (v["old"], v["err"], v["name"]), (True, True, "CHRISTMAS DAY"))
    a.idx = 3; a.on_key("F11")
    v = a.view(data, 1000.0, "")
    check("F11: next country, which waits for its own data", (a.s["country"], a.idx, v["wait"], v["land"]),
          ("GB", 0, True, "UNITED KINGDOM"))
    v = a.view(dict(cc="GB", days=[]), c.t, "")
    check("a country with nothing listed", (v["wait"], v["n"]), (False, 0))
    for _ in range(len(CODES) - 1):
        a.on_key("F11")
    check("the countries go round", a.s["country"], "US")
    b, c = _app("TW")
    check("a code from the save file is kept", b.view(None, 0.0, "")["cc"], "TW")
    b.on_key("F11")
    check("and F11 leaves it for the list", b.s["country"], "US")
    for name in [h[1] for h in days] + ["A" * 60, "DAY OF THE " + "VERY " * 30 + "LONG NAME"]:
        size, lines, whole = fit_block(name, BOX_W, BOX_H, TYPE, 0.16)
        check("name fits its box: " + name[:16],
              (all(smooth_width(ln, size, 0.16) <= BOX_W for ln in lines),
               len(lines) * pitch_of(size) - (pitch_of(size) - size) <= BOX_H, bool(lines)), (True, True, True))
    shots = [x[1] for x in previews()] + [v, a.view(None, 0.0, ""), a.view(None, 0.0, "HTTPError"), b.view(None, 0.0, "")]
    one = previews()[0][1]
    shots += [dict(one, hint=True), dict(one, part=True), dict(one, left=1), dict(one, name="A" * 200, old=True),
              dict(v, hint=True)]
    for sn in shots:
        render(sn)
    print("holidays sim:", "ok" if ok else "FAILED")
    return ok
