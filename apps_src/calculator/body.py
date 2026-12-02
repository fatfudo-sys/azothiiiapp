"""ROG AZOTH II Calculator -- a pocket calculator that you type into on the keyboard.

Tap INS and type a sum with the number pad or the number row: the expression shows above, the result big below
(live while you type), and the last two results stay on top. Tap INS again (or Esc on an empty display) to give
the keys back to your other programs; the result stays on screen.
Keys: outside typing only INS chords and F9 are swallowed (normal typing is untouched). While typing (after INS):
  0-9 . + - * / % ( ) on the number row and the number pad, = and Enter (result), Backspace (one character),
  Esc (clear; on an empty display: stop typing)   INS stop typing   INS+ESC quit
  INS+0-9, INS+ENTER and INS+BACKSPACE work like the plain keys.   Spare keys: F9 start / stop typing   F12 quit
  Typing also stops by itself after two minutes without a key.
Percent: 50% is 0.5, and 200 + 10% is 220 (like a pocket calculator).
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: re

def shift_held():
    """Shift is read inside the keyboard hook (see ShiftKeys): on the number row it turns 8 into *, 5 into % ..."""
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(0x10) & 0x8000)
    except Exception:                                      # not Windows: never shifted
        return False

class ShiftKeys(dict):
    """vk -> key name, like any KEYS dict; the hook looks a name up while the key is down, so Shift is still known."""
    shifted = {0x38: "*", 0x35: "%", 0x39: "(", 0x30: ")", 0xBB: "+"}
    def __getitem__(self, vk):
        name = dict.get(self, vk, "")
        if 0x30 <= vk <= 0x39 or vk in (0xBB, 0xBD, 0xBE, 0xBF):
            if shift_held():
                return self.shifted.get(vk, "")            # Shift+1 is "!", which a calculator ignores
        return name

KEYS = ShiftKeys({0x30 + i: str(i) for i in range(10)})
KEYS.update({0x60 + i: str(i) for i in range(10)})                  # number pad
KEYS.update({0x6A: "*", 0x6B: "+", 0x6D: "-", 0x6E: ".", 0x6F: "/",  # number pad operators
             0xBB: "=", 0xBD: "-", 0xBE: ".", 0xBF: "/",            # = - . / on the main keys
             0x0D: "ENTER", 0x08: "BACK", 0x1B: "ESC", 0x78: "F9"})
REPEAT = (0x08,)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+ENTER": "ENTER", "INS+BACKSPACE": "BACK", "INS+0": "0", "INS+1": "1", "INS+2": "2",
            "INS+3": "3", "INS+4": "4", "INS+5": "5", "INS+6": "6", "INS+7": "7", "INS+8": "8", "INS+9": "9"}
MAX_LEN, IDLE_S = 40, 120
OPS = "+-*/"
TOKEN = re.compile(r"\s*(?:(\d+\.?\d*(?:E[+-]?\d+)?|\.\d+(?:E[+-]?\d+)?)|(.))")

class CalcError(Exception):
    pass

def tokenize(s):
    out = []
    for num, op in TOKEN.findall(s.upper()):
        if num:
            out.append(float(num))
        elif op in OPS + "%()":
            out.append(op)
        elif op.strip():
            raise CalcError("ERROR")
    return out

def evaluate(s):
    """A small recursive-descent parser: + - below * /, unary minus, postfix %, parentheses. Never eval()."""
    toks, pos = tokenize(s), [0]
    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None
    def take():
        pos[0] += 1
        return toks[pos[0] - 1]
    def primary():
        t = peek()
        if isinstance(t, float):
            return take()
        if t == "(":
            take()
            v = expr()
            if peek() != ")":
                raise CalcError("ERROR")
            take()
            return v
        raise CalcError("ERROR")
    def unary():
        """-> (value, is_percent): a percent right after + or - is a share of what comes before it."""
        if peek() in ("-", "+"):
            sign = -1.0 if take() == "-" else 1.0
            v, pct = unary()
            return sign * v, pct
        v, pct = primary(), False
        while peek() == "%":
            take()
            v, pct = v / 100.0, True
        return v, pct
    def term():
        v, pct = unary()
        while peek() in ("*", "/"):
            op = take()
            w, _ = unary()
            if op == "*":
                v = v * w
            elif w == 0:
                raise CalcError("DIV BY 0")
            else:
                v = v / w
            pct = False
        return v, pct
    def expr():
        v, _ = term()
        while peek() in ("+", "-"):
            op = take()
            w, pct = term()
            if pct:
                w = v * w
            v = v + w if op == "+" else v - w
        return v
    if not toks:
        raise CalcError("ERROR")
    v = expr()
    if pos[0] != len(toks):
        raise CalcError("ERROR")
    if v != v or abs(v) == float("inf") or abs(v) >= 1e100:
        raise CalcError("TOO BIG")
    return v

def plain(v):
    """A result as typed text (no commas), so that it can be used in the next sum."""
    s = "%.10g" % v
    if "e" in s:
        m, e = s.split("e")
        s = m + "E" + ("+" if e[0] == "+" else "-") + e[1:].lstrip("0")
    return "0" if s in ("-0", "0") else s

def pretty(v):
    """A result for the screen: thousands separated by commas."""
    s = plain(v)
    if "E" in s:
        return s
    neg, s = s.startswith("-"), s.lstrip("-")
    whole, _, frac = s.partition(".")
    return ("-" if neg else "") + "{:,}".format(int(whole)) + ("." + frac if frac else "")

def show(raw):
    """A stored result for the screen; anything unreadable (a hand-edited save file) is shown as it is."""
    try:
        return pretty(evaluate(raw))
    except CalcError:
        return raw.upper()[:20]

def live(expr):
    """The value of an expression still being typed: trailing operators dropped, open brackets closed."""
    e = expr.rstrip(OPS + "(.")
    e += ")" * max(0, e.count("(") - e.count(")"))
    try:
        return evaluate(e) if e else None
    except CalcError:
        return None

class App:
    def __init__(self, clock=time.monotonic, persist=True):
        self.clock, self.persist = clock, persist
        d = {"history": [], "last": ""}
        self.s = load_settings(d) if persist else d
        self.s["history"] = [h for h in self.s["history"] if isinstance(h, list) and len(h) == 2
                             and all(isinstance(x, str) for x in h)][-2:]
        self.on, self.expr, self.err, self.shown = False, "", "", ""
        self.result = self.s["last"] if isinstance(self.s["last"], str) else ""
        self.done = bool(self.result)                      # the big number is a finished result
        self.last_key = self.clock()
        self.hint_until = self.clock() + 8
    def start(self):
        self._sync()
    def stop(self):
        typing_paused.clear()
    def _sync(self):
        (typing_paused.clear if self.on else typing_paused.set)()
    def _save(self):
        if self.persist:
            save_settings(self.s)
    def _append(self, ch):
        e = self.expr
        if self.done and not e:                            # after a result: an operator goes on from it
            e = self.result if ch in OPS + "%" and self.result and not self.err else ""
            self.done, self.err = False, ""
        last = e[-1:]
        if ch in "*/+%" and (not e or last in "(" or (last in OPS and ch == "%")):
            return
        if ch in "*/+" and last in OPS:
            e = e[:-1]                                     # a second operator replaces the first
            if e[-1:] in OPS:
                e = e[:-1]
        if ch == "-" and last in "+-":
            e = e[:-1]
        if ch == "." and re.search(r"\d*\.\d*$", e):
            return                                         # one dot per number
        if ch == ")" and e.count("(") <= e.count(")"):
            return
        if len(e) < MAX_LEN:
            self.expr = e + ch
    def _equals(self):
        if not self.expr:
            return
        e = self.expr + ")" * max(0, self.expr.count("(") - self.expr.count(")"))
        try:
            v = evaluate(e.rstrip(OPS + "("))
            self.result, self.err = plain(v), ""
            self.s["history"] = (self.s["history"] + [[e, self.result]])[-2:]
            self.s["last"] = self.result
            self._save()
        except CalcError as x:
            self.result, self.err = "", str(x)
        self.expr, self.shown, self.done = "", e, True
    def on_key(self, key):
        now = self.clock()
        self.last_key, self.hint_until = now, now + 4
        if key == "F9":
            self.on = not self.on
            self._sync()
            return
        if not self.on or not key:
            return
        if key == "ESC":
            if self.expr or self.err or self.result:
                self.expr, self.err, self.result, self.done = "", "", "", False
            else:
                self.on = False
                self._sync()
        elif key in ("ENTER", "="):
            self._equals()
        elif key == "BACK":
            self.expr = self.expr[:-1]
            if not self.expr and self.done:
                self.err = ""
        else:
            self._append(key)
    def snapshot(self):
        now = self.clock()
        if self.on and now - self.last_key > IDLE_S:       # forgotten: give the keyboard back
            self.on = False
            self._sync()
        if self.expr:
            v = live(self.expr)
            big, line, final = ("" if v is None else pretty(v)), self.expr, False
        elif self.done:
            big = self.err or (show(self.result) if self.result else "0")
            line, final = self.shown + ("=" if self.shown else ""), True
        else:
            big, line, final = "0", "", False
        hist = [(e.upper()[:MAX_LEN], show(r)) for e, r in self.s["history"]]
        return dict(on=self.on, big=big, line=line, final=final, err=bool(self.err) and not self.expr,
                    history=hist if not (final and hist and line.rstrip("=") == hist[-1][0]) else hist[:-1],
                    hint=now < self.hint_until)

ACCENT = SYS_ORANGE

def expr_width(s, size, weight=0.15):
    return sum(smooth_width("+" if ch == "*" else ch, size, weight) + (1 if i else 0) for i, ch in enumerate(s)) \
        if s else 0

def draw_expr(cv, s, xr, y, size, color, weight=0.15):
    """Right-aligned at xr; * is drawn as a small cross, since the typeface has no multiplication sign."""
    x = xr - expr_width(s, size, weight) + 1
    for ch in s:
        if ch == "*":
            w = smooth_width("+", size, weight)
            m, h = y + size * 0.56, w * 0.36
            cx = x + w / 2.0
            t = max(1.0, size * weight)
            cv.polyline([(cx - h, m - h), (cx + h, m + h)], t, color)
            cv.polyline([(cx - h, m + h), (cx + h, m - h)], t, color)
        else:
            w = smooth_width(ch, size, weight)
            draw_smooth(cv, ch, x, y, size, color, weight)
        x += w + 1

def tail(s, width, size):
    """The end of a long expression, with '..' in front, so the part being typed stays visible."""
    if expr_width(s, size) <= width:
        return s
    while s and expr_width(".." + s, size) > width:
        s = s[1:]
    return ".." + s

def render(s):
    cv = Canvas()
    header(cv, "CALC", ACCENT, "TYPING ON" if s["on"] else "", ACCENT)
    hist = s["history"][-2:]
    for i, (e, r) in enumerate(hist):                       # the last results, the newest just above the display
        t, y = "=" + r, 23 - (len(hist) - 1 - i) * 9
        rsmooth(cv, t, R, y, 7, LABEL2 if i == len(hist) - 1 else GRAY2)
        room = R - L - smooth_width(t, 7) - 4
        if room > 20:
            draw_expr(cv, tail(e, room, 7), R - smooth_width(t, 7) - 2, y, 7, GRAY2)
    cv.rrect(X0 + 1, 33, X1 - X0 - 1, 42, 6, GRAY6)
    if s["on"]:
        cv.rframe(X0 + 1, 33, X1 - X0 - 1, 42, 6, ACCENT, 1.2)
    if s["line"]:
        draw_expr(cv, tail(s["line"], R - L - 8, 8), R - 4, 37, 8, LABEL2)
    big = s["big"]
    if big:
        col = SYS_RED if s["err"] else LABEL if s["final"] or not s["line"] else LABEL2
        size = fit_size(big, R - L - 8, range(22, 6, -1), 0.17)
        rsmooth(cv, big, R - 4, min(71 - size, 66 - size // 2 - 6), size, col, 0.17)
    if s["on"]:
        footer(cv, "ENTER =  INS DONE" if s["line"] and not s["final"] and not s["hint"] else "ESC CLEAR  INS DONE")
    else:
        footer(cv, "INS TYPE A SUM")
    return cv

def _app(keys, on=True):
    t = [0.0]
    a = App(clock=lambda: t[0], persist=False)
    a.on_key("F9")
    for k in keys:
        a.on_key(k)
    if not on:
        a.on_key("F9")
    a.hint_until = -1
    return a

def previews():
    one = _app(list("1250*12") + ["ENTER"] + list("3480/4") + ["ENTER"] + list("15000+7.5%"))
    two = _app(list("1250*12") + ["ENTER"] + list("(18.5+4.25)*3") + ["ENTER"] + list("2/3") + ["ENTER"], on=False)
    three = _app(list("42/0") + ["ENTER"])
    return [("1_typing.png", one.snapshot()), ("2_result.png", two.snapshot()), ("3_error.png", three.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def ev(s):
        try:
            return plain(evaluate(s))
        except CalcError as e:
            return str(e)
    check("precedence", [ev("2+3*4"), ev("2*3+4"), ev("10-4-3"), ev("100/10/5"), ev("(2+3)*4")], ["14", "10", "3", "2", "20"])
    check("unary minus", [ev("-5+2"), ev("3*-2"), ev("--4"), ev("-(2+3)"), ev("2--3")], ["-3", "-6", "4", "-5", "5"])
    check("decimals", [ev("0.1+0.2"), ev(".5*4"), ev("7/2"), ev("1/3"), ev("2.50")], ["0.3", "2", "3.5", "0.3333333333", "2.5"])
    check("percent", [ev("50%"), ev("200+10%"), ev("200-25%"), ev("200*10%"), ev("10%+5")], ["0.5", "220", "150", "20", "5.1"])
    check("divide by zero", [ev("1/0"), ev("5/(2-2)"), ev("0/5")], ["DIV BY 0", "DIV BY 0", "0"])
    check("bad input", [ev(""), ev("2+"), ev("(1"), ev("1)"), ev("*3"), ev("2x3"), ev("1..2")], ["ERROR"] * 7)
    check("big and small", [ev("99999*99999*99999"), ev("1/80000000"), ev("10E+3*2"), ev("1E99*1E99")],
          ["9.999700003E+14", "1.25E-8", "20000", "TOO BIG"])
    check("pretty", [pretty(1234567.5), pretty(-1234), pretty(0.25), pretty(-0.0), pretty(1e20)],
          ["1,234,567.5", "-1,234", "0.25", "0", "1E+20"])
    check("live value while typing", [live("12+3*"), live("(2+3"), live("5/0"), live("-"), live("4.")],
          [15.0, 5.0, None, None, 4.0])
    t = [0.0]
    a = App(clock=lambda: t[0], persist=False)
    a.on_key("1")
    check("digits are ignored until F9", (a.expr, a.on), ("", False))
    a.on_key("F9")
    check("F9 takes the keys", (a.on, typing_paused.is_set()), (True, False))
    for k in "12+*3":
        a.on_key(k)
    check("a second operator replaces the first", a.expr, "12*3")
    for k in "-.5.5":
        a.on_key(k)
    check("minus after times is a sign, one dot per number", a.expr, "12*3-.55")
    check("live result", a.snapshot()["big"], "35.45")
    a.on_key("ENTER")
    s = a.snapshot()
    check("Enter shows the result and keeps it", (s["big"], s["line"], s["final"], a.s["history"][-1]),
          ("35.45", "12*3-.55=", True, ["12*3-.55", "35.45"]))
    a.on_key("+"); a.on_key("1")
    check("an operator goes on from the result", a.expr, "35.45+1")
    a.on_key("ENTER"); a.on_key("7")
    check("a digit after a result starts afresh", a.expr, "7")
    a.on_key("BACK"); a.on_key("BACK")
    check("Backspace", a.expr, "")
    for k in "(2+3": a.on_key(k)
    a.on_key(")"); a.on_key(")")
    check("no ) without a (", a.expr, "(2+3)")
    a.on_key("=")
    check("= works like Enter; history keeps two", (a.result, len(a.s["history"])), ("5", 2))
    for k in "9/0": a.on_key(k)
    a.on_key("ENTER")
    s = a.snapshot()
    check("divide by zero is shown, not a crash", (s["big"], s["err"]), ("DIV BY 0", True))
    a.on_key("ESC")
    check("Esc clears", (a.expr, a.result, a.snapshot()["big"], a.on), ("", "", "0", True))
    a.on_key("ESC")
    check("Esc on an empty display gives the keys back", (a.on, typing_paused.is_set()), (False, True))
    a.on_key("F9"); a.on_key("4"); t[0] = IDLE_S + 1
    check("typing stops by itself after two minutes", (a.snapshot()["on"], typing_paused.is_set()), (False, True))
    b = App(persist=False)
    b.s.update(last="oops", history=[["1+", "??"]]); b.result, b.done = "oops", True
    check("a damaged save file does not crash", b.snapshot()["big"], "OOPS")
    k = ShiftKeys({0x38: "8", 0x78: "F9"})
    check("key names without Shift", (k[0x38], k[0x78], 0x38 in k, 0x41 in k), ("8", "F9", True, False))
    for _, sn in previews():
        render(sn)
    render(dict(s, big="-1,234,567,890.123", line="1" * 39 + "*", on=True))
    render(dict(s, history=[("1" * 40, "123,456,789,012"), ("2", "2")]))
    a.stop()
    print("calculator sim:", "ok" if ok else "FAILED")
    return ok
