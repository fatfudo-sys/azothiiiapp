"""ROG AZOTH II To-Do -- a small to-do list on the keyboard's screen.

Up to five items at a time as rounded rows with a check circle, and how many are done. The list is kept in a
plain text file, todo.txt, in the app's data folder: one item per line, "x " in front of an item that is done.
You can edit that file with any text editor; changes show within a few seconds.
Keys (outside typing, only INS chords and F9-F12 are swallowed, normal typing is untouched):
  INS or INS+DOWN next item (after the last item comes "+ NEW")
  INS+ENTER or INS+2 done / not done; on "+ NEW": start typing a new item
  INS+BACKSPACE or INS+3 delete (press twice)   INS+ESC quit
  Spare keys: F9 next item   F10 done / new item   F11 delete   F12 quit
  While typing a new item: A-Z, 0-9, space, - . , and Backspace go to the item, Enter saves, Esc cancels.
  Typing also ends by itself after a minute without a key.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x41 + i: chr(65 + i) for i in range(26)}
KEYS.update({0x30 + i: str(i) for i in range(10)})
KEYS.update({0x60 + i: str(i) for i in range(10)})                  # number pad digits
KEYS.update({0x20: " ", 0xBD: "-", 0xBE: ".", 0xBC: ",", 0x6D: "-", 0x6E: ".",
             0x0D: "ENTER", 0x08: "BACK", 0x1B: "ESC", 0x78: "F9", 0x79: "F10", 0x7A: "F11"})
REPEAT = (0x08,)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+DOWN": "F9", "INS+ENTER": "F10", "INS+BACKSPACE": "F11"}
MAX_LEN, SHOW, IDLE_S, RELOAD_S, CONFIRM_S = 40, 5, 60, 3, 4

def parse_todo(text):
    """todo.txt -> [[text, done], ...]: one item per line, "x " in front means done, empty lines are skipped."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        done = line[:2].lower() == "x "
        if done:
            line = line[2:].strip()
        if line:
            out.append([line, done])
    return out

def format_todo(items):
    return "".join(("x " if done else "") + t + "\n" for t, done in items)

