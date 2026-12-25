"""ROG AZOTH II Cheer Machine.

Kind words in Traditional Chinese on the keyboard screen, one after another, all day long: encouragement, praise,
pep talk, relaxing, work and coding, greetings. It also reacts to how you type -- it only COUNTS key presses and
Backspaces, it never records which keys: the first keys of the day bring a good-morning line, 50 minutes of typing
without a pause a suggestion to rest, a burst of Backspaces a word of comfort, the evening a "well done today", and
coming back after a long pause a welcome back. Save the lines you like as favourites and read them again later.
Your nickname, the pace, the kinds of lines and the colours are set on the store page.
Chinese is drawn with the Windows font "Microsoft JhengHei" (through GDI).
Keys (only these are swallowed, normal typing is untouched):
  INS next line   INS+RIGHT next kind of line   INS+ENTER save to / remove from favourites   INS+LEFT favourites on/off
  spare keys: F9 next   F10 kind   F11 save   F12 quit
Every line is written for this app. Nothing is sent anywhere.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, datetime, random
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7C: "F13"}     # F13: a key the keyboard lacks, reached with INS+LEFT
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F11", "INS+LEFT": "F13", "INS+BACKSPACE": None}

# ---------------------------------------------------------------- the lines
# One line per phrase. A prefix says when it is used: m| first keys of the day / morning, a| afternoon,
# e| evening, b| back after a long pause, r| rest after long typing, o| after many Backspaces. No prefix: any time.
# {name} is the nickname from the store page; without one it is left out (with its comma).
RAW = (
    ("cheer", """
慢慢來，比較快
你已經做得很好了
每一步都算數
不完美也沒關係
今天的你也很努力
跌倒了，就坐一下再起來
你比自己想的更堅強
困難只是暫時的
再試一次，你可以的
一點一點，就會到達
別急，你正在進步
相信自己的節奏
你的努力有人看見
小小前進也是前進
做不完的，明天再做
今天先照顧好自己
{name}，你一直都很棒
你值得被溫柔對待
錯誤是學習的一部分
別小看你走過的路
你已經撐過很多難關
卡關了？休息一下再看
每個高手都曾是新手
你的存在本身就很重要
給自己一點耐心
現在的辛苦會有回報
一次做好一件事就夠了
沒關係，重新開始就好
你不是一個人在努力
{name}，我相信你
今天也是值得的一天
有進步就值得開心
你的步調剛剛好
累了就停一下，沒關係
你可以慢，但不要放棄
失敗只是還沒成功
勇敢的你最好看
難的事，代表你在成長
再撐一下，快到了
你走得比昨天更遠了
不用和別人比，跟自己比
你的努力不會白費
一步一腳印，穩穩的
心累的時候，先深呼吸
你已經很接近了
這關過了，你會更強
好好努力，也好好休息
允許自己偶爾不完美
願意開始就很了不起
你的堅持很動人
{name}，加油，我挺你
就算慢，也是在前進
你做得到，真的
今天不順，明天會更好
想清楚再出發也很好
你的用心一定會發光
一切都會慢慢變好的
給自己拍拍手吧
盡力就好，不用勉強
你比你以為的更有能力
o|刪刪改改，好作品就是這樣來的
o|打錯沒關係，改掉就好
o|修改代表你很用心
o|寫錯也是在前進
o|退一步，是為了寫得更好
o|慢慢打，不急
o|好作品都改過很多次
o|刪掉的字也幫了你一把
o|卡住了？先喝口水吧
o|錯字退散，你最棒
o|越改越好，繼續加油
o|重寫一次，會更清楚
"""),
    ("praise", """
你真的很厲害
{name}，你真的很厲害
你的想法很有創意
你笑起來很好看
你做事好細心
你的品味真好
跟你合作很愉快
你很會照顧別人
你的認真很迷人
你說話讓人很安心
你是很棒的夥伴
你的點子太讚了
你今天的狀態很好
你學東西好快
你的耐心令人佩服
有你在真好
你很有自己的風格
你的溫柔被看見了
你處理得很漂亮
你的眼光很準
你是大家的開心果
你總是很可靠
你寫的字很有溫度
這個主意只有你想得到
{name}，你是我的驕傲
你的努力閃閃發亮
你很懂得生活
你真是個好人
你的反應好快
你的專注力超強
你很有責任感
你讓事情變簡單了
你的善良很珍貴
你今天也很帥氣
你今天也很漂亮
你的成長大家都看到了
你真的很有天分
你把複雜的事說得好清楚
你很有勇氣
你是很棒的聆聽者
你的幽默感一流
你很會解決問題
{name}，你真的很優秀
你的作品很有質感
你做得比要求的更好
你的態度很加分
你打字的節奏真好聽
有你幫忙，事半功倍
你很值得信任
你的決定很明智
你是很溫暖的存在
你很會鼓勵別人
你的細節做得好到位
你今天超有效率
你的堅持很帥
你的想像力好豐富
你真的很不簡單
能認識你很幸運
你的思路好清晰
你值得所有的掌聲
"""),
    ("boost", """
衝吧！你可以的
今天也要元氣滿滿
加油加油，再一下下
{name}，衝啊！
你是最棒的！
拿出你的超能力吧
一鼓作氣，完成它
目標就在前方
氣勢不能輸
準備好了嗎？出發！
今天也要閃閃發光
讓我們一起拚一下
相信自己，全力以赴
你就是今天的主角
帥氣地搞定它吧
再完成一件就好
火力全開！
你的能量滿格了
勝利在向你招手
一起把今天拿下
就是現在，開始吧
抬頭挺胸，往前走
你今天一定會很順
好運站在你這邊
{name}，今天也要加油喔
一口氣衝過終點
你的努力正在累積
把握今天，好好發揮
先做最重要的那件事
加油！我幫你打氣
一步一步，穩穩拿下
你已經準備好了
繼續保持，好樣的
越挫越勇就是你
動起來，就會順起來
世界需要你的點子
今天的你特別有力量
這一關，你過得去
再拚一下，就收工
讓好事發生吧
你的熱情會帶來好運
打起精神，往前衝
今天的目標，一定達成
給自己一個大大的讚
就差最後一哩路
嘿，你超讚的，繼續
小步快跑，不停下來
你就是行動派
{name}，大家都在幫你加油
有你在，一定沒問題
再接再厲！
勇往直前吧
出發吧，夢想在等你
你是自己的英雄
今天也要勇敢一點
"""),
    ("relax", """
