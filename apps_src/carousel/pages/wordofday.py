"""ROG AZOTH II Word of the Day.

One interesting English word each day with its part of speech and a short definition. The list is built in
(nothing is fetched) and everyone sees the same word on the same date.
Keys (only these are swallowed, normal typing is untouched; hold F9/F10 to browse quickly):
  F9 next word   F10 previous word   F11 back to today's word   F12 quit
Two minutes after the last key it returns to today's word by itself.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10", "INS+3": "F11", "INS+ENTER": "F11",
            "INS+BACKSPACE": None}                                           # used when it runs on its own
BACK_S = 120                   # browsing ends by itself after this many seconds without a key
COLS, MAX_DEF = 19, 54         # a definition is at most 54 characters and wraps to three lines of 19
POS = {"N": "NOUN", "V": "VERB", "A": "ADJECTIVE"}
WD = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

# word | N noun, V verb, A adjective | definition (written for this app)
WORD_TEXT = """
SERENDIPITY|N|A HAPPY DISCOVERY MADE BY PURE CHANCE
EPHEMERAL|A|LASTING ONLY A VERY SHORT TIME
PRAGMATIC|A|GUIDED BY WHAT WORKS IN PRACTICE
RESILIENT|A|ABLE TO RECOVER QUICKLY FROM SETBACKS
ELOQUENT|A|FLUENT, CLEAR AND MOVING IN SPEECH
CANDID|A|FRANK AND HONEST, WITHOUT PRETENCE
TENACIOUS|A|HOLDING ON FIRMLY, NOT GIVING UP
LUCID|A|CLEAR AND EASY TO UNDERSTAND
NUANCE|N|A SMALL, SUBTLE SHADE OF MEANING
ZENITH|N|THE HIGHEST POINT, THE PEAK
NADIR|N|THE LOWEST POINT OF ANYTHING
CATALYST|N|SOMETHING THAT SPEEDS UP A CHANGE
PARADOX|N|A TRUE STATEMENT THAT SEEMS TO DENY ITSELF
AMBIGUOUS|A|OPEN TO MORE THAN ONE MEANING
METICULOUS|A|VERY CAREFUL ABOUT SMALL DETAILS
FRUGAL|A|CAREFUL NOT TO WASTE MONEY OR GOODS
GREGARIOUS|A|FOND OF COMPANY, SOCIABLE
STOIC|A|BEARING HARDSHIP WITHOUT COMPLAINT
WANDERLUST|N|A STRONG WISH TO TRAVEL AND EXPLORE
NOSTALGIA|N|A FOND LONGING FOR TIMES GONE BY
EUPHORIA|N|A FEELING OF INTENSE JOY
SOLITUDE|N|THE STATE OF BEING PEACEFULLY ALONE
EMPATHY|N|FEELING WHAT ANOTHER PERSON FEELS
INTEGRITY|N|HONESTY AND FIRM MORAL PRINCIPLES
HUMILITY|N|A MODEST VIEW OF ONE'S OWN WORTH
DILIGENT|A|STEADY AND CAREFUL IN ONE'S WORK
ASTUTE|A|SHREWD, QUICK TO SEE WHAT REALLY MATTERS
BENEVOLENT|A|KIND AND WISHING OTHERS WELL
CONCISE|A|SAYING MUCH IN FEW WORDS
VERBOSE|A|USING MORE WORDS THAN NEEDED
OBSOLETE|A|NO LONGER IN USE, OUT OF DATE
UBIQUITOUS|A|SEEMING TO BE EVERYWHERE AT ONCE
INEVITABLE|A|CERTAIN TO HAPPEN, UNAVOIDABLE
PLAUSIBLE|A|SEEMING REASONABLE OR LIKELY
TANGIBLE|A|REAL ENOUGH TO BE TOUCHED
ABSTRACT|A|EXISTING AS AN IDEA, NOT A THING
ARBITRARY|A|BASED ON WHIM RATHER THAN REASON
COHERENT|A|LOGICAL AND FITTING TOGETHER WELL
EMPIRICAL|A|BASED ON OBSERVATION, NOT THEORY
IMPLICIT|A|SUGGESTED BUT NOT STATED DIRECTLY
EXPLICIT|A|STATED CLEARLY, LEAVING NO DOUBT
INTRINSIC|A|BELONGING TO THE NATURE OF A THING
REDUNDANT|A|NO LONGER NEEDED, SUPERFLUOUS
TRIVIAL|A|OF LITTLE VALUE OR IMPORTANCE
VIABLE|A|ABLE TO WORK OR SUCCEED
VOLATILE|A|LIKELY TO CHANGE FAST AND WITHOUT WARNING
DORMANT|A|ASLEEP OR INACTIVE FOR A TIME
PRISTINE|A|FRESH AND CLEAN, AS IF NEW
OPAQUE|A|NOT LETTING LIGHT THROUGH, HARD TO GRASP
RADIANT|A|SHINING BRIGHTLY, GLOWING WITH JOY
SERENE|A|CALM, PEACEFUL AND UNTROUBLED
VIVID|A|BRIGHT, STRONG AND FULL OF LIFE
AUSTERE|A|PLAIN AND STRICT, WITHOUT COMFORTS
ROBUST|A|STRONG, STURDY AND HARD TO BREAK
NIMBLE|A|QUICK AND LIGHT IN MOVEMENT OR THOUGHT
AGILE|A|ABLE TO MOVE AND ADAPT QUICKLY
PRUDENT|A|ACTING WITH CARE FOR THE FUTURE
ZEALOUS|A|FULL OF ENERGY FOR A CAUSE
VIGILANT|A|KEEPING CAREFUL WATCH FOR DANGER
WHIMSICAL|A|PLAYFULLY ODD OR FANCIFUL
QUIRKY|A|UNUSUAL IN AN APPEALING WAY
JOVIAL|A|CHEERFUL AND FRIENDLY
EARNEST|A|SERIOUS AND SINCERE IN INTENT
PENSIVE|A|DEEP IN QUIET, SERIOUS THOUGHT
WISTFUL|A|FULL OF GENTLE, SAD LONGING
AMIABLE|A|FRIENDLY AND PLEASANT TO BE WITH
CORDIAL|A|WARM AND POLITE
DISCREET|A|CAREFUL NOT TO REVEAL TOO MUCH
ADEPT|A|VERY SKILLED AT SOMETHING
NOVICE|N|A BEGINNER, NEW TO A SKILL
MENTOR|N|A TRUSTED AND EXPERIENCED ADVISER
PIONEER|N|ONE OF THE FIRST TO EXPLORE A FIELD
ARTISAN|N|A WORKER SKILLED IN A CRAFT
NOMAD|N|A WANDERER WITH NO FIXED HOME
MAVERICK|N|AN INDEPENDENT, UNORTHODOX THINKER
POLYMATH|N|A PERSON LEARNED IN MANY FIELDS
ALTRUISM|N|SELFLESS CARE FOR THE GOOD OF OTHERS
ANOMALY|N|SOMETHING THAT DEPARTS FROM THE NORM
ANALOGY|N|A COMPARISON THAT EXPLAINS AN IDEA
AXIOM|N|A STATEMENT ACCEPTED AS SELF-EVIDENT
CAVEAT|N|A WARNING OR CONDITION TO KEEP IN MIND
DILEMMA|N|A HARD CHOICE BETWEEN TWO OPTIONS
ENIGMA|N|A PUZZLING PERSON OR THING
EPIPHANY|N|A SUDDEN MOMENT OF INSIGHT
EPITOME|N|A PERFECT EXAMPLE OF A QUALITY
FACADE|N|THE FRONT OF A BUILDING, A FALSE SHOW
FALLACY|N|A MISTAKEN BELIEF OR FAULTY ARGUMENT
HIERARCHY|N|A SYSTEM OF RANKS, ONE ABOVE ANOTHER
HYPOTHESIS|N|AN IDEA PUT FORWARD TO BE TESTED
IRONY|N|SAYING ONE THING AND MEANING THE OPPOSITE
METAPHOR|N|DESCRIBING ONE THING AS IF IT WERE ANOTHER
MOMENTUM|N|THE FORCE THAT KEEPS A THING MOVING
PARADIGM|N|A MODEL OR PATTERN OF THINKING
PARITY|N|THE STATE OF BEING EQUAL
PINNACLE|N|THE HIGHEST OR MOST SUCCESSFUL POINT
PRECEDENT|N|AN EARLIER CASE TAKEN AS A GUIDE
QUANDARY|N|A STATE OF DOUBT ABOUT WHAT TO DO
RAPPORT|N|A CLOSE, EASY UNDERSTANDING BETWEEN PEOPLE
SYNERGY|N|JOINT EFFORT WORTH MORE THAN ITS PARTS
SYMMETRY|N|EXACT BALANCE BETWEEN TWO HALVES
THRESHOLD|N|A DOORSILL, THE POINT WHERE CHANGE BEGINS
TRAJECTORY|N|THE PATH OF A MOVING OBJECT
UTOPIA|N|AN IMAGINED PERFECT PLACE
VERTIGO|N|A DIZZY FEELING OF WHIRLING
VORTEX|N|A WHIRLING MASS OF AIR OR WATER
ZEITGEIST|N|THE SPIRIT AND MOOD OF AN ERA
ARCHIVE|N|A STORE OF HISTORICAL RECORDS
ARTIFACT|N|AN OBJECT MADE BY PEOPLE LONG AGO
CADENCE|N|THE RHYTHM AND FLOW OF SOUND
CIPHER|N|A SECRET CODE FOR WRITING
COMPASS|N|A TOOL THAT SHOWS WHERE NORTH LIES
ECLIPSE|N|THE HIDING OF ONE SKY BODY BY ANOTHER
EQUINOX|N|A DAY WHEN DAY AND NIGHT ARE EQUAL
SOLSTICE|N|THE LONGEST OR SHORTEST DAY OF THE YEAR
HORIZON|N|THE LINE WHERE EARTH AND SKY MEET
LABYRINTH|N|A MAZE OF WINDING PATHS
MIRAGE|N|AN IMAGE OF WATER THAT IS NOT THERE
MOSAIC|N|A PICTURE MADE OF SMALL COLOURED PIECES
OASIS|N|A GREEN, WATERED SPOT IN A DESERT
ODYSSEY|N|A LONG JOURNEY FULL OF ADVENTURE
PANORAMA|N|A WIDE, UNBROKEN VIEW ALL AROUND
PRISM|N|GLASS THAT SPLITS LIGHT INTO COLOURS
QUASAR|N|A VERY BRIGHT AND DISTANT GALAXY CORE
NEBULA|N|A CLOUD OF GAS AND DUST IN SPACE
SILHOUETTE|N|A DARK SHAPE SEEN AGAINST LIGHT
TAPESTRY|N|A HEAVY CLOTH WITH WOVEN PICTURES
TWILIGHT|N|THE SOFT LIGHT JUST AFTER SUNSET
AURORA|N|COLOURED LIGHTS IN THE POLAR NIGHT SKY
CASCADE|N|A SMALL WATERFALL, A FLOWING SERIES
EMBER|N|A GLOWING PIECE OF A DYING FIRE
GLACIER|N|A SLOW RIVER OF ICE
LAGOON|N|SHALLOW WATER CUT OFF FROM THE SEA
MERIDIAN|N|A LINE OF LONGITUDE FROM POLE TO POLE
MONSOON|N|A SEASONAL WIND THAT BRINGS HEAVY RAIN
PLATEAU|N|A STRETCH OF HIGH, FLAT LAND
TUNDRA|N|A COLD, TREELESS ARCTIC PLAIN
ZEPHYR|N|A SOFT, GENTLE BREEZE
ADAPT|V|TO CHANGE TO SUIT NEW CONDITIONS
ADVOCATE|V|TO SPEAK UP IN SUPPORT OF A CAUSE
ALLEVIATE|V|TO MAKE PAIN OR A PROBLEM LESS SEVERE
AMPLIFY|V|TO MAKE LOUDER OR STRONGER
CULTIVATE|V|TO GROW OR DEVELOP WITH CARE
DECIPHER|V|TO WORK OUT THE MEANING OF A CODE
DELEGATE|V|TO HAND A TASK TO SOMEONE ELSE
DEVIATE|V|TO TURN AWAY FROM THE USUAL COURSE
DISCERN|V|TO SEE OR UNDERSTAND WITH EFFORT
ELABORATE|V|TO EXPLAIN IN MORE DETAIL
EMULATE|V|TO TRY TO EQUAL BY IMITATING
ENDEAVOUR|V|TO TRY HARD TO ACHIEVE SOMETHING
ENHANCE|V|TO IMPROVE THE QUALITY OF
EVOKE|V|TO CALL UP A FEELING OR MEMORY
FATHOM|V|TO UNDERSTAND AFTER MUCH THOUGHT
FLOURISH|V|TO GROW WELL AND THRIVE
FOSTER|V|TO HELP SOMETHING GROW OR DEVELOP
GALVANIZE|V|TO SHOCK OR STIR INTO ACTION
ILLUMINATE|V|TO LIGHT UP, TO MAKE CLEAR
IMPROVISE|V|TO MAKE UP ON THE SPOT
INFER|V|TO REACH A CONCLUSION FROM EVIDENCE
INNOVATE|V|TO BRING IN NEW IDEAS OR METHODS
MEANDER|V|TO WANDER ALONG A WINDING PATH
MITIGATE|V|TO MAKE LESS HARSH OR SERIOUS
NAVIGATE|V|TO FIND AND STEER A WAY THROUGH
NURTURE|V|TO CARE FOR AND HELP TO GROW
PERSEVERE|V|TO KEEP GOING DESPITE DIFFICULTY
PONDER|V|TO THINK ABOUT CAREFULLY AND AT LENGTH
RECONCILE|V|TO BRING BACK INTO AGREEMENT
REFINE|V|TO IMPROVE BY SMALL CHANGES
REITERATE|V|TO SAY AGAIN FOR EMPHASIS
RESONATE|V|TO ECHO, TO STRIKE A CHORD WITH SOMEONE
SAVOUR|V|TO ENJOY SLOWLY AND FULLY
SCRUTINIZE|V|TO EXAMINE CLOSELY AND CRITICALLY
SPECULATE|V|TO GUESS WITHOUT FIRM EVIDENCE
STREAMLINE|V|TO MAKE SIMPLER AND MORE EFFICIENT
SYNTHESIZE|V|TO COMBINE PARTS INTO A WHOLE
THRIVE|V|TO GROW STRONG AND DO WELL
TRANSCEND|V|TO RISE ABOVE THE USUAL LIMITS
UNRAVEL|V|TO UNTANGLE, TO SOLVE A MYSTERY
VALIDATE|V|TO CONFIRM THAT SOMETHING IS SOUND
VENTURE|V|TO DARE TO GO SOMEWHERE RISKY
WANDER|V|TO ROAM WITHOUT A FIXED AIM
ACUMEN|N|SHARP, QUICK JUDGEMENT
AMBIENCE|N|THE MOOD OR FEEL OF A PLACE
BREVITY|N|SHORTNESS OF SPEECH OR TIME
CANDOUR|N|OPEN AND HONEST SPEECH
CLARITY|N|THE QUALITY OF BEING CLEAR
COURAGE|N|STRENGTH TO FACE FEAR OR DANGER
FINESSE|N|DELICATE SKILL IN HANDLING THINGS
FORTITUDE|N|COURAGE IN PAIN OR ADVERSITY
GRATITUDE|N|THE FEELING OF BEING THANKFUL
HARMONY|N|A PLEASING BLEND OF PARTS OR SOUNDS
INGENUITY|N|CLEVERNESS IN INVENTING THINGS
INSIGHT|N|A DEEP AND CLEAR UNDERSTANDING
PATIENCE|N|CALM ENDURANCE OF DELAY OR TROUBLE
PROWESS|N|GREAT SKILL OR BRAVERY
RESOLVE|N|FIRM DETERMINATION TO DO SOMETHING
TENACITY|N|THE HABIT OF NEVER LETTING GO
VERACITY|N|TRUTHFULNESS AND ACCURACY
WISDOM|N|GOOD JUDGEMENT BORN OF EXPERIENCE
ZEAL|N|GREAT ENERGY IN PURSUIT OF A GOAL
ALACRITY|N|CHEERFUL READINESS AND SPEED
AESTHETIC|A|CONCERNED WITH BEAUTY AND TASTE
AUTHENTIC|A|GENUINE, NOT A COPY
ECLECTIC|A|DRAWN FROM MANY DIFFERENT SOURCES
ELUSIVE|A|HARD TO FIND, CATCH OR REMEMBER
FEASIBLE|A|POSSIBLE TO DO WITHOUT GREAT TROUBLE
IMMINENT|A|ABOUT TO HAPPEN VERY SOON
INTREPID|A|FEARLESS AND ADVENTUROUS
LATENT|A|PRESENT BUT NOT YET VISIBLE
MUNDANE|A|ORDINARY AND RATHER DULL
OMINOUS|A|HINTING THAT SOMETHING BAD IS COMING
POIGNANT|A|TOUCHING THE HEART WITH SADNESS
PROFOUND|A|VERY DEEP IN FEELING OR MEANING
RUSTIC|A|SIMPLE AND OF THE COUNTRYSIDE
SUBLIME|A|SO GRAND IT INSPIRES AWE
SUBTLE|A|SO FINE IT IS HARD TO NOTICE
TACIT|A|UNDERSTOOD WITHOUT BEING SAID
TRANQUIL|A|FREE FROM NOISE AND DISTURBANCE
VERSATILE|A|ABLE TO DO MANY DIFFERENT THINGS
VIBRANT|A|FULL OF ENERGY AND COLOUR
LUMINOUS|A|GIVING OFF LIGHT, SHINING
"""
WORDS = [tuple(ln.split("|")) for ln in WORD_TEXT.split("\n") if ln]

def shuffled(n, seed):
    """A fixed order of 0..n-1, the same on every PC and every Python version: Fisher-Yates driven by a 64-bit LCG."""
    order, x = list(range(n)), seed
    for i in range(n - 1, 0, -1):
        x = (x * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
        j = (x >> 33) % (i + 1)
        order[i], order[j] = order[j], order[i]
    return order

ORDER = shuffled(len(WORDS), 20261)

def daily(ordinal):
    """Index into WORDS of the word for a date given as its ordinal (datetime.date.toordinal)."""
    return ORDER[ordinal % len(ORDER)]

def big_fits(word):
    """True when the word can be drawn at scale 2 inside the safe area (10 letters at most)."""
    return text_width(word, 2) <= X1 - X0 + 1

class App:
    def __init__(self, today=datetime.date.today, clock=time.monotonic, persist=True):
        self.today, self.clock, self.persist = today, clock, persist    # nothing to save: the word follows the date
        self.off = 0                                           # days ahead of today, counted round the whole list
        self.back_at = 0.0
        self.hint_until = clock() + 8
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        n = len(WORDS)
        if key == "F9":
            self.off = (self.off + 1) % n
        elif key == "F10":
            self.off = (self.off - 1) % n
        elif key == "F11":
            self.off = 0
        self.back_at = self.clock() + BACK_S
        self.hint_until = self.clock() + 5
    def snapshot(self):
        now = self.clock()
        if self.off and now > self.back_at:
            self.off = 0                                       # back to today's word after a while without a key
        d, n = self.today(), len(WORDS)
        word, pos, text = WORDS[daily(d.toordinal() + self.off)]
        return dict(word=word, pos=POS[pos], lines=wrap_text(text, COLS),
                    off=self.off if self.off <= n // 2 else self.off - n,
                    date="%s %d %s %d" % (WD[d.weekday()], d.day, MON[d.month - 1], d.year), hint=now < self.hint_until)

ACCENT = SYS_YELLOW
WORD_SIZES = (20, 18, 16, 14, 12, 11, 10, 9, 8)               # the word itself, as large as its length allows

def when(off):
    """The bottom line while browsing: how far the word shown is from today's."""
    if off in (1, -1):
        return "TOMORROW'S WORD" if off > 0 else "YESTERDAY'S WORD"
    return "IN %d DAYS" % off if off > 0 else "%d DAYS AGO" % -off