class App:
    def __init__(self, clock=time.monotonic, persist=True, path=None):
        self.clock, self.persist = clock, persist
        self.path = path or os.path.join(os.path.dirname(SAVE), "todo.txt")
        self.items, self.sel = [], 0                      # sel == len(items) is the "+ NEW" row
        self.typing, self.buf = False, ""
        self.confirm_until, self.last_key, self.mtime, self.checked = 0.0, 0.0, None, -1e9
        self.msg = ""
        self.hint_until = self.clock() + 8
        if persist:
            self._load()
    def start(self):
        self._sync()
    def stop(self):
        typing_paused.clear()
    def _sync(self):
        """Letters reach other programs except while a new item is being typed."""
        (typing_paused.clear if self.typing else typing_paused.set)()
    def _load(self):
        try:
            st = os.stat(self.path)
            with open(self.path, encoding="utf-8-sig") as f:
                self.items = parse_todo(f.read())
            self.mtime, self.msg = st.st_mtime, ""
        except FileNotFoundError:
            self.items, self.mtime = [], None
        except (OSError, ValueError):
            self.msg = "CANNOT READ"
        self.sel = max(0, min(self.sel, len(self.items)))
    def _save(self):
        if not self.persist:
            return
        try:
            with open(self.path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
                f.write(format_todo(self.items))
            os.replace(self.path + ".tmp", self.path)
            self.mtime, self.msg = os.stat(self.path).st_mtime, ""
        except OSError:
            self.msg = "CANNOT SAVE"
    def _end_typing(self):
        self.typing, self.buf = False, ""
        self._sync()
    def on_key(self, key):
        now = self.clock()
        self.last_key, self.hint_until = now, now + 4
        if self.typing:
            if key == "ENTER":
                text = " ".join(self.buf.split())
                if text:
                    self.items.append([text, False])
                    self.sel = len(self.items)              # stay on "+ NEW": quick to add another one
                    self._save()
                self._end_typing()
            elif key == "ESC":
                self._end_typing()
            elif key == "BACK":
                self.buf = self.buf[:-1]
            elif len(key) == 1 and len(self.buf) < MAX_LEN and (key != " " or self.buf):
                self.buf += key
            return                                          # F9-F11 do nothing while typing
        if key == "F9":
            self.sel = (self.sel + 1) % (len(self.items) + 1)
            self.confirm_until = 0.0
        elif key == "F10":
            self.confirm_until = 0.0
            if self.sel == len(self.items):
                self.typing, self.buf = True, ""
                self._sync()
            else:
                self.items[self.sel][1] = not self.items[self.sel][1]
                self._save()
        elif key == "F11" and self.sel < len(self.items):
            if now < self.confirm_until:
                del self.items[self.sel]
                self.sel = min(self.sel, len(self.items))
                self.confirm_until = 0.0
                self._save()
            else:
                self.confirm_until = now + CONFIRM_S
    def snapshot(self):
        now = self.clock()
        if self.typing and now - self.last_key > IDLE_S:    # forgotten: give the keyboard back
            self._end_typing()
        if self.persist and not self.typing and now - self.checked >= RELOAD_S:
            self.checked = now                              # the file was edited elsewhere: read it again
            try:
                m = os.stat(self.path).st_mtime
            except OSError:
                m = None
            if m != self.mtime:
                self._load()
        n = len(self.items)
        first = max(0, min(self.sel - SHOW + 1, n + 1 - SHOW))     # rows are the items and "+ NEW"
        rows = [(t.upper(), d, first + i == self.sel) for i, (t, d) in enumerate(self.items[first:first + SHOW])]
        return dict(rows=rows, new=first + SHOW > n, new_sel=self.sel == n, typing=self.typing, buf=self.buf,
                    done=sum(1 for _, d in self.items if d), total=n, confirm=now < self.confirm_until,
                    more_up=first > 0, more_down=first + SHOW < n + 1, msg=self.msg, hint=now < self.hint_until)

ACCENT = SYS_GREEN
ROW_H, ROW_Y = 12, 13

def fit_text(t, width, sizes=(8, 7)):
    """(text, size): the largest size at which it fits, else the smallest size cut with '..'."""
    size = fit_size(t, width, sizes)
    if smooth_width(t, size) <= width:
        return t, size
    while t and smooth_width(t + "..", size) > width:
        t = t[:-1]
    return t.rstrip() + "..", size

def check_circle(cv, cx, cy, done, color):
    if done:
        cv.dot(cx, cy, 3.6, ACCENT)
        cv.polyline([(cx - 1.8, cy + 0.1), (cx - 0.5, cy + 1.5), (cx + 1.9, cy - 1.4)], 1.2, BLACK)
    else:
        cv.ring(cx, cy, 3.1, 1.1, color)

def render_typing(cv, s):
    header(cv, "NEW ITEM", ACCENT, "%d/%d" % (len(s["buf"]), MAX_LEN))
    cv.rrect(X0 + 1, 15, X1 - X0 - 1, 42, 6, GRAY6)
    cv.rframe(X0 + 1, 15, X1 - X0 - 1, 42, 6, ACCENT, 1.2)
    lines = wrap_text(s["buf"], 14)[-3:] if s["buf"].strip() else [""]
    for i, ln in enumerate(lines):
        draw_smooth(cv, ln, L + 4, 20 + i * 12, 8, LABEL, 0.16)
    last = lines[-1]
    x = L + 4 + smooth_width(last, 8, 0.16) + (3 if last else 0)
    cv.rect(int(x), 19 + (len(lines) - 1) * 12, 1, 10, ACCENT)   # the text cursor
    if not s["buf"]:
        draw_smooth(cv, "TYPE A-Z 0-9", L + 8, 20, 8, GRAY2, 0.15)
    csmooth(cv, "TYPING IS CAPTURED", 62, 7, LABEL2)
    footer(cv, "ENTER SAVE  ESC CANCEL")

def render(s):
    cv = Canvas()
    if s["typing"]:
        render_typing(cv, s)
        return cv
    right = "%d/%d DONE" % (s["done"], s["total"]) if s["total"] else ""
    header(cv, "TO DO", ACCENT, right)
    y = ROW_Y
    for text, done, sel in s["rows"]:
        warn = sel and s["confirm"]
        cv.rrect(X0 + 1, y, X1 - X0 - 1, ROW_H - 1, 5, (70, 20, 18) if warn else GRAY5 if sel else GRAY6)
        if sel:
            cv.rframe(X0 + 1, y, X1 - X0 - 1, ROW_H - 1, 5, SYS_RED if warn else LABEL2, 1.0)
        check_circle(cv, L + 6, y + 5.5, done, LABEL2 if sel else GRAY2)
        t, size = fit_text("DELETE? INS+BKSP" if warn else text, R - L - 17)
        draw_smooth(cv, t, L + 13, y + 10 - size, size, SYS_RED if warn else GRAY2 if done else LABEL, 0.16)
        y += ROW_H
    if s["new"]:
        sel = s["new_sel"]
        if sel:
            cv.rrect(X0 + 1, y, X1 - X0 - 1, ROW_H - 1, 5, GRAY5)
        draw_smooth(cv, "+ NEW", L + 13, y + 2, 8, ACCENT if sel else GRAY2, 0.16)
        if sel:
            rsmooth(cv, "INS+ENTER", R - 3, y + 3, 7, LABEL2)
    if not s["rows"]:
        csmooth(cv, "NOTHING TO DO", 38, 9, LABEL2, 0.16)
    if s["msg"]:
        footer(cv, s["msg"], SYS_ORANGE)
    elif not s["rows"]:
        footer(cv, "INS+ENTER ADD AN ITEM")
    elif s["hint"]:
        footer(cv, "INS NEXT  INS+2 DONE")
    elif s["more_down"]:
        csmooth(cv, "MORE \u25bc", 77, 7, GRAY2)
    return cv

SAMPLE = """x Buy coffee beans
Call the dentist
Review PR 42
x Water the plants
Book train to Taipei
Renew passport
"""

def _app(text=SAMPLE):
    t = [0.0]
    a = App(clock=lambda: t[0], persist=False)
    a.items = parse_todo(text)
    a.hint_until = -1
    return a, t

def previews():
    a, _ = _app()
    a.sel = 1
    one = a.snapshot()
    b, _ = _app()
    for k in "F9 F9 F9 F9 F9 F9 F10".split() + list("FIX BIKE LIGHT"):
        b.on_key(k)
    b.hint_until = -1
    c, _ = _app("x Buy coffee beans\nCall the dentist\nx Review PR 42\n")
    c.sel = 1
    c.on_key("F11")
    c.hint_until = -1
    return [("1_list.png", one), ("2_add.png", b.snapshot()), ("3_delete.png", c.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    check("parse", parse_todo("x Done thing\n\n  open one  \nX caps done\nxylophone\n"),
          [["Done thing", True], ["open one", False], ["caps done", True], ["xylophone", False]])
    check("format round-trip", parse_todo(format_todo([["a b", True], ["c", False]])), [["a b", True], ["c", False]])
    folder = tempfile.mkdtemp(prefix="azoth_todo_sim_")
    path = os.path.join(folder, "todo.txt")
    t = [0.0]
    a = App(clock=lambda: t[0], persist=True, path=path)
    check("no file: empty list on + NEW", (a.items, a.snapshot()["new_sel"]), ([], True))
    a.on_key("A")
    check("letters are ignored outside typing", a.buf, "")
    a.on_key("F10")
    check("F10 on + NEW starts typing and takes the keys", (a.typing, typing_paused.is_set()), (True, False))
    for k in [" ", "M", "I", "L", "K", " ", " ", "2", "X", "BACK", "L"]:
        a.on_key(k)
    check("typed text, no leading space", a.buf, "MILK  2L")
    a.on_key("F9")
    check("function keys do nothing while typing", (a.typing, a.sel), (True, 0))
    a.on_key("ENTER")
    check("Enter saves (spaces tidied), keyboard freed", (a.items, a.typing, typing_paused.is_set()),
          ([["MILK 2L", False]], False, True))
    with open(path, encoding="utf-8") as f:
        check("written to todo.txt", f.read(), "MILK 2L\n")
    a.on_key("F10"); a.on_key("EGGS"[0]); a.on_key("ESC")
    check("Esc cancels", (len(a.items), a.typing), (1, False))
    a.on_key("F10"); a.on_key("ENTER")
    check("an empty item is not added", len(a.items), 1)
    a.on_key("F10")
    for k in "EGGS": a.on_key(k)
    t[0] = 10.0; a.on_key("ENTER")
    a.on_key("F9")
    check("F9 wraps to the first item", a.sel, 0)
    a.on_key("F10")
    s = a.snapshot()
    check("F10 marks done", (s["done"], s["total"], s["rows"][0][1]), (1, 2, True))
    a.on_key("F11")
    check("first F11 only asks", (len(a.items), a.snapshot()["confirm"]), (2, True))
    t[0] = 20.0
    a.on_key("F11")
    check("the question times out", len(a.items), 2)
    a.on_key("F11"); a.on_key("F11")
    check("F11 twice deletes", a.items, [["EGGS", False]])
    b = App(clock=lambda: t[0], persist=True, path=path)
    check("reloaded from the file", b.items, [["EGGS", False]])
    with open(path, "w", encoding="utf-8") as f:
        f.write("x paid rent\nwalk dog\n")
    os.utime(path, (1, 1))
    t[0] = 100.0
    s = b.snapshot()
    check("an edit made elsewhere is picked up", (s["rows"][0][:2], s["rows"][1][:2], s["done"]),
          (("PAID RENT", True), ("WALK DOG", False), 1))
    b.on_key("F9"); b.on_key("F9"); b.on_key("F10")
    t[0] = 100.0 + IDLE_S + 1
    check("typing ends by itself after a minute", (b.snapshot()["typing"], typing_paused.is_set()), (False, True))
    c, t2 = _app("\n".join("ITEM %d" % i for i in range(9)))
    for _ in range(7): c.on_key("F9")
    s = c.snapshot()
    check("scrolls to keep the selection in view", ([r[0] for r in s["rows"]], s["more_up"], s["more_down"]),
          (["ITEM 3", "ITEM 4", "ITEM 5", "ITEM 6", "ITEM 7"], True, True))
    c.on_key("F9"); c.on_key("F9")
    s = c.snapshot()
    check("+ NEW shown at the end", (s["new"], s["new_sel"], len(s["rows"])), (True, True, 4))
    check("fit_text cuts long text", fit_text("A VERY LONG TODO ITEM THAT DOES NOT FIT", 80)[0][-2:], "..")
    d = App(persist=False, path=os.path.join(folder, "never.txt"))
    d.on_key("F10"); d.on_key("Z"); d.on_key("ENTER")
    check("persist=False writes nothing", os.path.exists(os.path.join(folder, "never.txt")), False)
    for _, sn in previews():
        render(sn)
    for sn in (a.snapshot(), App(persist=False).snapshot(), dict(s, msg="CANNOT SAVE"),
               dict(s, typing=True, buf="X" * MAX_LEN), dict(s, typing=True, buf="")):
        render(sn)
    a.stop()
    try:
        os.remove(path); os.rmdir(folder)
    except OSError:
        pass
    print("todo sim:", "ok" if ok else "FAILED")
    return ok
