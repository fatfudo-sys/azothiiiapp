"""ROG AZOTH II Quotes.

A short saying each day: traditional proverbs and lines from authors who died before 1900 (all in the public
domain). The list is built in (nothing is fetched) and everyone sees the same saying on the same date.
Keys (only these are swallowed, normal typing is untouched; hold F9/F10 to browse quickly):
  F9 next saying   F10 previous saying   F11 back to today's   F12 quit
Two minutes after the last key it returns to today's saying by itself.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: datetime
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x78, 0x79)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9", "INS+LEFT": "F10"}
BACK_S = 120                   # browsing ends by itself after this many seconds without a key
COLS, ROWS, MAX_LEN = 19, 5, 95

# saying | author, or PROVERB for a traditional saying
QUOTE_TEXT = """
A STITCH IN TIME SAVES NINE.|PROVERB
MANY HANDS MAKE LIGHT WORK.|PROVERB
ACTIONS SPEAK LOUDER THAN WORDS.|PROVERB
THE EARLY BIRD CATCHES THE WORM.|PROVERB
PRACTICE MAKES PERFECT.|PROVERB
BETTER LATE THAN NEVER.|PROVERB
WHERE THERE IS A WILL, THERE IS A WAY.|PROVERB
ROME WAS NOT BUILT IN A DAY.|PROVERB
TWO HEADS ARE BETTER THAN ONE.|PROVERB
STILL WATERS RUN DEEP.|PROVERB
EVERY CLOUD HAS A SILVER LINING.|PROVERB
STRIKE WHILE THE IRON IS HOT.|PROVERB
MEASURE TWICE, CUT ONCE.|PROVERB
A FRIEND IN NEED IS A FRIEND INDEED.|PROVERB
THE PROOF OF THE PUDDING IS IN THE EATING.|PROVERB
DON'T COUNT YOUR CHICKENS BEFORE THEY HATCH.|PROVERB
NOTHING VENTURED, NOTHING GAINED.|PROVERB
NECESSITY IS THE MOTHER OF INVENTION.|PROVERB
HONESTY IS THE BEST POLICY.|PROVERB
LOOK BEFORE YOU LEAP.|PROVERB
A WATCHED POT NEVER BOILS.|PROVERB
EMPTY VESSELS MAKE THE MOST NOISE.|PROVERB
MAKE HAY WHILE THE SUN SHINES.|PROVERB
FORTUNE FAVOURS THE BOLD.|PROVERB
TIME AND TIDE WAIT FOR NO MAN.|PROVERB
A BIRD IN THE HAND IS WORTH TWO IN THE BUSH.|PROVERB
WHEN IN ROME, DO AS THE ROMANS DO.|PROVERB
ALL GOOD THINGS COME TO THOSE WHO WAIT.|PROVERB
A CHAIN IS ONLY AS STRONG AS ITS WEAKEST LINK.|PROVERB
OUT OF SIGHT, OUT OF MIND.|PROVERB
PRIDE GOES BEFORE A FALL.|PROVERB
HASTE MAKES WASTE.|PROVERB
SMOOTH SEAS DO NOT MAKE SKILFUL SAILORS.|PROVERB
FALL SEVEN TIMES, STAND UP EIGHT.|PROVERB
DIG THE WELL BEFORE YOU ARE THIRSTY.|PROVERB
A BOOK IS LIKE A GARDEN CARRIED IN THE POCKET.|PROVERB
LITTLE BY LITTLE, ONE TRAVELS FAR.|PROVERB
A GOOD BEGINNING MAKES A GOOD ENDING.|PROVERB
AFTER RAIN COMES FAIR WEATHER.|PROVERB
MIGHTY OAKS FROM LITTLE ACORNS GROW.|PROVERB
IF YOU CHASE TWO RABBITS, YOU WILL CATCH NEITHER.|PROVERB
SHARED JOY IS DOUBLE JOY, SHARED SORROW IS HALF A SORROW.|PROVERB
EVEN A SMALL STAR SHINES IN THE DARKNESS.|PROVERB
ONE KIND WORD CAN WARM THREE WINTER MONTHS.|PROVERB
VISION WITHOUT ACTION IS A DAYDREAM. ACTION WITHOUT VISION IS A NIGHTMARE.|PROVERB
THE FROG IN THE WELL KNOWS NOTHING OF THE GREAT OCEAN.|PROVERB
IT TAKES ALL SORTS TO MAKE A WORLD.|PROVERB
A PROBLEM SHARED IS A PROBLEM HALVED.|PROVERB
THE DARKEST HOUR IS JUST BEFORE THE DAWN.|PROVERB
EASY COME, EASY GO.|PROVERB
IF AT FIRST YOU DON'T SUCCEED, TRY, TRY AGAIN.|PROVERB
A PLACE FOR EVERYTHING, AND EVERYTHING IN ITS PLACE.|PROVERB
GOOD THINGS COME IN SMALL PACKAGES.|PROVERB
BETTER SAFE THAN SORRY.|PROVERB
PRACTISE WHAT YOU PREACH.|PROVERB
THE GRASS IS ALWAYS GREENER ON THE OTHER SIDE.|PROVERB
ONE GOOD TURN DESERVES ANOTHER.|PROVERB
TOMORROW IS ANOTHER DAY.|PROVERB
YOU REAP WHAT YOU SOW.|PROVERB
A ROLLING STONE GATHERS NO MOSS.|PROVERB
LEARN TO WALK BEFORE YOU RUN.|PROVERB
WHEN THE WINDS OF CHANGE BLOW, SOME BUILD WALLS AND OTHERS BUILD WINDMILLS.|PROVERB
A WISE MAN CHANGES HIS MIND, A FOOL NEVER WILL.|PROVERB
DO NOT PUT ALL YOUR EGGS IN ONE BASKET.|PROVERB
EXPERIENCE IS THE BEST TEACHER.|PROVERB
HOPE FOR THE BEST AND PREPARE FOR THE WORST.|PROVERB
WELL BEGUN IS HALF DONE.|PROVERB
A LITTLE AXE CAN CUT DOWN A BIG TREE.|PROVERB
HE WHO WOULD CLIMB THE LADDER MUST BEGIN AT THE BOTTOM.|PROVERB
BE NOT AFRAID OF GROWING SLOWLY, BE AFRAID ONLY OF STANDING STILL.|PROVERB
TALK DOES NOT COOK RICE.|PROVERB
DEEP DOUBTS, DEEP WISDOM. SMALL DOUBTS, LITTLE WISDOM.|PROVERB
TO KNOW THE ROAD AHEAD, ASK THOSE COMING BACK.|PROVERB
THE PALEST INK IS BETTER THAN THE BEST MEMORY.|PROVERB
WHO BEGINS TOO MUCH ACCOMPLISHES LITTLE.|PROVERB
TURN YOUR FACE TO THE SUN AND THE SHADOWS FALL BEHIND YOU.|PROVERB
BY LEARNING YOU WILL TEACH, BY TEACHING YOU WILL LEARN.|PROVERB
THERE IS NO TIME LIKE THE PRESENT.|PROVERB
GREAT MINDS THINK ALIKE.|PROVERB
LAUGHTER IS THE BEST MEDICINE.|PROVERB
DON'T CROSS THE BRIDGE UNTIL YOU COME TO IT.|PROVERB
EVERY DOG HAS ITS DAY.|PROVERB
HE WHO HESITATES IS LOST.|PROVERB
PATIENCE IS BITTER, BUT ITS FRUIT IS SWEET.|J.-J. ROUSSEAU
THE ONLY WAY TO HAVE A FRIEND IS TO BE ONE.|RALPH WALDO EMERSON
HITCH YOUR WAGON TO A STAR.|RALPH WALDO EMERSON
NOTHING GREAT WAS EVER ACHIEVED WITHOUT ENTHUSIASM.|RALPH WALDO EMERSON
THE REWARD OF A THING WELL DONE IS TO HAVE DONE IT.|RALPH WALDO EMERSON
THE EARTH LAUGHS IN FLOWERS.|RALPH WALDO EMERSON
ADOPT THE PACE OF NATURE. HER SECRET IS PATIENCE.|RALPH WALDO EMERSON
THE SKY IS THE DAILY BREAD OF THE EYES.|RALPH WALDO EMERSON
WELL DONE IS BETTER THAN WELL SAID.|BENJAMIN FRANKLIN
LOST TIME IS NEVER FOUND AGAIN.|BENJAMIN FRANKLIN
LITTLE STROKES FELL GREAT OAKS.|BENJAMIN FRANKLIN
THERE ARE NO GAINS WITHOUT PAINS.|BENJAMIN FRANKLIN
HE THAT CAN HAVE PATIENCE CAN HAVE WHAT HE WILL.|BENJAMIN FRANKLIN
ONE TODAY IS WORTH TWO TOMORROWS.|BENJAMIN FRANKLIN
DILIGENCE IS THE MOTHER OF GOOD LUCK.|BENJAMIN FRANKLIN
BREVITY IS THE SOUL OF WIT.|WILLIAM SHAKESPEARE
TO THINE OWN SELF BE TRUE.|WILLIAM SHAKESPEARE
ALL THAT GLITTERS IS NOT GOLD.|WILLIAM SHAKESPEARE
BETTER THREE HOURS TOO SOON THAN A MINUTE TOO LATE.|WILLIAM SHAKESPEARE
WE KNOW WHAT WE ARE, BUT KNOW NOT WHAT WE MAY BE.|WILLIAM SHAKESPEARE
LOVE ALL, TRUST A FEW, DO WRONG TO NONE.|WILLIAM SHAKESPEARE
HOW POOR ARE THEY THAT HAVE NOT PATIENCE!|WILLIAM SHAKESPEARE
NOTHING WILL COME OF NOTHING.|WILLIAM SHAKESPEARE
WHAT'S DONE CANNOT BE UNDONE.|WILLIAM SHAKESPEARE
THE COURSE OF TRUE LOVE NEVER DID RUN SMOOTH.|WILLIAM SHAKESPEARE
THERE IS NOTHING EITHER GOOD OR BAD, BUT THINKING MAKES IT SO.|WILLIAM SHAKESPEARE
BE NOT AFRAID OF GREATNESS.|WILLIAM SHAKESPEARE
THE WHEEL IS COME FULL CIRCLE.|WILLIAM SHAKESPEARE
THE UNEXAMINED LIFE IS NOT WORTH LIVING.|SOCRATES
WONDER IS THE BEGINNING OF WISDOM.|SOCRATES
THE BEGINNING IS THE MOST IMPORTANT PART OF THE WORK.|PLATO
ONE SWALLOW DOES NOT MAKE A SUMMER.|ARISTOTLE
THE ROOTS OF EDUCATION ARE BITTER, BUT THE FRUIT IS SWEET.|ARISTOTLE
A FRIEND TO ALL IS A FRIEND TO NONE.|ARISTOTLE
NO MAN EVER STEPS IN THE SAME RIVER TWICE.|HERACLITUS
CHARACTER IS DESTINY.|HERACLITUS
LIFE IS SHORT, ART IS LONG.|HIPPOCRATES
WHO SEEKS SHALL FIND.|SOPHOCLES
TIME IS THE WISEST COUNSELLOR OF ALL.|PERICLES
THE MIND IS NOT A VESSEL TO BE FILLED BUT A FIRE TO BE KINDLED.|PLUTARCH
SEIZE THE DAY.|HORACE
LOVE CONQUERS ALL.|VIRGIL
DRIPPING WATER HOLLOWS OUT A STONE.|OVID
WHILE THERE IS LIFE, THERE IS HOPE.|CICERO
PRACTICE IS THE BEST OF ALL INSTRUCTORS.|PUBLILIUS SYRUS
SLOW AND STEADY WINS THE RACE.|AESOP
NO ACT OF KINDNESS, NO MATTER HOW SMALL, IS EVER WASTED.|AESOP
UNITED WE STAND, DIVIDED WE FALL.|AESOP
NO GREAT THING IS CREATED SUDDENLY.|EPICTETUS
IT IS NOT WHAT HAPPENS TO YOU, BUT HOW YOU REACT TO IT THAT MATTERS.|EPICTETUS
WHILE WE ARE POSTPONING, LIFE SPEEDS BY.|SENECA
WE SUFFER MORE OFTEN IN IMAGINATION THAN IN REALITY.|SENECA
HE WHO IS BRAVE IS FREE.|SENECA
NOT HOW LONG, BUT HOW WELL YOU HAVE LIVED IS THE MAIN THING.|SENECA
WASTE NO MORE TIME ARGUING WHAT A GOOD MAN SHOULD BE. BE ONE.|MARCUS AURELIUS
THE SOUL BECOMES DYED WITH THE COLOUR OF ITS THOUGHTS.|MARCUS AURELIUS
THE JOURNEY OF A THOUSAND MILES BEGINS WITH A SINGLE STEP.|LAO TZU
NATURE DOES NOT HURRY, YET EVERYTHING IS ACCOMPLISHED.|LAO TZU
HE WHO KNOWS OTHERS IS WISE. HE WHO KNOWS HIMSELF IS ENLIGHTENED.|LAO TZU
IT DOES NOT MATTER HOW SLOWLY YOU GO AS LONG AS YOU DO NOT STOP.|CONFUCIUS
REAL KNOWLEDGE IS TO KNOW THE EXTENT OF ONE'S IGNORANCE.|CONFUCIUS
I THINK, THEREFORE I AM.|RENE DESCARTES
THE HEART HAS ITS REASONS WHICH REASON KNOWS NOT.|BLAISE PASCAL
THE BEST IS THE ENEMY OF THE GOOD.|VOLTAIRE
WE MUST CULTIVATE OUR GARDEN.|VOLTAIRE
KNOWLEDGE IS POWER.|FRANCIS BACON
A WISE MAN WILL MAKE MORE OPPORTUNITIES THAN HE FINDS.|FRANCIS BACON
IF I HAVE SEEN FURTHER IT IS BY STANDING ON THE SHOULDERS OF GIANTS.|ISAAC NEWTON
AND YET IT MOVES.|GALILEO GALILEI
ALL THINGS EXCELLENT ARE AS DIFFICULT AS THEY ARE RARE.|BARUCH SPINOZA
TO ERR IS HUMAN, TO FORGIVE DIVINE.|ALEXANDER POPE
A LITTLE LEARNING IS A DANGEROUS THING.|ALEXANDER POPE
HOPE SPRINGS ETERNAL IN THE HUMAN BREAST.|ALEXANDER POPE
NO MAN IS AN ISLAND.|JOHN DONNE
THEY ALSO SERVE WHO ONLY STAND AND WAIT.|JOHN MILTON
THE MIND IS ITS OWN PLACE.|JOHN MILTON
LIVING WELL IS THE BEST REVENGE.|GEORGE HERBERT
IT IS ALWAYS DARKEST JUST BEFORE THE DAY DAWNETH.|THOMAS FULLER
GOOD COMPANY IN A JOURNEY MAKES THE WAY SEEM SHORTER.|IZAAK WALTON
WHATEVER IS WORTH DOING AT ALL IS WORTH DOING WELL.|LORD CHESTERFIELD
GREAT WORKS ARE PERFORMED NOT BY STRENGTH BUT BY PERSEVERANCE.|SAMUEL JOHNSON
OUR GREATEST GLORY IS NOT IN NEVER FALLING, BUT IN RISING EVERY TIME WE FALL.|OLIVER GOLDSMITH
VARIETY'S THE VERY SPICE OF LIFE.|WILLIAM COWPER
THE BEST LAID SCHEMES OF MICE AND MEN GO OFT AWRY.|ROBERT BURNS
NO BIRD SOARS TOO HIGH IF HE SOARS WITH HIS OWN WINGS.|WILLIAM BLAKE
TO SEE A WORLD IN A GRAIN OF SAND.|WILLIAM BLAKE
THE CHILD IS FATHER OF THE MAN.|WILLIAM WORDSWORTH
A THING OF BEAUTY IS A JOY FOR EVER.|JOHN KEATS
BEAUTY IS TRUTH, TRUTH BEAUTY.|JOHN KEATS
HEARD MELODIES ARE SWEET, BUT THOSE UNHEARD ARE SWEETER.|JOHN KEATS
IF WINTER COMES, CAN SPRING BE FAR BEHIND?|PERCY B. SHELLEY
TRUTH IS ALWAYS STRANGE, STRANGER THAN FICTION.|LORD BYRON
THERE IS NO CHARM EQUAL TO TENDERNESS OF HEART.|JANE AUSTEN
NEVER PUT OFF TILL TOMORROW WHAT YOU CAN DO TODAY.|THOMAS JEFFERSON
THE HARDER THE CONFLICT, THE MORE GLORIOUS THE TRIUMPH.|THOMAS PAINE
KNOWING IS NOT ENOUGH, WE MUST APPLY. WILLING IS NOT ENOUGH, WE MUST DO.|J. W. VON GOETHE
THE PEN IS MIGHTIER THAN THE SWORD.|E. BULWER-LYTTON
'TIS BETTER TO HAVE LOVED AND LOST THAN NEVER TO HAVE LOVED AT ALL.|ALFRED TENNYSON
A MAN'S REACH SHOULD EXCEED HIS GRASP.|ROBERT BROWNING
HOPE IS THE THING WITH FEATHERS.|EMILY DICKINSON
FOREVER IS COMPOSED OF NOWS.|EMILY DICKINSON
I AM LARGE, I CONTAIN MULTITUDES.|WALT WHITMAN
INTO EACH LIFE SOME RAIN MUST FALL.|H. W. LONGFELLOW
THE QUESTION IS NOT WHAT YOU LOOK AT, BUT WHAT YOU SEE.|HENRY DAVID THOREAU
OUR LIFE IS FRITTERED AWAY BY DETAIL. SIMPLIFY, SIMPLIFY.|HENRY DAVID THOREAU
THINGS DO NOT CHANGE, WE CHANGE.|HENRY DAVID THOREAU
HEAVEN IS UNDER OUR FEET AS WELL AS OVER OUR HEADS.|HENRY DAVID THOREAU
NO ONE IS USELESS IN THIS WORLD WHO LIGHTENS THE BURDEN OF IT FOR ANYONE ELSE.|CHARLES DICKENS
A GOOD LAUGH IS SUNSHINE IN THE HOUSE.|W. M. THACKERAY
I AM NO BIRD, AND NO NET ENSNARES ME.|CHARLOTTE BRONTE
WHAT DO WE LIVE FOR, IF IT IS NOT TO MAKE LIFE LESS DIFFICULT FOR EACH OTHER?|GEORGE ELIOT
EVEN THE DARKEST NIGHT WILL END AND THE SUN WILL RISE.|VICTOR HUGO
ALL THAT WE SEE OR SEEM IS BUT A DREAM WITHIN A DREAM.|EDGAR ALLAN POE
IT IS BETTER TO FAIL IN ORIGINALITY THAN TO SUCCEED IN IMITATION.|HERMAN MELVILLE
TIME FLIES OVER US, BUT LEAVES ITS SHADOW BEHIND.|NATHANIEL HAWTHORNE
THE SECRET OF SUCCESS IS CONSTANCY TO PURPOSE.|BENJAMIN DISRAELI
THE BALLOT IS STRONGER THAN THE BULLET.|ABRAHAM LINCOLN
IF THERE IS NO STRUGGLE, THERE IS NO PROGRESS.|FREDERICK DOUGLASS
NEVER GIVE UP, FOR THAT IS JUST THE PLACE AND TIME THAT THE TIDE WILL TURN.|HARRIET B. STOWE
I AM NOT AFRAID OF STORMS, FOR I AM LEARNING HOW TO SAIL MY SHIP.|LOUISA MAY ALCOTT
IT'S NO USE GOING BACK TO YESTERDAY, BECAUSE I WAS A DIFFERENT PERSON THEN.|LEWIS CARROLL
TO TRAVEL HOPEFULLY IS A BETTER THING THAN TO ARRIVE.|R. L. STEVENSON
WHAT WE LEARN WITH PLEASURE WE NEVER FORGET.|ALFRED MERCIER
"""
QUOTES = [tuple(ln.split("|")) for ln in QUOTE_TEXT.split("\n") if ln]

def shuffled(n, seed):
    """A fixed order of 0..n-1, the same on every PC and every Python version: Fisher-Yates driven by a 64-bit LCG."""
    order, x = list(range(n)), seed
    for i in range(n - 1, 0, -1):
        x = (x * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
        j = (x >> 33) % (i + 1)
        order[i], order[j] = order[j], order[i]
    return order

ORDER = shuffled(len(QUOTES), 1899)

def daily(ordinal):
    """Index into QUOTES of the saying for a date given as its ordinal (datetime.date.toordinal)."""
    return ORDER[ordinal % len(ORDER)]

def layout(text):
    """(scale, lines): a very short saying is drawn large (three lines of nine letters), the others at normal size."""
    big = wrap_text(text, 9)
    if len(big) <= 3 and all(len(w) <= 9 for w in text.split()):
        return 2, big
    return 1, wrap_text(text, COLS)

class App:
    def __init__(self, today=datetime.date.today, clock=time.monotonic, persist=True):
        self.today, self.clock, self.persist = today, clock, persist    # nothing to save: the saying follows the date
        self.off = 0                                           # days ahead of today, counted round the whole list
        self.back_at = 0.0
        self.hint_until = clock() + 8
    def start(self): pass
    def stop(self): pass
    def on_key(self, key):
        n = len(QUOTES)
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
            self.off = 0                                       # back to today's saying after a while without a key
        n = len(QUOTES)
        text, author = QUOTES[daily(self.today().toordinal() + self.off)]
        sc, lines = layout(text)
        return dict(sc=sc, lines=lines, author=author, off=self.off if self.off <= n // 2 else self.off - n,
                    hint=now < self.hint_until)

ACCENT = SYS_TEAL
TYPE = (16, 14, 12, 11, 10, 9, 8, 7)                           # sizes to try for the saying, largest first

def wrap_px(text, width, size, weight=0.15):
    """Words wrapped into lines of at most `width` pixels, or None if a single word is wider than that."""
    lines, cur = [], ""
    for word in text.split():
        if smooth_width(word, size, weight) > width:
            return None
        if cur and smooth_width(cur + " " + word, size, weight) > width:
            lines.append(cur); cur = word
        else:
            cur = cur + " " + word if cur else word
    return lines + [cur] if cur else lines

def fit_block(text, width, height, sizes, weight=0.15):
    """(size, line pitch, lines): the largest of the sizes at which the wrapped text fits the width and the height."""
    for size in sizes:
        pitch = size + max(3, int(size * 0.34 + 0.5))
        lines = wrap_px(text, width, size, weight)
        if lines is not None and len(lines) * pitch - (pitch - size) <= height:
            return size, pitch, lines
    return size, pitch, (lines or text.split())[:max(1, (height + pitch - size) // pitch)]

def when(off):
    """The bottom line while browsing: how far the saying shown is from today's."""
    if off in (1, -1):
        return "TOMORROW'S QUOTE" if off > 0 else "YESTERDAY'S QUOTE"
    return "IN %d DAYS" % off if off > 0 else "%d DAYS AGO" % -off

