"""ROG AZOTH II message board.

Shows the text of a file named message.txt that you put in the app's data folder: a note to yourself, a list,
a notice for whoever walks past. Small text is 19 characters by 8 lines, large text 9 by 4; a longer text is
split into screens. The file is read again whenever it is saved. The screen has capital letters, digits and a
few signs only: lower case is shown as upper case and anything else as a space.
Keys (only these are swallowed, normal typing is untouched):
  F9 next screen   F10 small / large text   F11 turn the screens by itself: OFF / every 5 s / every 10 s   F12 quit
The first 4000 characters are used. UTF-8 (with or without a byte order mark) is expected; UTF-16 with a mark and
the Windows code page are understood too.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: unicodedata
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F9"}
NAME = "message.txt"
SIZES = ((19, 8, 1, 9), (9, 4, 2, 18))         # small and large: columns, lines, text scale, line pitch
AUTO = (0, 5, 10)                              # seconds per screen; 0 = turn with F9 only
MAX_CHARS = 4000
MAX_BYTES = 4 * MAX_CHARS + 4                  # a UTF-8 character takes up to four bytes
ALIAS = {"\u2018": "'", "\u2019": "'", "`": "'", "\u00b4": "'", '"': "'", "\u201c": "'", "\u201d": "'", "\u300c": "'",
         "\u300d": "'", "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u2010": "-", "~": "-", "\u3002": ".", "\u3001": ",",
         "\u00d7": "*", "\u00f8": "O", "\u00d8": "O", "\u0111": "D", "\u0142": "L", "\u00e6": "AE", "\u00c6": "AE"}
HELP = {"nofile": "PUT MESSAGE.TXT IN THE APP'S DATA FOLDER. ITS TEXT IS SHOWN HERE.",
        "nochars": "MESSAGE.TXT HAS NO TEXT THIS SCREEN CAN SHOW. USE A-Z, 0-9 AND SIMPLE SIGNS."}

def decode(raw, ansi="mbcs"):
    """The bytes of the file -> text. UTF-8 with or without a byte order mark; UTF-16 if it starts with that mark;
    otherwise the Windows code page (`mbcs`, so that a Big5 file does not turn into random letters), and Latin-1
    where that is missing or does not fit."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw[:len(raw) // 2 * 2].decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        if len(raw) >= MAX_BYTES and e.start >= len(raw) - 3:      # the read limit cut the last character in two
            return raw[:e.start].decode("utf-8-sig", "replace")
    try:
        return raw.decode(ansi)
    except (LookupError, UnicodeDecodeError):
        return raw.decode("latin-1")

def plain(text):
    """Text -> what the screen's font can draw: upper case, accents dropped, full-width forms made narrow, and a
    space for every character that is left over. Line breaks stay."""
    out = []
    for ch in text[:MAX_CHARS].replace("\r\n", "\n").replace("\r", "\n"):
        if ch == "\n":
            out.append(ch)
            continue
        for c in unicodedata.normalize("NFKD", ALIAS.get(ch, ch)).upper():
            if not unicodedata.combining(c):
                c = ALIAS.get(c, c)
                out.append(c if c in FONT else " ")
    return "".join(out)

def layout(text, cols, rows):
    """Drawable text -> screens, each a list of at most `rows` lines of at most `cols` characters. Every line of the
    file is wrapped on its own. An empty line stays as a paragraph break (several count as one), except at the
    top or the bottom of a screen."""
    lines = []
    for raw in text.split("\n"):
        part = wrap_text(raw, cols)
        if part:
            lines += part
        elif lines and lines[-1]:
            lines.append("")
    pages, cur = [], []
    for ln in lines:
        if ln or cur:
            cur.append(ln)
        if len(cur) == rows:
            pages.append(cur); cur = []
    pages.append(cur)
    for p in pages:
        while p and not p[-1]:
            p.pop()
    return [p for p in pages if p]

def folder_text(path):
    """The folder of the file as far as the font can show it: its last 38 characters, two lines of small text."""
    s = os.path.dirname(os.path.abspath(path)).replace("\\", "/").upper()
    s = "".join(c if c in FONT or c == " " else "?" for c in s)
    return "..." + s[-35:] if len(s) > 38 else s

