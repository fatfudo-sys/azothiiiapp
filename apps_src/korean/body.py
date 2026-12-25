"""ROG AZOTH II Korean Flashcards (韓文字卡).

Hangul flashcards for Chinese speakers: the letters, simple syllables, everyday words and phrases, each block on
its own tile with the sound written under it (Revised Romanization) and the meaning in Traditional Chinese. A
"parts" page takes a syllable apart into its letters. Spaced repetition with five Leitner boxes (1, 2, 4, 8, 16
days); a patchwork cloth shows how far you are. The hangul is drawn by the app itself from the letters' strokes.
Keys (only these are swallowed, normal typing is untouched):
  INS show the answer / next   INS+RIGHT knew it   INS+LEFT not yet
  INS+UP, INS+DOWN next view (card, parts, patchwork)   INS+ESC quit   (spares: F13 F14 F15 F16)
Everything is built in, nothing is fetched. Keeps azoth_korean_save.json.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, datetime
# uses: viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15", 0x7F: "F16"}
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F14", "INS+LEFT": "F15", "INS+UP": "F16", "INS+DOWN": "F16",
            "INS+ENTER": None, "INS+BACKSPACE": None, "INS+1": None, "INS+2": None, "INS+3": None}
OPT_DEFAULTS = {"deck": "letters", "direction": "ko2zh", "per_day": 5}
DECKS = ("letters", "syllables", "words", "phrases", "all")
DECK_NAME = {"letters": "LETTERS", "syllables": "SYLLABLES", "words": "WORDS", "phrases": "PHRASES", "all": "ALL"}
DIRECTIONS = ("ko2zh", "zh2ko")
PER_DAY = (5, 10, 20)
VIEWS = ("card", "parts", "cloth")
INTERVALS = (1, 2, 4, 8, 16)
HINT_S, IDLE_S, KEEP_DAYS = 6, 180, 400

# ---------------------------------------------------------------- hangul: letters, syllables, romanisation
LEADS = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
VOWELS = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
TAILS = ("",) + tuple("ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ")
LEAD_ROM = "g kk n d tt r m b pp s ss - j jj ch k t p h".split()
VOWEL_ROM = "a ae ya yae eo e yeo ye o wa wae oe yo u wo we wi yu eu ui i".split()
TAIL_ROM = "- k k k n n n t l k m l l l p l m p p t t ng t t k t p t".split()
CLUSTERS = {"ㄲ": "ㄱㄱ", "ㄸ": "ㄷㄷ", "ㅃ": "ㅂㅂ", "ㅆ": "ㅅㅅ", "ㅉ": "ㅈㅈ", "ㄳ": "ㄱㅅ",
            "ㄵ": "ㄴㅈ", "ㄶ": "ㄴㅎ",
            "ㄺ": "ㄹㄱ", "ㄻ": "ㄹㅁ", "ㄼ": "ㄹㅂ", "ㄽ": "ㄹㅅ",
            "ㄾ": "ㄹㅌ", "ㄿ": "ㄹㅍ", "ㅀ": "ㄹㅎ", "ㅄ": "ㅂㅅ"}

def split(ch):
    """A precomposed syllable -> (initial, vowel, final or "")."""
    n = ord(ch) - 0xAC00
    if not 0 <= n < 11172:
        raise ValueError("not a syllable")
    return LEADS[n // 588], VOWELS[n % 588 // 28], TAILS[n % 28]

def join_syllable(lead, vowel, tail=""):
    return chr(0xAC00 + LEADS.index(lead) * 588 + VOWELS.index(vowel) * 28 + TAILS.index(tail))

def romanize(word):
    """Revised Romanization, one string per syllable, with the sound changes it writes down: linking, nasals,
    double L, aspiration with a final h, and d/t before i. Tensed sounds are not written (that is the standard)."""
    parts = [split(c) for c in word]
    lead = ["" if p[0] == "ㅇ" else LEAD_ROM[LEADS.index(p[0])] for p in parts]
    tail = ["" if not p[2] else TAIL_ROM[TAILS.index(p[2])] for p in parts]
    for i in range(len(parts) - 1):
        t, nl, nv = parts[i][2], parts[i + 1][0], parts[i + 1][1]
        if not t:
            continue
        if nl == "ㅇ":
            if t == "ㅇ":
                continue
            move = CLUSTERS.get(t, t) if t not in ("ㄲ", "ㅆ") else t
            stay = ""
            if len(move) == 2:
                stay, move = TAIL_ROM[TAILS.index(move[0])], move[1]
            if move == "ㅎ":                                    # h falls silent; what is before it links on
                move, stay = (stay and {"n": "ㄴ", "l": "ㄹ"}[stay]), ""
            if move:
                sound = LEAD_ROM[LEADS.index(move)]
                if nv == "ㅣ" and move in "ㄷㅌ":
                    sound = "j" if move == "ㄷ" else "ch"
                lead[i + 1] = sound
            tail[i] = stay
        elif t in ("ㅎ", "ㄶ", "ㅀ") and nl in "ㄱㄷㅈ":
            tail[i] = {"ㅎ": "", "ㄶ": "n", "ㅀ": "l"}[t]
            lead[i + 1] = {"ㄱ": "k", "ㄷ": "t", "ㅈ": "ch"}[nl]
        elif nl in "ㄴㅁ" and tail[i] in ("k", "t", "p"):
            tail[i] = {"k": "ng", "t": "n", "p": "m"}[tail[i]]
        elif nl == "ㄹ":
            if tail[i] in ("n", "l"):
                tail[i], lead[i + 1] = "l", "l"
            else:
                tail[i] = {"k": "ng", "p": "m"}.get(tail[i], tail[i])
                lead[i + 1] = "n"
        if nl == "ㄴ" and tail[i] == "l":
            lead[i + 1] = "l"
    return [lead[i] + VOWEL_ROM[VOWELS.index(p[1])] + tail[i] for i, p in enumerate(parts)]

# ---------------------------------------------------------------- the strokes of the letters (unit boxes, y down)
def _ellipse(cx, cy, rx, ry, n=18):
    return [(cx + rx * math.cos(i * 2 * math.pi / n), cy + ry * math.sin(i * 2 * math.pi / n)) for i in range(n + 1)]

_J = [[(0.08, 0.1), (0.92, 0.1)], [(0.5, 0.1), (0.45, 0.45), (0.05, 0.95)], [(0.47, 0.45), (0.95, 0.95)]]
CONSONANTS = {
    "ㄱ": [[(0.05, 0.1), (0.92, 0.1), (0.92, 0.95)]],
    "ㄴ": [[(0.1, 0.05), (0.1, 0.9), (0.95, 0.9)]],
    "ㄷ": [[(0.92, 0.08), (0.1, 0.08), (0.1, 0.92), (0.95, 0.92)]],
    "ㄹ": [[(0.08, 0.04), (0.9, 0.04), (0.9, 0.5), (0.1, 0.5), (0.1, 0.96), (0.95, 0.96)]],
    "ㅁ": [[(0.1, 0.08), (0.9, 0.08), (0.9, 0.92), (0.1, 0.92), (0.1, 0.08)]],
    "ㅂ": [[(0.1, 0.02), (0.1, 0.95), (0.9, 0.95), (0.9, 0.02)], [(0.1, 0.5), (0.9, 0.5)]],
    "ㅅ": [[(0.5, 0.06), (0.46, 0.4), (0.04, 0.95)], [(0.48, 0.4), (0.96, 0.95)]],
    "ㅇ": [_ellipse(0.5, 0.5, 0.42, 0.46)],
    "ㅈ": _J,
    "ㅊ": [[(0.34, -0.04), (0.66, -0.04)]] + [[(x, 0.16 + y * 0.84) for x, y in s] for s in _J],
    "ㅋ": [[(0.05, 0.1), (0.92, 0.1), (0.92, 0.95)], [(0.08, 0.52), (0.92, 0.52)]],
    "ㅌ": [[(0.92, 0.08), (0.1, 0.08), (0.1, 0.92), (0.95, 0.92)], [(0.1, 0.5), (0.9, 0.5)]],
    "ㅍ": [[(0.05, 0.1), (0.95, 0.1)], [(0.02, 0.92), (0.98, 0.92)], [(0.32, 0.1), (0.32, 0.92)], [(0.68, 0.1), (0.68, 0.92)]],
    "ㅎ": [[(0.34, -0.02), (0.66, -0.02)], [(0.08, 0.25), (0.92, 0.25)], _ellipse(0.5, 0.72, 0.3, 0.27)],
}
SLANT = {"ㄱ": [[(0.05, 0.1), (0.9, 0.1), (0.86, 0.45), (0.3, 0.98)]],         # the G of 가: the leg sweeps left
         "ㅋ": [[(0.05, 0.1), (0.9, 0.1), (0.86, 0.45), (0.3, 0.98)], [(0.08, 0.52), (0.82, 0.46)]]}

def _upright(x, ticks=(), side=1, y0=0.0):
    out = [[(x, y0), (x, 1.0)]]
    for y in ticks:
        out.append([(x, y), (x + 0.55 * side, y)])
    return out

TALL = {"ㅣ": _upright(0.5), "ㅏ": _upright(0.35, (0.5,)), "ㅑ": _upright(0.35, (0.35, 0.65)),
        "ㅓ": _upright(0.72, (0.5,), -1), "ㅕ": _upright(0.72, (0.35, 0.65), -1),
        "ㅐ": _upright(0.2) + _upright(0.82) + [[(0.2, 0.5), (0.82, 0.5)]],
        "ㅒ": _upright(0.2) + _upright(0.82) + [[(0.2, 0.35), (0.82, 0.35)], [(0.2, 0.65), (0.82, 0.65)]],
        "ㅔ": _upright(0.56) + _upright(0.98) + [[(0.04, 0.5), (0.56, 0.5)]],
        "ㅖ": _upright(0.56) + _upright(0.98) + [[(0.04, 0.35), (0.56, 0.35)], [(0.04, 0.65), (0.56, 0.65)]]}

def _flat(y, ticks=(), to=0.0):
    return [[(0.0, y), (1.0, y)]] + [[(x, y), (x, to)] for x in ticks]

FLAT = {"ㅡ": _flat(0.55), "ㅗ": _flat(0.85, (0.5,), 0.12), "ㅛ": _flat(0.85, (0.3, 0.7), 0.12),
        "ㅜ": _flat(0.2, (0.5,), 0.98), "ㅠ": _flat(0.2, (0.3, 0.7), 0.98)}
MIXED = {"ㅘ": ("ㅗ", "ㅏ"), "ㅙ": ("ㅗ", "ㅐ"), "ㅚ": ("ㅗ", "ㅣ"), "ㅝ": ("ㅜ", "ㅓ"), "ㅞ": ("ㅜ", "ㅔ"),
         "ㅟ": ("ㅜ", "ㅣ"), "ㅢ": ("ㅡ", "ㅣ")}

def _into(box, strokes):
    x0, y0, x1, y1 = box
    return [[(x0 + x * (x1 - x0), y0 + y * (y1 - y0)) for x, y in s] for s in strokes]

def consonant(ch, box, slant=False):
    """The strokes of one consonant, a double or a final pair, inside a box."""
    pair = CLUSTERS.get(ch)
    if pair:
        x0, y0, x1, y1 = box
        gap = (x1 - x0) * 0.1
        mid = (x0 + x1) / 2.0
        return (consonant(pair[0], (x0, y0, mid - gap / 2, y1), slant)
                + consonant(pair[1], (mid + gap / 2, y0, x1, y1), slant))
    return _into(box, (SLANT if slant and ch in SLANT else CONSONANTS)[ch])

def strokes(ch):
    """All strokes of a syllable block or a single letter, in the unit square."""
    if ch in CONSONANTS or ch in CLUSTERS:
        return consonant(ch, (0.08, 0.1, 0.92, 0.9))
    if ch in TALL:
        return _into((0.28, 0.02, 0.72, 0.98), TALL[ch])
    if ch in FLAT:
        return _into((0.04, 0.12, 0.96, 0.88), FLAT[ch])
    if ch in MIXED:
        h, v = MIXED[ch]
        return _into((0.04, 0.34, 0.66, 0.86), FLAT[h]) + _into((0.68, 0.02, 0.98, 0.98), TALL[v])
    lead, vowel, tail = split(ch)
    if vowel in TALL:
        out = consonant(lead, (0.02, 0.04, 0.54, 0.5) if tail else (0.02, 0.14, 0.55, 0.86), not tail)
        out += _into((0.62, 0.0, 1.0, 0.56) if tail else (0.62, 0.0, 1.0, 1.0), TALL[vowel])
        low = (0.14, 0.66, 0.92, 1.0)
    elif vowel in FLAT:
        out = consonant(lead, (0.22, 0.0, 0.78, 0.29) if tail else (0.18, 0.04, 0.82, 0.48))
        out += _into((0.0, 0.39, 1.0, 0.62) if tail else (0.0, 0.56, 1.0, 0.98), FLAT[vowel])
        low = (0.18, 0.73, 0.84, 1.0)
    else:
        h, v = MIXED[vowel]
        out = consonant(lead, (0.02, 0.02, 0.52, 0.3) if tail else (0.02, 0.06, 0.52, 0.46))
        out += _into((0.0, 0.39, 0.66, 0.63) if tail else (0.0, 0.54, 0.66, 0.94), FLAT[h])
        right = _into((0.7, 0.0, 1.0, 0.63) if tail else (0.7, 0.0, 1.0, 1.0), TALL[v])
        if v in ("ㅓ", "ㅔ"):                                   # its tick sits under the bar of the u
            right = [[(x, y + 0.17 * (0.63 if tail else 1.0)) if abs(a[1] - b[1]) < 0.01 else (x, y) for x, y in s]
                     for s in right for a, b in ((s[0], s[-1]),)]
        out += right
        low = (0.14, 0.73, 0.92, 1.0)
    if tail:
        out += consonant(tail, low)
    return out

def draw_hangul(cv, ch, x, y, size, color, weight=None):
    """One block or letter in a square of `size` pixels, drawn from its strokes."""
    t = weight or max(1.25, size * 0.078)
    for s in strokes(ch):
        cv.polyline([(x + px * size, y + py * size) for px, py in s], t, color)

# ---------------------------------------------------------------- the cards
LETTER_TEXT = """ㄱ g/k giyeok 기역|ㄲ kk ssanggiyeok 쌍기역|ㄴ n nieun 니은|ㄷ d/t digeut 디귿
ㄸ tt ssangdigeut 쌍디귿
ㄹ r/l rieul 리을|ㅁ m mieum 미음|ㅂ b/p bieup 비읍
ㅃ pp ssangbieup 쌍비읍|ㅅ s siot 시옷|ㅆ ss ssangsiot 쌍시옷
ㅇ -/ng ieung 이응|ㅈ j jieut 지읒|ㅉ jj ssangjieut 쌍지읒|ㅊ ch chieut 치읓|ㅋ k kieuk 키읔|ㅌ t tieut 티읕
ㅍ p pieup 피읖|ㅎ h hieut 히읗"""

WORD_TEXT = """물|mul|水|water
불|bul|火|fire
산|san|山|mountain
강|gang|河、江|river
하늘|haneul|天空|sky
바다|bada|海|sea
해|hae|太陽|sun
달|dal|月亮|moon
별|byeol|星星|star
구름|gureum|雲|cloud
비|bi|雨|rain
눈|nun|雪、眼睛|snow, eye
바람|baram|風|wind
꽃|kkot|花|flower
나무|namu|樹|tree
숲|sup|森林|forest
돌|dol|石頭|stone
개|gae|狗|dog
고양이|goyangi|貓|cat
새|sae|鳥|bird
말|mal|馬、話語|horse, words
소|so|牛|cow
돼지|dwaeji|豬|pig
토끼|tokki|兔子|rabbit
호랑이|horangi|老虎|tiger
곰|gom|熊|bear
물고기|mulgogi|魚|fish
밥|bap|飯|rice, meal
김치|gimchi|泡菜|kimchi
빵|ppang|麵包|bread
우유|uyu|牛奶|milk
차|cha|茶、車|tea, car
커피|keopi|咖啡|coffee
사과|sagwa|蘋果|apple
바나나|banana|香蕉|banana
딸기|ttalgi|草莓|strawberry
포도|podo|葡萄|grape
수박|subak|西瓜|watermelon
고기|gogi|肉|meat
계란|gyeran|雞蛋|egg
국|guk|湯|soup
라면|ramyeon|泡麵|ramen
비빔밥|bibimbap|拌飯|bibimbap
떡|tteok|年糕|rice cake
과자|gwaja|餅乾、零食|snack
설탕|seoltang|砂糖|sugar
소금|sogeum|鹽|salt
사람|saram|人|person
친구|chingu|朋友|friend
가족|gajok|家人|family
엄마|eomma|媽媽|mom
아빠|appa|爸爸|dad
아이|ai|小孩|child
선생님|seonsaengnim|老師|teacher
학생|haksaeng|學生|student
의사|uisa|醫生|doctor
이름|ireum|名字|name
남자|namja|男生|man
여자|yeoja|女生|woman
동생|dongsaeng|弟弟、妹妹|younger sibling
머리|meori|頭|head
손|son|手|hand
발|bal|腳|foot
입|ip|嘴巴|mouth
코|ko|鼻子|nose
귀|gwi|耳朵|ear
마음|maeum|心|heart, mind
집|jip|家|home
학교|hakgyo|學校|school
회사|hoesa|公司|company
병원|byeongwon|醫院|hospital
식당|sikdang|餐廳|restaurant
시장|sijang|市場|market
은행|eunhaeng|銀行|bank
공원|gongwon|公園|park
도서관|doseogwan|圖書館|library
화장실|hwajangsil|洗手間|restroom
공항|gonghang|機場|airport
역|yeok|車站|station
길|gil|道路|road
방|bang|房間|room
책|chaek|書|book
연필|yeonpil|鉛筆|pencil
의자|uija|椅子|chair
책상|chaeksang|書桌|desk
문|mun|門|door
창문|changmun|窗戶|window
시계|sigye|時鐘、手錶|clock, watch
전화|jeonhwa|電話|phone
컴퓨터|keompyuteo|電腦|computer
가방|gabang|包包|bag
신발|sinbal|鞋子|shoes
옷|ot|衣服|clothes
돈|don|錢|money
우산|usan|雨傘|umbrella
버스|beoseu|公車|bus
지하철|jihacheol|地鐵|subway
택시|taeksi|計程車|taxi
자전거|jajeongeo|腳踏車|bicycle
비행기|bihaenggi|飛機|airplane
지도|jido|地圖|map
오늘|oneul|今天|today
내일|naeil|明天|tomorrow
어제|eoje|昨天|yesterday
아침|achim|早上、早餐|morning
점심|jeomsim|中午、午餐|noon, lunch
저녁|jeonyeok|晚上、晚餐|evening
밤|bam|夜晚、栗子|night, chestnut
시간|sigan|時間|time
지금|jigeum|現在|now
주말|jumal|週末|weekend
봄|bom|春天|spring
여름|yeoreum|夏天|summer
가을|gaeul|秋天|autumn
겨울|gyeoul|冬天|winter
생일|saengil|生日|birthday
하나|hana|一|one
둘|dul|二|two
셋|set|三|three
넷|net|四|four
다섯|daseot|五|five
여섯|yeoseot|六|six
일곱|ilgop|七|seven
여덟|yeodeol|八|eight
아홉|ahop|九|nine
열|yeol|十|ten
좋다|jota|好|good
크다|keuda|大|big
작다|jakda|小|small
많다|manta|多|many
적다|jeokda|少|few
덥다|deopda|熱|hot
춥다|chupda|冷|cold
예쁘다|yeppeuda|漂亮|pretty
맛있다|masitda|好吃|tasty
가다|gada|去|go
오다|oda|來|come
먹다|meokda|吃|eat
마시다|masida|喝|drink
보다|boda|看|see
듣다|deutda|聽|listen
읽다|ikda|讀|read
쓰다|sseuda|寫|write
자다|jada|睡覺|sleep
일하다|ilhada|工作|work
배우다|baeuda|學習|learn
말하다|malhada|說話|speak
웃다|utda|笑|laugh
울다|ulda|哭|cry
놀다|nolda|玩|play
앉다|anda|坐|sit
살다|salda|居住|live
알다|alda|知道|know
있다|itda|有、在|there is
없다|eopda|沒有|there is not
빨강|ppalgang|紅色|red
파랑|parang|藍色|blue
노랑|norang|黃色|yellow
초록|chorok|綠色|green
하양|hayang|白色|white
검정|geomjeong|黑色|black"""

PHRASE_TEXT = """안녕|annyeong|嗨（平語）|hi
안녕하세요|annyeonghaseyo|您好|hello
감사합니다|gamsahamnida|謝謝您|thank you
고마워|gomawo|謝啦（平語）|thanks
미안해|mianhae|抱歉（平語）|sorry
죄송합니다|joesonghamnida|非常抱歉|I am sorry
괜찮아요|gwaenchanayo|沒關係|it is okay
네|ne|是、好的|yes
아니요|aniyo|不是|no
주세요|juseyo|請給我|please give me
얼마예요|eolmayeyo|多少錢？|how much?
어디예요|eodiyeyo|在哪裡？|where is it?
맛있어요|masisseoyo|很好吃|delicious
좋아요|joayo|很好、喜歡|good, I like it
싫어요|sireoyo|不要、不喜歡|I do not like it
몰라요|mollayo|不知道|I do not know
알겠습니다|algetseumnida|了解了|understood
반가워요|bangawoyo|很高興認識你|nice to meet you
사랑해|saranghae|我愛你|love you
파이팅|paiting|加油！|you can do it
천천히|cheoncheonhi|慢慢地|slowly
다시|dasi|再一次|again
정말|jeongmal|真的|really
같이|gachi|一起|together
한국어|hangugeo|韓語|Korean
한국말|hangungmal|韓國話|spoken Korean
설날|seollal|農曆新年|lunar new year"""

def build_cards():
    """{id: card}, and {deck: [ids]} in the order they are taught."""
    cards, pools = {}, {d: [] for d in DECKS}
    def add(deck, cid, **c):
        cards[cid] = dict(c, deck=deck)
        pools[deck].append(cid)
        pools["all"].append(cid)
    for entry in LETTER_TEXT.replace("\n", "|").split("|"):
        ko, sound, name_rom, name = entry.split()
        add("letters", "l" + ko, ko=ko, rom=sound, name=name, name_rom=name_rom, zh="", en="")
    for i, v in enumerate(VOWELS):
        add("letters", "l" + v, ko=v, rom=VOWEL_ROM[i], name=join_syllable("ㅇ", v), name_rom=VOWEL_ROM[i], zh="", en="")
    for v in "ㅏㅓㅗㅜㅡㅣ":
        for lead in "ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ":
            ko = join_syllable(lead, v)
            add("syllables", "s" + ko, ko=ko, rom=romanize(ko)[0], name="", name_rom="", zh="", en="")
    for deck, text in (("words", WORD_TEXT), ("phrases", PHRASE_TEXT)):
        for line in text.split("\n"):
            ko, rom, zh, en = line.split("|")
            add(deck, deck[0] + ko, ko=ko, rom=rom, name="", name_rom="", zh=zh, en=en)
    return cards, pools

CARDS, POOLS = build_cards()

def iso(day):
    return datetime.date.fromordinal(day).isoformat()

def grade(card, knew, today):
    """[box, due day] after an answer: a known card moves up a box, another one goes back to today."""
    box = card[0]
    if knew:
        box = min(len(INTERVALS), box + 1)
        return [box, today + INTERVALS[box - 1]]
    return [0, today]

def clean(d):
    """A saved history with every value of the right kind."""
    d = d if isinstance(d, dict) else {}
    cards = {k: [v[0], v[1]] for k, v in (d.get("cards") or {}).items()
             if k in CARDS and isinstance(v, list) and len(v) == 2 and all(type(x) is int for x in v)
             and 0 <= v[0] <= len(INTERVALS) and 0 < v[1] < 3_000_000} if isinstance(d.get("cards"), dict) else {}
    def texts(k):
        return [x for x in d.get(k) if isinstance(x, str)][-KEEP_DAYS:] if isinstance(d.get(k), list) else []
    return dict(cards=cards, active=texts("active"), new=[k for k in texts("new") if k in CARDS],
                day=d.get("day") if isinstance(d.get("day"), str) else "",
                pick=d.get("pick") if isinstance(d.get("pick"), str) else "",
                done=d.get("done") if type(d.get("done")) is int else 0)

def utf16_len(s):
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI and read back as rows of coverage digits 0-f (as in Next Meeting); one font per pixel size."""
    WB, HB = 200, 28
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")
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
        self.g = gdi32
        self.dc = gdi32.CreateCompatibleDC(None)
        bmi = BMI(ctypes.sizeof(BMI), self.WB, -self.HB, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        if not bmp or not self.bits.value:
            raise OSError("CreateDIBSection failed")
        gdi32.SelectObject(self.dc, bmp)
        self.fonts = {}
        gdi32.SetBkMode(self.dc, 1)
        gdi32.SetTextColor(self.dc, 0xFFFFFF)
        self.buf = (ctypes.c_ubyte * (self.WB * self.HB * 4)).from_address(self.bits.value)
    def raster(self, s, px):
        if px not in self.fonts:                               # DEFAULT_CHARSET (1), ANTIALIASED_QUALITY (4)
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, "Microsoft JhengHei")
        self.g.SelectObject(self.dc, self.fonts[px])
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()
        b = bytes(self.buf)
        return tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows: the English meaning instead
        return None

