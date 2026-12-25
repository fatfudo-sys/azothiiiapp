"""ROG AZOTH II Wikipedia Most Read.

The articles of a Wikipedia that were read most yesterday, set as a little newspaper: a front page with the top
article as the headline, then inside pages with the ranking. The pages turn by themselves. Special pages and obviously
adult titles are left out. Chinese, Japanese and Korean titles are drawn with a Windows font.
Keys (only INS chords, no ordinary key is ever taken):
  INS or INS+RIGHT next page   INS+LEFT previous page   INS+ENTER back to the front page   INS+ESC quit
  F8-F12 stay with other programs. Ctrl+Alt+Q or the store's stop button also quit.
Data: Wikimedia page view statistics (wikimedia.org/api/rest_v1, public, no key). Nothing personal is sent.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: re, unicodedata
# uses: net, viz
KEYS = {0x7C: "F13", 0x7D: "F14", 0x7E: "F15"}            # codes no keyboard has: reached through INS chords only
REPEAT = ()
QUIT_KEY = False
INS_KEYS = {"INS": "F13", "INS+RIGHT": "F13", "INS+LEFT": "F14", "INS+ENTER": "F15"}
OPTIONS = {"lang": "en", "rotate": 10, "paper": "day"}
API = "https://wikimedia.org/api/rest_v1/metrics/pageviews/top/%s.wikipedia/all-access/%s"
LANGS = ("en", "zh", "ja", "ko", "de", "fr", "es", "pt", "it")
EVERY_S, HOLD_S, HINT_S, TURN_S = 3 * 3600, 30, 5, 1.6
PER_PAGE, PAGES = 4, 4                                     # the front page, then three pages of four
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
PAPERS = {"day": ((212, 204, 184), (30, 26, 22), (104, 94, 78), (158, 40, 30)),
          "night": ((22, 20, 18), (226, 218, 198), (140, 130, 112), (236, 120, 92))}      # paper, ink, faint, red

# pages that are not articles: the namespaces and front pages of the languages offered
SPACES = set((
    "special wikipedia file portal help category template talk user draft module mediawiki timedtext book wp image "
    "spezial datei kategorie benutzer hilfe vorlage diskussion spécial wikipédia fichier catégorie aide modèle portail "
    "utilisateur discussion especial archivo categoría ayuda plantilla usuario usuário wikipédia ficheiro predefinição "
    "speciale categoria aiuto utente portale progetto 特殊 维基百科 維基百科 用户 模板 分类 分類 特別 利用者 ファイル ノート "
    "특수 위키백과 파일 분류 사용자 사용자토론").split())
TALK = {"discussion", "discussioni", "discusión", "discussão", "diskussion", "talk"}      # "discussioni_wikipedia:..."
ANNEX = "anexo:"                              # Spanish and Portuguese keep lists here: real articles, shown without it
FRONT = {"main_page", "main", "首页", "首頁", "メインページ", "wikipedia:首页", "hauptseite", "portada", "-", "search",
         "página_principal", "pagina_principale", "accueil_principal", "대문", "wiki", "undefined"}
# whole words, then parts of words. "Sexuality" and its kinds (homosexuality ...) are ordinary subjects and stay.
ADULT_WORDS = re.compile(r"(^|[\W_])(sex|sexo|sexe|porn\w*|xxx+|nudes?|nudity|penis|vagina|vulva|anal|milf|bdsm)($|[\W_])", re.I)
ADULT_PARTS = ("porn", "hentai", "onlyfans", "xvideos", "xnxx", "xhamster", "erotic", "orgasm", "fetish", "kamasutra",
               "masturba", "prostitut", "fellatio", "cunnilingus", "intercourse", "sexual_position", "oralverkehr",
               "analverkehr", "geschlechtsverkehr",
               "色情", "性交", "做爱", "做愛", "阴茎", "陰莖", "阴道", "陰道", "自慰", "口交", "肛交", "成人影片", "av女优",
               "av女優", "性行為", "ポルノ", "セックス", "포르노", "섹스", "야동", "pornograph", "pénis",
               "zoofili", "zoophil", "brazzers", "rule_34", "vaginalverkehr", "position_sexuelle", "rapport_sexuel",
               "postura_sexual", "posición_sexual", "posição_sexual", "posições_sexuais", "relação_sexual",
               "relación_sexual", "ejacula", "eyacula", "éjacul", "女陰", "女阴", "射精", "阴蒂", "陰蒂", "淫梦", "淫夢", "オナニー",
               "フェラチオ", "クンニ", "陰核", "陰茎", "女性器", "男性器", "膣", "자위행위", "성행위", "음경", "음핵", "여성_사정",
               "사정_(생리학)", "밴대질", "(체위)",
               "av_여배우", "av_배우",
               "커닐링", "펠라티오", "오르가슴", "시오후키", "대음순", "소음순", "pene_humano", "pênis", "felación", "felação",
               "penetrazione_sessuale", "penetración_sexual", "penetração_sexual")
ADULT_HANGUL = re.compile("\uc131\uad50(?![^\\W_])")      # intercourse where a word ends: not sex education or a women's prison
ADULT_WHOLE = {"질", "성기", "음순", "음문", "보지", "자지"}   # too short to look for inside longer words (an actor is called 안성기)
ADULT_KANA = re.compile("(?<![\u30a1-\u30fa\u30fc])\u30a8\u30ed")        # "ero" as a word, not the end of "piero" (clown)

ELLIPSIS = chr(0x2026)

# ---------------------------------------------------------------- text: the kit typeface, else a Windows font
def plain(s):
    """Upper case without accents, only what the kit typeface has."""
    s = str(s or "")
    for a, b in (("\u00df", "SS"), ("\u00f8", "O"), ("\u00d8", "O"), ("\u00e6", "AE"), ("\u0153", "OE"), ("\u0142", "L"),
                 ("\u2013", "-"), ("\u2014", "-"), ("\u2019", "'")):
        s = s.replace(a, b)
    s = unicodedata.normalize("NFKD", s).upper()
    return " ".join("".join(c for c in s if c in GLYPHS or c.isspace()).split())

def needs_font(s):
    """True when the text has letters the kit typeface cannot show even without accents (Chinese, kana, Hangul ...)."""
    return any(ord(c) > 0x24F and c.isalnum() for c in unicodedata.normalize("NFKD", s or ""))

def face_for(s):
    if any(0xAC00 <= ord(c) <= 0xD7A3 or 0x1100 <= ord(c) <= 0x11FF or 0x3130 <= ord(c) <= 0x318F for c in s):
        return "Malgun Gothic"
    return "Microsoft JhengHei"

def utf16_len(s):
    """The length Windows counts: an emoji or a rare CJK letter is two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app with the kit typeface (as in Now Playing)."""
    WB, HB = 256, 28
    def __init__(self):
        gdi32 = ctypes.WinDLL("gdi32")                         # our own instance: argtypes stay ours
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
        self.g, self.fonts = gdi32, {}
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
    def _use(self, s, px):
        key = (face_for(s), px)
        if key not in self.fonts:                              # ANTIALIASED_QUALITY (4), DEFAULT_CHARSET (1)
            self.fonts[key] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, key[0])
        self.g.SelectObject(self.dc, self.fonts[key])
    def width(self, s, px):
        self._use(s, px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(s, px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: the kit typeface
        return None

def wrap_chars(measure, text, width, maxlines):
    """Lines of at most `width` pixels, broken character by character (CJK has no spaces); ellipsis when cut."""
    lines, cur = [], ""
    for ch in text:
        if cur and measure(cur + ch) > width:
            lines.append(cur.rstrip())
            cur = "" if ch == " " else ch
            if len(lines) == maxlines:
                break
        else:
            cur += ch
    else:
        if cur.strip():
            lines.append(cur.rstrip())
        return lines
    last = lines[-1]
    while last and measure(last + ELLIPSIS) > width:
        last = last[:-1]
    lines[-1] = last + ELLIPSIS
    return lines

def cut(s, width, size, weight=0.15):
    if smooth_width(s, size, weight) <= width:
        return s
    while s and smooth_width(s + "..", size, weight) > width:
        s = s[:-1]
    return s.rstrip() + ".."

def wrap_title(s, width, size, weight, most=2):
    """At most `most` lines of kit text, or None when the title does not fit them at this size."""
    lines, cur = [], ""
    for word in s.split():
        cand = (cur + " " + word).strip()
        if smooth_width(cand, size, weight) <= width:
            cur = cand
        elif not cur or smooth_width(word, size, weight) > width:
            return None
        else:
            lines.append(cur)
            cur = word
    lines.append(cur)
    return lines if len(lines) <= most else None

# ---------------------------------------------------------------- the ranking
def wanted(article):
    """Is this a real article that may be shown?"""
    low = article.lower()
    if low in FRONT or low.endswith((".php", ".ico", ".html", ".png", ".jpg")):
        return False
    if ":" in low and not low.split(":", 1)[1].startswith("_"):      # "talk_to_me:_..." is a title with a subtitle
        space = low.split(":", 1)[0]
        words = space.split("_")
        if space in SPACES or words[0] in TALK or words[-1] in TALK:
            return False
    return not (low in ADULT_WHOLE or ADULT_WORDS.search(low) or ADULT_KANA.search(low) or ADULT_HANGUL.search(low)
                or any(w in low for w in ADULT_PARTS))

def parse(doc):
    """{"date": (year, month, day), "items": [[title, views], ...]} of the 13 most read articles that may be shown."""
    try:
        top = doc["items"][0]
        date = (int(top["year"]), int(top["month"]), int(top["day"]))
        arts = list(top["articles"])
    except (KeyError, IndexError, TypeError, ValueError):
        raise ValueError("unexpected answer")
    items = []
    for a in arts:
        if isinstance(a, dict) and isinstance(a.get("article"), str) and type(a.get("views")) is int \
                and 0 <= a["views"] < 10 ** 12 and wanted(a["article"]):
            title = a["article"][len(ANNEX):] if a["article"].lower().startswith(ANNEX) else a["article"]
            items.append([title[:120].replace("_", " "), a["views"]])           # a huge title takes seconds to lay out
            if len(items) == 1 + PER_PAGE * (PAGES - 1):
                break
    if not items or not (2000 <= date[0] <= 2100 and 1 <= date[1] <= 12 and 1 <= date[2] <= 31):
        raise ValueError("no articles")
    return {"date": date, "items": items}

def views_words(n):
    if n >= 1_000_000:
        return "%.1fM" % (n / 1e6)
    if n >= 10_000:
        return "%dK" % (n // 1000)
    return "{:,}".format(n)

def fetch_json(url):
    """As http_json, but naming the app: Wikimedia's policy asks clients not to pose as a browser."""
    req = urllib.request.Request(url, headers={"User-Agent": "azoth-wikitrend/1.0 (keyboard screen app)",
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as r:
        data = r.read(1_000_001)
    if len(data) > 1_000_000:
        raise ValueError("response too large")
    return json.loads(data.decode("utf-8"))

def fetch_top(lang, now, fetch):
    """Yesterday's list (UTC days); when it is not made yet, the day before."""
    for back in (1, 2, 3):
        day = time.strftime("%Y/%m/%d", time.gmtime(now - back * 86400))
        try:
            return parse(fetch(API % (lang, day)))
        except OSError as e:
            if getattr(e, "code", None) != 404 or back == 3:
                raise

class App:
    def __init__(self, now=time.time, persist=True, options=None, fetch=fetch_json, text=None):
        self.now, self.fetch = now, fetch
        self.options = options or ((lambda: load_options(OPTIONS)) if persist else (lambda: dict(OPTIONS)))
        self.text, self.text_ready, self.cache = text, text is not None, {}
        self.opts, self.read_at = self.options(), now()
        self.lang = self._lang()
        self.poller = Poller(self._fetch, EVERY_S, 300)
        t = now()
        self.page, self.prev, self.since, self.hold_until, self.hint_until = 0, 0, t - 60, 0.0, t + HINT_S
        self.turn_at = t

    def _lang(self):
        lang = self.opts.get("lang")
        return lang if lang in LANGS else "en"

    def start(self):
        self.poller.start()

    def stop(self):
        pass

    def _fetch(self):
        lang = self.lang
        return lang, fetch_top(lang, self.now(), self.fetch), self.now()

    def _turn(self, page):
        self.prev, self.page, self.since, self.turn_at = self.page, page % PAGES, self.now(), self.now()

    def on_key(self, key):
        now = self.now()
        self.hint_until, self.hold_until = now + HINT_S, now + HOLD_S
        if key in ("F13", "F14"):
            self._turn(self.page + (1 if key == "F13" else -1))
        elif key == "F15" and self.page:
            self._turn(0)

    def line(self, s, px, size, width, weight=0.15):
        """One line as something drawable: ("R", width, rows) through the Windows font, else ("S", text, size)."""
        if needs_font(s):
            if not self.text_ready:
                self.text, self.text_ready = windows_text(), True
            if self.text is not None:
                try:
                    key = (s, px, width)
                    if key not in self.cache:
                        if len(self.cache) > 200:
                            self.cache.clear()
                        one = wrap_chars(lambda t: self.text.width(t, px), s, width, 1)[0]
                        self.cache[key] = ("R",) + self.text.raster(one, px)
                    return self.cache[key]
                except Exception:
                    self.text = None                           # GDI failed: the kit typeface from now on
        a = plain(s)
        if not a or (needs_font(s) and len(a) < len(s) // 2):
            a = "(NO FONT FOR THIS)"
        return ("S", cut(a, width, size, weight), size)

    def headline(self, s):
        """The top article as large as it goes, on up to two lines."""
        if not needs_font(s):
            a = plain(s) or "?"
            for size in (18, 15):                              # one line
                if smooth_width(a, size, 0.18) <= 113:
                    return [("S", a, size)]
            for size, most in ((14, 2), (12, 2), (10, 2), (8, 3), (7, 3)):
                lines = wrap_title(a, 113, size, 0.18, most)
                if lines:
                    return [("S", ln, size) for ln in lines]
        elif not self.text_ready or self.text is not None:
            first = self.line(s, 18, 11, 113)
            if first[0] == "R":
                try:
                    if self.text.width(s, 18) <= 113:
                        return [first]
                    lines = wrap_chars(lambda t: self.text.width(t, 14), s, 113, 2)      # a long one: two smaller lines
                    return [("R",) + self.text.raster(ln, 14) for ln in lines]
                except Exception:
                    self.text = None
        return [self.line(s, 14, 10, 113, 0.18)]

    def _page(self, data, page, lang):
        items, (year, month, day) = data["items"], data["date"]
        p = {"page": page, "date": "%d %s %d" % (day, MONTHS[month - 1], year), "lang": lang.upper()}
        if page == 0:
            p["head"] = self.headline(items[0][0])
            p["views"] = views_words(items[0][1])
            p["rows"] = [(i + 2, self.line(t, 11, 7, 80), views_words(v)) for i, (t, v) in enumerate(items[1:3])]
        else:
            start = 1 + (page - 1) * PER_PAGE
            top = max(1, items[1][1] if len(items) > 1 else items[0][1])
            p["rows"] = []
            for i, (t, v) in enumerate(items[start:start + PER_PAGE]):
                views = views_words(v)
                # a Windows-font title reaches down beside its count: it has to end before the number begins
                px, room = (11, 95 - text_width(views, 1)) if needs_font(t) else (13, 96)
                p["rows"].append((start + i + 1, self.line(t, px, 8, room, 0.17), views, int(66 * min(1.0, v / top))))
        return p

    def snapshot(self):
        now = self.now()
        if not 0 <= now - self.read_at < 3:
            self.opts, self.read_at = self.options(), now
            if self._lang() != self.lang:
                self.lang, self.page = self._lang(), 0
                self.poller.poke()
        data, _, err, _ = self.poller.get()
        paper = self.opts.get("paper")
        s = {"state": "wait", "paper": paper if paper in PAPERS else "day", "hint": now < self.hint_until, "err": err,
             "t": 0}
        if data is None or data[0] != self.lang:
            self.turn_at = now                                 # the front page gets its full time once it is there
            s.update(state="error" if err else "wait", t=0 if err else int(now) % 4)
            return s
        lang, ranking, _ = data
        rotate = self.opts.get("rotate")
        if rotate in (6, 10, 15, 30) and now >= self.hold_until and now - self.turn_at >= rotate:
            self._turn(self.page + 1)
        if 1 + (self.page - 1) * PER_PAGE >= len(ranking["items"]):
            self.page = 0
        turn = min(1.0, int((now - self.since) / TURN_S * 3 + 1e-6) / 3.0)
        s.update(state="ok", turn=turn, new=self._page(ranking, self.page, lang),
                 old=self._page(ranking, self.prev, lang) if turn < 1 else None)
        return s

# ---------------------------------------------------------------- drawing
def put(cv, item, x, y, color, weight=0.15, centre=False):
    """One line from App.line(): kit text with its capitals at y, or a font raster around the same place."""
    if item[0] == "R":
        w, rows = item[1], item[2]
        x = max(X0, CX - w // 2) if centre else x
        y -= max(0, (len(rows) - 8) // 2)
        for dy, row in enumerate(rows):
            for dx, ch in enumerate(row[:X1 + 1 - x]):
                if ch != "0":
                    cv.blend(x + dx, y + dy, color, int(ch, 16) / 15.0)
    elif centre:
        csmooth(cv, item[1], y, item[2], color, weight)
    else:
        draw_smooth(cv, item[1], x, y, item[2], color, weight)

def sheet_of(paper):
    tone, ink, faint, red = PAPERS[paper]
    cv = Canvas()
    viz_paper(cv, tone)
    return cv, ink, faint, red

def rule(cv, y, color, thick=1):
    cv.rect(23, y, 115, thick, color)

def page_picture(p, paper, hint):
    cv, ink, faint, red = sheet_of(paper)
    if p["page"] == 0:
        csmooth(cv, "MOST READ", 3, 10, ink, 0.21)
        rule(cv, 14, ink, 2)
        draw_text(cv, "%s WIKIPEDIA" % p["lang"], 23, 17, 1, faint)
        rtext(cv, p["date"][:-5], 137, 17, 1, faint)
        rule(cv, 26, faint)
        head, rows = p["head"], p["rows"]
        tall = any(title[0] == "R" for _, title, _ in rows)     # Windows-font rows are taller than the kit's
        roomy = tall and len(head) == 1                         # short headline: the foot of the page moves up
        if head[0][0] == "R":
            for i, ln in enumerate(head):
                put(cv, ln, 23, (35 if roomy else 37) if len(head) == 1 else 33 + i * 15, ink, 0.18, True)
        elif len(head) == 1:
            put(cv, head[0], 23, (40 if roomy else 44) - head[0][2] // 2, ink, 0.18, True)
        else:
            size = head[0][2]
            for i, ln in enumerate(head):
                put(cv, ln, 23, (42 - size if len(head) == 2 else 29) + i * (size + 3), ink, 0.18, True)
        csmooth(cv, "NO.1  -  %s VIEWS" % p["views"], 51 if roomy else 61, 6, red, 0.18)
        rule(cv, 58 if roomy else 68, ink)
        places = (62, 75) if roomy else (73,) if tall else (70, 78)
        for y, (rank, title, views) in zip(places, rows):
            draw_smooth(cv, str(rank), 23, y, 6, red, 0.19)
            put(cv, title, 30, y, ink, 0.17)
            rsmooth(cv, views, 137, y, 6, faint, 0.17)
    else:
        draw_smooth(cv, "MOST READ", 23, 2, 7, ink, 0.21)
        rsmooth(cv, "PAGE %d" % (p["page"] + 1), 137, 2, 7, faint, 0.16)
        rule(cv, 10, ink)
        for i, (rank, title, views, wide) in enumerate(p["rows"]):
            y = 12 + i * 19
            csmooth(cv, str(rank), y + 2, 10, red, 0.19, 29)
            put(cv, title, 40, y + 1, ink, 0.17)
            thick = 2 if title[0] == "R" else 3                  # a lower, thinner bar under Windows-font text
            cv.rect(40, y + 15 - thick, wide, thick, viz_mix(PAPERS[paper][0], red, 0.55))
            rtext(cv, views, 137, y + 10, 1, faint)
            if i < 3:
                rule(cv, y + 18, viz_mix(PAPERS[paper][0], faint, 0.5))
    if hint:
        cv.rrect(36, 75, 88, 11, 5, ink)
        ctext(cv, "INS > PAGE", 77, 1, PAPERS[paper][0])
    return cv

def render(s):
    if s["state"] != "ok":
        cv, ink, faint, red = sheet_of(s["paper"])
        csmooth(cv, "MOST READ", 8, 11, ink, 0.21)
        rule(cv, 23, ink, 2)
        rule(cv, 26, ink)
        if s["state"] == "wait":
            csmooth(cv, "PRINTING" + "." * s["t"], 42, 10, ink, 0.17)
        else:
            csmooth(cv, "NO EDITION", 37, 10, red, 0.19)
            ctext(cv, plain(s["err"])[:18], 53, 1, faint)
        for i in range(4):
            cv.rect(23, 66 + i * 5, 115 if i < 3 else 70, 2, viz_mix(PAPERS[s["paper"]][0], faint, 0.55))
        return cv
    cv = page_picture(s["new"], s["paper"], s["hint"])
    if s["old"] and s["turn"] < 1:
        old = page_picture(s["old"], s["paper"], False)
        fold = X1 + 1 - int(VIZ_W * max(0.12, s["turn"]))     # the old leaf is pulled to the left, showing the new one
        for y in range(H):
            i = (y * W + X0) * 3
            cv.px[i:i + max(0, fold - X0) * 3] = old.px[i:i + max(0, fold - X0) * 3]
        curl = min(14, fold - X0, X1 + 1 - fold)
        tone = PAPERS[s["paper"]][0]
        for k in range(curl):
            cv.rect(fold - k - 1, 0, 1, H, viz_mix(tone, (255, 252, 240) if s["paper"] == "day" else (90, 84, 74),
                                                   1 - k / float(curl)))
        for k in range(min(7, X1 + 1 - fold)):
            viz_shade(cv, 0.6 + 0.06 * k, range(H), fold + k, fold + k)
    return cv

# ---------------------------------------------------------------- sample data (invented articles and figures)
SAMPLE_NOW = 1_798_221_600.0                               # 2026-12-25 18:00 UTC
SAMPLE_TITLES = ("Winter_solstice", "Imaginary_Comet", "The_Paper_Lighthouse", "Snow_leopard", "Sample_City_Marathon",
                 "Aurora", "Gingerbread", "Example_Island", "History_of_skiing", "Reindeer", "Mock_Film_Festival",
                 "Tide_clock", "Poinsettia", "Northern_Lights_Express")

def sample_doc(titles=SAMPLE_TITLES):
    arts = [{"article": "Main_Page", "views": 6000000, "rank": 1},
            {"article": "Special:Search", "views": 900000, "rank": 2}]
    arts += [{"article": t, "views": int(1240000 / (1 + i * 0.55)), "rank": i + 3} for i, t in enumerate(titles)]
    return {"items": [{"project": "en.wikipedia", "access": "all-access", "year": "2026", "month": "12", "day": "24",
                       "articles": arts}]}

def fed(page=0, prev=0, since=-9, paper="day", data=True, err="", lang="en", doc=None, text=None):
    opts = dict(OPTIONS, rotate=0, paper=paper, lang=lang)
    a = App(now=lambda: SAMPLE_NOW, persist=False, fetch=lambda url: sample_doc(), options=lambda: dict(opts), text=text)
    a.hint_until, a.page, a.prev, a.since = 0.0, page, prev, SAMPLE_NOW + since
    if data:
        a.poller.data = (lang, parse(doc or sample_doc()), SAMPLE_NOW)
    a.poller.err = err
    return a

def previews():
    return [("1_front.png", fed().snapshot()), ("2_inside.png", fed(1).snapshot()),
            ("3_night.png", fed(paper="night").snapshot())]

def demo():
    frames = [fed().snapshot()] * 3
    for page, prev in ((1, 0), (2, 1)):
        frames += [fed(page, prev, -v).snapshot() for v in (0.0, 0.6, 1.1)]
        frames += [fed(page, prev).snapshot()] * 3
    frames += [fed(0, 2, -v).snapshot() for v in (0.0, 0.6, 1.1)]
    frames += [fed().snapshot()] * 2
    return frames

class BoxText:
    """For the checks: every character a full box."""
    def width(self, s, px):
        return px * len(s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("wikitrend sim FAIL:", name, "got", repr(got), "want", repr(want))
    bad = ["Main_Page", "Special:Search", "Wikipedia:首页", "特殊:搜索", "Portal:Current_events", "Pornography",
           "Sex_position", "XXX", "AV女優", "Spezial:Suche", "index.html", "-"]
    good = ["Star_Trek:_Discovery", "Essex", "Sussex_Wildlife", "Analysis", "冬至", "Winter", "2001:_A_Space_Odyssey",
            "Homosexuality", "Asexuality", "Nudelsuppe", "\u30d4\u30a8\u30ed"]
    check("left out", [t for t in bad if wanted(t)], [])
    check("kept", [t for t in good if not wanted(t)], [])
    d = parse(sample_doc(("Sex_position",) + SAMPLE_TITLES))
    check("parse", (d["date"], len(d["items"]), d["items"][0][0]), ((2026, 12, 24), 13, "Winter solstice"))
    for junk in ({}, {"items": []}, {"items": [{"year": "2026", "month": "1", "day": "1", "articles": []}]}):
        try:
            parse(junk)
            check("rejects", junk, "ValueError")
        except ValueError:
            pass
    wild = {"items": [{"year": "2026", "month": "1", "day": "2", "articles": [
        {"article": "Huge", "views": 10 ** 400}, {"article": "q" * 5000, "views": 0}, {"article": "B", "views": 0}]}]}
    check("absurd values", ([len(t) for t, _ in parse(wild)["items"]], fed(1, doc=wild).snapshot()["new"]["rows"][0][3]),
          ([120, 1], 0))
    check("views", [views_words(v) for v in (9500, 48210, 1_240_000)], ["9,500", "48K", "1.2M"])
    # titles of the kinds found in the live rankings of 2026-12: talk pages, Spanish annexes, adult subjects
    check("talk and user pages", [t for t in ("Discussioni_Wikipedia:2_milioni_di_voci", "Usuário_Discussão:X",
                                              "Especial:Buscar", "특수:최근바뀜", "Datei:Map.svg") if wanted(t)], [])
    check("adult titles", [t for t in ("Zoofilia", "Position_sexuelle", "Sexe", "Vulva", "Brazzers", "Rule_34", "성교_체위",
                                       "여성_사정", "질", "69_(체위)", "オナニー", "女陰", "Masturbação") if wanted(t)], [])
    check("more of them", [t for t in ("커닐링구스", "펠라티오", "오르가슴", "대음순", "음문", "보지", "Pene_humano", "Pênis", "Felação",
                                       "Penetrazione_sessuale", "구강성교") if wanted(t)], [])
    check("near misses stay", [t for t in ("안성기", "성교육", "대한성공회", "청주여성교도소", "표음문자", "Essex", "Jumanji_:_Bienvenue",
                                           "Talk_to_Me:_Soundtrack") if not wanted(t)], [])
    annex = {"items": [{"project": "es.wikipedia", "access": "all-access", "year": "2026", "month": "12", "day": "24",
                        "articles": [{"article": "Wikipedia:Portada", "views": 90, "rank": 1},
                                     {"article": "Anexo:Filmograf\u00eda_de_Nadie", "views": 80, "rank": 2},
                                     {"article": "Anexo:Sexo", "views": 70, "rank": 3}]}]}
    check("annex lists are articles", parse(annex)["items"], [["Filmograf\u00eda de Nadie", 80]])
    title = "Mar\u00eda_Antonieta_Cayetana_\u00c1lvarez_de_Toledo_y_Peralta"
    long_name = fed(doc=sample_doc((title, "B"))).snapshot()["new"]["head"]
    check("a long name takes three lines, uncut", (len(long_name), " ".join(x[1] for x in long_name)),
          (3, "MARIA ANTONIETA CAYETANA ALVAREZ DE TOLEDO Y PERALTA"))
    two = fed(doc=sample_doc(("\u53f0" * 12, "\u96d9", "\u8b66")), lang="zh", text=BoxText()).snapshot()
    check("a long headline in another script takes two lines", [x[0] for x in two["new"]["head"]], ["R", "R"])
    class InkText(BoxText):                                    # ink where a CJK font has it: rows 1 to 11 of the box
        def raster(self, s, px):
            w = self.width(s, px)
            return w, tuple(("f" if 1 <= y <= 11 else "0") * w for y in range(px + 4))
    short = fed(doc=sample_doc(("\u53f0", "\u96d9", "\u8b66")), lang="zh", text=InkText()).snapshot()
    ink = bytes(PAPERS["day"][1][::-1])
    cv = render(short)
    lit = [y for y in range(69 - 10, H) if cv.px[(y * W + 33) * 3:(y * W + 33) * 3 + 3] == ink]
    check("two font rows under the headline, apart and on screen", (len(lit), sum(b - a > 1 for a, b in zip(lit, lit[1:]))),
          (22, 1))
    wide = fed(doc=sample_doc(("A",) + ("\u53f0" * 20,) * 4), lang="zh", text=BoxText())
    wide.on_key("F13")
    check("long font titles end before their counts",
          [40 + t[1] <= 137 - text_width(v, 1) for _, t, v, _ in wide.snapshot()["new"]["rows"]], [True] * 4)
    asked = []
    class NotYet(OSError):
        code = 404
    def fetch(url):
        asked.append(url[-10:])
        if len(asked) == 1:
            raise NotYet()
        return sample_doc()
    check("falls back a day", (fetch_top("en", SAMPLE_NOW, fetch)["date"], asked), ((2026, 12, 24), ["2026/12/24",
                                                                                         "2026/12/23"]))
    a = fed()
    a.on_key("F13")
    check("next page turns", (a.snapshot()["new"]["page"], a.snapshot()["turn"]), (1, 0.0))
    a.on_key("F14"); a.on_key("F14")
    check("wraps", a.snapshot()["new"]["page"], 3)
    a.on_key("F15")
    check("front", a.snapshot()["new"]["page"], 0)
    check("ranks", [r[0] for r in fed(3).snapshot()["new"]["rows"]], [10, 11, 12, 13])
    cjk = sample_doc(("冬至", "聖誕節", "極光"))
    s = fed(doc=cjk, lang="zh", text=BoxText()).snapshot()
    check("font text", (s["new"]["head"][0][0], s["new"]["rows"][0][1][0]), ("R", "R"))
    nofont = fed(doc=cjk, lang="zh")
    nofont.text_ready = True
    check("no font fallback", nofont.snapshot()["new"]["head"][0][1][:4], "(NO ")
    other = fed()
    other.poller.data = ("de",) + other.poller.data[1:]
    check("other language is not shown", other.snapshot()["state"], "wait")
    check("states", (fed(data=False).snapshot()["state"], fed(data=False, err="URLError").snapshot()["state"]),
          ("wait", "error"))
    long = sample_doc(("Supercalifragilisticexpialidocious_and_other_very_long_words_indeed", "A" * 60, "B " * 40))
    every = demo() + [fed(data=False).snapshot(), fed(data=False, err="X").snapshot(), s,
                      fed(1, doc=cjk, lang="zh", text=BoxText()).snapshot(), fed(doc=long).snapshot(),
                      fed(1, doc=long).snapshot(), dict(fed().snapshot(), hint=True), fed(1, paper="night").snapshot()]
    for i, f in enumerate(every):
        cv = render(f)
        lit = [x for x in range(W) for y in range(H) if any(cv.px[(y * W + x) * 3:(y * W + x) * 3 + 3])]
        check("safe area %d" % i, (min(lit) >= X0, max(lit) <= X1), (True, True))
    check("keys are chords only", (sorted(KEYS) == [0x7C, 0x7D, 0x7E], QUIT_KEY), (True, False))
    if ok:
        print("wikitrend sim: ok")
    return ok
