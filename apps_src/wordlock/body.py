"""ROG AZOTH II Word Lock -- crack the five-letter code word in six tries.

Type a five-letter word and press Enter. Each letter is then marked: a filled block means right letter in the
right place, a hollow box means the letter is in the word but elsewhere, a dim letter is not in the word.
There is one DAILY word per date (the same for everyone); after it you can keep playing PRACTICE rounds.
Your streak and results are saved.
Keys: while it runs, A-Z, Enter and Backspace are swallowed (other programs do not receive them).
  INS pause: gives the letter keys back to other programs until you tap INS again
  INS+ENTER (or INS+1) new practice round   INS+ESC quit   (keys pressed together with Ctrl or Alt are never swallowed)
  Spare keys: F9 new practice round   F10 pause / play   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime, random
KEYS = {0x41 + i: chr(65 + i) for i in range(26)}
KEYS.update({0x0D: "ENTER", 0x08: "BACK", 0x78: "F9", 0x79: "F10"})
REPEAT = (0x08,)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F10", "INS+ENTER": "F9", "INS+BACKSPACE": None}
TRIES = 6

WORDS = """
about above actor acute admit adopt adult after again agent agree ahead alarm album alert alike alive allow alone
along alter among anger angle angry apart apple apply arena argue arise array aside asset audio audit avoid award
aware badly baker basic basis beach began begin being below bench birth black blame blank blast blend bless blind
block blood board boost booth bound brain brand bread break breed brief bring broad broke brown build built buyer
cable carry catch cause chain chair chart chase cheap check chest chief child chose civil claim class clean clear
click clock close coach coast could count court cover craft crash cream crime cross crowd crown curve cycle daily
dance death debut delay depth doubt dozen draft drama drawn dream dress drill drink drive drove eager early earth
eight elite empty enemy enjoy enter entry equal error event every exact exist extra faith false fault fiber field
fifth fifty fight final first flash fleet floor fluid focus force forth forty forum found frame fraud fresh front
fruit fully funny giant given glass globe grace grade grand grant grass great green gross group grown guard guess
guest guide happy heart heavy hence horse hotel house human ideal image index inner input issue joint judge known
label large laser later laugh layer learn lease least leave legal level light limit local logic loose lower lucky
lunch magic major maker march match maybe mayor meant media metal might minor minus model money month moral motor
mount mouse mouth movie music never newly night noise north novel nurse occur ocean offer often order other ought
paint panel paper party peace phase phone photo piece pilot pitch place plain plane plant plate point pound power
press price pride prime print prior prize proof proud prove queen quick quiet quite radio raise range rapid ratio
reach ready refer right rival river robin rough round route royal rural scale scene scope score sense serve seven
shall shape share sharp sheet shelf shell shift shirt shock shoot short shown sight since sixth sixty skill sleep
slide small smart smile smoke solid solve sorry sound south space spare speak speed spend spent split spoke sport
staff stage stake stand start state steam steel stick still stock stone stood store storm story strip stuck study
stuff style sugar suite super sweet table taken taste teach teeth thank theft their theme there these thick thing
think third those three threw throw tight tired title today topic total touch tough tower track trade train treat
trend trial tried truck truly trust truth twice under union unity until upper upset urban usage usual valid value
video virus visit vital voice waste watch water wheel where which while white whole whose woman women world worry
worse worst worth would wound write wrong wrote yield young youth zebra pizza lemon mango grape peach melon berry
honey toast salad pasta spice sauce juice candy cocoa tiger eagle shark whale snake sheep camel panda koala otter
robot pixel piano flute tempo opera cloud sunny rainy windy frost flame spark shade couch towel brush broom brake
pedal metro ferry canoe kayak chess quest bonus sword armor arrow dwarf witch ghost fairy angel jewel pearl amber
coral ivory olive lilac tulip daisy lotus maple cedar birch grove cliff delta oasis lunar solar comet orbit quark
joker kebab sushi curry bagel donut fudge mocha latte chili onion bacon steak wafer brave witty jolly merry loyal
noble swift agile vivid crisp fuzzy shiny dusty rusty misty foggy snowy sandy rocky climb crawl fetch float glide
greet shout skate spell swing trace email login modem debug stack queue macro cache clone merge parse patch proxy
query reset token
""".split()
WORDS = [w.upper() for w in dict.fromkeys(WORDS)]
random.Random(708).shuffle(WORDS)                 # a fixed order: the daily word is the same on every PC

def marks(guess, target):
    """Per letter: 2 = right place, 1 = in the word elsewhere, 0 = not in the word (each target letter counts once)."""
    out = [2 if g == t else 0 for g, t in zip(guess, target)]
    rest = [t for g, t in zip(guess, target) if g != t]
    for i, g in enumerate(guess):
        if not out[i] and g in rest:
            out[i] = 1
            rest.remove(g)
    return out

def daily_word(day):
    return WORDS[day % len(WORDS)]

class App:
    def __init__(self, today=lambda: datetime.date.today().toordinal(), persist=True, rng=None):
        self.today, self.persist, self.rng = today, persist, rng or random.Random()
        d = {"day": 0, "guesses": [], "streak": 0, "last_win": 0, "played": 0, "wins": 0}
        self.s = load_settings(d) if persist else d
        self.paused = False
        self._daily()
    def start(self): pass
    def stop(self):
        typing_paused.clear()
    def _daily(self):
        day = self.today()
        if self.s["day"] != day or not all(isinstance(g, str) and len(g) == 5 and g.isalpha() for g in self.s["guesses"]):
            self.s["day"], self.s["guesses"] = day, []
        self.mode, self.target, self.cur, self.msg = "DAILY", daily_word(day), "", ""
        self.guesses = [g.upper() for g in self.s["guesses"][:TRIES]]
        self.over = bool(self.guesses) and (self.guesses[-1] == self.target or len(self.guesses) >= TRIES)
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def on_key(self, key):
        if key == "F10":
            self.paused = not self.paused
            (typing_paused.set if self.paused else typing_paused.clear)()
        elif self.paused:
            return
        elif key == "F9":
            if self.mode == "DAILY" and not self.over:
                self.msg = "FINISH DAILY"
            else:
                self.mode, self.target = "PRACTICE", self.rng.choice(WORDS)
                self.guesses, self.cur, self.over, self.msg = [], "", False, ""
        elif self.over:
            return
        elif key == "BACK":
            self.cur, self.msg = self.cur[:-1], ""
        elif key == "ENTER":
            if len(self.cur) < 5:
                self.msg = "5 LETTERS"
                return
            self.guesses.append(self.cur)
            won = self.cur == self.target
            self.cur, self.msg = "", ""
            self.over = won or len(self.guesses) >= TRIES
            if self.mode == "DAILY":
                self.s["guesses"] = list(self.guesses)
                if self.over:
                    self.s["played"] += 1
                    if won:
                        self.s["wins"] += 1
                        self.s["streak"] = self.s["streak"] + 1 if self.s["last_win"] == self.s["day"] - 1 else 1
                        self.s["last_win"] = self.s["day"]
                    else:
                        self.s["streak"] = 0
                self._save()
        elif len(key) == 1 and len(self.cur) < 5:
            self.cur, self.msg = self.cur + key, ""
    def snapshot(self):
        if self.mode == "DAILY" and self.today() != self.s["day"]:
            self._daily()                                      # a new day began while the app was running
        rows = [(g, marks(g, self.target)) for g in self.guesses]
        best = {}
        for g, m in rows:
            for ch, v in zip(g, m):
                best[ch] = max(best.get(ch, 0), v)
        won = bool(self.guesses) and self.guesses[-1] == self.target
        return dict(rows=rows, cur=self.cur, mode=self.mode, over=self.over, won=won, paused=self.paused,
                    letters=sorted(best.items()), msg=self.msg, answer=self.target if self.over and not won else "",
                    streak=self.s["streak"], wins=self.s["wins"], played=self.s["played"])

HIT, NEAR = SYS_CYAN, SYS_PURPLE                               # right place; in the word elsewhere
CELL, TILE = 12, 11
PX = L + 5 * CELL + 5                                          # left edge of the right-hand panel

def tile(cv, x, y, ch, color, weight=0.17):
    """One letter in the middle of its tile."""
    draw_smooth(cv, ch, x + (TILE + 1 - smooth_width(ch, 7, weight)) // 2, y + 2, 7, color, weight)

def render(s):
    cv = Canvas()
    for r in range(TRIES):                                     # the six rows of the lock
        y = 2 + r * CELL
        for c in range(5):
            x = L + c * CELL
            if r < len(s["rows"]):
                ch, m = s["rows"][r][0][c], s["rows"][r][1][c]
                if m == 2:                                     # filled: right place
                    cv.rrect(x, y, TILE, TILE, 3, HIT); tile(cv, x, y, ch, BLACK)
                elif m == 1:                                   # outlined: elsewhere in the word
                    cv.rframe(x, y, TILE, TILE, 3, NEAR); tile(cv, x, y, ch, NEAR)
                else:                                          # dim: not in the word
                    cv.rrect(x, y, TILE, TILE, 3, GRAY6); tile(cv, x, y, ch, GRAY2, 0.15)
            elif r == len(s["rows"]) and not s["over"]:        # the row being typed
                cv.rrect(x, y, TILE, TILE, 3, GRAY4)
                if c < len(s["cur"]):
                    tile(cv, x, y, s["cur"][c], LABEL)
                elif c == len(s["cur"]) and not s["paused"]:
                    cv.rframe(x, y, TILE, TILE, 3, LABEL)
            else:
                cv.rrect(x, y, TILE, TILE, 3, GRAY6)
    if s["msg"]:
        draw_smooth(cv, s["msg"], L, 77, 7, SYS_ORANGE, 0.15)
    elif s["over"]:
        draw_smooth(cv, "SOLVED!" if s["won"] else "WAS " + s["answer"], L, 77, 7, HIT if s["won"] else NEAR, 0.17)
    elif not s["paused"]:
        draw_smooth(cv, "TYPE WORD", L, 77, 7, LABEL2, 0.15)
    draw_smooth(cv, s["mode"], PX, 2, 8, HIT, 0.17)            # right-hand panel
    if s["paused"]:
        draw_smooth(cv, "PAUSED", PX, 22, 8, LABEL, 0.17)
        draw_smooth(cv, "KEYS ARE", PX, 36, 7, LABEL2, 0.15); draw_smooth(cv, "FREE", PX, 46, 7, LABEL2, 0.15)
        rsmooth(cv, "INS PLAY", R, 77, 7, GRAY1, 0.15)
    elif s["over"]:
        for i, (name, v) in enumerate((("STREAK", str(s["streak"])), ("WON", "%d/%d" % (s["wins"], s["played"])))):
            draw_smooth(cv, name, PX, 20 + i * 26, 7, LABEL2, 0.15)
            size = fit_size(v, R - PX + 1, (12, 10, 9, 8, 7), 0.16)
            draw_smooth(cv, v, PX, 30 + i * 26, size, LABEL, 0.16)
        rsmooth(cv, "INS+1 MORE", R, 77, 7, GRAY1, 0.15)
    else:
        draw_smooth(cv, "TRY %d/%d" % (len(s["rows"]) + 1, TRIES), PX, 14, 8, LABEL, 0.15)
        known = dict(s["letters"])
        for i in range(26):                                    # the alphabet, coloured by what is known so far
            ch = chr(65 + i)
            v = known.get(ch)
            x = PX + (i % 7) * 7
            draw_smooth(cv, ch, x + (8 - smooth_width(ch, 7, 0.15)) // 2, 30 + (i // 7) * 10, 7,
                        LABEL2 if v is None else HIT if v == 2 else NEAR if v == 1 else GRAY4, 0.15 if not v else 0.17)
        if not s["msg"]:
            rsmooth(cv, "INS PAUSE", R, 77, 7, GRAY2, 0.15)
    return cv

def previews():
    def game(target, guesses, cur=""):
        a = App(lambda: 0, persist=False)
        a.target, a.guesses, a.cur = target, list(guesses), cur
        a.over = bool(guesses) and (guesses[-1] == target or len(guesses) >= TRIES)
        return a
    one = game("ROBOT", ["STAGE", "MOUTH"], "ROB").snapshot()
    two = game("PIXEL", ["CRANE", "SPOIL", "PIXEL"])
    two.s.update(streak=4, wins=12, played=15)
    three = game("LEMON", ["TRAIN", "CLOUD", "MONEY", "MELON", "DEMON", "FELON"])
    three.s.update(streak=0, wins=12, played=16)
    return [("1_playing.png", one), ("2_solved.png", two.snapshot()), ("3_missed.png", three.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("word list is clean", [w for w in WORDS if len(w) != 5 or not w.isalpha() or not w.isupper()], [])
    check("word list is big enough and has no repeats", (len(WORDS) >= 500, len(set(WORDS)) == len(WORDS)), (True, True))
    check("marks 1", marks("PAPER", "APPLE"), [1, 1, 2, 1, 0])
    check("marks 2", marks("FLOOR", "ROBOT"), [0, 0, 1, 2, 1])
    check("marks 3 (a letter counts once)", marks("LLAMA", "ALLOY"), [1, 2, 1, 0, 0])
    check("marks solved", marks("ROBOT", "ROBOT"), [2] * 5)
    check("daily word is fixed per day", (daily_word(739587), daily_word(739587) == daily_word(739587 + len(WORDS))),
          (WORDS[739587 % len(WORDS)], True))
    day = [100]
    a = App(lambda: day[0], persist=False, rng=random.Random(1))
    target = a.target
    wrong = next(w for w in WORDS if w != target)
    for ch in wrong[:3]: a.on_key(ch)
    a.on_key("ENTER")
    check("short word is refused", (len(a.guesses), a.msg), (0, "5 LETTERS"))
    a.on_key("BACK"); a.on_key(wrong[2]); a.on_key(wrong[3]); a.on_key(wrong[4]); a.on_key("Z"); a.on_key("ENTER")
    check("a guess is entered", a.guesses, [wrong])
    a.on_key("F9")
    check("no practice before the daily is done", (a.mode, a.msg), ("DAILY", "FINISH DAILY"))
    a.on_key("F10"); a.on_key("A")
    check("paused: letters are ignored and released", (a.cur, typing_paused.is_set()), ("", True))
    a.on_key("F10")
    check("resumed", typing_paused.is_set(), False)
    for ch in target: a.on_key(ch)
    a.on_key("ENTER")
    s = a.snapshot()
    check("solved", (s["won"], s["over"], s["streak"], s["wins"], s["played"]), (True, True, 1, 1, 1))
    a.on_key("A")
    check("no typing after the end", a.cur, "")
    a.on_key("F9")
    check("practice starts", (a.mode, a.guesses, a.over), ("PRACTICE", [], False))
    for _ in range(TRIES):
        for ch in next(w for w in WORDS if w != a.target): a.on_key(ch)
        a.on_key("ENTER")
    s = a.snapshot()
    check("lost after six tries, answer shown, daily stats untouched", (s["over"], s["won"], s["answer"], s["played"]),
          (True, False, a.target, 1))
    day[0] = 101
    a.on_key("F9")                                             # practice again, then a new day arrives
    a.mode = "DAILY"
    s = a.snapshot()
    check("new day gives a new daily", (a.s["day"], s["rows"], s["over"]), (101, [], False))
    for ch in a.target: a.on_key(ch)
    a.on_key("ENTER")
    check("streak continues on the next day", a.s["streak"], 2)
    day[0] = 105; a.snapshot()
    for _ in range(TRIES):
        for ch in next(w for w in WORDS if w != a.target): a.on_key(ch)
        a.on_key("ENTER")
    check("a lost daily resets the streak", (a.s["streak"], a.s["played"], a.s["wins"]), (0, 3, 2))
    for _, sn in previews():
        render(sn)
    print("wordlock sim:", "ok" if ok else "FAILED")
    return ok
