"""ROG AZOTH II clipboard.

What is on the clipboard right now: for text its length in characters, words and lines; for anything else just
IMAGE, FILES or EMPTY. A short preview of the text (its first two lines) can be switched on.
PRIVACY: the preview is OFF every time the app starts and only counts are shown. Nothing is ever written to disk
and nothing leaves this PC; the text itself is dropped as soon as it has been counted (only the two cleaned preview
lines stay in memory). Anything that looks like a password or key (no spaces, 12 or more characters, letters mixed
with digits or symbols) is masked even with the preview on.
Keys (only these are swallowed, normal typing is untouched):
  F9 clear the clipboard (press twice within 5 s)   F11 preview on / off   F12 quit
The clipboard is read through Windows (user32), and only when its sequence number says it has changed.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x78: "F9", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F11", "INS+DEL": "F9"}    # a plain INS only shows or hides the preview; clearing needs INS+DEL twice
POLL_S, CONFIRM_S = 0.5, 5
CAP = 2000000                  # characters read at most; a longer text is shown as "2M+"
HEAD = 600                     # the preview only ever looks at this much of the start of the text
PREVIEW_W = 107                # pixels a preview line may take

class Clip:
    """The Windows clipboard. Every method answers None when it cannot (not Windows, or another program holds it)."""
    def __init__(self):
        self.u = self.k = None
        self.tried = False
    def _load(self):
        self.tried = True
        if os.name != "nt":
            return
        try:
            u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
            V, I, U = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32   # handles and pointers are 64 bits wide: c_void_p
            for fn, args, res in ((u.GetClipboardSequenceNumber, [], U), (u.OpenClipboard, [V], I),
                                  (u.CloseClipboard, [], I), (u.EmptyClipboard, [], I), (u.CountClipboardFormats, [], I),
                                  (u.IsClipboardFormatAvailable, [U], I), (u.GetClipboardData, [U], V),
                                  (k.GlobalLock, [V], V), (k.GlobalUnlock, [V], I), (k.GlobalSize, [V], ctypes.c_size_t)):
                fn.argtypes, fn.restype = args, res
            self.u, self.k = u, k
        except Exception:
            pass
    def _ready(self):
        if not self.tried:
            self._load()
        return self.u is not None
    def seq(self):
        """A number that changes whenever the clipboard does."""
        try:
            return int(self.u.GetClipboardSequenceNumber()) if self._ready() else None
        except Exception:
            return None
    def read(self):
        """(kind, text): kind is text / empty / image / files / other; text only for "text"."""
        if not self._ready():
            return None
        try:
            if not self.u.OpenClipboard(None):
                return None                                    # busy: another program has it open
            try:
                if self.u.IsClipboardFormatAvailable(13):      # CF_UNICODETEXT
                    h = self.u.GetClipboardData(13)            # owned by the clipboard: never freed here
                    p = self.k.GlobalLock(h) if h else None
                    if not p:
                        return "other", ""
                    try:
                        n = min(self.k.GlobalSize(h) // 2, CAP)        # never read past the block
                        text = ctypes.wstring_at(p, n).split("\0", 1)[0]
                    finally:
                        self.k.GlobalUnlock(h)
                    return ("text", text) if text else ("empty", "")
                for fmt, kind in ((15, "files"), (8, "image"), (2, "image")):      # CF_HDROP, CF_DIB, CF_BITMAP
                    if self.u.IsClipboardFormatAvailable(fmt):
                        return kind, ""
                return ("other" if self.u.CountClipboardFormats() else "empty"), ""
            finally:
                self.u.CloseClipboard()
        except Exception:
            return None
    def clear(self):
        if not self._ready():
            return None
        try:
            if not self.u.OpenClipboard(None):
                return None
            try:
                return bool(self.u.EmptyClipboard())
            finally:
                self.u.CloseClipboard()
        except Exception:
            return None

def looks_secret(w):
    """A password, token or key: one unbroken run of 12+ characters with letters and digits, or three kinds of
    characters (lower case, upper case, digits, symbols). Plain words and simple web addresses are not."""
    if len(w) < 12 or any(c.isspace() for c in w):
        return False
    lo, up = any(c.islower() for c in w), any(c.isupper() for c in w)
    dg, sy = any(c.isdigit() for c in w), any(not c.isalnum() for c in w)
    return ((lo or up) and dg) or lo + up + dg + sy >= 3

def clean_line(s):
    """A line in the characters the screen has: upper case, anything it cannot draw becomes one '?'."""
    out = []
    for c in s.upper():
        if c in GLYPHS:
            out.append(c)
        elif c.isspace():
            out.append(" ")
        elif not out or out[-1] != "?":
            out.append("?")
    return " ".join("".join(out).split())

def fit_line(s, width=PREVIEW_W, size=8):
    if smooth_width(s, size) <= width:
        return s
    while s and smooth_width(s + "..", size) > width:
        s = s[:-1]
    return s.rstrip() + ".."

def preview_lines(text, n=2):
    """The first n non-blank lines, each word that looks like a secret replaced by ####, cut to the screen."""
    out = []
    for line in text[:HEAD].splitlines():
        words = ["####" if looks_secret(w) else w for w in line.split()]
        if words:
            out.append(fit_line(clean_line(" ".join(words))))
            if len(out) == n:
                break
    return out

