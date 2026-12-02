"""ROG AZOTH II Balloon Words -- guess the hidden word before all six balloons pop.

A friendly take on hangman: six balloons hold up a gift, and every letter that is not in the word pops one.
Guess the whole word to save the gift. About 300 common English words in ten categories; wins and streaks are saved.
Keys while a word is being guessed (only these are swallowed): A-Z.
  INS pause: gives the letter keys back to other programs until you tap INS again
  INS+ENTER or INS+1 next word   INS+3 choose the category for the next word   INS+ESC quit
  (keys pressed with Ctrl or Alt are never swallowed)
  Spare keys: F9 next word   F10 pause / play   F11 category   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x41 + i: chr(65 + i) for i in range(26)}
KEYS.update({0x78: "F9", 0x79: "F10", 0x7A: "F11"})
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F10", "INS+ENTER": "F9", "INS+BACKSPACE": None}
LIVES = 6

CATEGORIES = (
    ("ANIMALS", "tiger zebra rabbit monkey donkey turtle parrot dolphin penguin giraffe kitten puppy horse camel koala "
                "panda otter beaver badger falcon eagle shark whale lizard spider beetle hamster squirrel walrus moose"),
    ("FOOD", "apple banana cherry orange lemon mango grape melon peach pizza pasta bread butter cheese honey cookie "
             "carrot potato tomato pepper onion salad soup noodle waffle pancake muffin yogurt cereal sandwich"),
    ("HOME", "table chair sofa pillow blanket window door kitchen garden mirror lamp shelf carpet curtain closet "
             "drawer bucket broom kettle teapot spoon plate bowl towel basket candle clock stairs ladder fridge"),
    ("NATURE", "forest river ocean island desert valley canyon meadow mountain volcano glacier rainbow thunder cloud "
               "breeze sunset sunrise flower blossom willow maple acorn pebble stream lagoon jungle prairie comet planet "
               "galaxy"),
    ("SPORTS", "soccer tennis hockey cricket rugby boxing karate judo cycling rowing sailing surfing skating skiing "
               "archery fencing golf bowling diving running jumping climbing hiking chess darts racket goalie trophy "
               "medal stadium"),
    ("JOBS", "doctor nurse farmer baker pilot sailor artist singer dancer writer teacher lawyer dentist plumber "
             "painter barber butcher chef waiter driver judge actor author coach miner tailor ranger banker cashier "
             "builder"),
    ("TRAVEL", "airport ticket luggage passport hotel taxi train bridge harbor castle museum temple palace market "
               "camera journey voyage cruise subway tunnel highway compass map postcard tourist suitcase backpack "
               "station beach resort"),
    ("MUSIC", "guitar piano violin cello flute trumpet drum banjo harp organ melody rhythm chorus concert singer "
              "band opera tempo ballad anthem lyrics whistle cymbal tuba bugle choir record stereo speaker"),
    ("SCHOOL", "pencil eraser ruler marker crayon paper notebook lesson teacher student library science history "
               "language music recess lunch locker desk chalk board diploma grammar spelling reading algebra puzzle "
               "homework classroom backpack"),
    ("MIXED BAG", "purple yellow silver golden scarlet violet indigo crimson turquoise maroon bronze ivory amber "
                        "copper rocket robot pirate wizard dragon castle treasure balloon kite marble button ribbon "
                        "zipper magnet whistle"),
)
CATEGORIES = tuple((name, tuple(dict.fromkeys(w.upper() for w in words.split()))) for name, words in CATEGORIES)
ALL = "ALL"

def mask(word, guessed):
    """The word as the player sees it: unknown letters are '_'."""
    return "".join(ch if ch in guessed else "_" for ch in word)

def wrong_letters(word, guessed):
    return [ch for ch in guessed if ch not in word]

class App:
    def __init__(self, now=time.time, rng=None, persist=True):
        self.now, self.rng, self.persist = now, rng or random.Random(), persist
        d = {"wins": 0, "played": 0, "streak": 0, "best": 0, "cat": 0, "recent": []}
        self.s = load_settings(d) if persist else d
        if not 0 <= self.s["cat"] <= len(CATEGORIES):
            self.s["cat"] = 0
        self.paused, self.msg, self.hint_until = False, "", self.now() + 6
        self.new_word()

    def new_word(self):
        """Pick a word from the chosen category (0 = all), avoiding the last 40 words played."""
        k = self.s["cat"]
        pool = [(name, w) for i, (name, words) in enumerate(CATEGORIES) if k == 0 or k == i + 1 for w in words]
        recent = set(self.s["recent"])
        fresh = [p for p in pool if p[1] not in recent] or pool
        self.category, self.word = self.rng.choice(fresh)
        self.s["recent"] = (self.s["recent"] + [self.word])[-40:]
        self.guessed, self.over, self.won, self.paused = [], False, False, False
        self._keys()

    def _keys(self):
        """Letters are swallowed only while a word is being guessed."""
        (typing_paused.set if self.paused or self.over else typing_paused.clear)()

    def start(self):
        self._keys()

    def stop(self):
        typing_paused.clear()

    def _save(self):
        if self.persist:
            save_settings(self.s)

    def guess(self, ch):
        if self.over or ch in self.guessed:
            return
        self.guessed.append(ch)
        if "_" not in mask(self.word, self.guessed):
            self.over, self.won = True, True
        elif len(wrong_letters(self.word, self.guessed)) >= LIVES:
            self.over = True
        if self.over:
            self.s["played"] += 1
            if self.won:
                self.s["wins"] += 1
                self.s["streak"] += 1
                self.s["best"] = max(self.s["best"], self.s["streak"])
            else:
                self.s["streak"] = 0
            self._save()
            self._keys()

    def on_key(self, key):
        self.hint_until = self.now() + 6
        self.msg = ""
        if key == "F10":
            if not self.over:
                self.paused = not self.paused
                self._keys()
        elif key == "F9":
            if not self.over and self.guessed:
                self.s["played"] += 1                   # giving up a started word counts as a miss
                self.s["streak"] = 0
            self.new_word()
            self._save()
        elif key == "F11":
            self.s["cat"] = (self.s["cat"] + 1) % (len(CATEGORIES) + 1)
            name = CATEGORIES[self.s["cat"] - 1][0] if self.s["cat"] else ALL
            if not self.guessed and not self.over:
                self.new_word()                          # nothing guessed yet: switch right away
            else:
                self.msg = "NEXT: " + name
            self._save()
        elif len(key) == 1 and not self.paused:
            self.guess(key)

    def snapshot(self):
        wrong = wrong_letters(self.word, self.guessed)
        return dict(category=self.category, mask=mask(self.word, self.guessed), word=self.word if self.over else "",
                    guessed="".join(sorted(self.guessed)), wrong=len(wrong), over=self.over, won=self.won,
                    paused=self.paused, msg=self.msg, streak=self.s["streak"], wins=self.s["wins"],
                    played=self.s["played"], hint=self.now() < self.hint_until)

ACC = SYS_PINK
BALLOONS = ((31, 21, SYS_RED), (41, 17, SYS_ORANGE), (51, 21, SYS_YELLOW),
            (29, 32, SYS_GREEN), (40, 28, SYS_BLUE), (52, 32, SYS_PURPLE))
GIFT_X, GIFT_Y = 35, 48

def draw_scene(cv, s):
    lost = s["over"] and not s["won"]
    gy = GIFT_Y
    for k, (x, y, c) in enumerate(BALLOONS):
        popped = k < s["wrong"]
        if popped:                                       # a little burst where the balloon was
            for dx, dy in ((-3, -3), (3, -3), (-3, 3), (3, 3)):
                cv.polyline([(x + dx * 0.4, y + dy * 0.4), (x + dx, y + dy)], 1.0, GRAY2)
            continue
        cv.polyline([(x, y + 5), (x + (GIFT_X + 6 - x) * 0.5, y + 10), (GIFT_X + 6, gy)], 0.8, GRAY1)
        cv.dot(x, y, 4.6, c)
        cv.dot(x - 1.6, y - 1.8, 1.1, LABEL, 0.55)        # shine
    color = SYS_GREEN if s["won"] else GRAY3 if lost else ACC
    cv.rrect(GIFT_X, gy, 13, 10, 2, color)
    cv.rect(GIFT_X + 5, gy, 3, 10, LABEL)
    cv.rect(GIFT_X, gy + 3, 13, 2, LABEL)

def render(s):
    cv = Canvas()
    header(cv, s["category"], ACC, "STREAK %d" % s["streak"])
    draw_scene(cv, s)
    lx = 68
    for i in range(26):                                  # the alphabet: green hits, dim misses
        ch = chr(65 + i)
        x, y = lx + (i % 7) * 10, 14 + (i // 7) * 10
        if ch in s["guessed"]:
            hit = ch in s["mask"] or ch in s["word"]
            if hit:
                cv.rrect(x - 1, y - 2, 10, 11, 3, tuple(v // 4 for v in SYS_GREEN))
            color = SYS_GREEN if hit else GRAY3
        else:
            color = GRAY1 if s["paused"] or s["over"] else LABEL
        draw_smooth(cv, ch, x + (8 - smooth_width(ch, 7, 0.16)) // 2, y, 7, color, 0.16)
    n = len(s["mask"])
    size = 9 if n <= 9 else 8
    step = min(12, (R - L + 1) // n)
    x0 = CX - step * n // 2
    full = s["word"] or s["mask"]
    for i, ch in enumerate(s["mask"]):
        x = x0 + i * step
        cv.rrect(x + 1, 70, step - 3, 2, 1, GRAY3)
        shown = ch if ch != "_" else full[i] if s["over"] else ""
        if shown:
            color = LABEL if ch != "_" else SYS_RED
            if s["won"]:
                color = SYS_GREEN
            draw_smooth(cv, shown, x + (step - 1 - smooth_width(shown, size, 0.17)) // 2, 59, size, color, 0.17)
    if s["msg"]:
        footer(cv, s["msg"], SYS_ORANGE)
    elif s["paused"]:
        footer(cv, "PAUSED  INS PLAY", ACC)
    elif s["over"]:
        footer(cv, ("SAVED IT!" if s["won"] else "GIFT FELL") + "  INS+1 NEXT", SYS_GREEN if s["won"] else SYS_RED)
    elif s["hint"]:
        footer(cv, "INS PAUSE  INS+3 TOPIC")
    else:
        footer(cv, "%d BALLOONS LEFT" % (LIVES - s["wrong"]) if s["wrong"] < LIVES - 1 else "LAST BALLOON!",
               GRAY1 if s["wrong"] < LIVES - 1 else SYS_ORANGE)
    return cv

def previews():
    def game(word, cat, letters, **stats):
        a = App(now=lambda: 100.0, rng=random.Random(1), persist=False)
        a.word, a.category = word, cat
        a.guessed, a.over, a.won = [], False, False
        a.s.update(stats)
        for ch in letters:
            a.guess(ch)
        a.hint_until = 0
        return a.snapshot()
    one = game("PENGUIN", "ANIMALS", "EATSNR", streak=3, wins=8, played=10)
    two = game("RAINBOW", "NATURE", "AEROWINTB", streak=4, wins=9, played=11)
    three = game("TRUMPET", "MUSIC", "AEOSILNRDC", streak=0, wins=9, played=12)
    return [("1_guessing.png", one), ("2_saved.png", two), ("3_fell.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    words = [w for _, ws in CATEGORIES for w in ws]
    check("about 300 words", 280 <= len(words) <= 320, True)
    check("words are 3-10 letters A-Z", [w for w in words if not (w.isalpha() and w.isascii() and 3 <= len(w) <= 10)], [])
    check("categories fit the header", [n for n, _ in CATEGORIES if smooth_width(n, 8, 0.17) > 60], [])
    check("mask", (mask("APPLE", ["P"]), mask("APPLE", list("APLE"))), ("_PP__", "APPLE"))
    check("wrong letters", wrong_letters("APPLE", list("AZPQ")), ["Z", "Q"])
    a = App(now=lambda: 0.0, rng=random.Random(4), persist=False)
    check("starts guessing with letters swallowed", (a.over, typing_paused.is_set()), (False, False))
    a.word = "BANANA"
    a.on_key("A"); a.on_key("A")
    check("a repeated letter counts once", a.guessed, ["A"])
    a.on_key("F10"); a.on_key("N")
    check("paused: letters ignored and released", (a.guessed, typing_paused.is_set()), (["A"], True))
    a.on_key("F10")
    check("resume", typing_paused.is_set(), False)
    for ch in "QXZ":
        a.on_key(ch)
    check("misses pop balloons", a.snapshot()["wrong"], 3)
    a.on_key("N"); a.on_key("B")
    s = a.snapshot()
    check("won", (s["over"], s["won"], s["mask"], s["streak"], s["wins"], s["played"], typing_paused.is_set()),
          (True, True, "BANANA", 1, 1, 1, True))
    a.on_key("C")
    check("no guessing after the end", "C" in a.guessed, False)
    render(s)
    a.on_key("F9")
    check("next word", (a.over, a.guessed, typing_paused.is_set()), (False, [], False))
    a.word = "KIWI"
    for ch in "ABCDEF":
        a.on_key(ch)
    s = a.snapshot()
    check("lost after six misses", (s["over"], s["won"], s["word"], s["streak"], s["played"]), (True, False, "KIWI", 0, 2))
    render(s)
    a.on_key("F9")
    a.on_key("F11")
    check("topic changes at once when nothing is guessed", (a.s["cat"], a.category), (1, "ANIMALS"))
    a.on_key("E")
    a.on_key("F11")
    check("topic for the next word", (a.s["cat"], a.msg), (2, "NEXT: FOOD"))
    a.on_key("F9")
    check("giving up counts as a miss", (a.s["played"], a.category), (3, "FOOD"))
    seen = set()
    for _ in range(25):
        a.new_word()
        seen.add(a.word)
    check("no repeats among recent words", len(seen), 25)
    for _ in range(len(CATEGORIES)):
        a.on_key("F11")
    check("topic wraps to ALL", a.s["cat"], 1)
    a.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    for _, sn in previews():
        render(sn)
    print("hangman sim:", "ok" if ok else "FAILED")
    return ok