深呼吸，吸氣……吐氣
肩膀放鬆一下
喝杯水吧
看看遠方，讓眼睛休息
伸個懶腰吧
慢一點也沒關係
給自己三分鐘發呆
站起來走一走
轉轉脖子，鬆一鬆
今天也辛苦你的眼睛了
泡杯茶，慢慢喝
閉上眼睛十秒鐘
聽一首喜歡的歌
不用每件事都做完
放下手機，看看窗外
吃點東西補充能量
笑一個，心情會變好
讓腦袋放空一下
別忘了眨眨眼
抬頭挺胸，坐正一點
動動手指，放鬆手腕
今天對自己好一點
休息是為了走更遠的路
偶爾偷懶也是必要的
給自己一個擁抱
把煩惱先放一邊
窗外的天空很美喔
慢慢呼吸，心就靜了
{name}，記得喝水喔
一切都會好好的
不舒服就早點休息
想想今天的小確幸
吃顆糖，甜一下
放輕鬆，一切有我
整理一下桌面吧
揉揉眼睛周圍
溫柔對待疲累的自己
現在就是休息的好時機
r|打了好久了，站起來動一動
r|專心很久了，休息五分鐘吧
r|眼睛累了，看看遠方
r|該起來倒杯水了
r|連續工作好久，伸展一下吧
r|你很專注，也要記得休息
r|休息一下，等等會更有效率
r|起身走走，回來思路更清楚
r|{name}，該休息一下囉
r|手腕辛苦了，甩一甩吧
r|讓眼睛和手指放個小假
r|休息五分鐘，換來好精神
"""),
    ("work", """
程式會跑起來的
這個錯誤逃不出你的手掌心
編譯成功的感覺真好
你的程式碼很乾淨
一行一行，慢慢寫
測試通過，給你拍拍手
先讓它動，再讓它好
每個錯誤都是線索
註解寫得好，未來的你會感謝
重構完的程式好清爽
卡住時，先去散個步
你的邏輯很清楚
小步提交，安心前進
今天的進度很不錯
會議再多，你也撐住了
收件匣清空，好有成就感
待辦清單又少一項
專心的你最有魅力
這段程式寫得真漂亮
錯誤訊息是在幫你
答案常常在休息時出現
你的文件寫得好清楚
簡單就是最好的設計
你解掉了一個大難題
一次只做一件事
{name}，這段寫得超好
你的報告很有說服力
交件前，再檢查一次就好
合併成功，太好了
今天的你很有生產力
好的命名讓人心情好
你的鍵盤今天很努力
這個問題難不倒你
一個一個錯誤擊破
你的效率令人佩服
先求有，再求好
寫程式也要記得喝水
你的作品會幫到很多人
部署順利，收工！
相信你的除錯直覺
打字的聲音好有節奏
這封信寫得很得體
你把專案顧得很好
每一次存檔都是進步
你的努力讓團隊更好
寫不出來時，先寫一行
今天的程式碼，明天更好
規劃好了，就不怕
你的修改一定會被採納
清楚的思路，漂亮的程式
測試寫得好，晚上睡得好
完成比完美更重要
你讓複雜的系統變簡單
辛苦了，工程師
{name}，你的程式碼會發光
會議記錄寫好了，太讚了
"""),
    ("daily", """
