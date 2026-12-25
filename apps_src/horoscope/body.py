"""ROG AZOTH II Daily Horoscope.

A light-hearted horoscope for your sign, new every day: overall stars, stars for love, work, money and health,
a short message, a lucky colour, number and best-matching sign, and a peek at tomorrow. It is for fun only:
every reading is put together on this PC from phrases written for this app, chosen by the date and the sign,
so the same day always gives the same reading. Pick your sign and the language on the store page.
Chinese is drawn with the Windows font "Microsoft JhengHei" (through GDI); without it the app shows English.
Keys (only these are swallowed, normal typing is untouched):
  INS next screen   INS+RIGHT next sign (a peek at the others)   INS+ENTER back to my sign and today
  spare keys: F9 next screen   F10 next sign   F11 back   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, datetime, random
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x79,)
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F11", "INS+BACKSPACE": None}
SCREENS = ("today", "detail", "message", "lucky", "tomorrow")
BACK_S, OPT_S, HINT_S = 90, 5, 5        # back to my sign after this long without a key; options re-read every 5 s
NAME_PX, TEXT_PX = 13, 12               # Chinese font heights in pixels
OPT_DEFAULTS = {"sign": "aries", "lang": "zh"}
FIRE, EARTH, AIR, WATER = SYS_ORANGE, SYS_GREEN, SYS_YELLOW, SYS_CYAN
MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
WD = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")

# key, English name, Chinese name, dates, element colour
SIGNS = (
    ("aries", "ARIES", "牡羊座", "3/21 - 4/19", FIRE),
    ("taurus", "TAURUS", "金牛座", "4/20 - 5/20", EARTH),
    ("gemini", "GEMINI", "雙子座", "5/21 - 6/20", AIR),
    ("cancer", "CANCER", "巨蟹座", "6/21 - 7/22", WATER),
    ("leo", "LEO", "獅子座", "7/23 - 8/22", FIRE),
    ("virgo", "VIRGO", "處女座", "8/23 - 9/22", EARTH),
    ("libra", "LIBRA", "天秤座", "9/23 - 10/22", AIR),
    ("scorpio", "SCORPIO", "天蠍座", "10/23 - 11/21", WATER),
    ("sagittarius", "SAGITTARIUS", "射手座", "11/22 - 12/21", FIRE),
    ("capricorn", "CAPRICORN", "摩羯座", "12/22 - 1/19", EARTH),
    ("aquarius", "AQUARIUS", "水瓶座", "1/20 - 2/18", AIR),
    ("pisces", "PISCES", "雙魚座", "2/19 - 3/20", WATER),
)
SIGN_KEYS = tuple(s[0] for s in SIGNS)

# the twelve symbols, drawn by this app as strokes in a unit box (x right, y down)
ZODIAC = (
    [[(0.5, 0.98), (0.5, 0.42)] + _arc(0.3, 0.34, 0.2, 0.22, 0, -205, 10),
     [(0.5, 0.42)] + _arc(0.7, 0.34, 0.2, 0.22, 180, 385, 10)],                                     # aries
    [_arc(0.5, 0.08, 0.4, 0.32, 180, 0, 12), _arc(0.5, 0.68, 0.27, 0.27, 0, 360, 18)],              # taurus
    [[(0.08, 0.06), (0.3, 0.17), (0.5, 0.2), (0.7, 0.17), (0.92, 0.06)],
     [(0.08, 0.94), (0.3, 0.83), (0.5, 0.8), (0.7, 0.83), (0.92, 0.94)],
     [(0.34, 0.18), (0.34, 0.82)], [(0.66, 0.18), (0.66, 0.82)]],                                     # gemini
    [_arc(0.27, 0.34, 0.14, 0.14, 0, 360, 12), [(0.27, 0.2), (0.5, 0.12), (0.72, 0.15), (0.94, 0.28)],
     _arc(0.73, 0.66, 0.14, 0.14, 0, 360, 12), [(0.73, 0.8), (0.5, 0.88), (0.28, 0.85), (0.06, 0.72)]],  # cancer
    [_arc(0.25, 0.68, 0.15, 0.15, 0, 360, 12),
     [(0.36, 0.58), (0.34, 0.36)] + _arc(0.55, 0.32, 0.21, 0.24, 180, 360, 10)
     + [(0.74, 0.5), (0.7, 0.72), (0.76, 0.9), (0.86, 0.92), (0.95, 0.82)]],                         # leo
    [[(0.06, 0.18), (0.06, 0.86)], [(0.06, 0.36)] + _arc(0.2, 0.36, 0.14, 0.16, 180, 360, 6) + [(0.34, 0.86)],
     [(0.34, 0.36)] + _arc(0.48, 0.36, 0.14, 0.16, 180, 360, 6) + [(0.62, 0.7), (0.66, 0.84), (0.7, 0.98)],
     [(0.62, 0.62), (0.76, 0.46), (0.9, 0.5), (0.88, 0.68), (0.66, 0.88)]],                           # virgo
    [[(0.04, 0.86), (0.96, 0.86)],
     [(0.04, 0.66), (0.3, 0.66)] + _arc(0.5, 0.47, 0.21, 0.21, 145, 395, 12) + [(0.7, 0.66), (0.96, 0.66)]],  # libra
    [[(0.04, 0.18), (0.04, 0.84)], [(0.04, 0.36)] + _arc(0.18, 0.36, 0.14, 0.16, 180, 360, 6) + [(0.32, 0.84)],
     [(0.32, 0.36)] + _arc(0.46, 0.36, 0.14, 0.16, 180, 360, 6) + [(0.6, 0.78), (0.68, 0.88), (0.92, 0.88)],
     [(0.82, 0.76), (0.94, 0.88), (0.82, 0.98)]],                                                     # scorpio
    [[(0.08, 0.92), (0.9, 0.1)], [(0.48, 0.1), (0.9, 0.1), (0.9, 0.52)], [(0.24, 0.44), (0.56, 0.76)]],  # sagittarius
    [[(0.04, 0.24), (0.18, 0.18), (0.3, 0.8), (0.46, 0.22), (0.56, 0.62)] + _arc(0.74, 0.64, 0.17, 0.17, 180, 520, 14)
     + [(0.62, 0.9), (0.44, 0.98)]],                                                                  # capricorn
    [[(0.04, 0.42), (0.24, 0.26), (0.42, 0.42), (0.6, 0.26), (0.78, 0.42), (0.96, 0.26)],
     [(0.04, 0.74), (0.24, 0.58), (0.42, 0.74), (0.6, 0.58), (0.78, 0.74), (0.96, 0.58)]],           # aquarius
    [_arc(-0.02, 0.5, 0.3, 0.46, -75, 75, 10), _arc(1.02, 0.5, 0.3, 0.46, 105, 255, 10),
     [(0.14, 0.5), (0.86, 0.5)]],                                                                     # pisces
)

# lucky colours: English, Chinese, the swatch
COLOURS = (("RED", "紅色", (255, 69, 58)), ("ORANGE", "橙色", SYS_ORANGE), ("GOLD", "金色", (255, 200, 60)),
           ("GREEN", "綠色", SYS_GREEN), ("MINT", "薄荷綠", SYS_MINT), ("TEAL", "藍綠色", SYS_TEAL),
           ("SKY", "天空藍", SYS_CYAN), ("BLUE", "藍色", SYS_BLUE), ("PURPLE", "紫色", SYS_PURPLE),
           ("PINK", "粉紅色", SYS_PINK), ("WHITE", "白色", (240, 240, 240)), ("SILVER", "銀色", (170, 176, 188)))
CATS = (("LOVE", "愛情"), ("WORK", "工作"), ("MONEY", "財運"), ("HEALTH", "健康"))
MOODS = (("TAKE IT EASY", "放慢腳步"), ("QUIET DAY", "平淡的一天"), ("STEADY DAY", "穩穩前進"),
         ("GOOD DAY", "順利的一天"), ("GREAT DAY", "超棒的一天"))
LUCKY = (("COLOUR", "幸運色"), ("NUMBER", "幸運數"), ("MATCH", "最速配"))

# The message of the day is one opener and one piece of advice; both lists are written for this app.
# The same line number is the same thought in both languages.
OPENERS = (
    ("A QUIET MORNING SETS A GOOD PACE.", "安靜的早晨替今天定下好節奏。"),
    ("SMALL WINS ADD UP FASTER THAN YOU THINK.", "小小的進展累積得比想像中快。"),
    ("YOUR CURIOSITY OPENS AN UNEXPECTED DOOR.", "好奇心替你打開一扇意外的門。"),
    ("A FRIENDLY WORD COMES AT THE RIGHT TIME.", "一句友善的話會在對的時刻出現。"),
    ("TODAY REWARDS PATIENCE OVER SPEED.", "今天耐心比速度更有回報。"),
    ("AN OLD IDEA LOOKS NEW IN FRESH LIGHT.", "舊點子換個角度看又有新意。"),
    ("YOUR ENERGY IS STEADY AND CLEAR.", "你今天的精神穩定又清楚。"),
    ("SOMEONE NOTICES YOUR CAREFUL WORK.", "有人注意到你細心的付出。"),
    ("A SLOW START TURNS INTO A STRONG FINISH.", "慢慢起步，最後衝得漂亮。"),
    ("PLANS SHIFT, BUT IN YOUR FAVOUR.", "計畫有變，但變得對你有利。"),
    ("THE DAY FEELS LIGHTER THAN EXPECTED.", "今天比預期中輕鬆一些。"),
    ("A SMALL SURPRISE BRIGHTENS THE AFTERNOON.", "午後有個小驚喜讓人開心。"),
    ("YOUR INSTINCTS ARE SHARP TODAY.", "今天你的直覺特別準。"),
    ("A CONVERSATION CLEARS UP A DOUBT.", "一段對話解開心中的疑問。"),
    ("TIME IS ON YOUR SIDE TODAY.", "時間今天站在你這邊。"),
    ("GOOD NEWS IS ON ITS WAY TO YOU.", "好消息正朝你走來。"),
    ("YOUR KINDNESS COMES BACK TO YOU.", "你的善意會繞一圈回到身邊。"),
    ("A TIDY DESK MAKES A TIDY MIND.", "桌面整齊，思緒也跟著清楚。"),
    ("TODAY IS MADE FOR FINISHING THINGS.", "今天很適合把事情做完。"),
    ("A NEW HABIT STARTS TO PAY OFF.", "新的習慣開始看到成果。"),
    ("LAUGHTER MAKES A HARD TASK EASIER.", "笑一笑，難事也變簡單。"),
    ("YOUR FOCUS IS YOUR SUPERPOWER TODAY.", "專注是你今天的超能力。"),
    ("A LITTLE RISK BRINGS A NICE REWARD.", "小小冒險會帶來不錯的收穫。"),
    ("THE STARS FAVOUR HONEST TALK TODAY.", "星星今天偏愛坦誠的對話。"),
    ("AN EARLY BREAK GIVES A BETTER AFTERNOON.", "早點休息一下，下午會更順。"),
    ("YOU SEE THE BIG PICTURE CLEARLY.", "你看得清楚事情的全貌。"),
    ("A HELPING HAND APPEARS WHEN NEEDED.", "需要幫忙時，自然有人伸手。"),
    ("YOUR GOOD MOOD LIFTS THE WHOLE ROOM.", "你的好心情感染了身邊的人。"),
    ("DETAILS MATTER MORE THAN USUAL TODAY.", "今天細節比平常更重要。"),
    ("A CALM MIND SOLVES A TRICKY PUZZLE.", "冷靜的頭腦解開棘手的難題。"),
    ("FRESH AIR BRINGS FRESH IDEAS.", "新鮮空氣帶來新鮮點子。"),
    ("A LONG WAIT IS NEARLY OVER.", "等了好久的事快有結果了。"),
    ("TEAMWORK BEATS GOING SOLO TODAY.", "今天團隊合作勝過單打獨鬥。"),
    ("YOUR CREATIVE SIDE WANTS TO PLAY.", "你的創意想出來玩一玩。"),
    ("A GENTLE PUSH MOVES THINGS FORWARD.", "輕輕推一把，事情就往前走。"),
    ("THE EVENING HOLDS A PLEASANT MOMENT.", "傍晚會有個愉快的片刻。"),
    ("YOU ARE READY FOR A SMALL CHALLENGE.", "你已經準備好接受小挑戰。"),
    ("A MESSAGE YOU WAITED FOR ARRIVES.", "等待中的訊息終於到了。"),
    ("STEADY STEPS BEAT BIG LEAPS TODAY.", "穩穩前進勝過一次大跳躍。"),
    ("YOUR GOOD HUMOUR IS CATCHING.", "你的幽默感很有感染力。"),
    ("SOMETHING LOST TURNS UP AGAIN.", "找不到的東西會再出現。"),
    ("TODAY HAS ROOM FOR SOMETHING NEW.", "今天還有空間嘗試新事物。"),
    ("AN HONEST ANSWER SAVES TIME.", "誠實的回答省下不少時間。"),
)
ADVICE = (
    ("DRINK WATER AND TAKE ONE STEP AT A TIME.", "多喝水，一步一步慢慢來。"),
    ("WRITE THE IDEA DOWN BEFORE IT FLOATS AWAY.", "有點子先寫下來，免得溜走。"),
    ("SAY THANK YOU TO SOMEONE WHO HELPED.", "向幫過你的人說聲謝謝。"),
    ("TAKE A SHORT WALK AFTER LUNCH.", "午餐後去散步一小段。"),
    ("FINISH ONE TASK BEFORE THE NEXT.", "做完一件事再開始下一件。"),
    ("LISTEN MORE THAN YOU SPEAK.", "今天多聽少說。"),
    ("TRY A NEW ROUTE OR A NEW SNACK.", "試試新的路線或新的點心。"),
    ("LEAVE SOME SPACE IN YOUR SCHEDULE.", "行程裡留一點空白。"),
    ("SEND THE MESSAGE YOU KEEP PUTTING OFF.", "把拖了很久的訊息傳出去。"),
    ("KEEP YOUR SPENDING SIMPLE TODAY.", "今天花錢保持簡單。"),
    ("STRETCH YOUR SHOULDERS EVERY HOUR.", "每小時伸展一下肩膀。"),
    ("ASK THE QUESTION, EVEN A SIMPLE ONE.", "有疑問就問，簡單的也好。"),
    ("TIDY ONE DRAWER OR ONE FOLDER.", "整理一個抽屜或一個資料夾。"),
    ("GO TO BED A LITTLE EARLIER TONIGHT.", "今晚早一點上床睡覺。"),
    ("SHARE A SMALL JOY WITH A FRIEND.", "和朋友分享一件小確幸。"),
    ("CHECK THE DETAILS TWICE BEFORE SENDING.", "送出前把細節再檢查一次。"),
    ("LET A SMALL ANNOYANCE GO.", "放下一件小小的煩心事。"),
    ("PLAN TOMORROW BEFORE YOU LOG OFF.", "下班前先想好明天的計畫。"),
    ("LOOK AWAY FROM THE SCREEN NOW AND THEN.", "偶爾讓眼睛離開螢幕。"),
    ("SAY YES TO A SMALL ADVENTURE.", "答應一個小小的冒險。"),
    ("KEEP A PROMISE, EVEN A TINY ONE.", "守住一個承諾，再小都算。"),
    ("PLAY A SONG THAT LIFTS YOUR MOOD.", "放一首讓心情變好的歌。"),
    ("PUT A LITTLE ASIDE FOR LATER.", "存一點起來留給以後。"),
    ("BE GENTLE WITH YOURSELF TODAY.", "今天對自己溫柔一點。"),
    ("START WITH THE HARDEST TASK.", "先處理最難的那件事。"),
    ("GIVE SOMEONE A SINCERE COMPLIMENT.", "真心稱讚身邊的一個人。"),
    ("TAKE THREE SLOW, DEEP BREATHS.", "慢慢深呼吸三次。"),
    ("LEARN ONE NEW WORD OR ONE NEW FACT.", "學一個新單字或新知識。"),
    ("CALL SOMEONE YOU HAVE MISSED.", "打給一位好久不見的人。"),
    ("CHOOSE QUALITY OVER QUANTITY.", "重質不重量。"),
    ("EAT SOMETHING GREEN TODAY.", "今天吃點綠色蔬菜。"),
    ("TRUST YOUR FIRST CLEAR THOUGHT.", "相信第一個清楚的念頭。"),
    ("KEEP ONE QUIET HOUR FOR YOURSELF.", "留一個安靜的小時給自己。"),
    ("NOTE THREE GOOD THINGS BEFORE BED.", "睡前寫下三件好事。"),
    ("OFFER HELP BEFORE YOU ARE ASKED.", "別人開口前先伸出援手。"),
    ("KEEP YOUR ANSWERS SHORT AND KIND.", "回答簡短又親切。"),
    ("SPEND TEN MINUTES ON A HOBBY.", "花十分鐘在興趣上。"),
    ("OPEN A WINDOW AND LET IN FRESH AIR.", "打開窗戶讓新鮮空氣進來。"),
    ("LET SOMEONE ELSE LEAD FOR ONCE.", "這次讓別人帶頭試試。"),
    ("CELEBRATE SOMETHING SMALL TONIGHT.", "今晚為一件小事慶祝。"),
    ("SORT OUT ONE THING YOU HAVE PUT OFF.", "處理一件拖延已久的小事。"),
)

def reading(sign, day):
    """The reading of one sign (0-11) for one day (a date ordinal): plain data, the same on every PC.
    The message parts step through their lists, so a sign does not see the same opener again for 43 days
    and the same opener with the same advice not for years."""
    rng = random.Random(day * 1009 + sign * 7919 + 17)
    cats = [rng.choice((1, 2, 2, 3, 3, 3, 4, 4, 4, 5, 5)) for _ in range(4)]
    overall = max(1, min(5, int(sum(cats) / 4.0 + rng.choice((-0.5, 0.0, 0.0, 0.5)) + 0.5)))
    return {"overall": overall, "cats": cats,
            "opener": (sign * 5 + day * 17) % len(OPENERS),
            "advice": (sign * 11 + day * 23 + day // len(OPENERS)) % len(ADVICE),
            "colour": rng.randrange(len(COLOURS)), "number": rng.randint(1, 99),
            "match": (sign + rng.choice((2, 4, 6, 8, 10))) % 12}

def day_label(day, weekday=True):
    d = datetime.date.fromordinal(day)
    return ("%s %s %d" % (WD[d.weekday()], MON[d.month - 1], d.day)) if weekday else "%s %d" % (MON[d.month - 1], d.day)

# ---------------------------------------------------------------- Chinese text (the same approach as the news app)
PUNCT = "，。、！？：；）」"

def wrap_px(measure, text, width, maxlines):
    """Break text into lines of at most `width` pixels: Chinese between any two characters (never before a
    punctuation mark), other text at spaces. More than `maxlines` lines: the rest is left out."""
    toks, word = [], ""
    for ch in text:
        if ch == " " or ord(ch) > 0x2E7F:
            if word:
                toks.append(word); word = ""
            toks.append(ch)
        else:
            word += ch
    if word:
        toks.append(word)
    lines, cur = [], ""
    for tk in toks:
        if tk == " ":
            cur += " " if cur else ""
        elif cur.strip() and measure(cur + tk) > width:
            if tk in PUNCT and len(cur.rstrip()) > 1:         # take the last character down with the mark
                lines.append(cur.rstrip()[:-1]); cur = cur.rstrip()[-1] + tk
            else:
                lines.append(cur.rstrip()); cur = tk
        else:
            cur += tk
    if cur.strip():
        lines.append(cur.rstrip())
    return lines[:maxlines]

def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with English."""
    WB, HB = 256, 24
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
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, self.face)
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
        self.t, self.missing = table, set()
    def width(self, s, px):
        g = self.t.get(str(px), {})
        return sum(g[ch][0] if ch in g else px // 2 for ch in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for ch in s:
            if ch not in g and ch != " ":
                self.missing.add(ch)
            adv, rr = g.get(ch, (px // 2, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: English instead
        return None

class Zh:
    """Chinese text for snapshots: rasters from GDI (Windows) or from a glyph table (previews), or None."""
    def __init__(self, text=None):
        self.text, self.ready, self.cache = text, text is not None, {}
    def ok(self):
        if not self.ready:
            self.text, self.ready = windows_text(), True
        return self.text is not None
    def raster(self, s, px):
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 400:
                self.cache.clear()
            try:
                self.cache[key] = self.text.raster(s, px)
            except Exception:                                  # GDI failed: English from now on
                self.text = None
                return None
        return self.cache[key]
    def lines(self, s, px, width, maxlines):
        try:
            parts = wrap_px(lambda t: self.text.width(t, px), s, width, maxlines)
        except Exception:
            self.text = None
            return None
        out = tuple(self.raster(p, px) for p in parts)
        return None if None in out else out

def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    _, rows = r
    lim = X1 + 1 - int(x)
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(int(x) + dx, y + dy, color, int(ch, 16) / 15.0)

def cblit(cv, r, cx, y, color):
    blit(cv, r, int(cx - r[0] / 2.0 + 0.5), y, color)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, today=datetime.date.today, mono=time.monotonic, text=None, options=None, persist=True):
        self.today, self.mono, self.persist = today, mono, persist       # nothing is saved: settings are options
        self.options = options or ((lambda: load_options(OPT_DEFAULTS)) if persist else (lambda: dict(OPT_DEFAULTS)))
        self.zh = Zh(text)
        self.screen, self.peek = 0, None
        self.sign, self.lang, self.opt_at = 0, "zh", -1e9
        m = mono()
        self.key_at, self.hint_until = m, m + 8
    def start(self): pass
    def stop(self): pass
    def _opts(self):
        m = self.mono()
        if m < self.opt_at:
            return
        self.opt_at = m + OPT_S
        try:
            o = self.options()
            o = o if isinstance(o, dict) else {}
        except Exception:
            o = {}
        sign, lang = o.get("sign"), o.get("lang")
        self.sign = SIGN_KEYS.index(sign) if sign in SIGN_KEYS else 0
        self.lang = lang if lang in ("zh", "en") else "zh"
    def on_key(self, key):
        self._opts()
        if key == "F9":
            self.screen = (self.screen + 1) % len(SCREENS)
        elif key == "F10":
            nxt = ((self.sign if self.peek is None else self.peek) + 1) % len(SIGNS)
            self.peek = None if nxt == self.sign else nxt
        elif key == "F11":
            self.peek, self.screen = None, 0
        m = self.mono()
        self.key_at, self.hint_until = m, m + HINT_S
    def _zh_parts(self, screen, sign, r, t):
        """The Chinese pieces the screen needs, as rasters; None as soon as one cannot be drawn."""
        z = self.zh
        if screen == "today":
            out = {"name": z.raster(SIGNS[sign][2], NAME_PX), "mood": z.raster(MOODS[r["overall"] - 1][1], TEXT_PX)}
        elif screen == "detail":
            out = {"cats": tuple(z.raster(c[1], TEXT_PX) for c in CATS), "name": z.raster(SIGNS[sign][2], TEXT_PX)}
        elif screen == "message":
            out = {"opener": z.lines(OPENERS[r["opener"]][1], TEXT_PX, R - L + 1, 2),
                   "advice": z.lines(ADVICE[r["advice"]][1], TEXT_PX, R - L + 1, 2)}
        elif screen == "lucky":
            out = {"labels": tuple(z.raster(c[1], TEXT_PX) for c in LUCKY),
                   "colour": z.raster(COLOURS[r["colour"]][1], TEXT_PX),
                   "match": z.raster(SIGNS[r["match"]][2], TEXT_PX)}
        else:
            out = {"mood": z.raster(MOODS[t["overall"] - 1][1], TEXT_PX), "cats": tuple(z.raster(c[1], TEXT_PX) for c in CATS)}
        return None if any(v is None or None in v for v in out.values()) else out
    def snapshot(self):
        self._opts()
        m = self.mono()
        if m - self.key_at > BACK_S and (self.peek is not None or self.screen):
            self.peek, self.screen = None, 0
        day = self.today().toordinal()
        sign = self.sign if self.peek is None else self.peek
        screen = SCREENS[self.screen]
        r, t = reading(sign, day), reading(sign, day + 1)
        z = self._zh_parts(screen, sign, r, t) if self.lang == "zh" and self.zh.ok() else None
        return dict(screen=screen, sign=sign, mine=self.peek is None, date=day_label(day), tdate=day_label(day + 1, False),
                    r=r, t=t, zh=z, hint=m < self.hint_until)

# ---------------------------------------------------------------- drawing
_stars = {}

def star(cv, cx, cy, r, color):
    """A filled five-pointed star centred on a pixel centre, edges smoothed by 4x4 samples (the mask is kept)."""
    mask = _stars.get(r)
    if mask is None:
        pts = [(r * (1 if i % 2 == 0 else 0.45) * math.cos(math.radians(-90 + 36 * i)),
                r * (1 if i % 2 == 0 else 0.45) * math.sin(math.radians(-90 + 36 * i))) for i in range(10)]
        def inside(px, py):
            c = False
            for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
                if (y0 > py) != (y1 > py) and px < x0 + (py - y0) * (x1 - x0) / (y1 - y0):
                    c = not c
            return c
        mask, k = [], int(r) + 1
        for dy in range(-k, k + 1):
            for dx in range(-k, k + 1):
                n = sum(inside(dx - 0.375 + sx * 0.25, dy - 0.375 + sy * 0.25) for sx in range(4) for sy in range(4))
                if n:
                    mask.append((dx, dy, n / 16.0))
        _stars[r] = mask
    for dx, dy, v in mask:
        cv.blend(cx + dx, cy + dy, color, v)

def stars(cv, n, x, cy, r, pitch, color, off=GRAY4):
    for i in range(5):
        star(cv, x + int(r) + i * pitch, cy, r, color if i < n else off)

def zodiac(cv, sign, cx, cy, size, color, t=2.0):
    for stroke in ZODIAC[sign]:
        cv.polyline([(cx + (x - 0.5) * size, cy + (y - 0.5) * size) for x, y in stroke], t, color)

def hint_text(s):
    return "%s NEXT  %s SIGNS" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))