class App:
    def __init__(self, path=None, mono=time.monotonic, persist=True, saved=None, text=None):
        """path: the file to show (default: message.txt in the data folder; without `persist` no file at all).
        text: a fixed text instead of a file, for the sample screens."""
        self.mono, self.persist = mono, persist
        if text is not None:
            path = None
        elif path is None and persist:
            path = os.path.join(os.path.dirname(SAVE), NAME)
        self.path = path
        self.where = folder_text(path) if path else ""
        d = {"big": False, "auto": 0}
        d = saved if saved is not None else load_settings(d) if persist else d
        d = d if isinstance(d, dict) else {}
        self.big = d.get("big") is True
        self.auto = d["auto"] if type(d.get("auto")) is int and 0 <= d["auto"] < len(AUTO) else 0
        self.sig = None                        # time stamp and size of the file when it was last read
        self.text, self.empty = "", "nofile"
        self.pages, self.page = [], 0
        now = mono()
        self.next_check, self.turn_at = now, now + AUTO[self.auto]
        self.hint_until, self.hint_key = now + 8, ""
        if text is not None:
            self._set(text)
    def start(self): pass
    def stop(self): pass
    def _set(self, text):
        """A new text: lay it out and start at its first screen."""
        self.text = plain(text)
        self.empty = "" if self.text.strip() else "nochars" if text.strip() else "nofile"
        self.pages, self.page = layout(self.text, *SIZES[self.big][:2]), 0
        self.turn_at = self.mono() + AUTO[self.auto]
    def _check(self):
        """Read the file again when its time stamp or size has changed; forget the text when the file is gone."""
        try:
            st = os.stat(self.path)
            sig = (st.st_mtime, st.st_size)
        except OSError:
            sig = None
        if sig == self.sig:
            return
        raw = b""
        if sig:
            try:
                with open(self.path, "rb") as f:
                    raw = f.read(MAX_BYTES)
            except OSError:
                return                         # locked while it is being saved: keep the old text and try again
        self.sig = sig
        self._set(decode(raw))
    def on_key(self, key):
        now, n = self.mono(), len(self.pages)
        if key == "F9":
            if n:
                self.page = (self.page + 1) % n
        elif key == "F10":
            self.big = not self.big
            self.pages = layout(self.text, *SIZES[self.big][:2])
            self.page = self.page * len(self.pages) // n if n else 0       # about the same place in the text
        elif key == "F11":
            self.auto = (self.auto + 1) % len(AUTO)
        self.turn_at = now + AUTO[self.auto]                               # a key gives the screen its full time again
        self.hint_until, self.hint_key = now + 5, key
        if self.persist and key != "F9":
            save_settings({"big": self.big, "auto": self.auto})
    def snapshot(self):
        now = self.mono()
        if self.path and now >= self.next_check:                           # look at the file once a second at most
            self.next_check = now + 1.0
            self._check()
        n, secs = len(self.pages), AUTO[self.auto]
        if secs and n > 1 and now >= self.turn_at:
            self.page, self.turn_at = (self.page + 1) % n, now + secs
        left = self.hint_until - now                   # two hint lines in turn; after F11 its line comes at once
        return dict(big=self.big, lines=self.pages[self.page] if n else [], page=self.page + 1 if n else 0, pages=n,
                    auto=secs, empty=self.empty, where=self.where if self.empty == "nofile" else "",
                    hint=0 if left <= 0 else 2 if left <= 2.5 or self.hint_key == "F11" else 1)

ACCENT = SYS_YELLOW
TYPE = ((10, 9, 8, 7), (18, 16, 14, 12, 11, 10, 9, 8, 7))     # sizes to try for small and for large text, largest first

