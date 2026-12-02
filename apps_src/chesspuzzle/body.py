"""ROG AZOTH II Mate Puzzles -- find the checkmate in one or two moves.

A small chess board with forty mate-in-1 and mate-in-2 puzzles. Move the cursor to a piece, press Enter, move it
to the target square and press Enter again. A right move is answered (in mate-in-2 the defender replies), a wrong
one is refused. Solved puzzles, your current streak and your best streak are saved.
Keys while a puzzle is being played (only these are swallowed): arrows move the cursor, Enter picks / drops a piece
(INS+arrows and INS+ENTER / INS+SPACE too).
  INS pause: gives the arrows and Enter back to other programs   INS+2 next puzzle   INS+3 show the move (ends the
  streak)   INS+ESC quit
  Spare keys: F9 pause   F10 next puzzle   F11 show the move   F12 quit
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
KEYS = {0x25: "LEFT", 0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x0D: "ENTER", 0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = (0x25, 0x26, 0x27, 0x28)
# hold INS (see the kit README): the chords this app answers to, on top of its F keys
INS_KEYS = {"INS": "F9", "INS+ENTER": "ENTER", "INS+SPACE": "ENTER", "INS+BACKSPACE": None}

# (position as the first two FEN fields, solution in UCI). Original positions: composed for this app by a search
# over small piece sets around an exposed king, keeping only those with a single mating idea; every other one is
# mirrored so that Black is to move. No castling and no en passant at the start. sim() checks every solution with
# the move generator below: legal moves, mate at the end, and for mate-in-2 that every defence loses.
PUZZLES = (
    ("1R6/q4k2/4p1p1/4Q3/8/8/R3K3/8 w", "a2a7"),
    ("3k4/8/8/8/3B2b1/P7/K7/2q5 b", "g4e6"),
    ("1k6/pp4Q1/8/5Rp1/1Bb5/2K5/8/8 w", "f5f8"),
    ("4B1k1/5p2/1P5p/8/1n2QR2/1K6/8/8 w", "f4f7 g8h8 e4h7"),
    ("8/4b3/k5p1/1b6/7B/5PPP/6KR/r7 b", "e7c5 h2h1 a1a2"),
    ("4r3/2k5/8/N4p2/8/4qP1R/6P1/5K2 b", "e3e1"),
    ("7k/n6p/3Q2p1/8/8/8/4B2K/8 w", "d6f8"),
    ("8/1k6/8/8/8/B3P1p1/5P1q/5K2 b", "h2f2"),
    ("1k6/pp5n/7R/8/1Q5p/8/8/2K5 w", "h6h7 b8a8 h7h8"),
    ("5k2/8/1b5n/8/8/8/2P1P2p/2R1K3 b", "b6e3 c1b1 h2h1q"),
    ("1k6/p3p3/2R1Q3/8/8/1K6/8/8 w", "e6c8"),
    ("3k4/8/4p3/8/2q5/P7/7P/7K b", "c4f1"),
    ("4k3/3p1p2/3B4/1Q6/8/7K/2P5/8 w", "b5b8"),
    ("6k1/1P5p/p1p5/8/8/6K1/3Q1B2/3N4 w", "d2d7 g8f8 b7b8q"),
    ("3k2b1/8/8/2P5/N3n3/1q6/2P5/3K4 b", "b3e3 c2c3 e3d2"),
    ("8/4k3/6q1/1r6/8/8/4PP2/5K2 b", "b5b1"),
    ("2k5/1ppp4/1p3R2/5B2/2N5/8/1K6/8 w", "f6f8"),
    ("8/8/4k3/7q/R7/8/2P3rP/7K b", "h5h2"),
    ("1k6/1p1Q4/p5B1/8/6Np/2K5/8/8 w", "g6e4 b8a8 d7b7"),
    ("4k3/8/1r6/1q1p4/8/5P2/7P/6K1 b", "b5e2 g1h1 e2f1"),
    ("4k2n/3pp3/8/8/6Q1/6N1/8/1K6 w", "g4g8"),
    ("8/5p2/3k4/7q/3n4/4P2P/PP6/1K6 b", "h5d1"),
    ("2k5/1qp4B/3p4/1Q6/8/8/8/1K2R3 w", "e1e8"),
    ("3k4/2p3B1/3p4/2B5/8/5K1Q/7P/8 w", "h3e6 c7c6 c5b6"),
    ("8/6n1/3q1k2/8/8/6P1/7K/7b b", "d6d5 h2g1 d5g2"),
    ("8/8/3k2q1/8/8/6NB/bP1p4/K7 b", "g6b1"),
    ("1k6/ppp5/1N6/8/5B2/4R3/1K6/8 w", "e3e8"),
    ("8/7k/8/8/q4N2/2P4n/2PP2n1/2K5 b", "a4a1"),
    ("3k4/Q7/7P/8/6p1/8/2P5/2K4R w", "h6h7 d8c8 h7h8q"),
    ("4n3/5k2/8/8/2q5/r7/5P2/4K3 b", "a3a2 e1d1 c4f1"),
    ("4k3/3pp3/4B3/8/2R5/1P6/3K4/8 w", "c4c8"),
    ("2k5/8/8/3b3r/4B3/3PPP2/4K3/2r5 b", "h5h2"),
    ("k7/p7/8/7N/8/8/1K6/2Q5 w", "c1c8"),
    ("QB2k3/3p4/8/8/8/7K/5B2/5R2 w", "f2h4 d7d6 a8c6"),
    ("8/5k2/4b3/7r/8/1P5P/K1p5/1n6 b", "c2c1q a2a1 b1c3"),
    ("8/5k2/2r5/8/8/4PPP1/5K2/1r6 b", "c6c2"),
    ("k7/1p6/r7/8/8/Q7/5B2/2K5 w", "a3f8"),
    ("8/8/3k4/q6P/2p5/r7/PP6/K7 b", "a5e1"),
    ("k7/1p6/P7/8/Q6N/5K2/8/8 w", "a4e4 a8b8 e4b7"),
    ("8/8/2k5/8/6Pq/1PPP4/2K3p1/8 b", "h4f2 c2b1 g2g1q"),
)

# ---------------------------------------------------------------- rules (no castling: puzzles never need it)
KN = ((-2, -1), (-2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2), (2, -1), (2, 1))
KG = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
DIAG, ORTH = ((-1, -1), (-1, 1), (1, -1), (1, 1)), ((-1, 0), (1, 0), (0, -1), (0, 1))

def parse_fen(fen):
    """FEN -> position dict {b: 64 chars, w: white to move, ep: en passant square or -1}. Castling is not used."""
    parts = fen.split()
    b = []
    for row in parts[0].split("/"):
        for ch in row:
            b.extend("." * int(ch) if ch.isdigit() else ch)
    if len(b) != 64:
        raise ValueError("bad board")
    ep = -1
    if len(parts) > 3 and parts[3] != "-":
        ep = (8 - int(parts[3][1])) * 8 + "abcdefgh".index(parts[3][0])
    return {"b": b, "w": parts[1] == "w", "ep": ep}

def sq_name(i):
    return "abcdefgh"[i % 8] + str(8 - i // 8)

def sq_index(name):
    return (8 - int(name[1])) * 8 + "abcdefgh".index(name[0])

def attacked(b, i, by_white):
    """Is square i attacked by the given side?"""
    r, f = divmod(i, 8)
    pawn, knight, king = ("P", "N", "K") if by_white else ("p", "n", "k")
    pr = r + 1 if by_white else r - 1                     # white pawns attack upwards (towards row 0)
    if 0 <= pr < 8:
        for df in (-1, 1):
            if 0 <= f + df < 8 and b[pr * 8 + f + df] == pawn:
                return True
    for dr, df in KN:
        if 0 <= r + dr < 8 and 0 <= f + df < 8 and b[(r + dr) * 8 + f + df] == knight:
            return True
    for dr, df in KG:
        if 0 <= r + dr < 8 and 0 <= f + df < 8 and b[(r + dr) * 8 + f + df] == king:
            return True
    for dirs, pieces in ((DIAG, "BQ"), (ORTH, "RQ")):
        if not by_white:
            pieces = pieces.lower()
        for dr, df in dirs:
            rr, ff = r + dr, f + df
            while 0 <= rr < 8 and 0 <= ff < 8:
                p = b[rr * 8 + ff]
                if p != ".":
                    if p in pieces:
                        return True
                    break
                rr += dr; ff += df
    return False

def own(p, white):
    return p != "." and p.isupper() == white

def pseudo(pos):
    """All moves (from, to, promotion) of the side to move, ignoring checks."""
    b, white, out = pos["b"], pos["w"], []
    for i, p in enumerate(b):
        if not own(p, white):
            continue
        r, f, k = i // 8, i % 8, p.upper()
        if k == "P":
            d, start, last = (-1, 6, 0) if white else (1, 1, 7)
            t = i + d * 8
            if 0 <= r + d < 8 and b[t] == ".":
                out.extend((i, t, q) for q in ("q", "r", "b", "n")) if r + d == last else out.append((i, t, ""))
                if r == start and b[t + d * 8] == ".":
                    out.append((i, t + d * 8, ""))
            for df in (-1, 1):
                if 0 <= f + df < 8 and 0 <= r + d < 8:
                    t = (r + d) * 8 + f + df
                    if (b[t] != "." and not own(b[t], white)) or t == pos["ep"]:
                        out.extend((i, t, q) for q in ("q", "r", "b", "n")) if r + d == last else out.append((i, t, ""))
        elif k in "NK":
            for dr, df in (KN if k == "N" else KG):
                if 0 <= r + dr < 8 and 0 <= f + df < 8 and not own(b[(r + dr) * 8 + f + df], white):
                    out.append((i, (r + dr) * 8 + f + df, ""))
        else:
            for dr, df in (DIAG if k == "B" else ORTH if k == "R" else DIAG + ORTH):
                rr, ff = r + dr, f + df
                while 0 <= rr < 8 and 0 <= ff < 8:
                    t = rr * 8 + ff
                    if own(b[t], white):
                        break
                    out.append((i, t, ""))
                    if b[t] != ".":
                        break
                    rr += dr; ff += df
    return out

def play(pos, mv):
    """The position after a move (no legality check)."""
    i, t, q = mv
    b = list(pos["b"])
    p = b[i]
    ep = -1
    if p in "Pp":
        if t == pos["ep"] and b[t] == ".":
            b[t + (8 if p == "P" else -8)] = "."         # en passant: the passed pawn is behind the target square
        if abs(t - i) == 16:
            ep = (i + t) // 2
        if q:
            p = q.upper() if p == "P" else q
    b[t], b[i] = p, "."
    return {"b": b, "w": not pos["w"], "ep": ep}

def in_check(pos, white=None):
    white = pos["w"] if white is None else white
    k = pos["b"].index("K" if white else "k")
    return attacked(pos["b"], k, not white)

def legal(pos):
    out = []
    for mv in pseudo(pos):
        nxt = play(pos, mv)
        if not in_check(nxt, pos["w"]):
            out.append(mv)
    return out

def has_legal(pos):
    for mv in pseudo(pos):
        if not in_check(play(pos, mv), pos["w"]):
            return True
    return False

def is_mate(pos):
    return in_check(pos) and not has_legal(pos)

def uci(mv):
    return sq_name(mv[0]) + sq_name(mv[1]) + mv[2]

def parse_uci(s):
    return (sq_index(s[:2]), sq_index(s[2:4]), s[4:5])

def mates_in_1(pos):
    return [mv for mv in legal(pos) if is_mate(play(pos, mv))]

def forces_mate2(pos, mv):
    """After our move mv, does every reply allow a mate in one? (and there is at least one reply, or it is mate)"""
    nxt = play(pos, mv)
    replies = legal(nxt)
    if not replies:
        return False                                      # mate in 1 or stalemate: not a mate-in-2 key
    for r in replies:
        after = play(nxt, r)
        if not any(is_mate(play(after, m)) for m in legal(after)):
            return False
    return True

def moves_needed(sol):
    return (len(sol.split()) + 1) // 2

class App:
    def __init__(self, now=time.time, persist=True):
        self.now, self.persist = now, persist
        d = {"index": 0, "solved": [], "streak": 0, "best": 0}
        self.s = load_settings(d) if persist else d
        self.s["solved"] = sorted(set(i for i in self.s["solved"] if isinstance(i, int) and 0 <= i < len(PUZZLES)))
        self.paused, self.hint_until = False, self.now() + 6
        self.load(self.s["index"] % len(PUZZLES) if isinstance(self.s["index"], int) else 0)

    def load(self, k):
        self.k = k
        fen, sol = PUZZLES[k]
        self.start_pos, self.line = parse_fen(fen), [parse_uci(m) for m in sol.split()]
        self.pos, self.ply, self.done, self.failed = self.start_pos, 0, False, False
        self.cur, self.sel, self.last, self.msg, self.show = 36 if self.pos["w"] else 27, -1, None, "", None
        self.paused = False
        self._keys()

    def _keys(self):
        """Arrows and Enter are swallowed only while a puzzle is being played."""
        (typing_paused.set if self.paused or self.done else typing_paused.clear)()

    def start(self):
        self._keys()

    def stop(self):
        typing_paused.clear()

    def _save(self):
        self.s["index"] = self.k
        if self.persist:
            save_settings(self.s)

    def flipped(self):
        return not self.start_pos["w"]                  # the side to solve plays from the bottom

    def try_move(self, mv):
        """Play the user's move if it is right; returns 'mate', 'good', 'wrong' or 'illegal'."""
        moves = legal(self.pos)
        if mv not in moves and (mv[0], mv[1], "q") in moves:
            mv = (mv[0], mv[1], "q")                      # a pawn reaching the last rank becomes a queen
        if mv not in moves:
            return "illegal"
        nxt = play(self.pos, mv)
        if is_mate(nxt):                                  # any mate is accepted, also one the line did not list
            self.pos, self.last, self.done = nxt, mv, True
            return "mate"
        if self.ply == 0 and len(self.line) == 3 and (mv == self.line[0] or forces_mate2(self.pos, mv)):
            reply = self.line[1] if mv == self.line[0] else legal(nxt)[0]
            self.pos, self.last, self.ply = play(nxt, reply), reply, 2
            return "good"
        return "wrong"

    def on_key(self, key):
        self.hint_until = self.now() + 6
        if key == "F9":
            if not self.done:
                self.paused = not self.paused
                self._keys()
            return
        if key == "F10":
            self.load((self.k + 1) % len(PUZZLES))
            self._save()
            return
        if self.paused or self.done:
            return
        if key == "F11":
            mv = self.line[self.ply] if self.ply < len(self.line) else None
            if mv:
                self.show, self.failed, self.msg = mv, True, "SHOWN"
                self.s["streak"] = 0
                self._save()
        elif key in ("LEFT", "RIGHT", "UP", "DOWN"):
            r, f = divmod(self.cur, 8)
            dr, df = {"LEFT": (0, -1), "RIGHT": (0, 1), "UP": (-1, 0), "DOWN": (1, 0)}[key]
            if self.flipped():
                dr, df = -dr, -df
            self.cur = (r + dr) % 8 * 8 + (f + df) % 8
        elif key == "ENTER":
            p = self.pos["b"][self.cur]
            if own(p, self.pos["w"]):
                self.sel = -1 if self.sel == self.cur else self.cur
                self.msg = ""
                return
            if self.sel < 0:
                return
            result = self.try_move((self.sel, self.cur, ""))
            if result == "illegal":
                self.msg = "ILLEGAL"
                return
            self.sel, self.show = -1, None
            if result == "wrong":
                self.msg, self.failed = "WRONG", True
                self.s["streak"] = 0
            elif result == "good":
                self.msg = "GOOD"
            else:
                self.msg = "MATE!"
                if self.k not in self.s["solved"]:
                    self.s["solved"] = sorted(self.s["solved"] + [self.k])
                if not self.failed:
                    self.s["streak"] += 1
                    self.s["best"] = max(self.s["best"], self.s["streak"])
                self._keys()
            self._save()

    def snapshot(self):
        targets = [t for f, t, q in legal(self.pos) if f == self.sel] if self.sel >= 0 else []
        hint = self.now() < self.hint_until and not self.msg
        return dict(b="".join(self.pos["b"]), flip=self.flipped(), white=self.start_pos["w"], k=self.k,
                    n=moves_needed(PUZZLES[self.k][1]), cur=self.cur if not (self.paused or self.done) else -1,
                    sel=self.sel, targets=sorted(set(targets)), last=list(self.last[:2]) if self.last else [],
                    show=list(self.show[:2]) if self.show else [], msg=self.msg, done=self.done, paused=self.paused,
                    streak=self.s["streak"], best=self.s["best"], solved=len(self.s["solved"]),
                    hint=int(self.now() - self.hint_until + 6) // 2 % 3 if hint else -1)

# 8x8 piece shapes; each gets a one-pixel outline in the opposite colour so it reads on both square colours
SHAPES = {
    "P": ("........", "...##...", "..####..", "..####..", "...##...", "..####..", ".######.", "........"),
    "N": ("..##....", ".#####..", "#######.", "##.####.", "...####.", "..#####.", ".######.", ".######."),
    "B": ("...##...", "..####..", ".###.##.", ".##.###.", "..####..", "...##...", ".######.", ".######."),
    "R": ("##.##.##", "########", ".######.", "..####..", "..####..", ".######.", "########", "........"),
    "Q": ("#..##..#", "##.##.##", "########", ".######.", "..####..", ".######.", "########", "........"),
    "K": ("...##...", ".######.", "...##...", ".######.", "########", ".######.", "..####..", "########"),
}
_OUT = {}
def outline(k):
    if k not in _OUT:
        fill = set((x, y) for y, row in enumerate(SHAPES[k]) for x, ch in enumerate(row) if ch == "#")
        _OUT[k] = (fill, set((x + dx, y + dy) for x, y in fill for dx in (-1, 0, 1) for dy in (-1, 0, 1)) - fill)
    return _OUT[k]

ACC = SYS_TEAL
SQ, BX, BY = 10, X0, 3
PX = 102
LIGHT, DARK = (112, 112, 118), (58, 58, 62)

def square_xy(i, flip):
    r, f = divmod(i, 8)
    if flip:
        r, f = 7 - r, 7 - f
    return BX + f * SQ, BY + r * SQ

def render(s):
    cv = Canvas()
    for i in range(64):
        x, y = square_xy(i, s["flip"])
        cv.rect(x, y, SQ, SQ, LIGHT if (i // 8 + i % 8) % 2 == 0 else DARK)
        if i in s["last"]:
            for yy in range(y, y + SQ):
                for xx in range(x, x + SQ):
                    cv.blend(xx, yy, SYS_YELLOW, 0.35)
        if i == s["sel"]:
            cv.rect(x, y, SQ, SQ, tuple(c * 2 // 3 for c in ACC))
        if i in s["show"]:
            cv.rframe(x, y, SQ, SQ, 2, SYS_ORANGE, 2)
        p = s["b"][i]
        if p != ".":
            fill, edge = outline(p.upper())
            ink, rim = (LABEL, BLACK) if p.isupper() else ((16, 16, 18), (205, 205, 210))
            for px, py in edge:
                cv.pset(x + 1 + px, y + 1 + py, rim)
            for px, py in fill:
                cv.pset(x + 1 + px, y + 1 + py, ink)
        if i in s["targets"]:
            cv.dot(x + 5, y + 5, 1.8 if p == "." else 2.6, ACC, 0.9)
        if i == s["cur"]:
            cv.rframe(x, y, SQ, SQ, 2, ACC, 1.5)
    draw_smooth(cv, "#%d" % (s["k"] + 1), PX, 2, 8, ACC, 0.17)
    draw_smooth(cv, "MATE", PX, 13, 8, LABEL, 0.16)
    draw_smooth(cv, "IN %d" % s["n"], PX, 23, 8, LABEL, 0.16)
    white = s["white"]
    cv.dot(PX + 2.5, 39.5, 2.5, LABEL if white else (16, 16, 18))
    if not white:
        cv.ring(PX + 2.5, 39.5, 2.5, 1, LABEL2)
    draw_smooth(cv, "WHITE" if white else "BLACK", PX + 7, 36, 7, LABEL2, 0.15)
    if s["paused"]:
        draw_smooth(cv, "PAUSED", PX, 49, 7, ACC, 0.17)
        draw_smooth(cv, "INS", PX, 67, 7, LABEL, 0.17)
        draw_smooth(cv, "PLAY", PX, 76, 7, GRAY1, 0.15)
        return cv
    if s["msg"]:
        good = s["msg"] in ("MATE!", "GOOD")
        color = SYS_GREEN if good else SYS_ORANGE if s["msg"] in ("SHOWN", "ILLEGAL") else SYS_RED
        draw_smooth(cv, s["msg"], PX, 49, fit_size(s["msg"], X1 - PX + 1, (8, 7), 0.17), color, 0.17)
    elif s["hint"] >= 0:
        key, word = (("ENTER", "MOVE"), ("INS+3", "SHOW"), ("INS", "PAUSE"))[s["hint"]]
        draw_smooth(cv, key, PX, 49, 7, LABEL, 0.17)
        draw_smooth(cv, word, PX, 58, 7, GRAY1, 0.15)
    else:
        draw_smooth(cv, "SOLVED", PX, 49, 7, LABEL2, 0.15)
        draw_smooth(cv, "%d/%d" % (s["solved"], len(PUZZLES)), PX, 58, 7, LABEL, 0.16)
    if s["done"]:
        draw_smooth(cv, "INS+2", PX, 67, 7, LABEL, 0.17)
        draw_smooth(cv, "NEXT", PX, 76, 7, GRAY1, 0.15)
    else:
        draw_smooth(cv, "STREAK", PX, 67, 7, LABEL2, 0.15)
        draw_smooth(cv, str(s["streak"]), PX, 76, 7, LABEL, 0.16)
    return cv

def previews():
    t = [0.0]
    a = App(now=lambda: t[0], persist=False)
    a.s.update(streak=3, best=7, solved=list(range(11)))
    a.load(3)                                            # mate in 2, White to move: pick the key move's piece
    a.cur = a.line[0][0]
    a.on_key("ENTER")
    a.cur = a.line[0][1]
    t[0] += 10
    one = a.snapshot()
    a.on_key("ENTER")                                    # right: the defender answers
    t[0] += 10
    two = a.snapshot()
    b = App(now=lambda: t[0], persist=False)
    b.s.update(streak=4, best=7, solved=list(range(12)))
    b.load(1)                                            # mate in 1, Black to move (board turned round)
    b.cur, b.sel = b.line[0][1], b.line[0][0]
    b.on_key("ENTER")
    return [("1_pick.png", one), ("2_reply.png", two), ("3_mate.png", b.snapshot())]

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    def perft(p, d):
        return 1 if d == 0 else sum(perft(play(p, m), d - 1) for m in legal(p))
    check("move generator: start position", [perft(parse_fen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w"), d)
                                              for d in (1, 2, 3)], [20, 400, 8902])
    check("move generator: checks, pins, en passant (perft 3)",
          perft(parse_fen("8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - -"), 3), 2812)
    check("en passant capture removes the pawn",
          play(parse_fen("8/8/8/3Pp3/8/8/8/k6K w - e6"), parse_uci("d5e6"))["b"][28], ".")
    check("promotion", play(parse_fen("8/P7/8/8/8/8/8/k6K w"), parse_uci("a7a8q"))["b"][0], "Q")
    check("back rank mate is mate", is_mate(parse_fen("R5k1/5ppp/8/8/8/8/8/6K1 b")), True)
    check("stalemate is not mate", is_mate(parse_fen("7k/5Q2/6K1/8/8/8/8/8 b")), False)
    check("count", (len(PUZZLES), sum(1 for f, s in PUZZLES if len(s.split()) == 1)), (40, 24))
    for k, (fen, sol) in enumerate(PUZZLES):
        pos = parse_fen(fen)
        line = [parse_uci(m) for m in sol.split()]
        name = "puzzle %d" % (k + 1)
        check(name + " start is legal", (pos["b"].count("K"), pos["b"].count("k"), in_check(pos, not pos["w"])),
              (1, 1, False))
        p, good = pos, True
        for mv in line:
            if mv not in legal(p):
                good = False
                break
            p = play(p, mv)
        check(name + " line is legal and ends in mate", good and is_mate(p), True)
        if len(line) == 3:
            check(name + " has no mate in one", mates_in_1(pos), [])
            check(name + " key forces mate in two against every defence", forces_mate2(pos, line[0]), True)
    t = [0.0]
    a = App(now=lambda: t[0], persist=False)
    a.load(0)                                            # mate in 1 for White: a2a7
    check("starts playing", (typing_paused.is_set(), a.flipped()), (False, False))
    a.cur = sq_index("a2"); a.on_key("ENTER")
    check("select a piece", a.sel, sq_index("a2"))
    a.cur = sq_index("a5"); a.on_key("ENTER")
    check("a legal move that does not mate is wrong", (a.msg, a.failed, a.pos is a.start_pos), ("WRONG", True, True))
    a.cur = sq_index("a2"); a.on_key("ENTER")
    a.cur = sq_index("b3"); a.on_key("ENTER")
    check("an illegal move is refused", (a.msg, a.sel), ("ILLEGAL", sq_index("a2")))
    a.cur = sq_index("a2"); a.on_key("ENTER")
    check("Enter on the selected piece drops it", a.sel, -1)
    a.on_key("F9"); a.on_key("ENTER")
    check("pause frees the keys and ignores Enter", (typing_paused.is_set(), a.sel), (True, -1))
    a.on_key("F9")
    a.cur = sq_index("a2"); a.on_key("ENTER"); a.cur = sq_index("a7"); a.on_key("ENTER")
    check("mate after a mistake: solved, streak not raised", (a.done, a.s["solved"], a.s["streak"], typing_paused.is_set()),
          (True, [0], 0, True))
    render(a.snapshot())
    a.on_key("F10")
    check("next puzzle", (a.k, a.done, a.flipped(), typing_paused.is_set()), (1, False, True, False))
    a.cur = sq_index("d8")
    a.on_key("UP")                                       # the board is turned round: up goes towards rank 1
    check("cursor follows the turned board", sq_name(a.cur), "d7")
    a.cur = sq_index("g4"); a.on_key("ENTER"); a.cur = sq_index("e6"); a.on_key("ENTER")
    check("clean solve raises the streak", (a.done, a.s["streak"], a.s["best"]), (True, 1, 1))
    a.load(3)                                            # mate in 2
    a.on_key("F11")
    check("show the move ends the streak", (a.show, a.s["streak"], a.msg), (a.line[0], 0, "SHOWN"))
    render(a.snapshot())
    a.cur, a.sel = a.line[0][1], a.line[0][0]
    a.on_key("ENTER")
    check("right key: the defender replies", (a.msg, a.ply, a.last == a.line[1], a.pos["w"]), ("GOOD", 2, True, True))
    a.cur, a.sel = a.line[2][1], a.line[2][0]
    a.on_key("ENTER")
    check("mate in two solved", (a.done, a.msg), (True, "MATE!"))
    a.load(len(PUZZLES) - 1)                             # black promotes on the last move
    a.cur, a.sel = a.line[0][1], a.line[0][0]; a.on_key("ENTER")
    mv = a.line[2]
    a.cur, a.sel = mv[1], mv[0]; a.on_key("ENTER")
    check("promotion to a queen happens by itself", (a.done, a.pos["b"][mv[1]]), (True, "q"))
    a.on_key("F10")
    check("F10 wraps to the first puzzle", a.k, 0)
    a.stop()
    check("stop frees the keys", typing_paused.is_set(), False)
    for _, sn in previews():
        render(sn)
    print("chesspuzzle sim:", "ok" if ok else "FAILED")
    return ok
