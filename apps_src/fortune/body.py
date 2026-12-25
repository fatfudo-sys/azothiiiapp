"""ROG AZOTH II Fortune Sticks.

Temple-style fortune sticks, for fun. Tap INS: the stick cylinder shakes for two seconds, then a stick (1-60) falls
out. Its lot has a grade (from great blessing to great bad luck, most of them good), a four-line poem and short
readings for wishes, work, love, health and money. Views: result, poem, readings. The first draw of the day is kept
as today's stick; later draws that day are marked as a redraw. All poems and readings are original, written for this
app. Chinese is drawn with the Windows font "Microsoft JhengHei" (through GDI); without it the English text is shown.
Keys (only these are swallowed, normal typing is untouched):
  INS draw a stick   INS+RIGHT / INS+LEFT next / previous view
  spare keys: F9 draw   F10 next view   F11 previous view   F12 quit
Keeps azoth_fortune_save.json: the day and the number of today's first stick. Option "lang": zh or en.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, datetime, random
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F11", "INS+ENTER": None, "INS+BACKSPACE": None}
OPTS = {"lang": "zh"}
SHAKE_S, STEP_S = 2.0, 0.4
VIEWS = ("result", "poem", "read")
ACCENT = (230, 60, 50)                         # temple red
GOLD, WOOD, BAMBOO = (240, 196, 90), (150, 36, 30), (226, 194, 128)
BIG_PX, POEM_PX, READ_PX, TAG_PX = 34, 13, 12, 12
ELLIPSIS = chr(0x2026)

# ---------------------------------------------------------------- the lots
# (Chinese, English, colour); the readings use one of four tiers
GRADES = (("大吉", "GREAT BLESSING", SYS_YELLOW), ("中吉", "GOOD BLESSING", SYS_ORANGE),
          ("小吉", "SMALL BLESSING", SYS_GREEN), ("吉", "BLESSING", SYS_MINT), ("末吉", "LATE BLESSING", SYS_TEAL),
          ("凶", "BAD LUCK", SYS_INDIGO), ("大凶", "VERY BAD LUCK", SYS_PURPLE))
TIER = (0, 0, 1, 1, 2, 3, 3)
GOOD = 5                                       # grades below this index are good ones
# the grade of stick 1..60 (a fixed shuffle of 8 + 12 + 12 + 12 + 8 + 6 + 2)
ORDER = "440250333032215214121051222411116453516040123244323331035320"

# original poems, four lines of seven characters, and an English gist; listed by grade
POEMS = (
    (("春風一夜到山家，滿樹枝頭盡是花，莫問前程何處好，晴天萬里看朝霞", "SPRING WIND REACHES THE HILL HOME. EVERY BRANCH IS IN BLOOM."),
     ("金鯉翻身過石門，一聲雷響動乾坤，十年辛苦今朝報，處處逢人笑語溫", "THE GOLDEN CARP LEAPS THE GATE. YEARS OF WORK PAY OFF."),
     ("明月當空照大江，千帆齊發順風揚，心中所願皆如意，好事成雙喜滿堂", "A FULL MOON OVER THE RIVER, A THOUSAND SAILS WITH THE WIND."),
     ("紫氣東來滿院香，貴人引路步康莊，耕耘已久收成日，穀滿倉中米滿缸", "A KIND GUIDE OPENS THE ROAD. THE HARVEST FILLS THE BARN."),
     ("鳳鳴高岡百鳥隨，青雲有路不須疑，登高一望山河闊，正是乘風得意時", "THE PHOENIX SINGS ON THE HILL. RIDE THE WIND, YOUR TIME IS NOW."),
     ("雪消冰解見春陽，枯木逢時再吐芳，舊夢今朝都實現，一家和樂福綿長", "THE SNOW MELTS, OLD TREES BLOOM, OLD DREAMS COME TRUE."),
     ("海闊天高任鳥飛，雲開霧散見光輝，前程錦繡無人阻，滿載而歸笑展眉", "WIDE SEA, HIGH SKY: FLY FREE. YOU COME HOME WITH FULL HANDS."),
     ("燈火通明照夜船，順流直下到桃源，所求所想皆如願，花好月圓人團圓", "LANTERNS LIGHT THE NIGHT BOAT DOWN TO A LAND OF PEACH BLOSSOM.")),
    (("小舟輕過萬重山，一路青峰笑等閒，只要初心常不改，好風自會送君還", "A LIGHT BOAT PASSES A THOUSAND HILLS. KEEP YOUR FIRST HEART."),
     ("山前流水繞山行，曲折終歸大海平，慢步不妨行得遠，明朝雨後見天晴", "THE STREAM WINDS ROUND THE HILL BUT STILL REACHES THE SEA."),
     ("梅花香自苦寒開，雪裡紅英次第栽，耐得冬深風與冷，春光已近不須猜", "PLUM BLOSSOMS OPEN IN THE COLD. SPRING IS CLOSER THAN IT SEEMS."),
     ("新竹拔節一寸高，年年向上不辭勞，且把根基深處紮，他日凌雲第一梢", "NEW BAMBOO GROWS FAST. ROOT DEEP, THEN REACH THE CLOUDS."),
     ("遠山如黛水如藍，客路逢人笑語甘，結伴同行添氣力，好消息在嶺之南", "GOOD COMPANY ON THE ROAD. GOOD NEWS WAITS PAST THE RIDGE."),
     ("晨光初照小窗前，案上茶香伴硯田，一步一階登得穩，功成自在不須言", "MORNING LIGHT ON THE DESK. CLIMB ONE STEP AT A TIME."),
     ("秋田稻熟一片金，汗水澆來果實沉，莫嫌收穫來得晚，豐年正好慰初心", "GOLDEN FIELDS IN AUTUMN. A LATE HARVEST IS STILL A RICH ONE."),
     ("雨後青山分外清，林間鳥語報新晴，舊時煩惱隨風去，眼下行舟穩又輕", "GREEN HILLS AFTER RAIN. OLD WORRIES DRIFT AWAY ON THE WIND."),
     ("船到江心風漸平，搖櫓聲中月色明，一路波濤都過去，前方燈火照歸程", "MID-RIVER THE WIND CALMS. THE WAVES ARE BEHIND YOU."),
     ("春蠶吐絲細又長，織成錦緞放光芒，用心做事終有報，莫急一時論短長", "SILK IS SPUN THREAD BY THREAD. CAREFUL WORK SHINES IN THE END."),
     ("林中小徑轉彎多，轉過山腰見綠坡，步步穩當休躁進，好花深處有清歌", "THE FOREST PATH BENDS OFTEN. PAST THE TURN LIE GREEN SLOPES."),
     ("一盞清燈照讀書，窗前月白夜何如，多年積學今朝用，自有知音到草廬", "YEARS BY THE LAMP WITH BOOKS. TODAY THAT LEARNING IS USED.")),
    (("細雨輕敲小院門，庭前新綠長三分，雖然未見花開日，根已深埋待好春", "SOFT RAIN AT THE GATE. NO FLOWERS YET, BUT THE ROOTS ARE DEEP."),
     ("溪水潺潺過小橋，輕舟緩緩不辭遙，慢行亦可到彼岸，何必爭先逐浪潮", "A SLOW BOAT STILL REACHES THE FAR SHORE. NO NEED TO RACE."),
     ("半山亭裡暫停留，回望來時路已悠，歇足再行身更健，山頂風光在上頭", "REST AT THE HALFWAY PAVILION. THE BEST VIEW IS STILL AHEAD."),
     ("籬邊菊放兩三枝，秋意淡然自有時，小小歡喜常在手，平安二字最相宜", "A FEW FLOWERS BY THE FENCE. SMALL JOYS AND SAFE DAYS."),
     ("燕子歸來築新巢，一枝一葉費辛勞，家中漸有溫暖意，不必羨他樓閣高", "THE SWALLOW BUILDS TWIG BY TWIG. A WARM NEST BEATS A TALL TOWER."),
     ("晨霧初開路漸明，小心腳下莫貪程，待到日高霧散盡，自然前路坦然平", "MORNING FOG LIFTS SLOWLY. WATCH YOUR STEP, THE ROAD WILL CLEAR."),
     ("石縫青松長得遲，經年風雪未曾移，一分耐性一分福，靜待花開結果時", "A PINE IN THE ROCK GROWS SLOWLY BUT NEVER MOVES. BE PATIENT."),
     ("小河彎彎繞村流，水聲淙淙不知愁，日子平常最是好，家常飯菜也溫柔", "A LITTLE RIVER ROUND THE VILLAGE. ORDINARY DAYS ARE GOOD DAYS."),
     ("紙鳶初放線還長，風來風去意未央，手中握穩莫鬆放，自有高飛那一場", "THE KITE IS UP AND THE STRING IS LONG. HOLD ON, IT WILL SOAR."),
     ("一杯清茶一卷書，閒中滋味勝珍珠，莫將小事看太重，心寬自覺路寬舒", "TEA AND A BOOK. A WIDE HEART MAKES A WIDE ROAD."),
     ("池中蓮葉正田田，荷苞初綻小如拳，今日雖然花尚小，明朝定見滿池妍", "LOTUS BUDS ARE SMALL TODAY. TOMORROW THE POND IS IN BLOOM."),
     ("微光一點照前程，夜路雖長腳步輕，但向東方耐心走，天邊不久露光明", "A SMALL LIGHT ON A LONG NIGHT ROAD. WALK EAST, DAWN IS NEAR.")),
    (("平地行車穩又安，不求快馬過千山，尋常日子尋常過，自在心中是福田", "A STEADY CART ON LEVEL GROUND. NO NEED FOR A RACING HORSE."),
     ("門前老樹又抽芽，簷下春泥燕子家，不驚不擾平常事，一壺清水煮新茶", "THE OLD TREE BUDS AGAIN. A QUIET DAY AND A POT OF NEW TEA."),
     ("舟行湖上浪無驚，兩岸垂楊映水清，隨緣隨分心安樂，不爭不搶得太平", "A CALM LAKE, WILLOWS IN THE WATER. NO RUSH, NO TROUBLE."),
     ("白雲悠悠過遠山，人間萬事且從寬，該來終會來門口，何須日夜倚欄干", "CLOUDS DRIFT OVER FAR HILLS. WHAT IS YOURS WILL FIND YOUR DOOR."),
     ("田間青苗日漸長，不聲不響自成行，勤勞自有勤勞報，秋後滿園稻穀香", "GREEN SHOOTS GROW QUIETLY IN ROWS. HARD WORK HAS ITS REWARD."),
     ("小橋流水有人家，炊煙裊裊映晚霞，平安是福休多想，一碗熱湯一盞茶", "SMOKE FROM A KITCHEN AT SUNSET. SAFE AND WARM IS ENOUGH."),
     ("春來江水綠如藍，坐看行雲意自甘，守住當下休貪遠，福在身邊不必探", "THE RIVER TURNS GREEN IN SPRING. LUCK IS CLOSE, NOT FAR AWAY."),
     ("竹籬茅舍也安然，一窗明月照床前，知足之人常自在，粗茶淡飯也香甜", "A SIMPLE HUT, A BRIGHT MOON. PLAIN FOOD TASTES SWEET."),
     ("石上清泉細細流，涓涓不息到江頭，積少成多終可見，莫因點滴便停留", "A THIN SPRING NEVER STOPS AND REACHES THE RIVER. KEEP GOING."),
     ("雨過天青雲漸開，風吹竹影掃塵埃，往事不必頻回首，新的日子正走來", "BLUE SKY AFTER RAIN. DON'T LOOK BACK, NEW DAYS ARE COMING."),
     ("晚風輕拂稻花香，蛙鼓聲聲報吉祥，莫問收成多與少，家人安好便無妨", "RICE BLOSSOM ON THE EVENING WIND. A SAFE FAMILY IS THE HARVEST."),
     ("山間小路有人行，偶遇知音話舊情，一路相扶同進退，前頭自有好風景", "A FRIEND MET ON A MOUNTAIN PATH. WALK ON TOGETHER.")),
    (("冬枝雖瘦根猶在，冰雪過後見芽來，眼下莫嫌時運淺，耐心守到暖風開", "THIN WINTER BRANCHES, LIVING ROOTS. BUDS COME AFTER THE ICE."),
     ("雲遮明月夜朦朧，路上行人步履重，莫急莫慌先歇腳，天明自有好東風", "CLOUDS HIDE THE MOON. REST YOUR FEET, A GOOD WIND COMES AT DAWN."),
     ("船行逆水力須多，一槳一槳過灘河，今日雖然難順意，熬過此段便高歌", "ROWING UPSTREAM IS HARD. GET PAST THIS STRETCH AND SING."),
     ("花開半樹半含羞，好事未成且慢求，留得青山休急躁，明年此日再回頭", "HALF THE TREE IN BLOOM. GOOD THINGS ARE NOT DONE YET: WAIT."),
     ("新苗入土未生根，風雨來時要護存，用心照料休放手，日後終能見綠蔭", "A NEW SEEDLING HAS NO ROOTS YET. PROTECT IT AND IT WILL GIVE SHADE."),
     ("遠行客子夜投宿，燈下獨坐想歸途，熬過寒夜天將亮，晨光一到路自舒", "A TRAVELLER AT A NIGHT INN. AFTER THE COLD NIGHT THE ROAD EASES."),
     ("鳥困籠中望遠天，展翅未能且安眠，養好羽毛待時起，終有一日上青天", "A BIRD THAT CANNOT FLY YET. GROOM YOUR WINGS AND WAIT."),
     ("牆角寒梅未肯開，枝頭只見雪皚皚，不是春光忘了你，只因好事慢慢來", "THE PLUM HAS NOT OPENED. SPRING HAS NOT FORGOTTEN YOU.")),
    (("山高路險霧沉沉，行到半途少知音，此時宜守不宜進，閉門讀書養精神", "STEEP ROAD, THICK FOG. HOLD YOUR GROUND AND REST TODAY."),
     ("狂風吹落滿園花，屋漏偏逢雨又加，莫怨天公多作弄，先修門窗護好家", "A STORM STRIPS THE GARDEN. FIX THE WINDOWS BEFORE ANYTHING ELSE."),
     ("水急灘高莫放舟，強行恐怕惹人愁，不如岸上暫歇息，等到風平再出遊", "THE RAPIDS ARE HIGH. KEEP THE BOAT ASHORE UNTIL THE WIND DROPS."),
     ("枯井無泉莫苦汲，強求只會更添愁，今宜收手多觀望，靜待天時再運籌", "DON'T DRAW FROM A DRY WELL. STEP BACK, WATCH AND WAIT."),
     ("雲黑風高不見星，孤舟夜渡浪難平，謹言慎行多忍讓，風波過後見清明", "DARK CLOUDS, NO STARS. SPEAK GENTLY: CALM COMES AFTER THE STORM."),
     ("錯過花期莫自傷，一時不順也平常，今宜退步多思量，換個方向再登場", "MISSED THE BLOOM? IT HAPPENS. STEP BACK AND TRY ANOTHER WAY.")),
    (("寒冬臘月雪封門，四野茫茫不見人，此刻萬事宜低調，守住爐火等回春", "SNOW SEALS THE DOOR. KEEP THE FIRE GOING UNTIL SPRING."),
     ("驚濤拍岸雨傾盆，一夜風聲撼柴門，事事小心勿冒進，否極之後泰來臨", "WAVES AND POURING RAIN. BE CAREFUL: THE WORST TURNS TO THE BEST.")),
)

def build_lots():
    """[(grade, (four poem lines), English gist)] for sticks 1..60, in ORDER."""
    left = [list(p) for p in POEMS]
    lots = []
    for ch in ORDER:
        g = int(ch)
        poem, gist = left[g].pop(0)
        lots.append((g, tuple(poem.split("，")), gist))
    return lots

LOTS = build_lots()

LABELS = (("願望", "WISH"), ("工作", "WORK"), ("感情", "LOVE"), ("健康", "HEALTH"), ("財運", "MONEY"))
# readings by tier (great, good, fair, poor) and topic, three of each; a lot uses one picked by its number
READINGS = (
    ((("心想事成", "COMES TRUE"), ("很快就會實現", "VERY SOON"), ("大膽說出口", "SAY IT ALOUD")),
     (("貴人相助", "HELP ARRIVES"), ("升遷有望", "A STEP UP"), ("放手去做", "GO FOR IT")),
     (("兩情相悅", "MUTUAL SPARK"), ("良緣就在身邊", "LOVE IS NEAR"), ("甜蜜加溫", "SWEETER DAYS")),
     (("精神飽滿", "FULL OF PEP"), ("身強體健", "STRONG, WELL"), ("活力十足", "BRIGHT AND FIT")),
     (("財源滾滾", "MONEY FLOWS"), ("意外之財", "A NICE BONUS"), ("付出有回報", "EFFORT PAYS"))),
    ((("慢慢會實現", "STEP BY STEP"), ("八九不離十", "ALMOST THERE"), ("再加把勁", "PUSH A BIT")),
     (("穩定前進", "STEADY GAINS"), ("按部就班", "ONE BY ONE"), ("小有進展", "SMALL STEPS")),
     (("細水長流", "SLOW, WARM"), ("多聊聊天", "TALK MORE"), ("溫和相處", "BE GENTLE")),
     (("作息規律", "SLEEP ON TIME"), ("多喝溫水", "DRINK WATER"), ("散步有益", "TAKE A WALK")),
     (("小有收穫", "SMALL GAINS"), ("量入為出", "SPEND WISELY"), ("穩穩存錢", "SAVE STEADILY"))),
    ((("時機未到", "NOT YET"), ("耐心等候", "BE PATIENT"), ("先做準備", "PREPARE FIRST")),
     (("先求穩定", "KEEP IT STEADY"), ("多學少說", "LISTEN, LEARN"), ("守住本分", "DO THE BASICS")),
     (("給彼此空間", "GIVE SPACE"), ("有誤會就說開", "CLEAR THE AIR"), ("緣分慢熱", "SLOW TO WARM")),
     (("早點休息", "REST EARLY"), ("別太勞累", "TAKE IT EASY"), ("注意保暖", "STAY WARM")),
     (("不宜冒險", "NO BIG BETS"), ("先存後花", "SAVE FIRST"), ("小心花費", "SPEND LESS"))),
    ((("暫且放下", "LET IT REST"), ("換個方向", "ANOTHER PATH"), ("改日再求", "ANOTHER DAY")),
     (("謹慎行事", "GO CAREFULLY"), ("避免爭執", "NO QUARRELS"), ("多做確認", "DOUBLE-CHECK")),
     (("冷靜為上", "KEEP CALM"), ("少說氣話", "SOFT WORDS"), ("先照顧好自己", "CARE FOR YOU")),
     (("多休息", "REST MORE"), ("按時吃飯", "EAT ON TIME"), ("放慢腳步", "SLOW DOWN")),
     (("守住荷包", "GUARD SAVINGS"), ("別借錢給人", "DON'T LEND"), ("不宜投資", "NO INVESTING"))),
)

def readings(lot):
    """[(label zh, label en, text zh, text en)] for a stick number 1..60."""
    g = LOTS[lot - 1][0]
    out = []
    for i, (lz, le) in enumerate(LABELS):
        zh, en = READINGS[TIER[g]][i][(lot + i) % 3]
        out.append((lz, le, zh, en))
    return out

def drawn(v):
    """True when every raster in a nest of tuples could be made (none is None)."""
    if v is None:
        return False
    if isinstance(v, tuple) and v and not isinstance(v[0], int):
        return all(drawn(x) for x in v)
    return True

def clean_lang(o):
    v = o.get("lang") if isinstance(o, dict) else None
    return v if v in ("zh", "en") else "zh"

# ---------------------------------------------------------------- Chinese text (Windows GDI, or a glyph table)
def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with its English text."""
    WB, HB = 256, 48                                           # the drawing surface
    def __init__(self, face="Microsoft JhengHei"):
        gdi32 = ctypes.windll.gdi32
        class BMI(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                        ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD)]
        for fn, res, args in (("CreateCompatibleDC", wt.HDC, [wt.HDC]),
                              ("CreateFontW", wt.HFONT, [ctypes.c_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]),
                              ("SelectObject", wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]),
                              ("CreateDIBSection", wt.HBITMAP, [wt.HDC, ctypes.c_void_p, wt.UINT,
                                                                ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]),
                              ("SetTextColor", wt.DWORD, [wt.HDC, wt.DWORD]),
                              ("SetBkMode", ctypes.c_int, [wt.HDC, ctypes.c_int]),
                              ("TextOutW", wt.BOOL, [wt.HDC, ctypes.c_int, ctypes.c_int, wt.LPCWSTR, ctypes.c_int]),
                              ("GetTextExtentPoint32W", wt.BOOL, [wt.HDC, wt.LPCWSTR, ctypes.c_int,
                                                                 ctypes.POINTER(wt.SIZE)])):
            f = getattr(gdi32, fn); f.restype = res; f.argtypes = args
        self.g, self.face, self.fonts = gdi32, face, {}
        self.dc = gdi32.CreateCompatibleDC(None)
        bmi = BMI(ctypes.sizeof(BMI), self.WB, -self.HB, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        if not bmp or not self.bits.value:
            raise OSError("CreateDIBSection failed")
        gdi32.SelectObject(self.dc, bmp)
        gdi32.SetBkMode(self.dc, 1)
        gdi32.SetTextColor(self.dc, 0xFFFFFF)
        self.buf = (ctypes.c_ubyte * (self.WB * self.HB * 4)).from_address(self.bits.value)
    def _use(self, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4): grey edges, no colour fringes
            weight = 700 if px >= 24 else 400
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 4, 0, self.face)
        self.g.SelectObject(self.dc, self.fonts[px])
    def width(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows)."""
    def __init__(self, table):
        self.t = table
    def width(self, s, px):
        g = self.t.get(str(px), {})
        return sum(g[ch][0] if ch in g else px // 2 for ch in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for ch in s:
            adv, rr = g.get(ch, (px // 2, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: English text
        return None

def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    _, rows = r
    lim = X1 + 1 - int(x)
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(int(x) + dx, y + dy, color, int(ch, 16) / 15.0)

def cblit(cv, r, y, color, cx=CX):
    blit(cv, r, cx - r[0] // 2, y, color)

def wrap_px(text, width, size, most):
    """English text in lines of at most `width` pixels at a size, breaking at spaces."""
    lines, cur = [], ""
    for word in text.split():
        if cur and smooth_width(cur + " " + word, size) > width:
            lines.append(cur); cur = word
        else:
            cur = (cur + " " + word).strip()
    if cur:
        lines.append(cur)
    return lines[:most]

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, rng=None, mono=time.monotonic, today=None, text=None, options=None, saved=None, persist=True,
                 save=None):
        self.rng, self.mono, self.persist = rng or random.Random(), mono, persist
        self.save = save or save_settings
        self.today = today or (lambda: datetime.date.today().isoformat())
        self.fixed_opts = options
        self.lang = clean_lang(options if options is not None else load_options(OPTS) if persist else OPTS)
        self.next_opts = mono() + 5
        d = saved if saved is not None else load_settings({"day": "", "lot": 0}) if persist else {}
        d = d if isinstance(d, dict) else {}
        day, lot = d.get("day"), d.get("lot")
        ok = isinstance(day, str) and len(day) == 10 and type(lot) is int and 1 <= lot <= len(LOTS)
        self.day, self.day_lot = (day, lot) if ok else ("", 0)
        self.lot, self.first, self.view = 0, False, 0
        if ok and day == self.today():                         # today's stick is shown again after a restart
            self.lot, self.first = lot, True
        self.shake_from = self.shake_until = -1e9
        self.text, self.text_ready, self.cache = text, text is not None, {}
        self.hint_until = mono() + 8
    def start(self): pass
    def stop(self): pass
    def draw(self):
        m = self.mono()
        lot = self.rng.randint(1, len(LOTS))
        day = self.today()
        first = day != self.day
        if first:
            self.day, self.day_lot = day, lot
            if self.persist:
                self.save({"day": day, "lot": lot})
        self.lot, self.first, self.view = lot, first, 0
        self.shake_from, self.shake_until = m, m + SHAKE_S
        return lot
    def on_key(self, key):
        m = self.mono()
        shaking = m < self.shake_until
        if key == "F9" and not shaking:
            self.draw()
        elif key in ("F10", "F11") and self.lot and not shaking:
            self.view = (self.view + (1 if key == "F10" else -1)) % len(VIEWS)
        self.hint_until = m + 5
    def ras(self, s, px):
        """The raster of Chinese text, or None when it cannot be drawn here."""
        if not self.text_ready:
            self.text, self.text_ready = windows_text(), True
        if self.text is None:
            return None
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 200:
                self.cache.clear()
            try:
                self.cache[key] = self.text.raster(s, px)
            except Exception:
                self.text = None                               # GDI failed: English from now on
                return None
        return self.cache[key]
    def snapshot(self):
        m = self.mono()
        if self.fixed_opts is None and self.persist and m >= self.next_opts:
            self.next_opts = m + 5
            self.lang = clean_lang(load_options(OPTS))
        hint = m < self.hint_until
        if m < self.shake_until:
            return dict(mode="shake", phase=int((m - self.shake_from) / STEP_S), hint=False)
        if not self.lot:
            zh = self.lang == "zh" and self.ras("默念心願", POEM_PX) is not None
            return dict(mode="idle", zh=zh, a=self.ras("默念心願", POEM_PX) if zh else None,
                        b=self.ras("按 INS 抽籤", TAG_PX) if zh else None, hint=hint)
        g, poem, gist = LOTS[self.lot - 1]
        view = VIEWS[self.view]
        s = dict(mode=view, lot=self.lot, grade=g, first=self.first, hint=hint, view=self.view, zh=False)
        if self.lang == "zh":
            tag = self.ras("今日籤" if self.first else "再抽", TAG_PX)
            if view == "result":
                parts = dict(tag=tag, big=self.ras(GRADES[g][0], BIG_PX), num=self.ras("第 %d 籤" % self.lot, POEM_PX))
            elif view == "poem":
                parts = dict(tag=self.ras(GRADES[g][0], TAG_PX), lines=tuple(self.ras(ln, POEM_PX) for ln in poem))
            else:
                parts = dict(rows=tuple((self.ras(lz, READ_PX), self.ras(tz, READ_PX)) for lz, _, tz, _ in readings(self.lot)))
            if drawn(tuple(parts.values())):
                s.update(parts, zh=True)
                return s
        if view == "result":
            s.update(name=GRADES[g][1], tag="TODAY" if self.first else "REDRAW")
        elif view == "poem":
            s.update(gist=tuple(wrap_px(gist, R - L + 1, 8, 5)))
        else:
            s.update(rows=tuple((le, te) for _, le, _, te in readings(self.lot)))
        return s

# ---------------------------------------------------------------- drawing
def cylinder(cv, cx, tilt, phase, lift=0):
    """The stick cylinder: a red capsule with gold bands, sticks fanning out of its top. `tilt` leans it,
    `phase` jiggles the sticks, `lift` pushes one stick out."""
    top, bot = (cx + tilt, 44), (cx - tilt * 0.4, 62)
    for i in range(9):                                         # sticks behind the rim
        off = (i - 4) * 2.6
        jig = ((phase * 7 + i * 5) % 5 - 2) * 0.8 if phase >= 0 else 0
        ln = 24 + (i * 7) % 6 + jig + (lift if i == 6 else 0)
        x0 = top[0] + off * 0.7
        x1 = top[0] + off * 1.5 + tilt * 0.6
        cv.polyline([(x0, top[1] + 2), (x1, top[1] - ln)], 2.2, BAMBOO)
        cv.dot(x1, top[1] - ln, 1.4, ACCENT if i != 6 or not lift else GOLD)
    cv.polyline([top, bot], 26, WOOD)
    for f in (0.12, 0.88):                                     # gold bands
        x, y = top[0] + (bot[0] - top[0]) * f, top[1] + (bot[1] - top[1]) * f
        cv.polyline([(x - 11, y), (x + 11, y)], 2, GOLD)
    cv.dot(top[0] + (bot[0] - top[0]) * 0.5, (top[1] + bot[1]) / 2.0, 4.5, GOLD)
    cv.dot(top[0] + (bot[0] - top[0]) * 0.5, (top[1] + bot[1]) / 2.0, 2.5, WOOD)

LABEL_W = max(smooth_width(le, 7, 0.17) for _, le in LABELS) + 5     # English reading labels and a gap

def dots(cv, i, n=len(VIEWS)):
    for k in range(n):
        cv.dot(CX - (n - 1) * 4 + k * 8, 80, 1.8, LABEL if k == i else GRAY3)

def hint_text():
    return "%s DRAW  %s NEXT" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

def render(s):
    cv = Canvas()
    mode = s["mode"]
    if mode == "shake":
        tilt = (-7, 7, -5, 6, -3, 2)[s["phase"] % 6]
        cylinder(cv, CX, tilt, s["phase"], lift=3 * s["phase"])
        footer(cv, "SHAKING", GRAY2)
        return cv
    if mode == "idle":
        header(cv, "FORTUNE", ACCENT)
        cylinder(cv, L + 24, 0, -1)
        x = L + 48
        if s["zh"]:
            blit(cv, s["a"], x, 24, LABEL)
            blit(cv, s["b"], x, 42, LABEL2)
        else:
            draw_smooth(cv, "MAKE A", x, 26, 9, LABEL, 0.17)
            draw_smooth(cv, "WISH", x, 39, 9, LABEL, 0.17)
            draw_smooth(cv, "%s DRAWS" % ins_label("F9", INS_KEYS), x, 55, 7, LABEL2)
        footer(cv, "%s DRAWS A STICK" % ins_label("F9", INS_KEYS) if s["hint"] else "60 STICKS",
               GRAY1 if s["hint"] else GRAY2)
        return cv
    g = s["grade"]
    col = GRADES[g][2]
    if mode == "result":
        header(cv, "FORTUNE", ACCENT)
        if s["zh"]:
            blit(cv, s["tag"], R + 1 - s["tag"][0], 0, SYS_YELLOW if s["first"] else LABEL2)
        else:
            rsmooth(cv, s["tag"], R, 2, 8, SYS_YELLOW if s["first"] else LABEL2, 0.14)
        cv.rrect(CX - 50, 14, 100, 40, 6, tuple(v // 5 for v in col))
        cv.rframe(CX - 50, 14, 100, 40, 6, col, 1.5)
        if s["zh"]:
            big = s["big"]
            cblit(cv, big, 34 - len(big[1]) // 2, col)
            cblit(cv, s["num"], 56, LABEL)
        else:
            words = s["name"].split()
            if smooth_width(s["name"], 11, 0.17) <= 92:
                csmooth(cv, s["name"], 28, 11, col, 0.17)
            else:
                csmooth(cv, " ".join(words[:-1]), 21, 10, col, 0.17)
                csmooth(cv, words[-1], 36, 10, col, 0.17)
            csmooth(cv, "STICK %d" % s["lot"], 60, 9, LABEL, 0.16)
    elif mode == "poem":
        header(cv, "NO.%d" % s["lot"], ACCENT)
        if s["zh"]:
            blit(cv, s["tag"], R + 1 - s["tag"][0], 0, col)
            for i, r in enumerate(s["lines"]):
                cblit(cv, r, 12 + i * 15, LABEL)
        else:
            if smooth_width("NO.%d  " % s["lot"], 8, 0.17) + smooth_width(GRADES[g][1], 8, 0.14) <= R - L:
                rsmooth(cv, GRADES[g][1], R, 2, 8, col, 0.14)
            lines = s["gist"]
            y = 14 + (5 - len(lines)) * 6
            for i, ln in enumerate(lines):
                csmooth(cv, ln, y + i * 12, 8, LABEL)
    else:
        for i, row in enumerate(s["rows"]):
            if s["zh"]:
                blit(cv, row[0], L, 2 + i * 14, ACCENT)
                blit(cv, row[1], L + row[0][0] + 6, 2 + i * 14, LABEL)
            else:
                draw_smooth(cv, row[0], L, 5 + i * 14, 7, ACCENT, 0.17)
                draw_smooth(cv, row[1], L + LABEL_W, 5 + i * 14, fit_size(row[1], R - L + 1 - LABEL_W, (8, 7)), LABEL)
    if s["hint"]:
        footer(cv, hint_text())
    else:
        dots(cv, s["view"])
    return cv

# ---------------------------------------------------------------- previews and checks
# glyphs of the preview text (WenQuanYi Zen Hei, anti-aliased), so that the previews can show Chinese without
# Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64. Made by a script from previews().
CJK_GLYPHS = (
    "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"
)

def preview_text():
    try:
        return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    except Exception:
        return GlyphText({})

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

class BoxText:
    """For the checks: every character a full box, px wide (Chinese) or px / 2 (anything else)."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else px // 2 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def _app(text=None, lang="zh", saved=None, day="2026-12-02", seed=7):
    c = FakeClock()
    a = App(random.Random(seed), c, lambda: day, text=text, options={"lang": lang}, saved=saved or {}, persist=False)
    return a, c