def block(lines, size):
    """(height, line pitch) of the lines at a size; an empty line, a paragraph break, takes half a line."""
    pitch = size + max(2, int(size * 0.3 + 0.5))
    return sum(pitch if ln else pitch // 2 for ln in lines) - (pitch - size), pitch

def cut_px(s, width, size, rows):
    """A folder cut into at most `rows` lines of `width` pixels, broken after a slash where possible; if it is too
    long its start is dropped, folder by folder."""
    bits = s.split("/")
    parts = [b + "/" for b in bits[:-1]] + bits[-1:]
    while True:
        lines, cur = [], ""
        for part in parts:
            if cur and smooth_width(cur + part, size) > width:
                lines.append(cur); cur = ""
            for ch in part:                                    # a name longer than a line is cut where the line ends
                if cur and smooth_width(cur + ch, size) > width:
                    lines.append(cur); cur = ""
                cur += ch
        lines.append(cur)
        if len(lines) <= rows or len(parts) < 3:
            return lines[-rows:]
        parts = [".../"] + parts[2 if parts[0] == ".../" else 1:]

def wrap_px(s, width, size):
    """Words wrapped into lines of at most `width` pixels."""
    lines, cur = [], ""
    for word in s.split():
        if cur and smooth_width(cur + " " + word, size) > width:
            lines.append(cur); cur = word
        else:
            cur = cur + " " + word if cur else word
    return lines + [cur] if cur else lines

def render(s):
    cv = Canvas()
    rows = SIZES[s["big"]][1]
    more = s["pages"] > 1
    auto = "AUTO %dS" % s["auto"] if s["auto"] else "AUTO OFF"
    pos = "%d/%d" % (s["page"], s["pages"]) if more else ""
    room = R - L + 1 - (smooth_width(pos, 7) + 6 if more else 0)   # pixels left of the screen number
    nxt, grow, turn = (ins_label(k, INS_KEYS) for k in ("F9", "F10", "F11"))
    if s["hint"] == 1: left = ("%s NEXT  %s SIZE" % (nxt, grow), "%s  %s SIZE" % (nxt, grow), grow + " SIZE")
    elif s["hint"]: left = (turn + " " + auto, auto)
    else: left = (auto if s["auto"] and more else "",)
    left = next((t for t in left if smooth_width(t, 7) <= room), "")
    foot = bool(left or more)
    if s["lines"]:
        lines = s["lines"][:rows]
        high = (73 if foot else 84) - 2                        # without a bottom line the text may use its room too
        for size in TYPE[s["big"]]:                            # as large as the widest line and the line count allow
            h, pitch = block(lines, size)
            if h <= high and max(smooth_width(ln, size) for ln in lines) <= R - L + 1:
                break
        y = 2 if more else 2 + (high - h) // 2                 # a short note sits in the middle
        for ln in lines:
            if smooth_width(ln, size) <= R - L + 1:
                draw_smooth(cv, ln, L, y, size, LABEL, 0.15)
            else:                                              # a line of very wide letters: the narrow pixel font
                draw_text(cv, ln[:19], L, y, 1, LABEL)
            y += pitch if ln else pitch // 2
    else:
        header(cv, "MESSAGE BOARD", ACCENT)
        y, size = 14, 7 if s["where"] else 8                   # larger when no folder has to be shown below
        for ln in wrap_px(HELP.get(s["empty"], HELP["nofile"]), R - L + 1, size)[:6]:
            draw_smooth(cv, ln, L, y, size, LABEL, 0.15)
            y += size + 3
        if s["where"]:                                         # the folder, on a card of its own
            cv.rrect(X0, y, X1 - X0 + 1, 73 - y, 5, GRAY6)
            for i, ln in enumerate(cut_px(s["where"], R - L - 5, 7, 2)):
                draw_smooth(cv, ln, L + 3, y + (73 - y - 17) // 2 + i * 10, 7, SYS_TEAL, 0.15)
    if foot:                                                   # the last line: keys or page turning, and where we are
        draw_smooth(cv, left, L, 77, 7, GRAY1, 0.15)
        rsmooth(cv, pos, R, 77, 7, LABEL2, 0.15)
    return cv

class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

SAMPLE = ("Team notes - 2 Dec\n\nStand-up is at 10:30 today. Deploy freeze from Friday noon.\n\n"
          "Lunch order: reply by 11:00!\n\nGuest wifi code: AZOTH-2026. The printer on floor 3 works again.\n\n"
          "Next week: demo day on Thursday, bring your laptop.")

def previews():
    c = FakeClock()
    a = App(mono=c, persist=False, text=SAMPLE)
    a.hint_until = 0
    one = a.snapshot()
    b = App(mono=c, persist=False, saved={"big": True, "auto": 1}, text="In a call\n\nBack at 15:30\n\nPlease knock first")
    b.hint_until = 0
    two = b.snapshot()
    three = App(mono=c, persist=False).snapshot()              # no file: what to do, and the key hint
    return [("1_small_text.png", one), ("2_large_text.png", two), ("3_no_file.png", three)]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # text the font can draw
    check("upper case; what cannot be drawn becomes a space", plain("Hello, w\u00f6rld {x} [y] ~ 100% @home\tok"),
          "HELLO, WORLD  X   Y  - 100%  HOME OK")
    fancy = "caf\u00e9 \u201cna\u00efve\u201d \u2013 it\u2019s \uff21\uff22\uff23\uff01 25\u2103 \u00df"
    check("accents, quotes, dashes, full-width forms", plain(fancy), "CAFE 'NAIVE' - IT'S ABC! 25\u00b0C SS")
    check("Chinese has no glyphs here", plain("\u4f60\u597d ok \u3002"), "   OK .")
    check("line ends", plain("a\r\nb\rc\n\nd"), "A\nB\nC\n\nD")
    check("at most 4000 characters", len(plain("x" * 5000)), MAX_CHARS)
    check("every drawn character is in the font", [c for c in plain("".join(map(chr, range(1, 1500)))) if c not in FONT
                                                   and c not in " \n"], [])
    # bytes -> text
    check("UTF-8", decode("gr\u00fc\u00df dich".encode("utf-8")), "gr\u00fc\u00df dich")
    check("UTF-8 with a byte order mark", decode(b"\xef\xbb\xbfhi \xe4\xbd\xa0"), "hi \u4f60")
    check("not UTF-8: Latin-1", decode(b"caf\xe9 \xa35", ansi="no-such-codec"), "caf\u00e9 \u00a35")
    check("not UTF-8: the Windows code page when it fits", plain(decode("ok \u4f60\u597d 123".encode("cp950"), ansi="cp950")),
          "OK    123")
    check("UTF-16 with a mark", (decode("hi \u00e9".encode("utf-16")), decode(b"\xfe\xff\x00h\x00i\x00")), ("hi \u00e9", "hi"))
    cut = ("x" * (MAX_BYTES - 2) + "\u4f60").encode("utf-8")[:MAX_BYTES]
    check("a character cut in two by the read limit", decode(cut), "x" * (MAX_BYTES - 2))
    # wrapping and screens
    text = plain("one two three four five six seven\n\n\n\neight\nnine ten\n" + "abcdefghijklmnopqrstuvwxyz\n\n")
    check("small: wrapped at 19, blank lines kept once",
          layout(text, 19, 8),
          [["ONE TWO THREE FOUR", "FIVE SIX SEVEN", "", "EIGHT", "NINE TEN", "ABCDEFGHIJKLMNOPQRS", "TUVWXYZ"]])
    check("large: 9 by 4, no blank line at the top or bottom of a screen", layout(text, 9, 4),
          [["ONE TWO", "THREE", "FOUR FIVE", "SIX SEVEN"], ["EIGHT", "NINE TEN", "ABCDEFGHI", "JKLMNOPQR"], ["STUVWXYZ"]])
    check("nothing to show", [layout(plain(x), 19, 8) for x in ("", "\n\n \n", "\u4f60\u597d")], [[], [], []])
    long = layout(plain("word " * 800), 19, 8)
    check("a long text: full screens", (len(long), {len(p) for p in long}, max(len(ln) for p in long for ln in p)),
          (25, {8}, 19))
    check("4000 characters in large text", len(layout(plain("ab cd " * 700), 9, 4)), 112)
    # the app without a file
    c = FakeClock()
    a = App(mono=c, persist=False)
    s = a.snapshot()
    check("no path without persist: instructions, the disk is not touched",
          (a.path, s["lines"], s["pages"], s["page"], s["empty"], s["where"], s["hint"]), (None, [], 0, 0, "nofile", "", 1))
    a.on_key("F9"); a.on_key("F10"); a.on_key("F11")
    render(a.snapshot())
    b = App(mono=c, persist=False, text="\u4f60\u597d")
    check("text without a single drawable character", (b.snapshot()["empty"], b.snapshot()["lines"]), ("nochars", []))
    render(b.snapshot())
    # the app with a file
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, NAME)
        stamp = [1700000000]
        def write(data):
            with open(path, "wb") as f:
                f.write(data)
            stamp[0] += 10                                     # a new time stamp, whatever the file system's clock does
            os.utime(path, (stamp[0], stamp[0]))
        a = App(path, c, persist=False)
        s = a.snapshot()
        check("no file yet", (s["empty"], s["lines"], s["where"] != ""), ("nofile", [], True))
        render(s)
        write(b"")
        c.t += 1; s = a.snapshot()
        check("an empty file", (s["empty"], s["pages"]), ("nofile", 0))
        write(("line %d\n" * 20 % tuple(range(1, 21))).encode())
        s = a.snapshot()
        check("the file is looked at once a second at most", s["pages"], 0)
        c.t += 1; s = a.snapshot()
        check("the file appears", (s["empty"], s["lines"][0], len(s["lines"]), s["page"], s["pages"]), ("", "LINE 1", 8, 1, 3))
        a.on_key("F9"); a.on_key("F9")
        s = a.snapshot()
        check("F9: next screen", (s["lines"], s["page"]), (["LINE 17", "LINE 18", "LINE 19", "LINE 20"], 3))
        a.on_key("F9")
        check("F9 wraps", a.snapshot()["page"], 1)
        a.on_key("F9"); a.on_key("F10")
        s = a.snapshot()
        check("F10: large text, about the same place", (s["big"], s["lines"], s["page"], s["pages"]),
              (True, ["LINE 5", "LINE 6", "LINE 7", "LINE 8"], 2, 5))
        render(s)
        a.on_key("F10")
        check("F10 again: small text", (a.snapshot()["big"], a.snapshot()["page"], a.snapshot()["pages"]), (False, 1, 3))
        # turning by itself
        c.t += 60
        check("AUTO OFF: the screen stays", a.snapshot()["page"], 1)
        a.on_key("F11")
        s = a.snapshot()
        check("F11: every 5 s, and the hint says so at once", (s["auto"], s["page"], s["hint"]), (5, 1, 2))
        c.t += 4.9; check("not before 5 s", a.snapshot()["page"], 1)
        c.t += 0.2; check("after 5 s", a.snapshot()["page"], 2)
        c.t += 5; check("and again", a.snapshot()["page"], 3)
        c.t += 5; check("round to the first screen", a.snapshot()["page"], 1)
        c.t += 3; a.on_key("F9"); c.t += 4
        check("after F9 the screen gets its full time", a.snapshot()["page"], 2)
        c.t += 1.1; check("then it goes on", a.snapshot()["page"], 3)
        a.on_key("F11"); c.t += 9.9
        check("every 10 s", (a.snapshot()["auto"], a.snapshot()["page"]), (10, 3))
        c.t += 0.2; check("after 10 s", a.snapshot()["page"], 1)
        a.on_key("F11"); c.t += 100
        check("OFF again", (a.snapshot()["auto"], a.snapshot()["page"], a.snapshot()["hint"]), (0, 1, 0))
        # the file changes
        a.on_key("F9"); a.on_key("F11")
        write("\ufeffNew text: caf\u00e9 \u4f60\u597d\n\n2nd paragraph".encode("utf-8"))
        c.t += 1.5; s = a.snapshot()
        check("a changed file is read again, from its first screen", (s["lines"], s["page"], s["pages"]),
              (["NEW TEXT: CAFE", "", "2ND PARAGRAPH"], 1, 1))
        c.t += 30
        check("a single screen does not turn", a.snapshot()["page"], 1)
        render(a.snapshot())
        write("\u4f60\u597d\n".encode("utf-8"))
        c.t += 1; s = a.snapshot()
        check("a file without drawable text", (s["empty"], s["lines"], s["where"]), ("nochars", [], ""))
        write(b"x" * 9000)
        c.t += 1; s = a.snapshot()
        check("only the first 4000 characters", (len(a.text), s["pages"]), (MAX_CHARS, 27))
        os.remove(path)
        c.t += 1; s = a.snapshot()
        check("the file is gone", (s["empty"], s["lines"], s["pages"]), ("nofile", [], 0))
        b = App(path, c, persist=False, saved={"big": True, "auto": 2})
        check("saved settings", (b.big, b.auto, b.snapshot()["auto"]), (True, 2, 10))
    check("malformed settings", [(x.big, x.auto) for x in (App(mono=c, persist=False, saved=v) for v in (
        None, [], "x", {}, {"big": 1, "auto": 3}, {"big": "yes", "auto": -1}, {"auto": True}, {"auto": 1.0}))],
          [(False, 0)] * 8)
    check("the folder as the font can show it", (folder_text(os.path.join(os.sep, "a b", "c_d", NAME)).endswith("/A B/C_D"),
                                                 len(folder_text(os.path.join(os.sep, "x" * 60, NAME)))), (True, 38))
    for hint in (0, 1, 2):
        for auto in (0, 5):
            render(dict(a.snapshot(), hint=hint, auto=auto, pages=134, page=100, lines=["W" * 19] * 8))
            render(dict(a.snapshot(), hint=hint, auto=auto, pages=2, page=1, lines=["W" * 9] * 4, big=True))
    for _, sn in previews():
        render(sn)
    print("messageboard sim:", "ok" if ok else "FAILED")
    return ok