def render(s):
    cv = Canvas()
    foot = bool(s["hint"] or s["off"])                         # the bottom line is used only for key hints and browsing
    header(cv, "QUOTE", ACCENT if not s["off"] else LABEL2, "" if s["off"] else "TODAY", GRAY2)
    by = 66 if foot else 77                                    # the author moves down when the bottom line is free
    top, bottom = 14, by - 5
    size, pitch, lines = fit_block(" ".join(s["lines"]), R - L + 1, bottom - top, TYPE)
    y = top + (bottom - top - (len(lines) * pitch - (pitch - size))) // 2
    for ln in lines:
        csmooth(cv, ln, y, size, LABEL, 0.15)
        y += pitch
    proverb = s["author"] == "PROVERB"
    csmooth(cv, s["author"], by, 7, LABEL2 if proverb else ACCENT, 0.16)
    if s["hint"]:
        nxt, back, today = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
        options = ("%s> %s< %s TODAY" % (nxt, back, today), "%s> %s< %s NOW" % (nxt, back, today),
                   "%s> %s TODAY" % (nxt, today))
        footer(cv, next((h for h in options if smooth_width(h, 7) <= R - L + 1), options[-1]))
    elif s["off"]:
        footer(cv, when(s["off"]), GRAY1)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

def day_of(start_of_text, start=datetime.date(2026, 12, 2)):
    """The first date from `start` whose saying begins with the given words (for the sample screens and the checks)."""
    o = next(o for o in range(start.toordinal(), start.toordinal() + len(QUOTES))
             if QUOTES[daily(o)][0].startswith(start_of_text))
    return datetime.date.fromordinal(o)

