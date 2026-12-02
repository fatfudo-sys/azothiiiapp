"""ROG AZOTH II word clock.

The time written out in words, in steps of five minutes (IT IS TWENTY FIVE PAST FOUR). One to four small dots
count the minutes that have passed since that step, so 16:27 shows the same words with two dots lit.
A second style adds a line with the time in digits and the date.
Keys (only these are swallowed, normal typing is untouched):
  F9 style (words only / words with digits and date)   F10 colour theme   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
KEYS = {0x78: "F9", 0x79: "F10"}
REPEAT = ()
HOURS = ("TWELVE", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN", "ELEVEN")
STEPS = ("", "FIVE PAST", "TEN PAST", "QUARTER PAST", "TWENTY PAST", "TWENTY FIVE PAST", "HALF PAST",
         "TWENTY FIVE TO", "TWENTY TO", "QUARTER TO", "TEN TO", "FIVE TO")
WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
COLS = 9                                                 # characters that fit on one line at double size
# colour themes: the words, the hour word and lit dots
THEMES = ((WHITE, AMBER), (AMBER, WHITE), (CYAN, WHITE), (GREEN, WHITE), ((255, 110, 130), WHITE),
          ((150, 150, 160), (255, 110, 130)))

def words(h, m):
    """The time in words (without IT IS), and the minutes left over after the five-minute step (0..4)."""
    step, extra = divmod(m, 5)
    hour = HOURS[(h + (1 if step > 6 else 0)) % 12]      # "... TO" names the hour that comes next
    return (hour + " O'CLOCK" if step == 0 else STEPS[step] + " " + hour), extra

def layout(h, m):
    """The words as lines that fit the screen: a list of lines, each a list of (word, is it the hour)."""
    text, _ = words(h, m)
    ws = text.split()
    hour_at = 0 if ws[-1] == "O'CLOCK" else len(ws) - 1
    lines, cur, used = [], [], 0
    for i, w in enumerate(ws):
        if cur and used + 1 + len(w) > COLS:
            lines.append(cur); cur, used = [], 0
        used += len(w) + (1 if cur else 0)
        cur.append((w, i == hour_at))
    lines.append(cur)
    return lines

class App:
    def __init__(self, clock=datetime.datetime.now, persist=True, mono=time.monotonic):
        self.clock, self.persist, self.mono = clock, persist, mono
        d = {"style": 0, "theme": 0}
        self.s = load_settings(d) if persist else d
        self.s["style"] = 1 if self.s["style"] else 0
        self.s["theme"] %= len(THEMES)
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        if key == "F9":
            self.s["style"] ^= 1
        elif key == "F10":
            self.s["theme"] = (self.s["theme"] + 1) % len(THEMES)
        self.hint_until = self.mono() + 5
        if self.persist:
            save_settings(self.s)
    def snapshot(self):
        t = self.clock()
        return dict(h=t.hour, m=t.minute, wd=t.weekday(), day=t.day, month=t.month, style=self.s["style"],
                    theme=self.s["theme"], hint=self.mono() < self.hint_until)

def render(s):
    cv = Canvas()
    main, mark = THEMES[s["theme"]]
    lines = layout(s["h"], s["m"])
    extra = s["m"] % 5
    digits = s["style"] == 1
    # the room for the words, the gap between lines and where the dots go depend on the style
    top, bottom, gap, dots_y = (11, 61, 3, 65) if digits else (13, 70, 5, 75)
    if s["hint"]:
        ctext(cv, "F9 STYLE  F10 THEME", 2, 1, GRAY)
    else:
        ctext(cv, "IT IS", 2, 1, GRAY)
    y = top + (bottom - top - (len(lines) * 14 + (len(lines) - 1) * gap)) // 2
    for line in lines:
        x = CX - text_width(" ".join(w for w, _ in line), 2) // 2
        for w, is_hour in line:
            draw_text(cv, w, x, y, 2, mark if is_hour else main)
            x += (len(w) + 1) * 12
        y += 14 + gap
    for i in range(4):                                   # four places, lit from the left
        cv.rect(CX - 16 + i * 9, dots_y, 4, 4, mark if i < extra else DIM)
    if digits:
        ctext(cv, "%02d:%02d  %s %02d %s" % (s["h"], s["m"], WDAYS[s["wd"]], s["day"], MONTHS[s["month"] - 1]),
              76, 1, GRAY)
    return cv

class FakeTime:
    def __init__(self, t): self.t, self.m = t, 1000.0
    def clock(self): return self.t
    def mono(self): return self.m

def _app(t):
    f = FakeTime(t)
    return App(f.clock, persist=False, mono=f.mono), f

def previews():
    D = datetime.datetime
    a, f = _app(D(2026, 12, 2, 16, 27))
    f.m += 60
    one = a.snapshot()                                   # three lines, two minute dots
    b, f = _app(D(2026, 12, 2, 21, 0))
    f.m += 60
    b.s.update(style=1, theme=2)
    two = b.snapshot()                                   # with digits and date
    c, f = _app(D(2026, 12, 5, 7, 49))
    c.on_key("F10")
    three = c.snapshot()                                 # another theme, with the key hint
    return [("1_words.png", one), ("2_digits.png", two), ("3_theme.png", three)]

def sim():
    D, ok = datetime.datetime, True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("every step of an hour", [words(4, m)[0] for m in range(0, 60, 5)],
          ["FOUR O'CLOCK", "FIVE PAST FOUR", "TEN PAST FOUR", "QUARTER PAST FOUR", "TWENTY PAST FOUR",
           "TWENTY FIVE PAST FOUR", "HALF PAST FOUR", "TWENTY FIVE TO FIVE", "TWENTY TO FIVE", "QUARTER TO FIVE",
           "TEN TO FIVE", "FIVE TO FIVE"])
    check("the step holds for five minutes", [words(16, m) for m in (25, 26, 29, 30)],
          [("TWENTY FIVE PAST FOUR", 0), ("TWENTY FIVE PAST FOUR", 1), ("TWENTY FIVE PAST FOUR", 4), ("HALF PAST FOUR", 0)])
    check("minute dots", [words(9, m)[1] for m in (0, 1, 2, 3, 4, 5, 58, 59)], [0, 1, 2, 3, 4, 0, 3, 4])
    check("12 -> 1", [words(12, 30)[0], words(12, 35)[0], words(12, 59)[0], words(13, 0)[0]],
          ["HALF PAST TWELVE", "TWENTY FIVE TO ONE", "FIVE TO ONE", "ONE O'CLOCK"])
    check("11 -> 12", [words(11, 34)[0], words(11, 35)[0], words(23, 45)[0]],
          ["HALF PAST ELEVEN", "TWENTY FIVE TO TWELVE", "QUARTER TO TWELVE"])
    check("midnight", [words(0, 0), words(0, 4), words(0, 5)[0], words(0, 30)[0], words(0, 40)[0], words(23, 59)],
          [("TWELVE O'CLOCK", 0), ("TWELVE O'CLOCK", 4), "FIVE PAST TWELVE", "HALF PAST TWELVE", "TWENTY TO ONE",
           ("FIVE TO TWELVE", 4)])
    check("noon", [words(12, 0), words(11, 55)[0], words(12, 5)[0]],
          [("TWELVE O'CLOCK", 0), "FIVE TO TWELVE", "FIVE PAST TWELVE"])
    check("afternoon uses the same twelve words", [words(15, 15)[0], words(19, 50)[0]],
          ["QUARTER PAST THREE", "TEN TO EIGHT"])
    # the layout: every minute of the day fits in at most three lines of nine characters, nothing is lost
    most, longest, lost = 0, 0, 0
    for h in range(24):
        for m in range(60):
            lines = layout(h, m)
            texts = [" ".join(w for w, _ in ln) for ln in lines]
            most, longest = max(most, len(lines)), max(longest, max(len(t) for t in texts))
            lost += " ".join(texts) != words(h, m)[0] or sum(mark for ln in lines for _, mark in ln) != 1
    check("fits the screen", (most, longest <= COLS, text_width("X" * COLS, 2) <= R - L + 1, lost), (3, True, True, 0))
    def plain(h, m):
        return [" ".join(w for w, _ in ln) for ln in layout(h, m)]
    def hour(h, m):
        return [w for ln in layout(h, m) for w, mark in ln if mark]
    check("lines", [plain(16, 25), plain(4, 0), plain(7, 15), plain(11, 45), plain(5, 5)],
          [["TWENTY", "FIVE PAST", "FOUR"], ["FOUR", "O'CLOCK"], ["QUARTER", "PAST", "SEVEN"], ["QUARTER", "TO TWELVE"],
           ["FIVE PAST", "FIVE"]])
    check("only the hour word is marked", [hour(5, 5), hour(4, 55), hour(10, 10), hour(4, 0)],
          [["FIVE"], ["FIVE"], ["TEN"], ["FOUR"]])
    check("FIVE PAST FIVE marks the second FIVE", layout(5, 5), [[("FIVE", False), ("PAST", False)], [("FIVE", True)]])
    # the app
    a, f = _app(D(2026, 12, 31, 23, 58))
    s = a.snapshot()
    check("snapshot", (s["h"], s["m"], s["style"], s["theme"], s["hint"], WDAYS[s["wd"]]), (23, 58, 0, 0, True, "THU"))
    f.m += 8
    check("hint ends", a.snapshot()["hint"], False)
    s1 = a.snapshot()
    f.t = D(2026, 12, 31, 23, 58, 59)
    check("same minute, same picture", a.snapshot(), s1)
    f.t = D(2027, 1, 1, 0, 0)
    s2 = a.snapshot()
    check("new year", (words(s2["h"], s2["m"]), s2["day"], s2["month"]), (("TWELVE O'CLOCK", 0), 1, 1))
    a.on_key("F9")
    check("F9 style", (a.snapshot()["style"], a.snapshot()["hint"]), (1, True))
    a.on_key("F9")
    check("F9 again", a.snapshot()["style"], 0)
    seen = []
    for _ in range(len(THEMES)):
        a.on_key("F10"); seen.append(a.snapshot()["theme"])
    check("F10 goes round the themes", seen, list(range(1, len(THEMES))) + [0])
    f.m += 5
    check("hint ends after a key", a.snapshot()["hint"], False)
    shots = [x[1] for x in previews()] + [s, s2, App(persist=False).snapshot()]
    for m in range(0, 60, 5):                            # every step, both styles, every theme
        for style in (0, 1):
            shots.append(dict(s, h=(m + 7) % 24, m=m + style, style=style, theme=(m // 5) % len(THEMES), hint=m % 2 == 0))
    for sn in shots:
        render(sn)
    print("wordclock sim:", "ok" if ok else "FAILED")
    return ok
