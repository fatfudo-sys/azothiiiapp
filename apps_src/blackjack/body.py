"""ROG AZOTH II Blackjack -- you against the dealer, with a saved chip bank.

One player against the dealer from a single shuffled deck. Get closer to 21 than the dealer without going over;
aces count 1 or 11. The dealer draws to 16 and stands on every 17. Blackjack pays 3:2, a win 1:1, a tie returns the
bet. You may double on your first two cards (one more card, twice the bet). The bank is saved; when it runs dry
you get a fresh 100.
Keys: hold INS (only INS chords are swallowed, normal typing is untouched):
  INS deal / hit   INS+ENTER or INS+SPACE stand
  INS+BACKSPACE double (during a hand) or change the bet (between hands)   INS+ESC quit   (INS+1/2/3 work too)
  Spare keys: F9 deal / hit   F10 stand   F11 double / bet   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: random
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+ENTER": "F10", "INS+SPACE": "F10", "INS+BACKSPACE": "F11"}
BETS = (10, 20, 50, 100)
START = 100
RANKS = {1: "A", 10: "10", 11: "J", 12: "Q", 13: "K"}

def hand_value(cards):
    """(total, soft): aces count 11 when that does not go over 21 (soft), else 1."""
    total = sum(min(10, r) for r, _ in cards)
    if any(r == 1 for r, _ in cards) and total + 10 <= 21:
        return total + 10, True
    return total, False

def is_blackjack(cards):
    return len(cards) == 2 and hand_value(cards)[0] == 21

def dealer_draws(cards):
    """The dealer draws below 17 and stands on every 17, soft ones too."""
    return hand_value(cards)[0] < 17

def settle(player, dealer, bet, doubled=False):
    """(money back to the bank, result word) for a finished hand; `bet` is the whole stake already taken."""
    pv, dv = hand_value(player)[0], hand_value(dealer)[0]
    pbj, dbj = is_blackjack(player) and not doubled, is_blackjack(dealer)
    if pbj and dbj:
        return bet, "PUSH"
    if pbj:
        return bet + bet * 3 // 2, "BLACKJACK!"
    if dbj:
        return 0, "DEALER BJ"
    if pv > 21:
        return 0, "BUST"
    if dv > 21:
        return 2 * bet, "DEALER BUST"
    if pv > dv:
        return 2 * bet, "WIN"
    if pv < dv:
        return 0, "LOSE"
    return bet, "PUSH"

class Shoe:
    def __init__(self, rng):
        self.rng, self.cards = rng, []
        self.shuffle()
    def shuffle(self):
        self.cards = [(r, s) for s in range(4) for r in range(1, 14)]
        self.rng.shuffle(self.cards)
    def draw(self):
        if not self.cards:
            self.shuffle()
        return self.cards.pop()

class App:
    def __init__(self, rng=None, persist=True, load=None, save=None):
        self.rng, self.persist = rng or random.Random(), persist
        self._load, self._save = load or load_settings, save or save_settings
        d = {"bank": START, "bet": BETS[0], "hands": 0, "wins": 0, "best": START}
        self.s = self._load(d) if persist else dict(d)
        for k in d:
            if self.s[k] < 0:
                self.s[k] = d[k]
        if self.s["bet"] not in BETS:
            self.s["bet"] = BETS[0]
        self.shoe = Shoe(self.rng)
        self.player, self.dealer, self.state = [], [], "idle"
        self.stake, self.doubled, self.result, self.net, self.refill = 0, False, "", 0, False
    def start(self): pass
    def stop(self): pass
    def store(self):
        if self.persist:
            self._save(self.s)
    def deal(self):
        self.refill = False
        if self.s["bank"] < BETS[0]:                           # broke: a fresh bank
            self.s["bank"], self.refill = START, True
        if len(self.shoe.cards) < 15:
            self.shoe.shuffle()
        self.stake = min(self.s["bet"], self.s["bank"])
        self.s["bank"] -= self.stake
        self.player, self.dealer, self.doubled, self.result, self.net = [], [], False, "", 0
        for _ in range(2):
            self.player.append(self.shoe.draw())
            self.dealer.append(self.shoe.draw())
        self.state = "play"
        if is_blackjack(self.player) or is_blackjack(self.dealer):
            self.finish()
        else:
            self.store()
    def hit(self):
        self.player.append(self.shoe.draw())
        v = hand_value(self.player)[0]
        if v > 21:
            self.finish()
        elif v == 21:
            self.stand()
    def stand(self):
        while dealer_draws(self.dealer):
            self.dealer.append(self.shoe.draw())
        self.finish()
    def can_double(self):
        return self.state == "play" and len(self.player) == 2 and self.s["bank"] >= self.stake
    def double(self):
        self.s["bank"] -= self.stake
        self.stake *= 2
        self.doubled = True
        self.player.append(self.shoe.draw())
        if hand_value(self.player)[0] > 21:
            self.finish()
        else:
            self.stand()
    def finish(self):
        back, self.result = settle(self.player, self.dealer, self.stake, self.doubled)
        self.s["bank"] += back
        self.net = back - self.stake
        self.state = "done"
        self.s["hands"] += 1
        self.s["wins"] += self.net > 0
        self.s["best"] = max(self.s["best"], self.s["bank"])
        self.store()
    def on_key(self, key):
        if self.state == "play":
            if key == "F9":
                self.hit()
            elif key == "F10":
                self.stand()
            elif key == "F11" and self.can_double():
                self.double()
        elif key == "F9":
            self.deal()
        elif key == "F11":                                     # between hands: the next bet
            i = BETS.index(self.s["bet"]) if self.s["bet"] in BETS else 0
            cap = max(self.s["bank"], BETS[0])
            nxt = (i + 1) % len(BETS)
            self.s["bet"] = BETS[nxt] if BETS[nxt] <= cap else BETS[0]
            self.store()
    def snapshot(self):
        hide = self.state == "play"
        def total(cards, hidden):
            if not cards:
                return ""
            v, soft = hand_value(cards[:1] if hidden else cards)
            return "%d/%d" % (v - 10, v) if soft and v < 21 and not hidden else str(v)
        return dict(player=list(self.player), dealer=list(self.dealer), hole=hide, state=self.state,
                    ptotal=total(self.player, False), dtotal=total(self.dealer, hide), bank=self.s["bank"],
                    bet=self.s["bet"], stake=self.stake, result=self.result, net=self.net, refill=self.refill,
                    double=self.can_double(), hands=self.s["hands"], wins=self.s["wins"])

ACCENT = SYS_GREEN
CW, CH = 15, 21
FACE, INK_RED, BACK = (228, 228, 233), (220, 40, 40), (24, 52, 120)
ROW_D, ROW_P = 13, 40
CARDS_R = 104                                  # cards stay left of this; the totals are right of it

def fill_poly(cv, pts, c, a=1.0):
    """A filled polygon with smooth edges (3x3 samples per pixel)."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    for yy in range(int(min(ys)), int(max(ys)) + 1):
        for xx in range(int(min(xs)), int(max(xs)) + 1):
            hit = 0
            for sy in (0.17, 0.5, 0.83):
                for sx in (0.17, 0.5, 0.83):
                    px, py, inside = xx + sx, yy + sy, False
                    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
                        if (y0 > py) != (y1 > py) and px < x0 + (py - y0) * (x1 - x0) / (y1 - y0):
                            inside = not inside
                    hit += inside
            cv.blend(xx, yy, c, a * hit / 9.0)