def digest(kind, text):
    """Everything the page keeps of a clipboard content: counts and the masked preview, never the text."""
    if kind != "text" or not text:
        return dict(kind=kind if kind != "text" else "empty", chars=0, words=0, lines=0, secret=False, pre=[], big=False)
    secret = looks_secret(text.strip())
    return dict(kind="text", chars=len(text.replace("\r\n", "\n")), words=len(text.split()), lines=len(text.splitlines()) or 1,
                secret=secret, pre=[] if secret else preview_lines(text), big=len(text) >= CAP)

class App:
    def __init__(self, clip=None, mono=time.monotonic, persist=True):
        self.clip, self.mono, self.persist = clip or Clip(), mono, persist       # nothing is saved, whatever persist says
        self.preview = False                                   # off at every start, on purpose
        self.info, self.last_seq, self.next_poll = digest("na", ""), None, 0.0
        m = mono()
        self.armed_until, self.hint_until, self.note, self.note_until = 0.0, m + 8, "", 0.0
        self._poll()
    def start(self): pass
    def stop(self):
        self.info = digest("na", "")
    def _poll(self, force=False):
        m = self.mono()
        if m < self.next_poll and not force:
            return
        self.next_poll = m + POLL_S
        try:
            seq = self.clip.seq()
            if seq is None:
                self.info, self.last_seq = digest("na", ""), None
            elif seq != self.last_seq:
                got = self.clip.read()                         # None: busy, try again at the next poll
                if got is not None:
                    self.info, self.last_seq = digest(*got), seq
        except Exception:
            self.info, self.last_seq = digest("na", ""), None
    def on_key(self, key):
        m = self.mono()
        armed, self.armed_until = m < self.armed_until, 0.0    # any key but the confirming F9 calls it off
        if key == "F9":
            if armed:
                try:
                    done = self.clip.clear()
                except Exception:
                    done = None
                self.note, self.note_until = "CLEARED" if done else "COULD NOT CLEAR", m + 3
                self._poll(True)
            elif self.info["kind"] not in ("na", "empty"):
                self.armed_until = m + CONFIRM_S
        elif key == "F11":
            self.preview = not self.preview
        self.hint_until = m + 5
    def snapshot(self):
        self._poll()
        m, i = self.mono(), self.info
        return dict(kind=i["kind"], chars=i["chars"], words=i["words"], lines=i["lines"], secret=i["secret"], big=i["big"],
                    preview=self.preview, pre=list(i["pre"]) if self.preview else [], armed=m < self.armed_until,
                    note=self.note if m < self.note_until else "", hint=m < self.hint_until)

ACCENT = SYS_TEAL
KIND_TEXT = {"image": ("IMAGE", "A PICTURE IS COPIED"), "files": ("FILES", "FILES ARE COPIED"),
             "other": ("DATA", "NOT TEXT"), "empty": ("EMPTY", "NOTHING IS COPIED"), "na": ("--", "CANNOT BE READ HERE")}