m|早安！今天也會很順利
m|早安，新的一天開始了
m|早安，先喝杯水吧
m|{name}，早安！
m|早安，今天也請多指教
m|新的一天，慢慢來就好
m|早安，陽光為你打開了
m|早安，吃早餐了嗎？
m|今天的第一個字，打得好
m|新的一天，新的開始
m|早安，今天也要好好的
m|嗨！今天也一起努力吧
m|早安，你今天氣色很好
m|今天也是充滿可能的一天
m|早安，深呼吸，準備出發
a|午安，記得吃午餐
a|下午也要繼續加油
a|午後的你也很有精神
a|喝杯咖啡，下午繼續
a|一天過了一半，你很棒
a|午安，{name}
e|今天辛苦了
e|{name}，今天辛苦了
e|晚上了，記得早點休息
e|今天的你，真的很努力
e|辛苦了一整天，給你拍拍
e|晚安，明天又是新的一天
e|今天就到這裡吧
e|好好吃頓晚餐吧
e|今天的工作，做得很好
e|晚上了，對自己好一點
e|收工吧，你值得休息
e|晚安，祝你好夢
e|今天也平安度過了，真好
e|熬夜不好，早點睡喔
e|把今天的累，留在今天
e|謝謝今天這麼努力的你
b|歡迎回來！
b|{name}，歡迎回來
b|休息夠了嗎？歡迎回來
b|你回來了，真好
b|回來啦，我們繼續吧
b|歡迎回來，慢慢進入狀態
b|好久不見，想你了
b|充完電了嗎？一起加油
b|歡迎回來，今天也很棒
b|回來了！準備好了嗎？
每一天都值得好好過
今天也謝謝你
今天有開心的事嗎？
願你今天心情晴朗
今天也辛苦你的雙手了
"""),
)

def load_phrases():
    """((category, template, context), ...) from RAW."""
    out = []
    for cat, block in RAW:
        for ln in block.strip().split("\n"):
            ln, ctx = ln.strip(), ""
            if len(ln) > 2 and ln[1] == "|":
                ctx, ln = ln[0], ln[2:]
            if ln:
                out.append((cat, ln, ctx))
    return tuple(out)

PHRASES = load_phrases()
BY_TEXT = {p[1]: p for p in PHRASES}
# key, tag on screen, pastel colour, words accepted in the "categories" option
CATS = (("cheer", "鼓勵", (255, 168, 184), ("鼓勵", "CHEER")),
        ("praise", "讚美", (255, 220, 140), ("讚美", "稱讚", "PRAISE")),
        ("boost", "打氣", (255, 186, 132), ("打氣", "加油", "BOOST")),
        ("relax", "放鬆", (150, 228, 196), ("放鬆", "休息", "RELAX")),
        ("work", "工作", (156, 198, 255), ("工作", "程式", "WORK", "CODE")),
        ("daily", "問候", (206, 178, 255), ("早安", "晚安", "問候", "DAILY")))
CAT_KEYS = tuple(c[0] for c in CATS)
CAT_TAG = {c[0]: c[1] for c in CATS}
CAT_COLOUR = {c[0]: c[2] for c in CATS}
CTX_TAG = {"m": "早安", "a": "午安", "e": "晚安", "b": "歡迎回來", "r": "休息一下", "o": "別灰心"}
CTX_CAT = {"m": "daily", "a": "daily", "e": "daily", "b": "daily", "r": "relax", "o": "cheer"}
FAV_TAG = "收藏"
EMPTY_FAV = "還沒有收藏"

EVERY = (5, 10, 30)
OPT_DEFAULTS = {"name": "", "every": 10, "categories": [c[1] for c in CATS], "style": "pastel"}
HINT_S, OPT_S, FADE_S, POP_S = 6.0, 5.0, 0.5, 1.0
CTX_HOLD = 20                       # a line that answers what you did stays at least this long
REST_S, PAUSE_S, AWAY_S = 50 * 60, 5 * 60, 30 * 60     # 50 min of typing; a 5 min gap ends it; 30 min away
OOPS_N, OOPS_WINDOW, OOPS_QUIET = 12, 60, 300          # 12 Backspaces within a minute, then quiet for 5 min
EVENING_H, MORNING_END_H = 18, 11
RECENT_N, FAV_MAX, NAME_MAX = 100, 200, 8
SIZES = (22, 20, 18, 16, 15, 14, 13, 12)               # Chinese text heights in pixels, largest first
TEXT_W = R - L - 1                                      # width a line of the phrase may take
TAG_PX = 11
BREAKS = "，！？：、…"
TYPED = [0, 0]      # key presses and Backspaces seen by the hook: counts only, which keys is never kept

def watch_key(vk):
    if not 0x70 <= vk <= 0x87:                          # F keys (and INS chords handed on as F keys) are not typing
        TYPED[0] += 1
        if vk == 0x08:
            TYPED[1] += 1

def with_name(tpl, name):
    """Put the nickname into a line; without one the {name} goes, with the comma that belongs to it."""
    if name:
        return tpl.replace("{name}", name)
    out = tpl.replace("{name}，", "").replace("，{name}", "").replace("{name}", "")
    return out.lstrip("，、 ") or tpl.replace("{name}", "")

def clean_name(v):
    s = "".join(ch for ch in str(v) if ch.isprintable() and ch not in "{}").strip()
    return s[:NAME_MAX]

def pick_cats(lines):
    """The category keys named in the option's lines (Chinese or English); none recognised means all of them."""
    out = []
    for ln in lines if isinstance(lines, list) else []:
        s = str(ln).strip().upper()
        for key, _, _, words in CATS:
            if key not in out and any(w in s for w in words):
                out.append(key)
    return [k for k in CAT_KEYS if k in out] or list(CAT_KEYS)

# ---------------------------------------------------------------- Chinese text (the approach of the news and horoscope apps)
PUNCT = "，。、！？：；）」…"