def previews():
    c = FakeClock()
    a = App(lambda: day_of("NO BIRD SOARS"), c, persist=False)
    c.t += 60
    one = a.snapshot()
    b = App(lambda: day_of("SEIZE THE DAY"), c, persist=False)
    c.t += 60
    two = b.snapshot()
    d = day_of("WHAT DO WE LIVE FOR") - datetime.timedelta(days=1)
    e = App(lambda: d, c, persist=False)
    e.on_key("F9")
    three = e.snapshot()
    return [("1_today.png", one), ("2_short.png", two), ("3_long.png", three)]

def sim():
    D, ok = datetime.date, True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    n = len(QUOTES)
    check("at least 140 sayings", n >= 140, True)
    check("two fields each", [q for q in QUOTES if len(q) != 2], [])
    check("no duplicates", len({q[0] for q in QUOTES}), n)
    check("only characters the screen can draw",
          [q[0][:20] for q in QUOTES if any(ch != " " and ch not in FONT for ch in q[0] + q[1])], [])
    check("at most 95 characters", [q[0][:20] for q in QUOTES if not 0 < len(q[0]) <= MAX_LEN], [])
    check("at most five lines of 19", [q[0][:20] for q in QUOTES if len(wrap_text(q[0], COLS)) > ROWS
                                       or any(len(ln) > COLS for ln in wrap_text(q[0], COLS))], [])
    check("the author fits one line", [q[1] for q in QUOTES if not 0 < len(q[1]) <= COLS], [])
    check("large layout only when it fits", [q[0][:20] for q in QUOTES if layout(q[0])[0] == 2
                                             and (len(layout(q[0])[1]) > 3 or any(len(ln) > 9 for ln in layout(q[0])[1]))], [])
    check("short and long layouts", (layout("SEIZE THE DAY."), layout("KNOWLEDGE IS POWER.")[0], layout(QUOTES[0][0])[0]),
          ((2, ["SEIZE THE", "DAY."]), 2, 1))
    check("the fixed order is a permutation", sorted(ORDER), list(range(n)))
    check("the order is the same everywhere", shuffled(10, 1899), [7, 9, 6, 3, 1, 8, 2, 4, 0, 5])
    day = [D(2026, 12, 2)]
    c = FakeClock(); a = App(lambda: day[0], c, persist=False)
    first = a.snapshot()
    want = QUOTES[daily(D(2026, 12, 2).toordinal())]
    check("stable within a day", a.snapshot(), first)
    check("the daily saying", (" ".join(first["lines"]), first["author"]), want)
    check("starts with the key hint, on today's saying", (first["hint"], first["off"]), (True, 0))
    c.t += 9
    check("the hint goes away", a.snapshot()["hint"], False)
    day[0] = D(2026, 12, 3)
    second = a.snapshot()
    check("changes with the date", second["lines"] != first["lines"], True)
    check("a full cycle shows every saying once", len({daily(o) for o in range(730000, 730000 + n)}), n)
    check("and then repeats", daily(730000 + n), daily(730000))
    a.on_key("F10")
    s = a.snapshot()
    check("F10 is yesterday's saying", (s["lines"], s["off"], s["hint"]), (first["lines"], -1, True))
    a.on_key("F9"); a.on_key("F9")
    check("F9 goes forward", (a.snapshot()["off"], a.snapshot()["author"]), (1, QUOTES[daily(day[0].toordinal() + 1)][1]))
    a.on_key("F11")
    check("F11 returns to today", (a.snapshot()["off"], a.snapshot()["lines"]), (0, second["lines"]))
    for _ in range(n):
        a.on_key("F9")
    check("browsing forward wraps round the list", (a.off, a.snapshot()["lines"]), (0, second["lines"]))
    a.on_key("F10")
    check("browsing backward wraps too", (a.off, a.snapshot()["off"]), (n - 1, -1))
    c.t += BACK_S - 1
    check("still browsing", a.snapshot()["off"], -1)
    c.t += 2
    check("returns to today by itself", a.snapshot()["off"], 0)
    check("bottom line", [when(x) for x in (1, -1, 5, -30)],
          ["TOMORROW'S QUOTE", "YESTERDAY'S QUOTE", "IN 5 DAYS", "30 DAYS AGO"])
    for q in QUOTES:                                           # every entry draws inside the safe area, above the bottom line
        sc, lines = layout(q[0])
        cv = render(dict(sc=sc, lines=lines, author=q[1], off=3, hint=False))
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]) or (74 <= y < 77 and any(row)):
                check("inside the safe area and clear of the bottom line: " + q[0][:20], False, True)
                break
    for _, sn in previews() + [("", s), ("", first)]:
        render(sn)
    print("quotes sim:", "ok" if ok else "FAILED")
    return ok