class GlyphText:
    """Glyphs made in advance for the previews and the store animation: {px: {char: rows of coverage digits}}."""
    def __init__(self, table):
        self.t = table
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        chars = [g[c] for c in s]                               # KeyError: not in the table, the English is shown
        return tuple("".join(rows[y] for rows in chars) for y in range(len(chars[0])))

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, persist=True, today=datetime.date.today, mono=time.monotonic, options=None, text=None, saved=None):
        self.persist, self.today, self.mono = persist, today, mono
        self.options = options or ((lambda: load_options(OPT_DEFAULTS)) if persist else (lambda: dict(OPT_DEFAULTS)))
        raw = saved if saved is not None else load_settings({"cards": {}, "active": [], "new": [], "day": "", "pick": "",
                                                              "done": 0}) if persist else {}
        self.d = clean(json.loads(json.dumps(raw)))
        self.text, self.text_tried, self.rasters = text, text is not None, {}
        self.view, self.shown, self.queue, self.part, self.built = "card", False, [], 0, False
        self.opt, self.opt_at = dict(OPT_DEFAULTS), -1e9
        m = mono()
        self.key_at, self.hint_until, self.note, self.note_until = m, m + HINT_S, "", 0.0
        self._opts()
        self._day()
    def start(self): pass
    def stop(self):
        self._save()
    def _save(self):
        if self.persist:
            save_settings(self.d)
    def _opts(self):
        m = self.mono()
        if m < self.opt_at:
            return
        self.opt_at = m + 5
        o = self.options()
        n = o.get("per_day")
        self.opt = dict(deck=o.get("deck") if o.get("deck") in DECKS else "letters",
                        direction=o.get("direction") if o.get("direction") in DIRECTIONS else "ko2zh",
                        per_day=int(n) if type(n) in (int, float) and n in PER_DAY else 5)
    def _day(self):
        """Today's ordinal; a new day or another deck picks today's new cards and builds the queue."""
        t = self.today().toordinal()
        d, deck, n = self.d, self.opt["deck"], self.opt["per_day"]
        mark = "%s %s %d" % (iso(t), deck, n)
        if d["pick"] == mark:
            if not self.built:                                 # today's cards were picked before a restart
                self._build(t)
            return t
        ids = POOLS[deck]
        same = d["day"] == iso(t)
        keep = [k for k in d["new"] if k in set(ids)][:n] if same else []
        keep += [k for k in ids if k not in d["cards"] and k not in keep][:n - len(keep)]
        if not same:
            d["done"] = 0
        for k in keep:
            d["cards"].setdefault(k, [0, t])
        d.update(day=iso(t), new=keep, pick=mark)
        self._build(t)
        self._save()
        return t
    def _build(self, t):
        """The cards of this deck that are due: the longest waiting first, then in teaching order."""
        cards = self.d["cards"]
        self.queue = sorted((k for k in POOLS[self.opt["deck"]] if k in cards and cards[k][1] <= t),
                            key=lambda k: cards[k][1])
        self.built, self.shown, self.part = True, False, 0
    def streak(self, t):
        days, n = set(self.d["active"]), 0
        start = t if iso(t) in days else t - 1
        while iso(start - n) in days and n < KEEP_DAYS:
            n += 1
        return n
    def _tell(self, word):
        self.note, self.note_until = word, self.mono() + 2.0
    def on_key(self, key):
        self._opts()
        t = self._day()
        m = self.mono()
        self.key_at, self.hint_until = m, m + HINT_S
        if key == "F16":
            self.view = VIEWS[(VIEWS.index(self.view) + 1) % len(VIEWS)]
            self.part = 0
        elif self.view == "cloth":
            self.view = "card"
        elif self.view == "parts":
            word = CARDS[self.queue[0]]["ko"] if self.queue else "가"
            if key == "F13":
                self.part = (self.part + 1) % len(word)
            elif key in ("F14", "F15"):
                self.part = (self.part + (1 if key == "F14" else -1)) % len(word)
        elif not self.queue:
            self.view = "cloth"
        elif key == "F13":
            self.shown = True                                  # pressed again: the header says how to answer
        elif key in ("F14", "F15"):
            if not self.shown:
                self.shown = True
                return
            k = self.queue.pop(0)
            knew = key == "F14"
            self.d["cards"][k] = grade(self.d["cards"].get(k, [0, t]), knew, t)
            if not knew:
                self.queue.append(k)
            self.d["done"] += 1
            if iso(t) not in self.d["active"]:
                self.d["active"] = (self.d["active"] + [iso(t)])[-KEEP_DAYS:]
            self.shown, self.part = False, 0
            self._tell("BOX %d - IN %dD" % (self.d["cards"][k][0], INTERVALS[self.d["cards"][k][0] - 1]) if knew
                       else "AGAIN LATER TODAY")
            self._save()
    def meaning(self, card, px):
        """("R", rows) of the Chinese meaning through a Windows font, else ("S", the English meaning)."""
        if not card["zh"]:
            return None
        key = (card["zh"], px)
        if key not in self.rasters:
            if not self.text_tried:
                self.text_tried, self.text = True, windows_text()
            try:
                if len(self.rasters) > 80:
                    self.rasters.clear()
                self.rasters[key] = ("R", self.text.raster(card["zh"], px))
            except Exception:
                return ("S", card["en"].upper())
        return self.rasters[key]
    def snapshot(self):
        self._opts()
        t = self._day()
        m = self.mono()
        if self.view != "card" and m - self.key_at > IDLE_S:
            self.view = "card"
        s = dict(view=self.view, hint=m < self.hint_until, note=self.note if m < self.note_until else "",
                 left=len(self.queue), deck=DECK_NAME[self.opt["deck"]])
        if self.view == "cloth":
            ids = POOLS[self.opt["deck"]]
            known = self.d["cards"]
            boxes = tuple(known[k][0] if k in known else -1 for k in ids)
            s.update(boxes=boxes, learned=sum(1 for b in boxes if b >= 0), total=len(ids), streak=self.streak(t),
                     done=self.d["done"])
            return s
        if not self.queue:
            s.update(view="done" if self.view == "card" else self.view, done=self.d["done"], streak=self.streak(t))
            if s["view"] == "done":
                return s
        card = CARDS[self.queue[0]] if self.queue else CARDS["w물"]
        ko = card["ko"]
        if self.view == "parts":
            i = self.part % len(ko)
            ch = ko[i]
            if "가" <= ch <= "힣":
                lead, vowel, tail = split(ch)
                rows = [(lead, "SILENT" if lead == "ㅇ" else LEAD_ROM[LEADS.index(lead)].upper(), 0),
                        (vowel, VOWEL_ROM[VOWELS.index(vowel)].upper(), 1)]
                if tail:
                    rows.append((tail, TAIL_ROM[TAILS.index(tail)].upper(), 2))
                sound = romanize(ko)[i].upper()
            else:
                rows, sound = [(ch, card["rom"].upper(), 1 if ch in VOWELS else 0)], card["rom"].upper()
            s.update(word=ko, index=i, sound=sound, rows=tuple(rows))
            return s
        box = self.d["cards"].get(self.queue[0], [0, 0])[0]
        front = "zh" if self.opt["direction"] == "zh2ko" else "ko"
        sounds = tuple(x.upper() for x in romanize(ko)) if "가" <= ko[0] <= "힣" else ()
        fresh = box == 0 and self.queue[0] in self.d["new"]
        s.update(ko=ko, kind=card["deck"], shown=self.shown, front=front, box=box, fresh=fresh, sounds=sounds,
                 rom=card["rom"].upper(),
                 name=card["name"], name_rom=card["name_rom"].upper(), meaning=self.meaning(card, 13 if self.shown else 17))
        return s