def bottom(cv, s, caption="", color=GRAY2):
    if s["hint"]:
        footer(cv, hint_text(s))
    elif not s["mine"]:
        footer(cv, "%s BACK TO MINE" % ins_label("F11", INS_KEYS), SYS_ORANGE)
    elif caption:
        footer(cv, caption, color)

def render_today(cv, s, acc):
    sg, r, z = SIGNS[s["sign"]], s["r"], s["zh"]
    header(cv, "TODAY" if s["mine"] else "PEEK", acc, s["date"])
    cv.ring(43.0, 43.0, 19.0, 1.6, tuple(v // 4 for v in acc))
    zodiac(cv, s["sign"], 43.0, 43.0, 22.0, acc, 2.2)
    x = 70
    if z:
        blit(cv, z["name"], x, 12, LABEL)
    else:
        draw_smooth(cv, sg[1], x, 15, fit_size(sg[1], R - x, (10, 9, 8, 7), 0.17), LABEL, 0.17)
    draw_smooth(cv, sg[3], x, 30, 7, LABEL2, 0.15)
    stars(cv, r["overall"], x, 47, 4.6, 13, acc)
    if z:
        blit(cv, z["mood"], x, 55, acc)
    else:
        draw_smooth(cv, MOODS[r["overall"] - 1][0], x, 58, 7, acc, 0.16)
    bottom(cv, s, "FOR FUN ONLY")

def render_detail(cv, s, acc):
    sg, r, z = SIGNS[s["sign"]], s["r"], s["zh"]
    header(cv, "DETAIL", acc, s["date"])
    for i, n in enumerate(r["cats"]):
        y = 18 + i * 14
        if z:
            blit(cv, z["cats"][i], L, y - 8, LABEL2)
        else:
            draw_smooth(cv, CATS[i][0], L, y - 3, 7, LABEL2, 0.15)
        stars(cv, n, 66, y, 4.6, 13, acc)
    if s["hint"] or not s["mine"]:
        bottom(cv, s)
    else:
        footer(cv, sg[1], GRAY2)

def render_message(cv, s, acc):
    r, z = s["r"], s["zh"]
    header(cv, "MESSAGE", acc, s["date"])
    if z:
        y = 13 + (4 - len(z["opener"]) - len(z["advice"])) * 7
        for ln in z["opener"]:
            blit(cv, ln, L, y, LABEL); y += 14
        y += 3
        for ln in z["advice"]:
            blit(cv, ln, L, y, acc); y += 14
    else:
        size, a, b = en_message(r)
        pitch = size + 3
        y = 14 + ((5 if size == 8 else 6) - len(a) - len(b)) * pitch // 2
        for ln in a:
            draw_smooth(cv, ln, L, y, size, LABEL, 0.15); y += pitch
        y += 3
        for ln in b:
            draw_smooth(cv, ln, L, y, size, acc, 0.15); y += pitch
    bottom(cv, s, SIGNS[s["sign"]][1])

def en_message(r):
    """(text size, opener lines, advice lines): size 8 when it fits in five lines, else 7."""
    for size in (8, 7):
        a = wrap_px(lambda t: smooth_width(t, size), OPENERS[r["opener"]][0], R - L + 1, 9)
        b = wrap_px(lambda t: smooth_width(t, size), ADVICE[r["advice"]][0], R - L + 1, 9)
        if len(a) + len(b) <= (5 if size == 8 else 6):
            return size, a, b
    return 7, a[:3], b[:3]

def render_lucky(cv, s, acc):
    r, z = s["r"], s["zh"]
    header(cv, "LUCKY", acc, s["date"])
    rows = (16, 36, 56)
    for i, y in enumerate(rows):
        if z:
            blit(cv, z["labels"][i], L, y - 3, LABEL2)
        else:
            draw_smooth(cv, LUCKY[i][0], L, y, 7, LABEL2, 0.15)
    name, _, rgb = COLOURS[r["colour"]]
    cv.dot(70.5, rows[0] + 3.5, 5.0, rgb)
    if z:
        blit(cv, z["colour"], 79, rows[0] - 4, LABEL)
    else:
        draw_smooth(cv, name, 79, rows[0], 8, LABEL, 0.15)
    draw_smooth(cv, str(r["number"]), 78, rows[1] - 5, 16, acc, 0.17)
    m = r["match"]
    zodiac(cv, m, 70.5, rows[2] + 3.5, 11.0, SIGNS[m][4], 1.5)
    if z:
        blit(cv, z["match"], 79, rows[2] - 4, LABEL)
    else:
        draw_smooth(cv, SIGNS[m][1], 79, rows[2], fit_size(SIGNS[m][1], X1 - 79, (8, 7)), LABEL, 0.15)
    bottom(cv, s)

def render_tomorrow(cv, s, acc):
    t, z = s["t"], s["zh"]
    header(cv, "TOMORROW", acc, s["tdate"])
    stars(cv, t["overall"], CX - 31, 19, 5.6, 14, acc)
    if z:
        cblit(cv, z["mood"], CX, 27, LABEL)
    else:
        csmooth(cv, MOODS[t["overall"] - 1][0], 30, 8, LABEL, 0.16)
    for i, n in enumerate(t["cats"]):                        # label, a star and the number of stars
        x, y = L + (i % 2) * 60, 50 + (i // 2) * 13
        if z:
            blit(cv, z["cats"][i], x, y - 8, LABEL2)
            w = z["cats"][i][0]
        else:
            draw_smooth(cv, CATS[i][0], x, y - 3, 7, LABEL2, 0.15)
            w = smooth_width(CATS[i][0], 7)
        star(cv, x + w + 6, y, 3.6, acc)
        draw_smooth(cv, str(n), x + w + 12, y - 3, 7, LABEL, 0.16)
    bottom(cv, s)

DRAW = {"today": render_today, "detail": render_detail, "message": render_message, "lucky": render_lucky,
        "tomorrow": render_tomorrow}

def render(s):
    cv = Canvas()
    DRAW[s["screen"]](cv, s, SIGNS[s["sign"]][4])
    return cv

# ---------------------------------------------------------------- previews and checks
# glyphs of the Chinese in the previews (WenQuanYi Zen Hei, anti-aliased), so that they can show Chinese without
# Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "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"
    "NT0cJJXg7Qz7Nufhw78B9IZCUQ=="
)

def preview_text():
    try:
        return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    except (ValueError, zlib.error):
        return GlyphText({})

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

SAMPLE_DAY = datetime.date(2026, 12, 2)

def _app(sign="leo", lang="zh", text="glyphs", day=SAMPLE_DAY):
    """An app on a fake clock and a fixed day. text: "glyphs" (the preview table), a text object, or None."""
    c, d, o = FakeClock(), [day], {"sign": sign, "lang": lang}
    a = App(today=lambda: d[0], mono=c, text=preview_text() if text == "glyphs" else text,
            options=lambda: dict(o), persist=False)
    return a, c, d, o

def previews(text=None):
    text = text or preview_text()
    a, c, _, _ = _app("leo", "zh", text)
    c.t += 20
    one = a.snapshot()
    a, c, _, _ = _app("scorpio", "en")
    a.on_key("F9"); c.t += 20
    two = a.snapshot()
    a, c, _, _ = _app("leo", "zh", text)
    a.on_key("F9"); a.on_key("F9"); c.t += 20
    three = a.snapshot()
    return [("1_today.png", one), ("2_detail.png", two), ("3_message.png", three)]

class BoxText:
    """For the checks: every Chinese character a full box px wide, anything else 7 px."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 7 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    day0 = SAMPLE_DAY.toordinal()
    check("enough openers and advice", (len(OPENERS) >= 40, len(ADVICE) >= 40), (True, True))
    drawable = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?")
    bad = [e for e, _ in OPENERS + ADVICE + MOODS + CATS + LUCKY if set(e) - drawable]
    check("English uses only what the typeface draws", bad, [])
    bad = [z for _, z in OPENERS + ADVICE if len(z) > 18 or any(ord(ch) < 0x2E80 for ch in z)]
    check("Chinese lines are short and all full-width", bad, [])
    check("no phrase twice", (len({e for e, _ in OPENERS + ADVICE}), len({z for _, z in OPENERS + ADVICE})),
          (len(OPENERS) + len(ADVICE),) * 2)
    for i in range(len(OPENERS)):
        for k in range(len(ADVICE)):
            size, a, b = en_message({"opener": i, "advice": k})
            if len(a) + len(b) > 6 or any(smooth_width(ln, size) > R - L + 1 for ln in a + b):
                check("English message %d/%d fits" % (i, k), False, True)
    box = Zh(BoxText())
    long_ = [z for _, z in OPENERS + ADVICE if len(wrap_px(lambda t: box.text.width(t, TEXT_PX), z, R - L + 1, 9)) > 2]
    check("Chinese parts fit two lines", long_, [])
    check("wrap: Chinese anywhere", wrap_px(lambda t: len(t) * 10, "一二三四五", 30, 9), ["一二三", "四五"])
    check("wrap: English at spaces", wrap_px(lambda t: len(t) * 5, "AB CD EF", 25, 9), ["AB CD", "EF"])
    check("same day, same sign: same reading", reading(4, day0), reading(4, day0))
    rs = [reading(s, d) for s in range(12) for d in range(day0, day0 + 400)]
    check("values in range", all(1 <= r["overall"] <= 5 and all(1 <= c <= 5 for c in r["cats"]) and 1 <= r["number"] <= 99
                                 and 0 <= r["colour"] < len(COLOURS) for r in rs), True)
    check("best match is another sign", [s for s in range(12) for d in range(day0, day0 + 60)
                                         if reading(s, d)["match"] == s], [])
    check("every star count and colour turns up", ({r["overall"] for r in rs}, len({r["colour"] for r in rs})),
          ({1, 2, 3, 4, 5}, len(COLOURS)))
    check("signs differ on the same day", len({reading(s, day0)["opener"] for s in range(12)}), 12)
    check("and their stars too", len({tuple(reading(s, day0)["cats"]) for s in range(12)}) >= 8, True)
    for s in range(12):
        ops = [reading(s, d)["opener"] for d in range(day0, day0 + len(OPENERS))]
        pairs = [(reading(s, d)["opener"], reading(s, d)["advice"]) for d in range(day0, day0 + 730)]
        if len(set(ops)) != len(OPENERS) or len(set(pairs)) != 730:
            check("sign %d: no repeated message for weeks" % s, False, True)
    check("tomorrow is another reading", reading(0, day0) != reading(0, day0 + 1), True)
    a, c, d, o = _app("leo", "en", None)
    a.zh.ready = True                                          # as if there were no Chinese font
    v = a.snapshot()
    check("my sign, today, English", (v["sign"], v["screen"], v["mine"], v["zh"], v["date"], v["tdate"]),
          (4, "today", True, None, "WED DEC 2", "DEC 3"))
    check("the reading shown is the day's", (v["r"], v["t"]), (reading(4, day0), reading(4, day0 + 1)))
    screens = []
    for _ in range(6):
        screens.append(a.snapshot()["screen"]); a.on_key("F9")
    check("INS walks the screens and wraps", screens, list(SCREENS) + ["today"])
    a.on_key("F10")
    check("INS+> peeks at the next sign", (a.snapshot()["sign"], a.snapshot()["mine"]), (5, False))
    for _ in range(10):
        a.on_key("F10")
    check("round the zodiac", a.snapshot()["sign"], 3)
    a.on_key("F10")
    check("back on my sign by going round", (a.snapshot()["sign"], a.snapshot()["mine"]), (4, True))
    a.on_key("F10"); a.on_key("F9"); a.on_key("F11")
    check("INS+ENTER: my sign, today", (a.snapshot()["sign"], a.snapshot()["screen"]), (4, "today"))
    a.on_key("F10"); a.on_key("F9")
    c.t += BACK_S + 1
    check("after a while without keys it comes home", (a.snapshot()["sign"], a.snapshot()["screen"]), (4, "today"))
    d[0] = SAMPLE_DAY + datetime.timedelta(days=1)
    check("a new day, a new reading", (a.snapshot()["r"], a.snapshot()["date"]), (reading(4, day0 + 1), "THU DEC 3"))
    o["sign"] = "pisces"
    check("an option change waits for the next read", a.snapshot()["sign"], 4)
    c.t += OPT_S
    check("then my sign is the new one", a.snapshot()["sign"], 11)
    o.update(sign="ophiuchus", lang="klingon")
    c.t += OPT_S
    check("unknown options fall back", (a.snapshot()["sign"], a.lang), (0, "zh"))
    check("defaults without options", (App(persist=False, text=None).sign, App(persist=False).lang), (0, "zh"))
    def broken():
        raise OSError("disk")
    check("a failing option file is survived", App(options=broken, persist=False, text=None).snapshot()["sign"], 0)
    check("zh without a Chinese font shows English", (a.snapshot()["zh"], a.lang), (None, "zh"))
    b, cb, _, _ = _app("virgo", "zh", BoxText())
    for _ in SCREENS:
        check("Chinese parts for " + SCREENS[b.screen], b.snapshot()["zh"] is not None, True); b.on_key("F9")
    class Broken:
        def width(self, s, px): raise OSError("gdi")
        def raster(self, s, px): raise OSError("gdi")
    e, ce, _, _ = _app("virgo", "zh", Broken())
    e.on_key("F9"); e.on_key("F9")
    check("a failing GDI falls back to English", (e.snapshot()["zh"], e.zh.text), (None, None))
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    check("hint fits", smooth_width(hint_text({}), 7) <= R - L + 1, True)
    check("INS chords", ins_table(KEYS, INS_KEYS), {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F11",
                                                    "INS+1": "F9", "INS+2": "F10", "INS+3": "F11", "INS+ESC": "QUIT"})
    g = preview_text()
    previews(g)
    check("the glyph table covers the previews", sorted(g.missing), [])
    snaps = [p for _, p in previews()]
    for lang, text in (("zh", "glyphs"), ("en", None), ("zh", BoxText())):
        for sg in range(12):
            f, cf, _, _ = _app(SIGN_KEYS[sg], lang, text)
            f.zh.ready = True
            for k in range(len(SCREENS)):
                snaps.append(f.snapshot()); f.on_key("F9")
            cf.t += 30
            snaps.append(f.snapshot())
            f.on_key("F10"); cf.t += 30
            snaps.append(f.snapshot())
    for sn in snaps:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area: %s %s" % (sn["screen"], SIGN_KEYS[sn["sign"]]), False, True)
                break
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
    print("horoscope sim:", "ok" if ok else "FAILED")
    return ok