def pip(cv, suit, cx, cy, s):
    """A suit sign about 2s pixels tall: 0 spades, 1 hearts, 2 diamonds, 3 clubs."""
    col = INK_RED if suit in (1, 2) else BLACK
    stem = [(cx, cy + s * 0.1), (cx + s * 0.5, cy + s * 1.05), (cx - s * 0.5, cy + s * 1.05)]
    if suit == 1:
        cv.dot(cx - s * 0.5, cy - s * 0.35, s * 0.56, col)
        cv.dot(cx + s * 0.5, cy - s * 0.35, s * 0.56, col)
        fill_poly(cv, [(cx - s * 1.03, cy - s * 0.2), (cx + s * 1.03, cy - s * 0.2), (cx, cy + s * 0.95)], col)
    elif suit == 2:
        fill_poly(cv, [(cx, cy - s * 1.05), (cx + s * 0.78, cy), (cx, cy + s * 1.05), (cx - s * 0.78, cy)], col)
    elif suit == 0:
        fill_poly(cv, [(cx, cy - s * 1.0), (cx + s * 1.03, cy + s * 0.2), (cx - s * 1.03, cy + s * 0.2)], col)
        cv.dot(cx - s * 0.5, cy + s * 0.25, s * 0.53, col)
        cv.dot(cx + s * 0.5, cy + s * 0.25, s * 0.53, col)
        fill_poly(cv, stem, col)
    else:
        for dx, dy in ((0, -0.5), (-0.55, 0.22), (0.55, 0.22)):
            cv.dot(cx + s * dx, cy + s * dy, s * 0.48, col)
        fill_poly(cv, stem, col)