# ---------------------------------------------------------------- drawing: celadon, paper tiles and a striped sleeve
NIGHT, PAPER, PAPER_EDGE, INK = (14, 44, 44), (240, 232, 212), (178, 164, 132), (28, 34, 40)
CELADON, CORAL, GOLD = (126, 196, 170), (232, 112, 90), (240, 190, 70)
SAEKDONG = ((214, 58, 62), (244, 190, 52), (58, 150, 92), (240, 232, 212), (52, 96, 180), (232, 112, 150))
PART_COLORS = ((44, 122, 106), (178, 70, 54), (150, 108, 24))

def ground(cv):
    """Celadon at night, and the many-coloured stripes of a festive sleeve along the top."""
    viz_vgrad(cv, ((20, 58, 58), NIGHT, (8, 28, 30)))
    for i in range(17):
        cv.rect(X0 + i * 7, 0, 7, 3, SAEKDONG[i % 6])

def tile(cv, ch, x, y, size, ink=INK, paper=PAPER):
    cv.rrect(x + 1, y + 2, size, size, max(3, size // 7), (4, 18, 18), 0.8)
    cv.rrect(x, y, size, size, max(3, size // 7), paper)
    pad = max(2, int(size * 0.14))
    draw_hangul(cv, ch, x + pad, y + pad, size - 2 * pad, ink)

def tile_row(cv, word, y, height):
    """The blocks of a word side by side, centred; returns [(centre x, width)]."""
    n = len(word)
    size = min(height, (VIZ_W - 4 - (n - 1) * 3) // n)
    x = CX - (n * size + (n - 1) * 3) // 2
    out = []
    for i, ch in enumerate(word):
        tile(cv, ch, x + i * (size + 3), y + (height - size) // 2, size)
        out.append((x + i * (size + 3) + size // 2, size))
    return out

def put_meaning(cv, m, y, color):
    if m is None:
        return
    if m[0] == "R":
        rows = m[1]
        w = min(len(rows[0]) if rows else 0, VIZ_W - 4)
        x = CX - w // 2
        for dy, row in enumerate(rows):
            for dx, ch in enumerate(row[:w]):
                if ch != "0" and y + dy < H:
                    cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)
    else:
        text = m[1]
        size = fit_size(text, VIZ_W - 6, (10, 9, 8, 7), 0.16)
        while smooth_width(text, size, 0.16) > VIZ_W - 6:
            text = text[:-1]
        csmooth(cv, text, y + 3, size, color, 0.16)

def sound_labels(cells, sounds):
    """([(centre, sound, size, weight)], "") under the blocks, or ([], one joined line) when neighbours would touch."""
    out, edge = [], X0
    for (cx, size), sound in zip(cells, sounds):
        px = fit_size(sound, size + 2, (8, 7), 0.17)
        weight = 0.17 if px > 7 else 0.15
        half = smooth_width(sound, px, weight) / 2.0
        if cx - half < edge + 3 or cx + half > X1:
            return [], "-".join(sounds)
        out.append((cx, sound, px, weight))
        edge = cx + half
    return out, ""

def topline(cv, left, right):
    draw_smooth(cv, left, L, 6, 7, CELADON, 0.17)
    rsmooth(cv, right, R, 6, 7, (190, 212, 204), 0.16)

def card_view(cv, s):
    ground(cv)
    shown, ko, kind = s["shown"], s["ko"], s["kind"]
    box = s["box"]
    if shown and s["hint"]:                                    # a few seconds after a key: how to answer
        topline(cv, "INS+< NO", "INS+> YES")
    else:
        topline(cv, "%d LEFT" % s["left"], "NEW" if s["fresh"] else "BOX %d" % box if box else "AGAIN")
    if not shown:
        if s["front"] == "ko":
            tile_row(cv, ko, 18, 48)
            caption = {"letters": "WHICH SOUND?", "syllables": "READ IT", "words": "WHAT IS IT?",
                       "phrases": "WHAT IS IT?"}[kind]
        else:
            if s["meaning"]:
                cv.rrect(27, 24, 106, 38, 8, (26, 72, 70))
                put_meaning(cv, s["meaning"], 32, LABEL)
            else:                                              # a letter or a syllable: from its sound
                csmooth(cv, s["rom"].replace("-/", ""), 30, 24, GOLD, 0.17)
            caption = "HOW IS IT WRITTEN?"
        csmooth(cv, "INS: ANSWER" if s["hint"] else caption, 74, 7, (150, 190, 180), 0.17)
    elif kind == "letters":
        tile(cv, ko, 27, 18, 48)
        rom = s["rom"].replace("-/", "")
        csmooth(cv, rom, 22, fit_size(rom, 54, (24, 20, 16), 0.17), GOLD, 0.17, 108)
        draw_name = s["name"]
        size = 14
        x = 108 - (len(draw_name) * size + (len(draw_name) - 1) * 2) // 2
        for i, ch in enumerate(draw_name):
            draw_hangul(cv, ch, x + i * (size + 2), 50, size, LABEL, 1.3)
        csmooth(cv, s["name_rom"], 74, 7, CELADON, 0.17, CX)
    else:
        big = 34 if s["meaning"] else 46
        cells = tile_row(cv, ko, 15, big)
        low = max(y for y in (15 + (big + size) // 2 for _, size in cells))
        under, line = sound_labels(cells, s["sounds"])
        for cx, sound, px, weight in under:
            csmooth(cv, sound, low + 4, px, GOLD, weight, cx)
        if line:                                               # too wide to sit under their own blocks
            csmooth(cv, line, low + 4, fit_size(line, VIZ_W - 4, (8, 7), 0.15), GOLD, 0.15)
        put_meaning(cv, s["meaning"], 65, LABEL)
    if s["note"]:
        cv.rrect(X0 + 2, 72, VIZ_W - 4, 13, 5, (4, 20, 20))
        csmooth(cv, s["note"], 75, 7, LABEL, 0.17)

def parts_view(cv, s):
    """One block taken apart: initial, vowel, final, each with its sound."""
    ground(cv)
    topline(cv, "PARTS", "%d/%d" % (s["index"] + 1, len(s["word"])))
    ch = s["word"][s["index"]]
    tile(cv, ch, 24, 19, 46)
    csmooth(cv, s["sound"], 71, fit_size(s["sound"], 46, (10, 9, 8), 0.17), GOLD, 0.17, 47)
    rows = s["rows"]
    y = 45 - (len(rows) * 23 - 2) // 2 + 2
    for i, (jamo, sound, role) in enumerate(rows):
        yy = y + i * 23
        cv.rrect(78, yy, 21, 21, 5, PART_COLORS[role])
        draw_hangul(cv, jamo, 81, yy + 3, 15, LABEL, 1.5)
        cv.polyline([(73, 42), (77, yy + 10)], 1.0, (100, 150, 140))
        draw_smooth(cv, sound, 104, yy + 6, fit_size(sound, 34, (10, 9, 8, 7), 0.17), LABEL, 0.17)

def cloth_layout(n):
    """(columns, rows, patch size) for n cards: it fits between the two text lines (111 x 64 pixels at most)."""
    return (8, 5, 11) if n <= 40 else (12, 7, 8) if n <= 84 else (14, 8, 7)

def cloth_view(cv, s):
    """The patchwork: a square for every card (or a few), sewn in as it is learned."""
    cv.rect(X0, 0, VIZ_W, H, (26, 20, 30))
    boxes = s["boxes"]
    cols, rows, size = cloth_layout(len(boxes))
    cells = min(cols * rows, len(boxes))
    x0 = CX - (cols * (size + 1) - 1) // 2
    hues = ((232, 112, 90), (244, 150, 72), (240, 196, 70), (120, 180, 96), (74, 160, 170), (104, 116, 200))
    for i in range(cells):
        part = boxes[i * len(boxes) // cells:(i + 1) * len(boxes) // cells]
        got = [b for b in part if b >= 0]
        x, y = x0 + i % cols * (size + 1), 12 + i // cols * (size + 1)
        if not got:
            cv.rect(x, y, size, size, (52, 44, 58))
            continue
        col = hues[min(5, int(sum(got) / len(got) + 0.5))]
        cv.rect(x, y, size, size, col)
        if i % 3 == 0:                                         # patches are cut across, like the real cloth
            viz_poly(cv, [(x, y), (x + size, y), (x, y + size)], viz_mix(col, LABEL, 0.28))
        cv.rect(x + 1, y + 1, size - 2, 1, viz_mix(col, BLACK, 0.2))
    draw_smooth(cv, s["deck"], L, 3, 7, GOLD, 0.17)
    rsmooth(cv, "%d/%d" % (s["learned"], s["total"]), R, 3, 7, LABEL, 0.17)
    draw_smooth(cv, "STREAK %d" % s["streak"], L, 77, 7, CORAL, 0.17)
    rsmooth(cv, "TODAY %d" % s["done"], R, 77, 7, CELADON, 0.17)

def done_view(cv, s):
    ground(cv)
    cv.ring(CX, 31, 17.0, 3.0, CELADON)
    cv.polyline([(CX - 8, 31), (CX - 2, 37), (CX + 9, 24)], 3.0, GOLD)
    csmooth(cv, "ALL DONE TODAY", 55, 9, LABEL, 0.18)
    csmooth(cv, "STREAK %d - %d ANSWERS" % (s["streak"], s["done"]), 71, 7, CELADON, 0.16)

def render(s):
    cv = Canvas()
    {"card": card_view, "parts": parts_view, "cloth": cloth_view, "done": done_view}[s["view"]](cv, s)
    viz_clip(cv)
    return cv

# ---------------------------------------------------------------- sample screens
# Chinese glyphs for the previews and the animation: {px: {char: rows of coverage digits}}, JSON, zlib, base64
CJK_GLYPHS = (
    "eNqtWEtyJCkMvUqH17NA/JmrTM8CELpBrzr67iPxyaTS6XLZMURUVtazEKDPk/DvNzBvf//4/fbzl0s68es/b2ofb3/9uAMy1kqVxy5B1ylPgS"
    "LTifVUhENCk3ucEkp5BBoUuwMlKI1wAFASv1t0E0jND8UVTQfMcRLz0eF24F9Gfv7yKscPbeON0noDoGmF+zEKT2+ZR9UdiKQSnyoon7tEzM1k"
    "HVQzYUxxCpWqArS1SYQa+alsGzpUs45/hPMY2ipw58bAs7UB+fQwgJjE/DopzSYSoMH0RwzVj2VVFqdUPsDrtgk55CdxE9wFMA1OYCwnDxxA4x"
    "lWTMpvHQgq8nY8eX7rgC5VFBjMU4cYQQaEIzpLKVi63Lnrdj3GM8BVVlFIHuEVU3xgm6gLfGgby1YeHptA4h+mLCCwYXBaZyVIfJCQM3O0p10p"
    "e1nOcexaEwiQ05SAKj5vNayDNtd0QJK9dCAb1Vw0Yotsp9I2P8c+REdCxLaW1d+wTQH8wDb9RD3LywA8b9dVsdUIE3ZLVWjxAIb/+CjWjjxn3o"
    "icNKida/aU8I23OqYEcS0q1A1OHaGFprybq9QqaUrHKsx2VZmKD4BvRoA6AB7MT6gKZ94xRZV85uVLtqnJfBg3UTjHqiPagyhPXi0Xe6zoS8PS"
    "ip8uFu7YJEyTqGAdfhk8Myd0Qh7HsMEiCgnhsq9uzDwbwL8TWZIqQDOyPCazSUCuUHYdEMWPPAXXFLWx8Stx80e0hKf16nbmJyDQOcyZWjwMyR"
    "Mep2u60fkKGGgfZa0uw5GDsdQ2PVB+rxMjwRV0TaV0ATUXPmiP1VQLZypDO+m4NhZxlBfrMx2EVSORykh6E7fIdeErRh4x7UqI3/AX10UN2u6g"
    "YWKG1Fr0tdACvbC9IbLizwNspXr0LrtaT1AINMeUL5LF8XRjS3mQhIJYNslUW0qZckb5Sp1bYITJGil0SZJN9UFMrxM8LIhor2eHZfYOujon92"
    "e5SL43nbE3IGL4elI863k+VQXmBszMgegfQcO5FtpFEiPj89xxVXO2bmMC86AizgRJXLEws8dJQ51xy38ksIqZjEwP/EFLivNFWgjSntyxEEGU"
    "XGfHBEYX6LjfCiib4iZkgrl3G/6SdMkcKbcCI0jXByion52HpdEKav6kOjeP0si56UedB+OKcXzrg8r3/BU1fMNfIz7c3sCu8OIa+x7srngAtf"
    "c+F350ojCD3XRgwAcfjtaFZrcO7eTYKlxmxREJNzZGFuK14YyBwDeFiJlbAEtulevGDmXncRct7fTMmsZbcr0JP2MAw9x8bHVtnjuBCdqRdr2q"
    "2QlaSsIk+zEhcQ/qKOxgop7FtqE9GzLnVz8Kz/x13zdf/OXgBsR6W2vsDuqHWkN6gsPh0EU3MLMLPKUT5LTJ5LvbmFfhuFzROJtthxO5l1gL66"
    "Ml1/VsCOHswksPb3mk/6mk3oJ15tH4Sl/uB+79dd/Lf66q9Ogi8xxMvFuitW2Kz6eHbvKsH8BOhEVfrl+tO5UduVWQficmuVWddby3uQzaLcIt"
    "DXCEwgAlM4SrCM8tRYqaTGpS5+Qi2msi5yqDGKGDDo+CPheSNfMFdL0yP4K+B/DZw5tX/XV7v1BnXdiGXVfJrtz6tfrop3P/j0K06mwDpEA5IO"
    "+FwM4uYkrcgJlTLIRIoedXkoLeJfnC4sjCJvmokyWzlAm+xzV/sxBXtg2McmXl6dVNUHp6aUnqrrON25zH96AncwVBmHAHpen31XBzrLTxk7dp"
    "6uTLuO2kOO868Ep+/fnzHxjz+x0="
)

def preview_text():
    return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8"))
                     if CJK_GLYPHS else {})

SAMPLE_DAY = datetime.date(2027, 3, 14)

def sample_app(text, deck="words", direction="ko2zh", saved=None, clock=None):
    clock = clock or {"t": 100.0}
    opts = {"deck": deck, "direction": direction, "per_day": 5}
    a = App(persist=False, today=lambda: SAMPLE_DAY, mono=lambda: clock["t"], options=lambda: opts, text=text, saved=saved)
    a.clock, a.hint_until = clock, 0.0
    return a

def sample_history(deck, n):
    """An invented history: the first n cards of a deck in various boxes, due later."""
    t = SAMPLE_DAY.toordinal()
    cards = {k: [1 + int(viz_rand(i, 61) * 5), t + 1 + i % 5] for i, k in enumerate(POOLS[deck][:n])}
    return dict(cards=cards, active=[iso(t - i) for i in range(6, 0, -1)], done=12, day=iso(t), new=[], pick="")

def front_of(a, *words):
    """Put these words at the head of the queue (for the screenshots)."""
    ids = [("w" if "w" + w in CARDS else "p") + w for w in words]
    a.queue, a.d["new"], a.shown = ids + a.queue, a.d["new"] + ids, False

def previews(text=None):
    text = text or preview_text()
    a = sample_app(text)
    front_of(a, "고양이")
    a.shown = True
    one = a.snapshot()
    a.view, a.part, a.queue[0] = "parts", 0, "w한국말" if "w한국말" in CARDS else "p한국말"
    two = a.snapshot()
    b = sample_app(text, "words", saved=sample_history("words", 120))
    b.view = "cloth"
    return [("1_card.png", one), ("2_parts.png", two), ("3_cloth.png", b.snapshot())]

def demo():
    return demo_story(preview_text())

def demo_story(text):
    a = sample_app(text)
    out = []
    def shot(n=1):
        for _ in range(n):
            out.append(a.snapshot())
            a.clock["t"] += 0.5
    a.queue = ["w하늘", "w꽃", "w학교", "p감사합니다"]
    a.d["new"] = list(a.queue)
    shot(3)
    a.on_key("F13"); a.hint_until = 0.0
    shot(3)
    a.on_key("F14"); a.note = ""
    shot(2)
    a.on_key("F13")
    shot(2)
    a.on_key("F14")
    shot(3)
    a.on_key("F16")                                            # take 학교 apart
    shot(2)
    a.on_key("F13")
    shot(2)
    a.view, a.shown, a.note = "card", False, ""
    a.on_key("F14")
    a.on_key("F14"); a.note = ""
    shot(2)
    a.on_key("F13")
    shot(3)
    a.d.update(sample_history("words", 96))
    a.view = "cloth"
    shot(4)
    return out

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL %s: got %r want %r" % (name, got, want))
    check("split", (split("한"), split("과"), split("닭")), 
          (("ㅎ", "ㅏ", "ㄴ"), ("ㄱ", "ㅘ", ""), ("ㄷ", "ㅏ", "ㄺ")))
    every = range(0xAC00, 0xD7A4, 97)
    check("compose all", all(join_syllable(*split(chr(n))) == chr(n) for n in every), True)
    # the sound changes, against examples of the Revised Romanization
    for word, rom in (("한국어", "han-gu-geo"), ("감사합니다", "gam-sa-ham-ni-da"), ("좋아", "jo-a"),
                      ("많아", "ma-na"),
                      ("좋다", "jo-ta"), ("같이", "ga-chi"), ("해돋이", "hae-do-ji"), ("신라", "sil-la"),
                      ("설날", "seol-lal"), ("정류장", "jeong-nyu-jang"), ("종로", "jong-no"), ("없어", "eop-seo"),
                      ("읽어", "il-geo"), ("있어", "i-sseo"), ("국물", "gung-mul"), ("축하", "chuk-ha"),
                      ("싫어", "si-reo")):
        check(word, "-".join(romanize(word)), rom)
    # every word's hand-written romanisation agrees with the rules
    wrong = [(c["ko"], c["rom"], "".join(romanize(c["ko"]))) for c in CARDS.values()
             if c["deck"] in ("words", "phrases") and "".join(romanize(c["ko"])) != c["rom"]]
    check("romanisation of the word list", wrong, [])
    for c in CARDS.values():                                   # every block can be drawn, inside its square
        for ch in c["ko"] + c["name"]:
            pts = [p for s in strokes(ch) for p in s]
            if not pts or not all(-0.08 <= x <= 1.02 and -0.08 <= y <= 1.02 for x, y in pts):
                check("strokes of " + ch, "outside", "inside")
    check("letter names", [c["name"] for c in CARDS.values() if c["ko"] in LEADS and c["deck"] == "letters"
                           and "".join(romanize(c["name"])) != c["name_rom"]], [])
    check("cloth fits", [n for n in range(1, 400) for c, r, z in (cloth_layout(n),)
                         if c * (z + 1) - 1 > VIZ_W - 4 or 12 + r * (z + 1) > 77], [])
    check("decks", [len(POOLS[d]) for d in ("letters", "syllables")], [40, 84])
    check("no repeats", len(CARDS), len(POOLS["all"]))
    check("short enough for the screen", max(len(c["ko"]) for c in CARDS.values()) <= 6, True)
    check("grades", (grade([0, 10], True, 10), grade([2, 10], True, 10), grade([4, 10], False, 10), grade([5, 1], True, 10)),
          ([1, 11], [3, 14], [0, 10], [5, 26]))
    check("clean", clean({"cards": {"l\u3131": [9, 1], "w\ubb3c": [1, 5], "x": [1, 1]}, "done": "3"})["cards"],
          {"w\ubb3c": [1, 5]})
    a = sample_app(None, "letters")
    check("new cards", (len(a.queue), a.snapshot()["ko"], a.snapshot()["shown"]), (5, "ㄱ", False))
    a.on_key("F13")
    check("answer", a.snapshot()["shown"], True)
    a.on_key("F14")
    check("knew", (len(a.queue), a.d["cards"]["l\u3131"], a.d["done"]), (4, [1, SAMPLE_DAY.toordinal() + 1], 1))
    a.on_key("F14")
    a.on_key("F15")
    check("again", (len(a.queue), a.queue[-1]), (4, "l\u3132"))
    a.on_key("F16")
    check("parts", (a.snapshot()["view"], a.snapshot()["word"]), ("parts", "ㄴ"))
    a.on_key("F16")
    check("cloth", (a.snapshot()["view"], a.snapshot()["learned"], a.snapshot()["total"]), ("cloth", 5, 40))
    a.on_key("F16")
    for _ in range(4):
        a.on_key("F14")
        a.on_key("F14")
    check("done", a.snapshot()["view"], "done")
    w = sample_app(None, "words", "zh2ko")
    s = w.snapshot()
    check("english fallback without a font", s["meaning"], ("S", "WATER"))
    check("front", (s["front"], s["shown"]), ("zh", False))
    check("glyphs cover the screenshots and the animation",
          [x["meaning"][0] for x in [p for _, p in previews()] + demo() if x.get("meaning")].count("S"), 0)
    crowded = []
    for c in CARDS.values():
        if c["deck"] in ("words", "phrases"):
            n, big = len(c["ko"]), 34
            size = min(big, (VIZ_W - 4 - (n - 1) * 3) // n)
            x = CX - (n * size + (n - 1) * 3) // 2
            cells = [(x + i * (size + 3) + size // 2, size) for i in range(n)]
            _, line = sound_labels(cells, [r.upper() for r in romanize(c["ko"])])
            if line and smooth_width(line, fit_size(line, VIZ_W - 4, (8, 7), 0.15), 0.15) > VIZ_W - 4:
                crowded.append(c["ko"])
    check("every sound line fits", crowded, [])
    check("keys", sorted(KEYS), [0x7C, 0x7D, 0x7E, 0x7F])
    check("quit key", QUIT_KEY, False)
    shots = [s for _, s in previews()] + demo()
    for deck in DECKS:
        for direction in DIRECTIONS:
            b = sample_app(None, deck, direction)
            shots.append(b.snapshot())
            b.shown = True
            shots.append(b.snapshot())
    for word in ("ppalgang", "알겠습니다", "죄송합니다", "뷁"):
        if "p" + word in CARDS or word == "뷁":
            b = sample_app(None, "phrases")
            if word == "뷁":
                b.view = "parts"
                CARDS["px"] = dict(CARDS["p네"], ko=word)
                b.queue = ["px"]
                shots.append(b.snapshot())
                del CARDS["px"]
            else:
                front_of(b, word)
                b.shown = True
                shots.append(b.snapshot())
    shots += [dict(w.snapshot(), meaning=("S", "A VERY LONG ENGLISH MEANING THAT DOES NOT FIT"), shown=True)]
    for n in (0, 40, 84, 190, len(CARDS)):
        b = sample_app(None, "all", saved=sample_history("all", n))
        b.view = "cloth"
        shots.append(b.snapshot())
    start = time.perf_counter()
    for s in shots:
        cv = render(s)
        check("safe area", any(cv.px[(y * W + x) * 3 + k] for y in range(H) for x in (0, X0 - 1, X1 + 1, W - 1)
                               for k in range(3)), False)
    check("fast", (time.perf_counter() - start) / len(shots) < 0.1, True)
    print("korean sim:", "ok" if ok else "FAILED")
    return ok
