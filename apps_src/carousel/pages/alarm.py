"""ROG AZOTH II alarm clock.

Three alarms, each with a time, on/off and a repeat rule (EVERY DAY, WEEKDAYS, WEEKENDS, ONCE). The screen shows
the time now, the alarm that rings next with how long until then, and the three alarms. When an alarm's minute
arrives the screen flashes and the PC beeps every few seconds, for one minute at most or until you press a key.
A ONCE alarm switches itself off when it rings. Alarms ring only while this app runs and the PC is awake.
Keys (only these are swallowed, normal typing is untouched; hold F10/F11 to change a value quickly):
  F9 step through: view -> alarm 1 hour -> minute -> on/off -> repeat -> alarm 2 ... -> view
     (setting ends by itself after 20 seconds without a key)
  F10 / F11 value up / down   F9, F10 or F11 stops a ringing alarm   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x79, 0x7A)
INS_KEYS = {"INS": "F9", "INS+UP": "F10", "INS+DOWN": "F11"}
RULES = ("EVERY DAY", "WEEKDAYS", "WEEKENDS", "ONCE")
FIELDS = ("HOUR", "MINUTE", "ON/OFF", "REPEAT")
WDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
SLOTS = 3
RING_S, BEEP_S, EDIT_S = 60, 3, 20                       # ring this long at most; beep this often; setting ends after
TUNE = ((1760, 110), (1319, 110), (1760, 110), (1319, 110), (1760, 110), (1319, 110))
DEFAULTS = ((7, 0, 0, 1), (9, 0, 0, 2), (12, 0, 0, 3))   # hour, minute, on, rule: nothing rings until it is switched on

def valid(a):
    """An alarm is [hour, minute, on (0 or 1), index of its repeat rule]."""
    return (isinstance(a, list) and len(a) == 4 and all(type(v) is int for v in a)
            and 0 <= a[0] < 24 and 0 <= a[1] < 60 and a[2] in (0, 1) and 0 <= a[3] < len(RULES))

def rings_on(rule, wd):
    """May an alarm with this rule ring on weekday wd (0 = Monday)? ONCE takes whichever day comes first."""
    return wd < 5 if rule == 1 else wd >= 5 if rule == 2 else True

def next_ring(a, now):
    """When alarm `a` rings next: the first minute after the current one with its time, on a day its rule allows."""
    base = now.replace(second=0, microsecond=0)
    for d in range(8):                                   # every rule allows a day within a week
        t = (base + datetime.timedelta(days=d)).replace(hour=a[0], minute=a[1])
        if t > base and rings_on(a[3], t.weekday()):
            break
    return t

def soonest(alarms, now):
    """(index, when) of the alarm that rings next among those switched on, or None when all are off."""
    best = None
    for i, a in enumerate(alarms):
        if a[2]:
            t = next_ring(a, now)
            if best is None or t < best[1]:
                best = (i, t)
    return best

def until(mins):
    if mins < 60:
        return "%d MIN" % mins
    if mins < 1440:
        return "%dH %02dM" % (mins // 60, mins % 60)
    return "%dD %dH" % (mins // 1440, mins % 1440 // 60)

class App:
    def __init__(self, clock=datetime.datetime.now, persist=True, sound=None, mono=time.monotonic):
        self.clock, self.persist, self.mono = clock, persist, mono
        # previews and checks run with persist off: they stay silent unless they pass their own `sound`
        self.sound = sound or (beep if persist else (lambda *tones: None))
        d = {"alarms": []}
        s = load_settings(d) if persist else d
        saved = [list(a) for a in s["alarms"] if valid(a)]
        self.alarms = saved[:SLOTS] if len(saved) >= SLOTS else [list(a) for a in DEFAULTS]
        self.cursor, self.edit_until = 0, 0.0            # cursor 0 = view, then four fields for each alarm
        self.ring, self.ring_t0, self.next_beep = None, 0.0, 0.0
        self.last_min = clock().replace(second=0, microsecond=0)      # alarms ring when a new minute begins
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self): pass
    def _save(self):
        if self.persist:
            save_settings({"alarms": self.alarms})
    def on_key(self, key):
        mono = self.mono()
        self.hint_until = mono + 5
        if self.ring is not None:                        # while it rings every key only stops it
            self.ring = None
            return
        self.edit_until = mono + EDIT_S
        if key == "F9":
            self.cursor = (self.cursor + 1) % (SLOTS * len(FIELDS) + 1)
        elif self.cursor:
            a, field = self.alarms[(self.cursor - 1) // 4], (self.cursor - 1) % 4
            step = 1 if key == "F10" else -1
            if field == 0: a[0] = (a[0] + step) % 24
            elif field == 1: a[1] = (a[1] + step) % 60
            elif field == 2: a[2] = 1 - a[2]
            else: a[3] = (a[3] + step) % len(RULES)
            self._save()
    def _start_ring(self, due, mono):
        first = self.alarms[due[0]]
        self.ring, self.ring_t0, self.next_beep = (due[0], first[0], first[1], first[3]), mono, mono
        self.cursor = 0
        once = [i for i in due if self.alarms[i][3] == 3]
        for i in once:
            self.alarms[i][2] = 0                        # a ONCE alarm has done its job
        if once:
            self._save()
    def snapshot(self):
        now, mono = self.clock(), self.mono()
        cur = now.replace(second=0, microsecond=0)
        if cur != self.last_min:                         # a new minute has begun: is an alarm due?
            self.last_min = cur
            due = [i for i, a in enumerate(self.alarms)
                   if a[2] and (a[0], a[1]) == (cur.hour, cur.minute) and rings_on(a[3], cur.weekday())]
            if due:
                self._start_ring(due, mono)
        if self.ring is not None and mono - self.ring_t0 >= RING_S:
            self.ring = None                             # nobody came: give up
        base = dict(hh=now.hour, mm=now.minute, wd=now.weekday(), day=now.day, month=now.month)
        if self.ring is not None:
            if mono >= self.next_beep:
                self.next_beep = mono + BEEP_S
                self.sound(*TUNE)
            return dict(base, ringing=True, flash=int(mono - self.ring_t0) % 2 == 0, ring=self.ring)
        if self.cursor and mono >= self.edit_until:
            self.cursor = 0
        nxt = soonest(self.alarms, now)
        return dict(base, ringing=False, cursor=self.cursor, rows=[tuple(a) for a in self.alarms],
                    nxt=(nxt[0], int((nxt[1] - cur).total_seconds()) // 60) if nxt else None,
                    hint=mono < self.hint_until)

def attention(s):
    """Inside the carousel: come to the front while an alarm rings."""
    return bool(s.get("ringing"))

ACCENT = SYS_ORANGE
ROW_Y, ROW_H = 34, 13                                    # the first alarm card and its height; one pixel between cards

def switch(cv, x, y, on):
    """A switch 15 x 9 pixels: green with the knob on the right when on, gray with the knob on the left when off."""
    cv.rrect(x, y, 15, 9, 4.5, SYS_GREEN if on else GRAY4)
    cv.dot(x + (10.5 if on else 4.5), y + 4.5, 3.0, LABEL if on else GRAY1)

def cell(cv, text, x, y, size, colour, picked):
    """One value of an alarm row; the one being set stands on a pill in the accent. Returns the x where it ends."""
    w = smooth_width(text, size, 0.16)
    if picked:
        cv.rrect(x - 2, y - 2, w + 4, size + 4, 3, ACCENT)
    draw_smooth(cv, text, x, y, size, BLACK if picked else colour, 0.16)
    return x + w

def big_time(cv, hh, mm, x, y, size, hour_c, min_c, colon_c):
    """HH:MM in large digits with a colour for each part; returns the x where it ends."""
    for text, colour in (("%02d" % hh, hour_c), (":", colon_c), ("%02d" % mm, min_c)):
        draw_smooth(cv, text, x, y, size, colour, 0.16)
        x += smooth_width(text, size, 0.16) + max(1, int(size * 0.12 + 0.5))
    return x

def render(s):
    cv = Canvas()
    if s["ringing"]:                                     # the whole safe area in the accent, every other second
        i, hh, mm, rule = s["ring"]
        fg, big, sub = ACCENT, LABEL, GRAY1
        if s["flash"]:
            cv.rrect(X0, 0, X1 - X0 + 1, H, 8, ACCENT)
            fg = big = sub = BLACK
        csmooth(cv, "ALARM %d" % (i + 1), 6, 10, fg, 0.17)
        csmooth(cv, "%02d:%02d" % (hh, mm), 22, 30, big, 0.17)
        csmooth(cv, RULES[rule], 59, 8, fg, 0.16)
        footer(cv, ins_label("F9", INS_KEYS) + " STOP", sub)
        return cv
    c, rows, nxt = s["cursor"], s["rows"], s["nxt"]
    sel, field = divmod(c - 1, 4) if c else (-1, -1)
    header(cv, "SET ALARM %d" % (sel + 1) if c else "NEXT ALARM" if nxt else "ALARM", ACCENT,
           "%02d:%02d" % (s["hh"], s["mm"]))
    show = sel if c else nxt[0] if nxt else -1           # the big time: the alarm being set, or the next to ring
    if show < 0:
        x = L + smooth_width("--:--", 18, 0.16) + 8
        draw_smooth(cv, "--:--", L, 13, 18, GRAY3, 0.16)
        draw_smooth(cv, "ALL OFF", x, 18, 8, LABEL2, 0.15)
    else:
        x = big_time(cv, rows[show][0], rows[show][1], L, 13, 18, ACCENT if field == 0 else LABEL,
                     ACCENT if field == 1 else LABEL, GRAY1) + 4
        if c:
            draw_smooth(cv, FIELDS[field], x, 13, 8, ACCENT, 0.17)
            draw_smooth(cv, "ON" if rows[sel][2] else "OFF", x, 24, 8, SYS_GREEN if rows[sel][2] else GRAY2, 0.16)
        else:
            left = until(nxt[1])
            draw_smooth(cv, "IN", x, 13, 7, LABEL2, 0.15)
            draw_smooth(cv, left, x, 23, fit_size(left, R - x + 1, (9, 8, 7), 0.16), LABEL, 0.16)
    for i, (hh, mm, on, rule) in enumerate(rows):        # each alarm on its own card: time, repeat rule, switch
        y = ROW_Y + i * (ROW_H + 1)
        mine = i == sel
        first = bool(nxt) and nxt[0] == i and not c
        cv.rrect(X0 + 1, y, X1 - X0 - 1, ROW_H, 5, GRAY5 if mine else GRAY6)
        ink = ACCENT if first else LABEL if on else GRAY2
        x = cell(cv, "%02d" % hh, L + 3, y + 3, 8, ink, mine and field == 0) + 2
        draw_smooth(cv, ":", x, y + 3, 8, GRAY1 if on else GRAY2, 0.16)
        x = cell(cv, "%02d" % mm, x + 4, y + 3, 8, ink, mine and field == 1)
        cell(cv, RULES[rule], x + 5, y + 3, 7, LABEL2 if on else GRAY3, mine and field == 3)
        if mine and field == 2:
            cv.rrect(R - 19, y + 1, 17, ROW_H - 2, 5.5, ACCENT)
        switch(cv, R - 18, y + 2, on)
    if c:
        up, dn = ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS)
        both = up + "/" + dn[4:] if up[:4] == dn[:4] == "INS+" else up + "/" + dn
        footer(cv, "%s NEXT  %s +/-" % (ins_label("F9", INS_KEYS), both))
    elif s["hint"]:
        footer(cv, ins_label("F9", INS_KEYS) + " SET ALARMS")
    else:
        footer(cv, "%s %02d %s" % (WDAYS[s["wd"]], s["day"], MONTHS[s["month"] - 1]), GRAY2)
    return cv

class FakeTime:
    """A clock for previews and checks: the time of day and the monotonic seconds move together."""
    def __init__(self, t):
        self.t, self.m, self.beeps = t, 1000.0, 0
    def clock(self): return self.t
    def mono(self): return self.m
    def sound(self, *tones): self.beeps += 1
    def go(self, secs):
        self.t += datetime.timedelta(seconds=secs); self.m += secs
    def to(self, t):
        self.go((t - self.t).total_seconds())

def _app(t, alarms):
    f = FakeTime(t)
    a = App(f.clock, persist=False, sound=f.sound, mono=f.mono)
    a.alarms = [list(x) for x in alarms]
    return a, f

def previews():
    D = datetime.datetime
    sample = ((7, 30, 1, 1), (9, 0, 1, 2), (22, 30, 0, 3))
    a, f = _app(D(2026, 12, 2, 14, 31), sample)
    f.go(60)
    one = a.snapshot()                                   # the next alarm and the list
    for _ in range(6):
        a.on_key("F9")
    two = a.snapshot()                                   # setting the minute of alarm 2
    b, f = _app(D(2026, 12, 3, 7, 29, 58), sample)
    f.go(2)
    three = b.snapshot()                                 # ringing (silent: the sound is a stand-in)
    return [("1_next.png", one), ("2_set.png", two), ("3_ringing.png", three)]

def sim():
    D, ok = datetime.datetime, True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("valid()", [valid(x) for x in ([7, 30, 1, 1], [24, 0, 0, 0], [7, 60, 1, 0], [7, 30, 2, 0], [7, 30, 1, 4],
                                         [7, 30, True, 0], [7, 30, 1], "0730", None)], [True] + [False] * 8)
    check("rules by weekday", [[rings_on(r, wd) for wd in range(7)] for r in range(4)],
          [[True] * 7, [True] * 5 + [False] * 2, [False] * 5 + [True] * 2, [True] * 7])
    # when it rings next; 2026-12-02 is a Wednesday
    wed, fri, sat, sun = D(2026, 12, 2, 14, 32, 40), D(2026, 12, 4, 8, 0), D(2026, 12, 5, 10, 0), D(2026, 12, 6, 10, 0)
    check("every day: later today", next_ring([15, 0, 1, 0], wed), D(2026, 12, 2, 15, 0))
    check("every day: tomorrow", next_ring([7, 30, 1, 0], wed), D(2026, 12, 3, 7, 30))
    check("every day: the next minute counts, the current one is over", (next_ring([14, 33, 1, 0], wed),
                                                                        next_ring([14, 32, 1, 0], wed)),
          (D(2026, 12, 2, 14, 33), D(2026, 12, 3, 14, 32)))
    check("every day: across midnight", next_ring([0, 10, 1, 0], D(2026, 12, 31, 23, 50)), D(2027, 1, 1, 0, 10))
    check("every day: the weekend is like any other day", (next_ring([7, 30, 1, 0], fri), next_ring([7, 30, 1, 0], sat),
                                                            next_ring([7, 30, 1, 0], sun)),
          (D(2026, 12, 5, 7, 30), D(2026, 12, 6, 7, 30), D(2026, 12, 7, 7, 30)))
    check("weekdays: Friday morning, still to come", next_ring([8, 30, 1, 1], fri), D(2026, 12, 4, 8, 30))
    check("weekdays: Friday, after it rang -> Monday", next_ring([7, 30, 1, 1], fri), D(2026, 12, 7, 7, 30))
    check("weekdays: from Saturday and Sunday -> Monday", (next_ring([7, 30, 1, 1], sat), next_ring([7, 30, 1, 1], sun)),
          (D(2026, 12, 7, 7, 30), D(2026, 12, 7, 7, 30)))
    check("weekdays: Sunday night across midnight", next_ring([0, 0, 1, 1], D(2026, 12, 6, 23, 59)), D(2026, 12, 7, 0, 0))
    check("weekdays: Friday night, not Saturday 00:10", next_ring([0, 10, 1, 1], D(2026, 12, 4, 23, 50)), D(2026, 12, 7, 0, 10))
    check("weekends: from Wednesday -> Saturday", next_ring([9, 0, 1, 2], wed), D(2026, 12, 5, 9, 0))
    check("weekends: Saturday after it rang -> Sunday", next_ring([9, 0, 1, 2], sat), D(2026, 12, 6, 9, 0))
    check("weekends: Sunday after it rang -> next Saturday", next_ring([9, 0, 1, 2], sun), D(2026, 12, 12, 9, 0))
    check("weekends: Friday night across midnight", next_ring([0, 10, 1, 2], D(2026, 12, 4, 23, 50)), D(2026, 12, 5, 0, 10))
    check("weekends: Sunday night, not Monday 00:10", next_ring([0, 10, 1, 2], D(2026, 12, 6, 23, 50)), D(2026, 12, 12, 0, 10))
    check("once: today or tomorrow, whatever the weekday", (next_ring([15, 0, 1, 3], wed), next_ring([7, 30, 1, 3], wed),
                                                            next_ring([0, 10, 1, 3], D(2026, 12, 4, 23, 50)),
                                                            next_ring([9, 0, 1, 3], sun)),
          (D(2026, 12, 2, 15, 0), D(2026, 12, 3, 7, 30), D(2026, 12, 5, 0, 10), D(2026, 12, 7, 9, 0)))
    check("the soonest of those switched on", soonest([[7, 30, 1, 1], [9, 0, 1, 2], [15, 0, 0, 0]], fri),
          (1, D(2026, 12, 5, 9, 0)))
    check("a tie goes to the first", soonest([[9, 0, 0, 0], [7, 30, 1, 0], [7, 30, 1, 3]], wed)[0], 1)
    check("all off", soonest([[7, 30, 0, 1], [9, 0, 0, 2], [15, 0, 0, 0]], wed), None)
    check("until()", [until(n) for n in (1, 59, 60, 1018, 1439, 1440, 4000)],
          ["1 MIN", "59 MIN", "1H 00M", "16H 58M", "23H 59M", "1D 0H", "2D 18H"])
    # ringing: alarm 1 every day and alarm 2 once, both at 07:30
    a, f = _app(D(2026, 12, 2, 7, 29, 30), ((7, 30, 1, 0), (7, 30, 1, 3), (8, 0, 0, 0)))
    s = a.snapshot()
    check("before", (s["ringing"], s["nxt"], attention(s)), (False, (0, 1), False))
    f.go(29.9)
    check("one tenth of a second early", (a.snapshot()["ringing"], f.beeps), (False, 0))
    f.go(0.1)
    s = ring = a.snapshot()
    check("rings as the minute begins", (s["ringing"], s["flash"], s["ring"], f.beeps, attention(s)),
          (True, True, (0, 7, 30, 0), 1, True))
    check("the ONCE alarm switched itself off, the other stays on", [x[2] for x in a.alarms], [1, 0, 0])
    f.go(1); s = a.snapshot()
    check("flashes once a second, beeps every few", (s["flash"], f.beeps), (False, 1))
    check("same second, same picture", a.snapshot(), s)
    f.go(2); s = a.snapshot()
    check("second beep", (s["flash"], f.beeps), (False, 2))
    before = [list(x) for x in a.alarms]
    a.on_key("F10")
    s = a.snapshot()
    check("a key stops it and changes nothing else", (s["ringing"], s["cursor"], a.alarms, attention(s)),
          (False, 0, before, False))
    f.go(20); s = a.snapshot()
    check("only once in its minute", (s["ringing"], f.beeps, s["nxt"]), (False, 2, (0, 1440)))
    f.go(60)
    check("nor in the next", a.snapshot()["ringing"], False)
    f.to(D(2026, 12, 3, 7, 29, 59)); a.snapshot(); f.go(1); s = a.snapshot()
    check("the next day: the daily alarm again", (s["ringing"], s["ring"][0], a.alarms[1][2]), (True, 0, 0))
    seen, n0 = [], f.beeps
    for _ in range(RING_S):
        f.go(1); seen.append(a.snapshot()["ringing"])
    check("left alone it stops after a minute", (seen[:RING_S - 1] == [True] * (RING_S - 1), seen[-1], f.beeps - n0),
          (True, False, RING_S // BEEP_S - 1))
    f.go(5)
    check("and stays quiet", (a.snapshot()["ringing"], f.beeps - n0), (False, RING_S // BEEP_S - 1))
    # rules decide the day: 2026-12-05 is a Saturday
    b, f = _app(D(2026, 12, 5, 8, 59, 59), ((9, 0, 1, 1), (9, 0, 0, 0), (9, 1, 1, 2)))
    b.snapshot(); f.go(1)
    check("a weekday alarm is silent on Saturday, so is one switched off", (b.snapshot()["ringing"], f.beeps), (False, 0))
    f.go(60); s = b.snapshot()
    check("the weekend alarm rings", (s["ringing"], s["ring"]), (True, (2, 9, 1, 2)))
    b.on_key("F9")
    check("F9 stops it too, without starting to set", (b.snapshot()["ringing"], b.cursor), (False, 0))
    f.to(D(2026, 12, 5, 9, 5)); b.snapshot()
    f.to(D(2026, 12, 6, 9, 2)); s = b.snapshot()
    check("a minute that was slept through is not made up for; next is Monday", (s["ringing"], s["nxt"]), (False, (0, 1438)))
    c, f = _app(D(2026, 12, 2, 7, 30, 10), ((7, 30, 1, 0),) * 3)
    check("no ring when started in the middle of the minute", c.snapshot()["ringing"], False)
    # setting
    a, f = _app(D(2026, 12, 2, 14, 32), ((0, 0, 0, 0), (23, 59, 1, 3), (12, 0, 0, 2)))
    a.on_key("F10"); a.on_key("F11")
    check("in the view F10/F11 change nothing", (a.cursor, a.alarms[0]), (0, [0, 0, 0, 0]))
    a.on_key("F9"); a.on_key("F11")
    check("hour wraps down", (a.cursor, a.alarms[0]), (1, [23, 0, 0, 0]))
    a.on_key("F10"); a.on_key("F10")
    check("hour wraps up", a.alarms[0], [1, 0, 0, 0])
    a.on_key("F9"); a.on_key("F11")
    check("minute wraps down, the hour stays", (a.cursor, a.alarms[0]), (2, [1, 59, 0, 0]))
    a.on_key("F10"); a.on_key("F10")
    check("minute wraps up", a.alarms[0], [1, 1, 0, 0])
    a.on_key("F9"); a.on_key("F10")
    check("on", (a.cursor, a.alarms[0]), (3, [1, 1, 1, 0]))
    a.on_key("F11"); a.on_key("F11")
    check("off and on again", a.alarms[0], [1, 1, 1, 0])
    a.on_key("F9"); a.on_key("F11")
    check("repeat wraps down", (a.cursor, RULES[a.alarms[0][3]]), (4, "ONCE"))
    a.on_key("F10"); a.on_key("F10")
    check("repeat wraps up", RULES[a.alarms[0][3]], "WEEKDAYS")
    a.on_key("F9"); a.on_key("F10"); a.on_key("F9"); a.on_key("F10")
    check("then alarm 2", (a.cursor, a.alarms[1], a.alarms[0]), (6, [0, 0, 1, 3], [1, 1, 1, 1]))
    s = a.snapshot()
    check("snapshot while setting", (s["cursor"], s["rows"][1], s["nxt"]), (6, (0, 0, 1, 3), (1, 568)))
    steps = 0
    while a.cursor:
        a.on_key("F9"); steps += 1
    check("after alarm 3 comes the view", (steps, a.snapshot()["cursor"]), (7, 0))
    a.on_key("F9"); f.go(EDIT_S - 1)
    left = a.snapshot()["cursor"]
    f.go(1)
    check("setting ends by itself", (left, a.snapshot()["cursor"]), (1, 0))
    a.on_key("F9"); a.on_key("F9")
    a.alarms[2] = [14, 33, 1, 0]
    f.to(D(2026, 12, 2, 14, 33)); s = a.snapshot()
    check("an alarm interrupts setting", (s["ringing"], s["ring"][0], a.cursor), (True, 2, 0))
    a.on_key("F11")
    check("the key that stops it sets nothing", (a.snapshot()["ringing"], a.alarms[2], a.cursor), (False, [14, 33, 1, 0], 0))
    f.go(4)
    check("hint after a key", a.snapshot()["hint"], True)
    f.go(1)
    check("hint ends", a.snapshot()["hint"], False)
    quiet = App(persist=False)
    check("checks never beep", (quiet.sound is beep, quiet.sound((880, 100))), (False, None))
    shots = [x[1] for x in previews()] + [ring, dict(ring, flash=False), s, quiet.snapshot()]
    view = previews()[0][1]
    shots += [dict(view, cursor=k) for k in range(1, SLOTS * 4 + 1)]
    shots += [dict(view, nxt=None, rows=[(0, 0, 0, 0)] * 3, hint=True), dict(view, nxt=(2, 6 * 1440 + 61))]
    for sn in shots:
        render(sn)
        check("attention answers yes or no", attention(sn) in (True, False), True)
    print("alarm sim:", "ok" if ok else "FAILED")
    return ok