def card(cv, x, y, c):
    if c is None:                                              # the dealer's hidden card
        cv.rrect(x, y, CW, CH, 3, BACK)
        cv.rframe(x + 2, y + 2, CW - 4, CH - 4, 2, SYS_BLUE, 1.0)
        fill_poly(cv, [(x + 7.5, y + 7), (x + 10.5, y + 10.5), (x + 7.5, y + 14), (x + 4.5, y + 10.5)], SYS_BLUE)
        return
    r, suit = c
    cv.rrect(x, y, CW, CH, 3, FACE)
    txt = RANKS.get(r, str(r))
    draw_smooth(cv, txt, x + (1 if len(txt) > 1 else 2), y + 2, 7, INK_RED if suit in (1, 2) else BLACK, 0.19)
    pip(cv, suit, x + CW / 2.0, y + CH - 7.0, 3.4)

def row(cv, cards, y, hole):
    n = len(cards)
    if not n:
        cv.rframe(L, y, CW, CH, 3, GRAY5)
        cv.rframe(L + 17, y, CW, CH, 3, GRAY5)
        return
    step = 17 if n <= 1 else min(17, (CARDS_R - L - CW) // (n - 1))
    for i, c in enumerate(cards):
        card(cv, L + i * step, y, None if hole and i == 1 else c)

def render(s):
    cv = Canvas()
    header(cv, "BLACKJACK", ACCENT, "$%d" % s["bank"], LABEL)
    for cards, y, name, tot, hole in ((s["dealer"], ROW_D, "DEALER", s["dtotal"], s["hole"]),
                                      (s["player"], ROW_P, "YOU", s["ptotal"], False)):
        row(cv, cards, y, hole)
        rsmooth(cv, name, R, y + 1, 7, LABEL2, 0.15)
        if tot:
            v = int(tot.split("/")[-1])
            col = SYS_RED if v > 21 else LABEL
            rsmooth(cv, tot, R, y + 10, fit_size(tot, R - CARDS_R - 2, (10, 9, 8, 7), 0.17), col, 0.17)
    if s["state"] == "done":
        good, bad = s["net"] > 0, s["net"] < 0
        col = SYS_GREEN if good else SYS_RED if bad else LABEL2
        txt = s["result"] + ("  %+d" % s["net"] if s["net"] else "")
        csmooth(cv, txt, 65, fit_size(txt, R - L, (8, 7), 0.17), col, 0.17)
        footer(cv, "INS DEAL  INS+3 BET %d" % s["bet"])
    elif s["state"] == "play":
        draw_smooth(cv, "BET %d" % s["stake"], L, 65, 8, LABEL2, 0.15)
        if s["refill"]:
            rsmooth(cv, "NEW BANK!", R, 66, 7, SYS_ORANGE, 0.17)
        elif s["double"]:
            rsmooth(cv, "INS+3 DOUBLE", R, 66, 7, GRAY1, 0.15)
        footer(cv, "INS HIT  INS+2 STAND")
    else:
        csmooth(cv, "NEW BANK $%d" % s["bank"] if s["refill"] else "DEALER STANDS ON 17", 65, 7, LABEL2, 0.15)
        footer(cv, "INS DEAL  INS+3 BET %d" % s["bet"])
    return cv

def rigged(cards, bank=START, bet=BETS[0]):
    """An app whose next cards are `cards` (dealt in order: you, dealer, you, dealer, then hits)."""
    a = App(random.Random(1), persist=False)
    a.s.update(bank=bank, bet=bet)
    a.shoe.cards = [(2, 3)] * 20 + list(reversed(cards))
    return a

def previews():
    one = rigged([(9, 1), (13, 0), (5, 3), (7, 2), (4, 2)], bank=140, bet=20)
    one.on_key("F9")
    one.on_key("F9")                                           # 9 + 5 + 4 = 18 against a king
    two = rigged([(1, 0), (6, 1), (12, 1), (9, 3)], bank=225, bet=50)
    two.on_key("F9")
    three = rigged([(10, 3), (6, 2), (7, 0), (10, 1), (8, 1)], bank=90, bet=20)
    three.on_key("F9")
    three.on_key("F10")                                        # 17 stands; the dealer draws 6 + 10 + 8
    return [("1_playing.png", one.snapshot()), ("2_blackjack.png", two.snapshot()), ("3_dealer_bust.png", three.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    A, K, Q = 1, 13, 12
    def h(*ranks):
        return [(r, 0) for r in ranks]
    check("A K", hand_value(h(A, K)), (21, True))
    check("A A", hand_value(h(A, A)), (12, True))
    check("A A 9", hand_value(h(A, A, 9)), (21, True))
    check("A 5 K is hard 16", hand_value(h(A, 5, K)), (16, False))
    check("K Q 2 busts", hand_value(h(K, Q, 2)), (22, False))
    check("A A A A 7", hand_value(h(A, A, A, A, 7)), (21, True))
    check("blackjack needs two cards", (is_blackjack(h(A, Q)), is_blackjack(h(7, 7, 7))), (True, False))
    check("dealer stands on soft 17", (dealer_draws(h(A, 6)), dealer_draws(h(10, 6)), dealer_draws(h(10, 7))),
          (False, True, False))
    check("blackjack pays 3:2", settle(h(A, K), h(10, 9), 10), (25, "BLACKJACK!"))
    check("both blackjack push", settle(h(A, K), h(A, Q), 10), (10, "PUSH"))
    check("dealer blackjack", settle(h(10, 10), h(A, Q), 10), (0, "DEALER BJ"))
    check("win pays 1:1", settle(h(10, 9), h(10, 8), 20), (40, "WIN"))
    check("tie returns the bet", settle(h(10, 8), h(9, 9), 20), (20, "PUSH"))
    check("bust loses even if the dealer busts", settle(h(10, 8, 5), h(10, 6, 9), 20), (0, "BUST"))
    check("dealer bust", settle(h(10, 8), h(10, 6, 9), 20), (40, "DEALER BUST"))
    check("21 after doubling is not a blackjack", settle(h(A, K), h(10, 9), 20, doubled=True), (40, "WIN"))
    deck = Shoe(random.Random(3))
    check("a shoe is one full deck", (len(deck.cards), len(set(deck.cards))), (52, 52))
    # whole hands through on_key
    a = rigged([(10, 0), (10, 1), (8, 0), (7, 1)])
    a.on_key("F9")
    s = a.snapshot()
    check("deal: bet taken, hole card hidden", (s["bank"], s["state"], s["dtotal"], s["ptotal"], s["double"]),
          (90, "play", "10", "18", True))
    a.on_key("F10")
    s = a.snapshot()
    check("stand on 18 beats 17", (s["result"], s["net"], s["bank"], s["hole"], s["dtotal"]), ("WIN", 10, 110, False, "17"))
    a.shoe.cards = [(2, 3)] * 20 + list(reversed([(A, 0), (9, 1), (K, 2), (8, 0)]))
    a.on_key("F9")
    check("natural blackjack settles at once, pays 3:2", (a.state, a.result, a.net, a.s["bank"]),
          ("done", "BLACKJACK!", 15, 125))
    a.shoe.cards = [(2, 3)] * 20 + list(reversed([(5, 0), (9, 1), (6, 2), (7, 0), (10, 3)]))
    a.on_key("F9")
    a.on_key("F11")
    check("double: one card, twice the bet, dealer draws to 17+", (len(a.player), a.stake, a.result, a.net, a.s["bank"]),
          (3, 20, "WIN", 20, 145))
    a.shoe.cards = [(2, 3)] * 20 + list(reversed([(10, 0), (9, 1), (6, 2), (7, 0), (K, 3)]))
    a.on_key("F9")
    a.on_key("F9")
    check("hit to a bust", (a.result, a.net, a.s["bank"], len(a.dealer)), ("BUST", -10, 135, 2))
    a.shoe.cards = [(2, 3)] * 20 + list(reversed([(A, 0), (9, 1), (5, 2), (7, 0), (5, 3)]))
    a.on_key("F9")
    check("soft total is shown both ways", a.snapshot()["ptotal"], "6/16")
    a.on_key("F9")
    check("hitting to 21 stands by itself", (a.state, hand_value(a.player)[0]), ("done", 21))
    check("stats", (a.s["hands"], a.s["wins"]), (5, 4))
    a.on_key("F11")
    check("F11 between hands raises the bet", a.s["bet"], 20)
    a.on_key("F11"); a.on_key("F11"); a.on_key("F11")
    check("the bet cycles back", a.s["bet"], 10)
    b = rigged([(10, 0), (10, 1), (6, 0), (9, 1)], bank=10)
    b.on_key("F9"); b.on_key("F10")
    check("losing the last chips", (b.s["bank"], b.result), (0, "LOSE"))
    b.on_key("F11")
    check("broke: bet stays 10", b.s["bet"], 10)
    b.shoe.cards = [(2, 3)] * 20 + list(reversed([(10, 0), (10, 1), (9, 0), (7, 1)]))
    b.on_key("F9")
    s = b.snapshot()
    check("broke: a fresh bank of 100", (s["refill"], s["bank"], s["stake"]), (True, 90, 10))
    render(s)
    c = rigged([(10, 0), (10, 1), (9, 0), (7, 1)], bank=15, bet=50)
    c.on_key("F9")
    check("a bet larger than the bank uses what is left", (c.stake, c.s["bank"], c.can_double()), (15, 0, False))
    c.on_key("F11")
    check("no double without chips", (c.state, len(c.player)), ("play", 2))
    disk = {}
    d = App(random.Random(4), load=lambda x: dict(x, **disk), save=lambda x: disk.update(x))
    d.shoe.cards = [(2, 3)] * 20 + list(reversed([(10, 0), (10, 1), (9, 0), (8, 1)]))
    d.on_key("F9"); d.on_key("F10")
    check("bank and stats saved", (disk.get("bank"), disk.get("hands"), disk.get("wins"), disk.get("best")),
          (110, 1, 1, 110))
    e = App(random.Random(4), load=lambda x: dict(x, **disk), save=lambda x: None)
    check("saved bank is read back", e.snapshot()["bank"], 110)
    bad = App(random.Random(4), load=lambda x: dict(x, bank=-5, bet=7), save=lambda x: None)
    check("bad saved values are fixed", (bad.s["bank"], bad.s["bet"]), (START, 10))
    render(App(random.Random(1), persist=False).snapshot())
    for _, sn in previews():
        render(sn)
    print("blackjack sim:", "ok" if ok else "FAILED")
    return ok