def wrap_px(text, width, size, weight=0.15):
    """Words wrapped into lines of at most `width` pixels."""
    lines, cur = [], ""
    for word in text.split():
        if cur and smooth_width(cur + " " + word, size, weight) > width:
            lines.append(cur); cur = word
        else:
            cur = cur + " " + word if cur else word
    return lines + [cur] if cur else lines

def render(s):
    cv = Canvas()
    today = s["off"] == 0
    header(cv, "WORD OF THE DAY", ACCENT if today else LABEL2)
    word = s["word"]
    size = fit_size(word, R - L + 1, WORD_SIZES, 0.17)
    csmooth(cv, word, 13 + (20 - size) // 2, size, LABEL, 0.17)
    w = int(smooth_width(s["pos"], 7, 0.16)) + 12              # the part of speech on a small capsule
    cv.rrect(CX - w // 2, 35, w, 11, 5.5, GRAY5)
    csmooth(cv, s["pos"], 37, 7, SYS_CYAN, 0.16, CX - w // 2 + w / 2.0)
    text = " ".join(s["lines"])
    for size in (9, 8, 7):                                     # the definition: two lines large, or three small
        lines = wrap_px(text, R - L + 1, size)
        pitch = size + (3 if size > 7 else 2)
        if len(lines) * pitch - (pitch - size) <= 25:
            break
    y = 49 + (25 - (len(lines[:3]) * pitch - (pitch - size))) // 2
    for i, ln in enumerate(lines[:3]):
        csmooth(cv, ln, y + i * pitch, size, LABEL, 0.15)
    if s["hint"]:
        footer(cv, "%s NEXT %s TODAY" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS)))
    else:
        footer(cv, s["date"] if today else when(s["off"]), GRAY2 if today else SYS_CYAN)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def day_of(word, start=datetime.date(2026, 12, 2)):
    """The first date from `start` on which `word` is the word of the day (for the sample screens and the checks)."""
    o = next(o for o in range(start.toordinal(), start.toordinal() + len(WORDS)) if WORDS[daily(o)][0] == word)
    return datetime.date.fromordinal(o)

def previews():
    c = FakeClock()
    a = App(lambda: day_of("EPHEMERAL"), c, persist=False)
    c.t += 60
    one = a.snapshot()
    d = day_of("SERENDIPITY") - datetime.timedelta(days=1)
    b = App(lambda: d, c, persist=False)
    b.on_key("F9"); c.t += 60
    two = b.snapshot()
    e = App(lambda: day_of("WANDERLUST"), c, persist=False)
    three = e.snapshot()
    return [("1_today.png", one), ("2_long_word.png", two), ("3_keys.png", three)]

def sim():
    D, ok = datetime.date, True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    n = len(WORDS)
    check("at least 180 words", n >= 180, True)
    check("three fields each, known part of speech", [w for w in WORDS if len(w) != 3 or w[1] not in POS], [])
    check("no duplicates", len({w[0] for w in WORDS}), n)
    check("words are letters only and fit one line", [w[0] for w in WORDS if not w[0].isalpha() or len(w[0]) > COLS
                                                      or w[0] != w[0].upper()], [])
    check("only characters the screen can draw", [w[0] for w in WORDS if any(ch != " " and ch not in FONT for ch in w[2])],
          [])
    check("definitions are short", [w[0] for w in WORDS if not 0 < len(w[2]) <= MAX_DEF], [])
    check("definitions wrap to three lines", [w[0] for w in WORDS if len(wrap_text(w[2], COLS)) > 3
                                              or any(len(ln) > COLS for ln in wrap_text(w[2], COLS))], [])
    check("every word fits the screen", [w[0] for w in WORDS if text_width(w[0], 2 if big_fits(w[0]) else 1) > X1 - X0 + 1],
          [])
    check("the fixed order is a permutation", sorted(ORDER), list(range(n)))
    check("the order is the same everywhere", shuffled(10, 20261), [7, 3, 9, 0, 1, 5, 2, 8, 6, 4])
    day = [D(2026, 12, 2)]
    c = FakeClock(); a = App(lambda: day[0], c, persist=False)
    first = a.snapshot()
    check("stable within a day", a.snapshot(), first)
    check("the daily word", first["word"], WORDS[daily(D(2026, 12, 2).toordinal())][0])
    check("starts with the key hint, on today's word", (first["hint"], first["off"], first["date"]),
          (True, 0, "WED 2 DEC 2026"))
    c.t += 9
    check("the hint goes away", a.snapshot()["hint"], False)
    day[0] = D(2026, 12, 3)
    second = a.snapshot()
    check("changes with the date", (second["word"] != first["word"], second["date"]), (True, "THU 3 DEC 2026"))
    check("a full cycle shows every word once", len({WORDS[daily(o)][0] for o in range(730000, 730000 + n)}), n)
    check("and then repeats", daily(730000 + n), daily(730000))
    a.on_key("F10")
    s = a.snapshot()
    check("F10 is yesterday's word", (s["word"], s["off"], s["hint"]), (first["word"], -1, True))
    a.on_key("F9"); a.on_key("F9")
    check("F9 goes forward", (a.snapshot()["off"], a.snapshot()["word"]), (1, WORDS[daily(day[0].toordinal() + 1)][0]))
    a.on_key("F11")
    check("F11 returns to today", (a.snapshot()["off"], a.snapshot()["word"]), (0, second["word"]))
    for _ in range(n):
        a.on_key("F9")
    check("browsing forward wraps round the list", (a.off, a.snapshot()["word"]), (0, second["word"]))
    a.on_key("F10")
    check("browsing backward wraps too", (a.off, a.snapshot()["off"]), (n - 1, -1))
    c.t += BACK_S - 1
    check("still browsing", a.snapshot()["off"], -1)
    c.t += 2
    check("returns to today by itself", a.snapshot()["off"], 0)
    check("bottom line", [when(x) for x in (1, -1, 5, -30)],
          ["TOMORROW'S WORD", "YESTERDAY'S WORD", "IN 5 DAYS", "30 DAYS AGO"])
    for w in WORDS:                                            # every entry draws without leaving the safe area
        cv = render(dict(word=w[0], pos=POS[w[1]], lines=wrap_text(w[2], COLS), off=0, date="WED 2 DEC 2026", hint=False))
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area: " + w[0], False, True)
                break
    for _, sn in previews() + [("", s), ("", first)]:
        render(sn)
    print("wordofday sim:", "ok" if ok else "FAILED")
    return ok