def previews(text=None):
    text = text or preview_text()
    out = []
    for name, view, first in (("1_result.png", 0, True), ("2_poem.png", 1, True), ("3_readings.png", 2, False)):
        a, c = _app(text, saved={"day": "2026-12-02" if not first else "2026-12-01", "lot": 9})
        a.rng = random.Random(4)
        a.draw()
        c.t += SHAKE_S
        a.view, a.hint_until = view, 0
        out.append((name, a.snapshot()))
    return out

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # -- the lots
    check("60 lots", len(LOTS), 60)
    check("grade counts", [sum(1 for g, _, _ in LOTS if g == k) for k in range(7)], [8, 12, 12, 12, 8, 6, 2])
    check("every poem: four lines of seven Chinese characters",
          [i + 1 for i, (_, p, _) in enumerate(LOTS) if len(p) != 4 or any(len(ln) != 7 or not all(ord(c) > 0x3400 for c in ln)
                                                                         for ln in p)], [])
    check("no poem twice", len({p for _, p, _ in LOTS}), 60)
    check("no poem line twice", len({ln for _, p, _ in LOTS for ln in p}), 240)
    drawable = set(GLYPHS) - {"▲", "▼"}
    check("English gists: drawable, at most five lines",
          [i + 1 for i, (_, _, e) in enumerate(LOTS) if not set(e) <= drawable or len(wrap_px(e, R - L + 1, 8, 9)) > 5], [])
    check("English readings fit", [t for tier in READINGS for topic in tier for _, t in topic
                                    if smooth_width(t, 7) > R - L + 1 - LABEL_W or not set(t) <= drawable], [])
    check("Chinese readings: at most seven characters", [t for tier in READINGS for topic in tier for t, _ in topic
                                                         if len(t) > 7], [])
    check("grade names fit", [n for _, n, _ in GRADES if smooth_width(n, 11, 0.17) > 92 and
                              max(smooth_width(w, 10, 0.17) for w in n.split()) > 92], [])
    check("readings follow the grade", (readings(LOTS.index(next(l for l in LOTS if l[0] == 0)) + 1)[0][2] in
                                        [t for t, _ in READINGS[0][0]], len(readings(1))), (True, 5))
    # -- the draw: a sensible distribution, most results good
    a, c = _app(BoxText(), seed=2026)
    counts = [0] * 7
    n = 30000
    for _ in range(n):
        counts[LOTS[a.rng.randint(1, 60) - 1][0]] += 1
    want = (8, 12, 12, 12, 8, 6, 2)
    check("each grade near its share", [abs(counts[k] / n - want[k] / 60.0) < 0.012 for k in range(7)], [True] * 7)
    check("most draws are good", sum(counts[:GOOD]) / n > 0.83, True)
    seen = set()
    for _ in range(2000):
        seen.add(a.draw())
    check("every stick can come out", seen, set(range(1, 61)))
    # -- today's stick: the first draw of the day is kept, later ones are redraws
    store = {}
    a, c = _app(BoxText(), saved={})
    a.persist, a.save = True, store.update
    check("nothing drawn yet", a.snapshot()["mode"], "idle")
    lot = a.draw()
    check("shaking first", a.snapshot()["mode"], "shake")
    a.on_key("F9")
    check("a key while shaking draws nothing", a.lot, lot)
    c.t += SHAKE_S
    s = a.snapshot()
    check("first draw of the day", (s["mode"], s["lot"], s["first"], store),
          ("result", lot, True, {"day": "2026-12-02", "lot": lot}))
    a.on_key("F9"); c.t += SHAKE_S
    s = a.snapshot()
    check("a second draw is a redraw and keeps today's stick", (s["first"], store["lot"]), (False, lot))
    a.today = lambda: "2026-12-03"
    a.on_key("F9"); c.t += SHAKE_S
    s = a.snapshot()
    check("the next day starts fresh", (s["first"], store["day"], store["lot"]), (True, "2026-12-03", s["lot"]))
    b, c = _app(BoxText(), saved={"day": "2026-12-02", "lot": 17})
    s = b.snapshot()
    check("restart the same day shows today's stick", (s["mode"], s["lot"], s["first"]), ("result", 17, True))
    b.on_key("F9"); c.t += SHAKE_S
    check("and a draw after it is a redraw", b.snapshot()["first"], False)
    check("restart on another day", _app(BoxText(), saved={"day": "2026-12-01", "lot": 17})[0].snapshot()["mode"], "idle")
    for bad in ({"day": "2026-12-02", "lot": 61}, {"day": "2026-12-02", "lot": "5"}, {"day": 5, "lot": 5}, [], None,
                {"day": "2026-12-02", "lot": True}):
        check("bad save %r" % (bad,), _app(BoxText(), saved=bad if bad is not None else {})[0].lot, 0)
    # -- views
    b, c = _app(BoxText(), saved={"day": "2026-12-02", "lot": 17})
    got = []
    for _ in range(4):
        got.append(b.snapshot()["mode"]); b.on_key("F10")
    check("INS+> cycles the views", got, ["result", "poem", "read", "result"])
    b.on_key("F11"); b.on_key("F11")
    check("INS+< goes back and wraps", b.snapshot()["mode"], "read")
    b.on_key("F9")
    check("a new draw starts on the result", (b.view, b.snapshot()["mode"]), (0, "shake"))
    c.t += SHAKE_S
    s = b.snapshot()
    check("Chinese rasters", (s["zh"], s["big"][0], s["num"] is not None), (True, len(GRADES[s["grade"]][0]) * BIG_PX, True))
    b.on_key("F10")
    s = b.snapshot()
    check("poem rasters fit", (len(s["lines"]), all(r[0] <= R - L + 1 for r in s["lines"])), (4, True))
    b.on_key("F10")
    s = b.snapshot()
    check("reading rows fit", [r[0][0] + 6 + r[1][0] <= R - L + 1 for r in s["rows"]], [True] * 5)
    # -- English, and no Chinese font
    e, c = _app(BoxText(), lang="en", saved={"day": "2026-12-02", "lot": 17})
    s = e.snapshot()
    check("English result", (s["zh"], s["name"], s["tag"]), (False, GRADES[LOTS[16][0]][1], "TODAY"))
    f, c = _app(None, saved={"day": "2026-12-02", "lot": 17})
    f.text_ready = True                                        # as if GDI were missing
    check("no Chinese font: English", (f.snapshot()["zh"], f.snapshot()["name"]), (False, GRADES[LOTS[16][0]][1]))
    class Broken:
        def raster(self, s, px): raise OSError("gdi")
    h, c = _app(Broken(), saved={"day": "2026-12-02", "lot": 17})
    check("failing GDI: English", (h.snapshot()["zh"], h.text), (False, None))
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    check("options", [clean_lang(o) for o in ({"lang": "en"}, {"lang": "fr"}, {}, None, {"lang": 1})],
          ["en", "zh", "zh", "zh", "zh"])
    check("hint fits", smooth_width(hint_text(), 7) <= R - L + 1, True)
    check("INS chords", ins_table(KEYS, INS_KEYS), {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F11", "INS+1": "F9",
                                                    "INS+2": "F10", "INS+3": "F11", "INS+ESC": "QUIT"})
    d = App(persist=False)
    d.on_key("F9")
    check("without arguments", 1 <= d.lot <= 60, True)
    # -- every screen, in both languages
    for lang in ("zh", "en"):
        for lot in range(1, 61):
            k, c = _app(BoxText(), lang=lang, saved={"day": "2026-12-02", "lot": lot})
            for v in range(3):
                k.view = v
                render(k.snapshot())
            k.hint_until = c.t + 1
            render(k.snapshot())
        k, c = _app(BoxText(), lang=lang)
        render(k.snapshot())
        k.on_key("F9")
        for _ in range(6):
            render(k.snapshot()); c.t += STEP_S
    for _, sn in previews():
        render(sn)
    class UnitGdi:                                             # notes the lengths GDI is given and when it is flushed
        calls = []
        def CreateFontW(self, *a): return 0
        def SelectObject(self, dc, obj): pass
        def GetTextExtentPoint32W(self, dc, s, n, size): self.calls.append(n)
        def TextOutW(self, dc, x, y, s, n): self.calls.append(n)
        def GdiFlush(self): self.calls.append("flush")
    g = object.__new__(GdiText)
    g.g, g.dc, g.face, g.fonts = UnitGdi(), 0, "", {}
    g.bits = g.buf = ctypes.create_string_buffer(GdiText.WB * GdiText.HB * 4)
    g.width("A\U0001F600", 12); g.raster("A\U0001F600", 12)
    check("GDI gets UTF-16 units, then is flushed", g.g.calls, [3, 3, 3, "flush"])
    print("fortune sim:", "ok" if ok else "FAILED")
    return ok