def wrap_px(measure, text, width, maxlines):
    """Break text into lines of at most `width` pixels: Chinese between any two characters (never before a
    punctuation mark), other text at spaces. More than `maxlines` lines: the rest is left out."""
    toks, word = [], ""
    for ch in text:
        if ch == " " or ord(ch) > 0x2E7F or ch in PUNCT:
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
    Built only when needed and only on Windows."""
    WB, HB = 256, 40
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
        return sum(g[ch][0] if ch in g else px for ch in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for ch in s:
            if ch not in g and ch != " ":
                self.missing.add((px, ch))
            adv, rr = g.get(ch, (px, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused
        return None

class Zh:
    """Chinese text for snapshots: rasters from GDI (Windows) or from a glyph table (previews), or None."""
    def __init__(self, text=None):
        self.text, self.ready, self.cache = text, text is not None, {}
    def ok(self):
        if not self.ready:
            self.text, self.ready = windows_text(), True
        return self.text is not None
    def width(self, s, px):
        try:
            return self.text.width(s, px)
        except Exception:
            self.text = None
            raise
    def raster(self, s, px):
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 300:
                self.cache.clear()
            try:
                self.cache[key] = self.text.raster(s, px)
            except Exception:                                  # GDI failed: no Chinese from now on
                self.text = None
                return None
        return self.cache[key]

def split2(measure, text, px, at_marks):
    """The most even split of text into two lines that both fit at px (only after a punctuation mark when at_marks),
    or None."""
    best = None
    for i in range(1, len(text)):
        a, b = text[:i], text[i:]
        if b[0] in PUNCT or b[0] == " " or (at_marks and a[-1] not in BREAKS):
            continue
        wa, wb = measure(a, px), measure(b, px)
        if wa <= TEXT_W and wb <= TEXT_W and (best is None or abs(wa - wb) < best[0]):
            best = (abs(wa - wb), [a.rstrip(), b.lstrip()])
    return best and best[1]

def layout(measure, text):
    """(px, lines): one line when it fits at 18 px or more; else two lines as large as they fit -- split after a
    punctuation mark when that costs at most two sizes, else where the halves are most even; long ones three lines."""
    one = next((px for px in SIZES if measure(text, px) <= TEXT_W), 0)
    if one >= 18:
        return one, [text]
    two = next(((px, ln) for px in SIZES if px > one for ln in [split2(measure, text, px, False)] if ln), None)
    if two:
        marks = next(((px, ln) for px in SIZES if px > one for ln in [split2(measure, text, px, True)] if ln), None)
        if marks and SIZES.index(marks[0]) - SIZES.index(two[0]) <= 2:
            return marks
        return two
    if one:
        return one, [text]
    for px in (14, 13, 12):
        lines = wrap_px(lambda t: measure(t, px), text, TEXT_W, 4)
        if len(lines) <= 3:
            return px, lines
    return 12, wrap_px(lambda t: measure(t, 12), text, TEXT_W, 3)

def ink(r):
    """(first, last) row of a raster with any ink; (0, -1) when empty."""
    rows = [i for i, row in enumerate(r[1]) if row.strip("0")]
    return (rows[0], rows[-1]) if rows else (0, -1)

def blit(cv, r, x, y, color, a=1.0):
    """Draw a raster (width, rows of coverage digits) at x, y; nothing outside the safe area."""
    _, rows = r
    x = int(x)
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != "0" and X0 <= x + dx <= X1:
                cv.blend(x + dx, y + dy, color, a * int(ch, 16) / 15.0)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, clock=datetime.datetime.now, mono=time.monotonic, rng=None, typed=None, text=None,
                 options=None, persist=True):
        self.clock, self.mono, self.persist = clock, mono, persist
        self.rng = rng or random.Random()
        self.typed = typed or (lambda: (TYPED[0], TYPED[1]))
        self.options = options or ((lambda: load_options(OPT_DEFAULTS)) if persist else (lambda: dict(OPT_DEFAULTS)))
        self.zh = Zh(text)
        d = {"favs": [], "recent": [], "last_day": 0, "evening_day": 0}
        self.s = load_settings(d) if persist else d
        self.s["favs"] = list(dict.fromkeys(t for t in self.s["favs"] if isinstance(t, str) and t))[-FAV_MAX:]
        self.s["recent"] = [t for t in self.s["recent"] if isinstance(t, str)][-RECENT_N:]
        self.name, self.every, self.cats, self.style, self.opt_at = "", 10, list(CAT_KEYS), "pastel", -1e9
        self.focus, self.favmode, self.fav_i, self.cur, self.shown = None, False, 0, None, 0
        self.layouts, self.trig, self.trig_line = {}, "", None
        m = mono()
        self.shown_at, self.next_at, self.pop_until = m, m, -1e9
        self.hint_from, self.hint_until = m, m + HINT_S
        self.seen = self._typed((0, 0))
        self.last_key, self.typing_since, self.bs_times, self.oops_quiet = None, None, [], -1e9
    def start(self): pass
    def stop(self):
        self._save()
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def _typed(self, old):
        try:
            a, b = self.typed()
            return int(a), int(b)
        except Exception:
            return old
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
        self.name = clean_name(o.get("name", ""))
        ev = o.get("every")
        self.every = int(ev) if isinstance(ev, (int, float)) and int(ev) in EVERY else 10
        self.cats = pick_cats(o.get("categories"))
        self.style = "mono" if o.get("style") == "mono" else "pastel"
        if self.focus not in self.cats:
            self.focus = None
    # ---- choosing lines
    def pool(self, hour):
        """The lines the rotation may show at this hour (the focused kind only, when one is chosen)."""
        cats = [self.focus] if self.focus else self.cats
        when = {""}
        if 5 <= hour < MORNING_END_H:
            when.add("m")
        if 12 <= hour < EVENING_H:
            when.add("a")
        if hour >= EVENING_H or hour < 5:
            when.add("e")
        return [p for p in PHRASES if p[0] in cats and p[2] in when]
    def pick(self, cands):
        """A line that was not among the last RECENT_N shown; if all were, the one shown longest ago."""
        recent, cur = self.s["recent"], self.cur[1] if self.cur else None
        seen = set(recent)
        fresh = [p for p in cands if p[1] not in seen and p[1] != cur]
        if fresh:
            return self.rng.choice(fresh)
        pos = {t: i for i, t in enumerate(recent)}
        others = [p for p in cands if p[1] != cur] or cands
        return min(others, key=lambda p: pos.get(p[1], -1)) if others else None
    def _show(self, p, m, hold, remember=True):
        self.cur, self.shown_at, self.next_at = p, m, m + hold
        if p and remember:
            r = self.s["recent"]
            if p[1] in r:
                r.remove(p[1])
            r.append(p[1])
            del r[:-RECENT_N]
            self.shown += 1
            if self.shown % 6 == 0:
                self._save()
    def advance(self, m):
        if self.favmode:
            favs = self.s["favs"]
            if favs:
                self.fav_i = (self.fav_i + 1) % len(favs)
                self._show(self.fav_line(favs[self.fav_i]), m, self.every, False)
            else:
                self._show(None, m, self.every, False)
            return
        self._show(self.pick(self.pool(self.clock().hour)), m, self.every)
    def fav_line(self, tpl):
        return BY_TEXT.get(tpl) or ("cheer", tpl, "")
    def trigger(self, ctx, m, hour):
        """Show a line that answers what just happened (unless its kind is switched off or favourites are open)."""
        if self.favmode or CTX_CAT[ctx] not in self.cats:
            return False
        cands = [p for p in PHRASES if p[2] == ctx]
        if ctx == "m" and hour >= MORNING_END_H:
            cands = [p for p in cands if "早" not in p[1]] or cands
        self.trig = ctx
        self._show(self.pick(cands), m, max(self.every, CTX_HOLD))
        self.trig_line = self.cur
        return True
    def activity(self, m, now):
        """Read the key counters and turn them into the context lines. Only counts are looked at."""
        tot, bs = self._typed(self.seen)
        dk, dbs = max(0, tot - self.seen[0]), max(0, bs - self.seen[1])
        self.seen = (tot, bs)
        day = now.date().toordinal()
        if dk:
            gap = 1e9 if self.last_key is None else m - self.last_key
            if self.s["last_day"] != day:
                self.s["last_day"] = day
                self._save()
                self.trigger("m", m, now.hour)
            elif gap >= AWAY_S:
                self.trigger("b", m, now.hour)
            if self.typing_since is None or gap >= PAUSE_S:
                self.typing_since = m
            self.last_key = m
        if dbs:
            self.bs_times = (self.bs_times + [m] * min(dbs, OOPS_N))[-OOPS_N * 2:]
        self.bs_times = [t for t in self.bs_times if m - t < OOPS_WINDOW]
        if len(self.bs_times) >= OOPS_N and m >= self.oops_quiet:
            self.bs_times, self.oops_quiet = [], m + OOPS_QUIET
            self.trigger("o", m, now.hour)
        busy = self.last_key is not None and m - self.last_key < PAUSE_S
        if busy and self.typing_since is not None and m - self.typing_since >= REST_S:
            self.typing_since = m                              # the next reminder after another 50 minutes
            self.trigger("r", m, now.hour)
        if (now.hour >= EVENING_H and self.s["evening_day"] != day and self.last_key is not None
                and m - self.last_key < 600):
            self.s["evening_day"] = day
            self._save()
            self.trigger("e", m, now.hour)
    # ---- keys
    def on_key(self, key):
        self._opts()
        m = self.mono()
        favs = self.s["favs"]
        if key == "F9":
            self.advance(m)
        elif key == "F10":
            if self.favmode:
                self.favmode = False
            else:
                order = [None] + self.cats
                self.focus = order[(order.index(self.focus) + 1) % len(order)] if self.focus in order else None
            self.advance(m)
        elif key == "F11" and self.cur:
            tpl = self.cur[1]
            if tpl in favs:
                favs.remove(tpl)
                if self.favmode:
                    self.fav_i -= 1
                    self.advance(m)
            else:
                favs.append(tpl)
                del favs[:-FAV_MAX]
                self.pop_until = m + POP_S
            self._save()
        elif key == "F13":
            self.favmode = not self.favmode
            if self.favmode:
                self.fav_i = len(favs) - 2                     # advance() steps to the newest favourite
            self.advance(m)
        self.hint_from, self.hint_until = m, m + HINT_S
    # ---- the picture
    def _layout(self, text):
        if text not in self.layouts:
            if len(self.layouts) > 200:
                self.layouts.clear()
            self.layouts[text] = layout(self.zh.width, text)
        return self.layouts[text]
    def snapshot(self):
        self._opts()
        m, now = self.mono(), self.clock()
        self.activity(m, now)
        if m >= self.next_at or (self.cur is None and not self.favmode):
            self.advance(m)
        favs = self.s["favs"]
        hint = 0 if m >= self.hint_until else min(3, 1 + int((m - self.hint_from) * 3 / HINT_S))
        base = dict(hearts=len(favs), hint=hint, fav=self.favmode, pop=m < self.pop_until, mono=self.style == "mono")
        if not self.zh.ok():
            return dict(base, mode="nofont")
        try:
            if self.favmode and not self.cur:
                tag, colour = self.zh.raster(FAV_TAG, TAG_PX), CAT_COLOUR["cheer"]
                lines, px, saved, ctx, pos = (self.zh.raster(EMPTY_FAV, 16),), 16, False, "", ""
            else:
                cat, tpl, ctx = self.cur
                px, parts = self._layout(with_name(tpl, self.name))
                lines = tuple(self.zh.raster(p, px) for p in parts)
                word = FAV_TAG if self.favmode else CTX_TAG.get(ctx) or CAT_TAG[cat]
                tag, colour, saved = self.zh.raster(word, TAG_PX), CAT_COLOUR[cat], tpl in favs
                pos = "%d/%d" % (self.fav_i % max(1, len(favs)) + 1, len(favs)) if self.favmode else ""
        except Exception:
            return dict(base, mode="nofont")
        if tag is None or None in lines:
            return dict(base, mode="nofont")
        return dict(base, mode="empty" if self.favmode and not self.cur else "line", tag=tag, lines=lines, px=px,
                    colour=colour, saved=saved, focus=self.focus is not None, pos=pos,
                    stage=1 if m - self.shown_at < FADE_S else 0)

# ---------------------------------------------------------------- drawing
_hearts = {}

def heart(cv, cx, cy, r, color, a=1.0):
    """A filled heart about 2r wide centred on (cx, cy), edges smoothed by 4x4 samples (the mask is kept)."""
    mask = _hearts.get(r)
    if mask is None:
        def inside(px, py):
            x, y = px / r * 1.16, -py / r * 1.16 + 0.12
            return (x * x + y * y - 1) ** 3 - x * x * y ** 3 <= 0
        mask, k = [], int(r * 1.2) + 2
        for dy in range(-k, k + 1):
            for dx in range(-k, k + 1):
                n = sum(inside(dx - 0.375 + sx * 0.25, dy - 0.375 + sy * 0.25) for sx in range(4) for sy in range(4))
                if n:
                    mask.append((dx, dy, n / 16.0))
        _hearts[r] = mask
    for dx, dy, v in mask:
        if X0 <= cx + dx <= X1:
            cv.blend(cx + dx, cy + dy, color, a * v)

def hint_text(stage):
    if stage == 1:
        return "%s NEXT  %s KIND" % (ins_label("F9", INS_KEYS), ins_label("F10", INS_KEYS))
    if stage == 2:
        return "%s SAVE LINE" % ins_label("F11", INS_KEYS)
    return "%s FAVOURITES" % ins_label("F13", INS_KEYS)

def render(s):
    cv = Canvas()
    pink = LABEL2 if s["mono"] else SYS_PINK
    n = str(s["hearts"])
    rsmooth(cv, n, R, 2, 8, LABEL2, 0.15)                     # the heart counter, top right
    heart(cv, R - int(smooth_width(n, 8)) - 7, 6, 4.0 if not s["pop"] else 5.0, pink)
    if s["mode"] == "nofont":
        header(cv, "CHEER", pink)
        csmooth(cv, "CHINESE FONT", 30, 9, LABEL, 0.16)
        csmooth(cv, "NEEDS WINDOWS", 46, 9, LABEL2, 0.15)
        if s["hint"]:
            footer(cv, hint_text(s["hint"]))
        return cv
    acc = LABEL if s["mono"] else s["colour"]
    tag = s["tag"]
    t0, t1 = ink(tag)
    pw = tag[0] + 10
    if s["focus"] or s["fav"]:                                 # a chosen kind (or the favourites): a filled tag
        cv.rrect(L, 1, pw, 13, 6.5, LABEL2 if s["mono"] else (pink if s["fav"] else acc))
        ink_c = (0, 0, 0)
    else:
        cv.rrect(L, 1, pw, 13, 6.5, GRAY5 if s["mono"] else tuple(v // 5 for v in acc))
        ink_c = LABEL2 if s["mono"] else acc
    blit(cv, tag, L + 5, 1 + (13 - (t1 - t0 + 1)) // 2 - t0, ink_c)
    if s["pos"]:
        draw_smooth(cv, s["pos"], L + pw + 4, 4, 7, GRAY1, 0.15)
    lines, px = s["lines"], s["px"]
    bounds = [ink(r) for r in lines]
    top = min(b[0] for b in bounds)
    pitch = int(px * 1.38 + 0.5)
    height = (len(lines) - 1) * pitch + max(b[1] for b in bounds[-1:]) - top + 1
    y = 45 - height // 2 - top + (3 if s["stage"] else 0)
    a = 0.45 if s["stage"] else (0.3 if s["pop"] else 1.0)
    colour = acc if s["mode"] == "line" else LABEL2
    for r in lines:
        blit(cv, r, CX - r[0] // 2, y, colour, a)
        y += pitch
    if s["pop"]:
        heart(cv, CX, 44, 15.0, pink)
        csmooth(cv, "+1", 40, 9, (0, 0, 0), 0.19)
    if s["hint"]:
        footer(cv, hint_text(s["hint"]))
    elif s["mode"] == "empty":
        footer(cv, "%s SAVES A LINE" % ins_label("F11", INS_KEYS), GRAY1)
    elif s.get("saved") and not s["fav"]:
        heart(cv, CX, 80, 2.5, pink)
    return cv

# ---------------------------------------------------------------- previews and checks
# glyphs of the Chinese in the previews (WenQuanYi Zen Hei, anti-aliased), so that they can show Chinese without
# Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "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"
)

def preview_text():
    try:
        return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    except (ValueError, zlib.error):
        return GlyphText({})

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

SAMPLE_NOW = datetime.datetime(2026, 12, 2, 10, 30)

def _app(text="glyphs", now=SAMPLE_NOW, **opts):
    """An app on a fake clock, fake key counters and fixed options. text: "glyphs", a text object, or None."""
    c, wall, keys = FakeClock(), [now], [0, 0]
    o = dict(OPT_DEFAULTS, **opts)
    a = App(clock=lambda: wall[0] + datetime.timedelta(seconds=c.t - 1000.0), mono=c, rng=random.Random(5),
            typed=lambda: tuple(keys), text=preview_text() if text == "glyphs" else text, options=lambda: dict(o),
            persist=False)
    return a, c, wall, keys, o

def type_for(a, c, keys, minutes, per_min=40, bs=0):
    """Simulated typing: a snapshot every minute with some key presses (and Backspaces) in between."""
    for _ in range(minutes):
        keys[0] += per_min; keys[1] += bs; c.t += 60
        a.snapshot()

def previews(text=None):
    text = text or preview_text()
    sample_favs = [p[1] for p in PHRASES[5:16]]
    a, c, _, _, _ = _app(text, name="小美")
    a.s["favs"] = list(sample_favs)
    a._show(BY_TEXT["{name}，你真的很厲害"], c.t, 10)
    c.t += 8
    one = a.snapshot()
    a, c, _, keys, _ = _app(BoxText(), now=datetime.datetime(2026, 12, 2, 14, 0))
    a.s["last_day"] = SAMPLE_NOW.date().toordinal()
    type_for(a, c, keys, 51)
    a.zh, a.layouts = Zh(text), {}                              # typed with stand-in text: only the shown line is drawn
    a.on_key("F10"); a.on_key("F10"); a.on_key("F10"); a.on_key("F10")     # focus on the relax lines
    a._show(BY_TEXT["打了好久了，站起來動一動"], c.t, 20)
    c.t += 1
    two = a.snapshot()
    a, c, _, _, _ = _app(text, style="mono", now=datetime.datetime(2026, 12, 2, 19, 0))
    a.s["favs"] = sample_favs[:2] + ["今天辛苦了"]
    a.on_key("F13")
    c.t += 7
    three = a.snapshot()
    return [("1_praise.png", one), ("2_rest.png", two), ("3_favourites.png", three)]

class BoxText:
    """For the checks: every Chinese character a full box px wide, anything else half of that."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else px // 2 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple(("f" * w) if 3 <= y < px + 3 else "0" * w for y in range(px + 6))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    texts = [p[1] for p in PHRASES]
    check("at least 300 lines", len(PHRASES) >= 300, True)
    check("no line twice", len(set(texts)), len(texts))
    counts = {k: sum(1 for p in PHRASES if p[0] == k) for k in CAT_KEYS}
    check("every kind has plenty", [k for k, n in counts.items() if n < 40], [])
    check("every context has lines", sorted({p[2] for p in PHRASES} - {""}), sorted(CTX_TAG))
    check("short lines", [t for t in texts if len(with_name(t, "")) > 16], [])
    check("only Chinese and its punctuation",
          [t for t in texts if any(ord(ch) < 0x2E80 and ch != "…" for ch in with_name(t, ""))], [])
    check("{name} only at the start or end", [t for t in texts if "{name}" in t and not (
        t.startswith("{name}，") or t.endswith("，{name}"))], [])
    # names
    check("name in", with_name("{name}，你真的很厲害", "小美"), "小美，你真的很厲害")
    check("no name: drop it with its comma", with_name("{name}，你真的很厲害", ""), "你真的很厲害")
    check("no name at the end", with_name("午安，{name}", ""), "午安")
    check("no name in any line", [t for t in texts if "{name}" in with_name(t, "") or with_name(t, "")[:1] in "，、"], [])
    check("names are cleaned", (clean_name("  {阿明}\n "), clean_name("一二三四五六七八九十")), ("阿明", "一二三四五六七八"))
    # categories option
    check("categories: Chinese words", pick_cats(["讚美", "工作/寫程式"]), ["praise", "work"])
    check("categories: English, any case", pick_cats(["relax", "Daily"]), ["relax", "daily"])
    check("categories: nothing known = all", (pick_cats([]), pick_cats("x"), pick_cats(["??"])), (list(CAT_KEYS),) * 3)
    # no repeat within the last 100
    a, c, wall, keys, o = _app(BoxText())
    seen = []
    for _ in range(300):
        a.on_key("F9")
        seen.append(a.cur[1])
    check("no repeat within 100", [i for i in range(len(seen)) if seen[i] in seen[max(0, i - 99):i]], [])
    check("the rotation never shows trigger-only lines", [t for t in seen if BY_TEXT[t][2] in "bro" and BY_TEXT[t][2]], [])
    check("morning lines only in the morning", all(BY_TEXT[t][2] in ("", "m") for t in seen), True)
    o["categories"] = ["放鬆"]; c.t += OPT_S
    a.snapshot()
    few = []
    for _ in range(60):
        a.on_key("F9"); few.append(a.cur)
    check("category filter", {p[0] for p in few}, {"relax"})
    check("a small pool still never repeats the line on screen", [i for i in range(1, 60) if few[i] == few[i - 1]], [])
    o["categories"] = OPT_DEFAULTS["categories"]; c.t += OPT_S
    a.snapshot()
    wall[0] = datetime.datetime(2026, 12, 2, 20, 0) - datetime.timedelta(seconds=c.t - 1000.0)
    check("evening lines join after 18:00", {p[2] for p in a.pool(20)}, {"", "e"})
    check("afternoon pool", {p[2] for p in a.pool(14)}, {"", "a"})
    # focus on a kind (INS+RIGHT)
    a, c, wall, keys, o = _app(BoxText())
    a.snapshot()
    order = []
    for _ in range(7):
        a.on_key("F10"); order.append(a.focus)
    check("INS+> walks the kinds and back to all", order, list(CAT_KEYS) + [None])
    a.on_key("F10"); a.on_key("F10")
    check("focus shows only that kind", {a.cur[0]} | {a.pick(a.pool(10))[0] for _ in range(20)}, {"praise"})
    o["categories"] = ["鼓勵"]; c.t += OPT_S
    a.snapshot()
    check("a focus that is switched off is dropped", a.focus, None)
    # favourites
    a, c, wall, keys, o = _app(BoxText())
    a.snapshot()
    first = a.cur[1]
    a.on_key("F11")
    v = a.snapshot()
    check("INS+ENTER saves, the heart pops", (a.s["favs"], v["hearts"], v["pop"], v["saved"]), ([first], 1, True, True))
    c.t += POP_S
    check("the pop is short", a.snapshot()["pop"], False)
    a.on_key("F9"); second = a.cur[1]; a.on_key("F11")
    a.on_key("F11")
    check("pressing again removes it", a.s["favs"], [first])
    a.on_key("F11")
    a.on_key("F13")
    v = a.snapshot()
    check("INS+< opens the favourites, newest first", (a.favmode, a.cur[1], v["pos"]), (True, second, "2/2"))
    a.on_key("F9")
    check("INS walks the favourites", (a.cur[1], a.snapshot()["pos"]), (first, "1/2"))
    c.t += 11
    check("favourites rotate by themselves", a.snapshot()["pos"], "2/2")
    a.on_key("F11")
    check("removing one in the favourites", (a.s["favs"], a.snapshot()["hearts"]), ([first], 1))
    a.on_key("F11"); c.t += 1
    v = a.snapshot()
    check("empty favourites", (v["mode"], a.cur, v["hearts"]), ("empty", None, 0))
    a.on_key("F11")
    check("nothing to save there", a.s["favs"], [])
    a.on_key("F13")
    check("INS+< again: back to the lines", (a.favmode, a.cur is not None), (False, True))
    a.on_key("F13"); a.on_key("F10")
    check("INS+> leaves the favourites", (a.favmode, a.focus), (False, None))
    # context: the first keys of the day, typing a long time, Backspaces, the evening, coming back
    a, c, wall, keys, o = _app(BoxText(), now=datetime.datetime(2026, 12, 2, 8, 0))
    a.snapshot()
    check("no keys, no trigger", a.trig, "")
    keys[0] += 3; c.t += 1
    v = a.snapshot()
    check("first keys of the day: good morning", (a.trig, a.cur[2], a.s["last_day"]),
          ("m", "m", datetime.date(2026, 12, 2).toordinal()))
    check("the tag says so", v["tag"][0], 2 * TAG_PX)
    a.trig = ""
    type_for(a, c, keys, 30)
    check("the morning line is once a day", a.trig, "")
    type_for(a, c, keys, 21)
    check("50 minutes of typing: rest", (a.trig, a.trig_line[2]), ("r", "r"))
    a.trig = ""
    type_for(a, c, keys, 40)
    check("not again right away", a.trig, "")
    c.t += 6 * 60
    type_for(a, c, keys, 45)
    check("a 5-minute pause starts the count again", a.trig, "")
    keys[1] += 5; c.t += 10; a.snapshot()
    keys[1] += 8; c.t += 10; a.snapshot()
    check("a burst of Backspaces: comfort", (a.trig, a.cur[2]), ("o", "o"))
    a.trig = ""
    keys[1] += 13; c.t += 10; a.snapshot()
    check("then quiet for a while", a.trig, "")
    keys[1] += 3; c.t += 30; a.snapshot()
    keys[1] += 3; c.t += 60; a.snapshot()
    check("slow Backspaces are fine", a.trig, "")
    c.t += AWAY_S
    a.snapshot()
    check("away: nothing yet", a.trig, "")
    keys[0] += 1; c.t += 1
    a.snapshot()
    check("back after a long pause: welcome back", (a.trig, a.cur[2]), ("b", "b"))
    a.trig = ""
    wall[0] = datetime.datetime(2026, 12, 2, 18, 5) - datetime.timedelta(seconds=c.t - 1000.0)
    keys[0] += 1; c.t += 1
    a.snapshot()
    check("after 18:00: well done today", (a.trig, a.cur[2]), ("e", "e"))
    a.trig = ""
    keys[0] += 1; c.t += 60; a.snapshot()
    check("the evening line is once a day", a.trig, "")
    wall[0] = datetime.datetime(2026, 12, 3, 13, 0) - datetime.timedelta(seconds=c.t - 1000.0)
    keys[0] += 1; c.t += 1
    a.snapshot()
    check("next day after 11:00: a hello without 早", (a.trig, "早" in a.cur[1]), ("m", False))
    o["categories"] = ["工作"]; c.t += OPT_S
    a.trig = ""
    wall[0] = datetime.datetime(2026, 12, 4, 9, 0) - datetime.timedelta(seconds=c.t - 1000.0)
    keys[0] += 1; c.t += 1
    a.snapshot()
    check("no greeting when greetings are switched off", (a.trig, a.s["last_day"]),
          ("", datetime.date(2026, 12, 4).toordinal()))
    check("counters going backwards are survived", (keys.__setitem__(0, 0), a.snapshot()["mode"])[1], "line")
    def boom():
        raise OSError("hook gone")
    b = App(clock=lambda: SAMPLE_NOW, mono=FakeClock(), typed=boom, text=BoxText(), options=boom, persist=False)
    check("failing counters and options are survived", (b.snapshot()["mode"], b.every, b.cats), ("line", 10, list(CAT_KEYS)))
    watch_key(0x41); watch_key(0x08); watch_key(0x78)
    check("the hook counts presses and Backspaces, not F keys", TYPED, [2, 1])
    # options
    a, c, wall, keys, o = _app(BoxText(), every=30, style="mono", name="  小明 ")
    a.snapshot()
    check("options read", (a.every, a.style, a.name), (30, "mono", "小明"))
    o.update(every=7, style="neon", name=12345678901)
    c.t += OPT_S; a.snapshot()
    check("bad options fall back", (a.every, a.style, a.name), (10, "pastel", "12345678"))
    t0 = c.t
    a.on_key("F9"); first = a.cur
    c.t += 9; a.snapshot()
    check("same line before the interval", a.cur, first)
    c.t += 1; a.snapshot()
    check("next line after it", a.cur != first, True)
    check("a fresh line fades in", (a.snapshot()["stage"], (c.__setattr__("t", c.t + FADE_S), a.snapshot()["stage"])[1]),
          (1, 0))
    # layout
    box = BoxText()
    check("short lines big, one line", layout(box.width, "你真的很厲害"), (18, ["你真的很厲害"]))
    check("a name splits at its comma", layout(box.width, "小美，你真的很厲害"), (18, ["小美，", "你真的很厲害"]))
    check("two big lines at the comma", layout(box.width, "慢慢來，比較快"), (22, ["慢慢來，", "比較快"]))
    px, ln = layout(box.width, "註解寫得好，未來的你會感謝")
    check("long line: two even lines", (len(ln), all(box.width(x, px) <= TEXT_W for x in ln)), (2, True))
    bad = []
    for t in texts:
        for nm in ("", "一二三四五六七八"):
            px, ln = layout(box.width, with_name(t, nm))
            if len(ln) > 3 or any(box.width(x, px) > TEXT_W for x in ln) or "".join(ln).replace(" ", "") != \
                    with_name(t, nm).replace(" ", "") or (len(ln) == 3 and not nm):
                bad.append(t)
    check("every line fits at most two lines (three with a long name)", bad, [])
    check("no line starts with punctuation", [t for t in texts if any(x[:1] in PUNCT for x in layout(box.width, t)[1])], [])
    check("hint fits", [smooth_width(hint_text(k), 7) <= R - L + 1 for k in (1, 2, 3)], [True] * 3)
    check("INS chords", ins_table(KEYS, INS_KEYS), {"INS": "F9", "INS+RIGHT": "F10", "INS+ENTER": "F11", "INS+LEFT": "F13",
                                                    "INS+1": "F9", "INS+2": "F10", "INS+3": "F11", "INS+ESC": "QUIT"})
    check("hint labels", (ins_label("F13", INS_KEYS), ins_label("F11", INS_KEYS)), ("INS+<", "INS+ENTER"))
    # no Chinese font
    n, cn, *_ = _app(None)
    n.zh.ready = True
    v = n.snapshot()
    check("without a Chinese font", v["mode"], "nofont")
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    class Broken:
        def width(self, s, px): raise OSError("gdi")
        def raster(self, s, px): raise OSError("gdi")
    e, ce, *_ = _app(Broken())
    check("a failing GDI is survived", (e.snapshot()["mode"], e.snapshot()["mode"]), ("nofont", "nofont"))
    g = preview_text()
    previews(g)
    check("the glyph table covers the previews", sorted(g.missing), [])
    # everything renders inside the safe area
    snaps = [p for _, p in previews()] + [v, e.snapshot()]
    for style in ("pastel", "mono"):
        f, cf, wf, kf, of = _app(BoxText(), style=style, name="一二三四五六七八")
        f.s["favs"] = [PHRASES[0][1]]
        for i in range(0, len(PHRASES), 7):
            f._show(PHRASES[i], cf.t, 10)
            snaps.append(f.snapshot())
        f.on_key("F11"); f.on_key("F11"); snaps.append(f.snapshot())
        f.on_key("F13"); snaps.append(f.snapshot())
        f.on_key("F11"); cf.t += 1; snaps.append(f.snapshot())
        f.on_key("F10"); f.on_key("F10"); snaps.append(f.snapshot())
    for sn in snaps:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area: %s" % sn.get("mode"), False, True)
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
    print("praise sim:", "ok" if ok else "FAILED")
    return ok