def short(n):
    if n < 10000:
        return "%d" % n
    return "%.1fK" % (n / 1000.0) if n < 100000 else "%dK" % (n // 1000) if n < 1000000 else "%.1fM" % (n / 1e6)

def render(s):
    cv = Canvas()
    kind = s["kind"]
    header(cv, "CLIPBOARD", ACCENT, "TEXT" if kind == "text" else "")
    if kind == "text":
        vals = (short(s["chars"]) + ("+" if s["big"] else ""), short(s["words"]), short(s["lines"]))
        for i, cap in enumerate(("CHARS", "WORDS", "LINES")):
            x = X0 + 1 + i * 40
            cv.rrect(x, 13, 37, 26, 5, GRAY6)
            csmooth(cv, vals[i], 17, fit_size(vals[i], 33, (10, 9, 8), 0.17), LABEL, 0.17, x + 18)
            csmooth(cv, cap, 30, 7, LABEL2, 0.15, x + 18)
        cv.rrect(X0 + 1, 42, X1 - X0 - 1, 32, 5, GRAY6)
        if not s["preview"]:
            csmooth(cv, "PREVIEW OFF", 48, 8, GRAY1, 0.16)
            csmooth(cv, ins_label("F11", INS_KEYS) + " SHOWS 2 LINES", 61, 7, GRAY2, 0.15)
        elif s["secret"]:
            csmooth(cv, "HIDDEN", 48, 8, SYS_ORANGE, 0.17)
            csmooth(cv, "LOOKS LIKE A SECRET", 61, 7, LABEL2, 0.15)
        else:
            for i, line in enumerate(s["pre"][:2]):
                draw_smooth(cv, line, L + 3, 47 + i * 13, 8, LABEL if i == 0 else LABEL2, 0.15)
            if not s["pre"]:
                csmooth(cv, "ONLY BLANK SPACE", 54, 7, GRAY1, 0.15)
    else:
        big, small = KIND_TEXT.get(kind, KIND_TEXT["other"])
        csmooth(cv, big, 26, 20, GRAY1 if kind in ("empty", "na") else LABEL, 0.17)
        csmooth(cv, small, 56, 7, LABEL2, 0.15)
    if s["armed"]:
        footer(cv, "CLEAR? %s AGAIN" % ins_label("F9", INS_KEYS), SYS_ORANGE)
    elif s["note"]:
        footer(cv, s["note"], LABEL2)
    elif s["hint"]:
        footer(cv, "%s VIEW  %s CLEAR" % (ins_label("F11", INS_KEYS), ins_label("F9", INS_KEYS)))
    elif kind == "text":
        footer(cv, "NOTHING IS SAVED", GRAY2)
    return cv

class FakeClip:
    """A clipboard for previews and checks."""
    def __init__(self, kind="empty", text=""):
        self.n, self.kind, self.text, self.reads, self.busy, self.dead = 1, kind, text, 0, False, False
    def put(self, kind, text=""):
        self.n, self.kind, self.text = self.n + 1, kind, text
    def seq(self):
        return None if self.dead else self.n
    def read(self):
        self.reads += 1
        return None if self.busy else (self.kind, self.text)
    def clear(self):
        if self.busy:
            return None
        self.put("empty")
        return True

def previews():
    t = [100.0]
    c = FakeClip("text", "Meeting moved to Thursday 14:30, room B2.\r\nPlease bring the Q4 numbers and the draft.\r\n"
                         "\r\nThanks, Ana")
    a = App(c, lambda: t[0], persist=False)
    a.hint_until = 0
    one = a.snapshot()
    a.on_key("F11"); a.hint_until = 0
    two = a.snapshot()
    c.put("text", "ghp_x8Kq2LmN7pR4sT9vW1yZ3bD5fH6jA0cE")
    t[0] += 1
    return [("1_counts_only.png", one), ("2_preview.png", two), ("3_secret_masked.png", a.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    # what counts as a secret
    check("secrets", [looks_secret(w) for w in ("hunter2hunter2", "Tr0ub4dor&3xyz", "sk-abcDEF123456", "A1b2C3d4E5f6G7h8",
                                                "CorrectHorse-Battery", "550e8400-e29b-41d4-a716-446655440000")], [True] * 6)
    check("not secrets", [looks_secret(w) for w in ("short1A!", "internationalization", "https://example.com/page",
                                                    "two words 12345678", "hello-world-again", "", "123456789012",
                                                    "ALLCAPSLONGWORD")], [False] * 8)
    odd = ["Hello,  World!\t ok", "caf\u00e9 \u4f60\u597d\u4e16\u754c x", "a*b~c", "", "  \u00e9\u00e9  "]
    check("cleaning to the screen's characters", [clean_line(x) for x in odd],
          ["HELLO, WORLD! OK", "CAF? ? X", "A?B?C", "", "?"])
    long = fit_line("THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG")
    check("a long line is cut to the card", (long.endswith(".."), smooth_width(long, 8) <= PREVIEW_W, len(long) > 8),
          (True, True, True))
    check("a short line is left alone", fit_line("HELLO"), "HELLO")
    check("preview: two non-blank lines, secrets masked word by word",
          preview_lines("\n\n  user: bob \n\npassword: Xy7$kkPq92LmZZ\nthird line"), ["USER: BOB", "PASSWORD: ####"])
    d = digest("text", "one two\r\nthree\n\nfour five six\n")
    check("counting", (d["chars"], d["words"], d["lines"], d["secret"], d["big"]), (29, 6, 4, False, False))
    check("one word, no line break", [digest("text", "word")[k] for k in ("chars", "words", "lines")], [4, 1, 1])
    d = digest("text", "  AKIAIOSFODNN7EXAMPLE\n")
    check("a lone secret: counted, never previewed", (d["chars"], d["secret"], d["pre"]), (23, True, []))
    check("the digest holds no text", sorted(digest("text", "some text here")),
          ["big", "chars", "kind", "lines", "pre", "secret", "words"])
    check("other kinds carry nothing", [(digest(k, "x")["kind"], digest(k, "x")["chars"]) for k in ("image", "files", "na")],
          [("image", 0), ("files", 0), ("na", 0)])
    check("empty text is empty", digest("text", "")["kind"], "empty")
    check("a huge text is marked", digest("text", "a" * CAP)["big"], True)
    # the page
    t = [10.0]
    c = FakeClip("text", "Hello there\nGeneral Kenobi")
    a = App(c, lambda: t[0], persist=False)
    s = a.snapshot()
    check("start: counts only, preview off", (s["kind"], s["chars"], s["words"], s["lines"], s["preview"], s["pre"], s["hint"]),
          ("text", 26, 4, 2, False, [], True))
    t[0] += 30
    for _ in range(5):
        a.snapshot()
    check("an unchanged clipboard is read once", c.reads, 1)
    a.on_key("F11")
    s = a.snapshot()
    check("F11 shows the preview", (s["preview"], s["pre"]), (True, ["HELLO THERE", "GENERAL KENOBI"]))
    c.put("text", "tok_9fK2mQ7xL0pZ4wB8")
    check("a change is not seen before the next poll", a.snapshot()["chars"], 26)
    t[0] += POLL_S
    s = a.snapshot()
    check("a secret is masked even with the preview on", (s["chars"], s["secret"], s["pre"], c.reads), (20, True, [], 2))
    c.busy = True; c.put("image"); t[0] += 1
    check("clipboard busy: the old reading stays", (a.snapshot()["kind"], a.snapshot()["chars"]), ("text", 20))
    c.busy = False; t[0] += 1
    check("and is read at the next poll", (a.snapshot()["kind"], a.snapshot()["chars"], a.snapshot()["pre"]), ("image", 0, []))
    a.on_key("F11")
    check("F11 again hides it", a.snapshot()["preview"], False)
    # clearing
    c.put("text", "to be cleared"); t[0] += 1; a.snapshot()
    a.on_key("F9")
    check("F9 asks first", (a.snapshot()["armed"], c.kind), (True, "text"))
    a.on_key("F11")
    check("another key calls it off", (a.snapshot()["armed"], c.kind), (False, "text"))
    a.on_key("F9"); t[0] += CONFIRM_S + 0.1; a.on_key("F9")
    check("the question times out, so this F9 only asks again", (a.snapshot()["armed"], c.kind), (True, "text"))
    a.on_key("F9")
    s = a.snapshot()
    check("the second F9 clears the clipboard, seen at once", (s["armed"], s["kind"], s["note"], c.kind),
          (False, "empty", "CLEARED", "empty"))
    a.on_key("F9")
    check("nothing to clear: no question", a.snapshot()["armed"], False)
    t[0] += 4
    check("the note goes away", a.snapshot()["note"], "")
    c.put("files"); t[0] += 1; a.snapshot(); c.busy = True
    a.on_key("F9"); a.on_key("F9")
    check("a clear that fails says so", (a.snapshot()["note"], a.snapshot()["kind"]), ("COULD NOT CLEAR", "files"))
    c.dead = True; t[0] += 1
    check("no clipboard at all", (a.snapshot()["kind"], a.snapshot()["chars"]), ("na", 0))
    a.stop()
    check("nothing is kept after stop, and there is no save data", (a.info["pre"], hasattr(a, "state")), ([], False))
    b = App(persist=True, clip=FakeClip("text", "x"), mono=lambda: t[0])
    check("the preview is off at every start, also when saving is allowed", b.snapshot()["preview"], False)
    class Broken:
        def seq(self): raise OSError("no")
        def read(self): raise OSError("no")
        def clear(self): raise OSError("no")
    e = App(Broken(), lambda: t[0], persist=False)
    e.on_key("F9"); e.on_key("F9")
    check("a failing clipboard is survived", e.snapshot()["kind"], "na")
    check("away from Windows", (Clip().seq(), Clip().read(), Clip().clear()) if os.name != "nt" else (None,) * 3, (None,) * 3)
    check("short numbers", [short(n) for n in (0, 9999, 12480, 250000, 2000000)], ["0", "9999", "12.5K", "250K", "2.0M"])
    g = App(persist=False)
    render(g.snapshot())
    for kind in ("text", "image", "files", "other", "empty", "na", "bogus"):
        for extra in (dict(), dict(hint=True), dict(armed=True), dict(note="CLEARED"), dict(preview=True, pre=["A", "B"]),
                      dict(preview=True, secret=True), dict(preview=True, pre=[]), dict(chars=CAP, big=True, words=333333)):
            render(dict(s, kind=kind, **extra))
    for _, sn in previews():
        render(sn)
    print("clipboard sim:", "ok" if ok else "FAILED")
    return ok
