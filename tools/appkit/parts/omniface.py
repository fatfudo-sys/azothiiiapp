# ---------------------------------------------------------------- faces (24x16 screen on OMNI's helmet)
PAL = {"r": (255, 70, 50), "y": (255, 225, 70), "k": (255, 120, 180), "p": (130, 90, 210), "g": (150, 150, 165),
       "w": (255, 255, 255), "+": (80, 220, 255), "G": (80, 255, 120), "o": (255, 150, 40)}
MAINC = {"W": (255, 255, 255), "P": (255, 120, 180), "G": (80, 255, 120), "Y": (255, 225, 70), "R": (255, 70, 60),
         "C": (80, 220, 255), "O": (255, 150, 40), "V": (170, 110, 255), "B": (90, 150, 255)}
EYES = {
    "serious": [".....", "##...", ".###.", "..###", "....."],
    "angry": ["##...", "###..", ".###.", "..###", "....."],
    "sad": [".....", "..###", ".###.", "##...", "....."],
    "line": [".....", ".....", "#####", ".....", "....."],
    "dot": [".....", ".###.", ".###.", ".###.", "....."],
    "big": [".###.", "#####", "#####", "#####", ".###."],
    "happy": [".....", ".###.", "#...#", ".....", "....."],
    "smile": [".....", "#...#", ".###.", ".....", "....."],
    "heart": [".#.#.", "#####", "#####", ".###.", "..#.."],
    "star": ["#.#.#", ".###.", "#####", ".###.", "#.#.#"],
    "dollar": [".###.", "#.#..", ".###.", "..#.#", ".###."],
    "dead": ["#...#", ".#.#.", "..#..", ".#.#.", "#...#"],
    "dizzy": [".###.", "#...#", "#.#.#", "#.###", ".###."],
    "cry": [".....", ".....", "#####", "..+..", "..+.."],
    "shock": ["#####", "#...#", "#.#.#", "#...#", "#####"],
    "sleepy": [".....", ".....", "#####", "#####", "....."],
    "tired": [".....", ".###.", ".###.", ".....", "ppppp"],
    "shades": ["ggggg", "gwggg", "ggggg", ".ggg.", "....."],
}
MOUTHS = {
    "flat": ["#####"], "tiny": ["###"],
    "smile": ["#...#", ".###."],
    "grin": ["#######", ".#####.", "..###.."],
    "teeth": ["#######", "#.#.#.#", "#######"],
    "sad": [".###.", "#...#"],
    "o": [".##.", "#..#", "#..#", ".##."],
    "oh": [".##.", "#..#", ".##."],
    "tongue": ["#######", "..kkk.."],
    "smirk": ["...###", "###..."],
    "wavy": ["#.#.#.#", ".#.#.#."],
    "cat": ["#.#.#", ".#.#."],
    "kiss": [".k.k.", "kkkkk", ".kkk.", "..k.."],
    "drool": ["#...#", ".###.", "..+..", "..+.."],
    "yawn": [".###.", "#...#", "#...#", "#...#", ".###."],
    "scream": ["#######", "#.....#", "#.....#", "#######"],
}
PINK2 = (255, 110, 150)
G3 = {"?": "111001010000010", "!": "010010010000010", "$": "011110010011110"}

def _g3(p, ch, x, y, c):
    for i, b in enumerate(G3[ch]):
        if b == "1":
            p(x + i % 3, y + i // 3, c)

def _plus(p, x, y, c):
    for dx, dy in ((1, 0), (0, 1), (1, 1), (2, 1), (1, 2)):
        p(x + dx, y + dy, c)

def _pts(color, pts):
    return lambda p: [p(x, y, color) for x, y in pts]

EXTRAS = {
    "blush": lambda p: [p(x, y, PINK2) for x in (1, 2, 3, 20, 21, 22) for y in (8, 9)],
    "sweat": _pts((80, 220, 255), [(1, 0), (1, 1), (0, 2), (1, 2), (2, 2), (0, 3), (1, 3), (2, 3), (1, 4)]),
    "vein": _pts((255, 70, 60), [(21, 0), (23, 0), (22, 1), (21, 2), (23, 2)]),
    "zzz": _pts((200, 200, 255), [(21, 0), (22, 0), (23, 0), (22, 1), (21, 2), (22, 2), (23, 2)]),
    "hearts": lambda p: [p(x + ox, y, (255, 120, 180)) for ox in (0, 21)
                         for x, y in ((0, 0), (2, 0), (0, 1), (1, 1), (2, 1), (1, 2))],
    "note": _pts((255, 225, 70), [(23, 0), (23, 1), (23, 2), (23, 3), (22, 3), (22, 4), (21, 4), (21, 3)]),
    "ques": lambda p: _g3(p, "?", 21, 0, (255, 225, 70)),
    "excl": lambda p: _g3(p, "!", 21, 0, (255, 80, 60)),
    "tears": _pts((80, 220, 255), [(3, 8), (3, 9), (3, 10), (3, 11), (20, 8), (20, 9), (20, 10), (20, 11)]),
    "bridge": lambda p: [p(x, 4, (150, 150, 165)) for x in range(8, 16)],
    "flame": lambda p: [p(10 + x, y, (255, 225, 70) if ch == "y" else (255, 80, 40))
                        for y, row in enumerate(("..r..", ".rrr.", "rryrr", ".rrr.")) for x, ch in enumerate(row)
                        if ch != "."],
    "gloom": _pts((90, 90, 220), [(9, 0), (9, 1), (9, 2), (12, 0), (12, 1), (12, 2), (12, 3), (15, 0), (15, 1), (15, 2)]),
    "dollars": lambda p: (_g3(p, "$", 21, 0, (80, 255, 120)), _g3(p, "$", 0, 0, (80, 255, 120))),
    "stars": lambda p: [_plus(p, x, 0, (255, 225, 70)) for x in (0, 10, 21)],
    "spark": lambda p: [_plus(p, x, 0, (255, 225, 70)) for x in (0, 21)],
    "snow": _pts((230, 240, 255), [(1, 1), (22, 2), (3, 13), (20, 12), (11, 0), (8, 14), (15, 14)]),
}

# name | eyes (left,right) | mouth | extras | colour | mood category | words that show it
EXPR_SRC = """
normal|serious|flat||W|calm|
happy|happy|smile|blush|W|joy|HAPPY,JOY,SMILE,FUN,YAY
laugh|happy|grin||W|joy|LOL,HAHA,LMAO,ROFL
love|heart|smile|hearts|P|love|LOVE,LUV,ILU
hate|angry|teeth|vein|R|anger|HATE,GRR,DISLIKE
money|dollar|grin|dollars|G|money|MONEY,CASH,RICH,COIN
sleep|sleepy|flat|zzz|W|sleep|SLEEP,ZZZ,NAP,BED
cry|cry|sad|tears|W|sad|CRY,TEAR,SOB
wow|shock|o|excl|W|surprise|WOW,OMG,WHOA
dizzy|dizzy|wavy|stars|Y|tired|DIZZY,SPIN
dead|dead|flat||W|tired|DEAD,RIP,DIE
cool|shades|smirk|bridge|W|cool|COOL,SWAG,BOSS
angry|angry|scream|vein,flame|R|anger|ANGRY,RAGE,MAD
think|dot|flat|ques|W|brain|THINK,HMM,WHY
wink|dot,happy|tongue||W|joy|WINK,TEASE
kiss|smile|kiss|hearts|P|love|KISS,MUA,XOXO
shy|smile|tiny|blush|P|love|SHY,BLUSH,CUTE
nervous|dot|wavy|sweat|W|stress|NERVOUS,PANIC,SWEAT
starry|star|grin|spark|Y|joy|STAR,SHINE
gg|happy|grin|spark|Y|gamer|GG,WP,GLHF
win|star|grin|stars|Y|gamer|WIN,VICTORY,CHAMP
lose|cry|sad|gloom|C|sad|LOSE,LOSS,DEFEAT
noob|dot|flat|ques|W|stress|NOOB,NEWBIE
carry|shades|grin|flame|Y|gamer|CARRY,MVP
headshot|serious|smirk|spark|R|gamer|HEADSHOT,AIM,SNIPE
ace|star|teeth|flame|Y|gamer|ACE,PENTA
clutch|serious|flat|flame|O|gamer|CLUTCH,FOCUS
lag|dizzy|wavy|sweat|C|stress|LAG,PING,DISCONNECT
pro|shades|smile|spark|W|gamer|PRO,ELITE
faker|serious|smirk|flame|R|gamer|FAKER,UNKILLABLE
rog|serious|grin|flame|R|gamer|ROG,REPUBLIC,OMNI
razer|angry|teeth|vein|G|anger|RAZER,SNAKE
logi|angry|flat|vein|C|anger|LOGI,LOGITECH
steel|serious|flat||C|calm|STEELSERIES,STEEL
corsair|serious|smirk||Y|calm|CORSAIR,PIRATE
hyperx|angry|smirk|vein|R|anger|HYPERX
buff|big|grin|flame|O|gamer|BUFF,POWER,STRONG
nerf|sad|wavy|gloom|C|sad|NERF,WEAK
tilt|angry|wavy|vein,sweat|R|anger|TILT,TOXIC
afk|sleepy|flat|zzz|W|sleep|AFK,IDLE
rush|serious|grin|flame|O|gamer|RUSH,GANK,FIGHT
hungry|dot|drool||W|hungry|HUNGRY,FOOD,EAT
pizza|heart|drool|hearts|O|hungry|PIZZA,BURGER,FRIES
boba|happy|smile|hearts|P|hungry|BOBA,TEA,MILK
ramen|happy|grin|spark|O|hungry|RAMEN,NOODLE,SUSHI
cake|star|smile|hearts|P|joy|CAKE,SWEET,CANDY
coffee|big|flat|spark|O|brain|COFFEE,CAFE
beer|smile|smirk|blush|Y|joy|BEER,CHEERS
full|smile|flat||W|calm|FULL,BURP
sick|dizzy|sad|sweat|G|tired|SICK,FLU,ILL
cold|dot|wavy|snow|C|tired|COLD,FREEZE,SNOW
hot|dizzy|o|sweat,flame|R|tired|HOT,FIRE,BURN
rain|sad|flat|gloom|C|sad|RAIN,STORM,CLOUD
sunny|shades|smile|spark|Y|joy|SUN,SUNNY,BEACH
tired|tired|flat||W|tired|TIRED,EXHAUSTED
yawn|sleepy|yawn|zzz|W|sleep|YAWN,SLEEPY
lazy|sleepy|smirk||W|sleep|LAZY,CHILL
bored|line|flat||W|calm|BORED,MEH,BLAH
busy|serious|flat|sweat|W|brain|BUSY,WORK,JOB
study|dot|flat|ques|W|brain|STUDY,LEARN,BOOK
genius|star|smirk|spark|Y|brain|GENIUS,SMART,BRAIN
idea|big|smile|excl|Y|brain|IDEA,LIGHT,EUREKA
sorry|cry|tiny|tears|W|sad|SORRY,FORGIVE
thanks|smile|smile|hearts|P|love|THANKS,THX
hello|happy|smile||W|joy|HELLO,HEY,YOYO
bye|smile|smile||W|calm|BYE,SEEYA,CYA
yes|happy|grin||G|joy|YES,YEP,SURE
nope|line|flat||R|calm|NOPE,NAH,NEVER
oops|shock|wavy|sweat|W|stress|OOPS,WHOOPS,MISTAKE
what|shock|o|ques|W|surprise|WHAT,HUH
wtf|shock|scream|excl|R|anger|WTF,WTH
please|cry|smile|tears|W|sad|PLEASE,PLS,BEG
nice|happy|smile|spark|G|joy|NICE,GOOD,GREAT
bad|angry|sad||R|sad|BAD,AWFUL,TERRIBLE
evil|angry|grin|flame|V|dark|EVIL,DARK,VILLAIN
devil|angry|grin|flame|R|dark|DEVIL,IMP,DEMON
angel|smile|smile|spark|Y|love|ANGEL,HEAVEN,HALO
ghost|dot|o|gloom|V|tired|GHOST,BOO,SPOOK
alien|big|flat|stars|G|calm|ALIEN,UFO,SPACE
robot|serious|flat||C|calm|ROBOT,BEEP,CYBORG
cat|dot|cat||W|joy|CAT,MEOW,KITTY
dog|happy|tongue||W|joy|DOG,WOOF,PUPPY
duck|dot|tiny||Y|joy|DUCK,QUACK
panda|dot|cat||W|joy|PANDA,BEAR
fish|dot|oh||C|calm|FISH,SEA
pig|dot|tiny|blush|P|joy|PIG,OINK
bunny|dot|cat|blush|P|joy|BUNNY,RABBIT
fox|serious|smirk||O|cool|FOX,TRICK
shark|angry|teeth||C|anger|SHARK,BITE
dragon|angry|teeth|flame|G|gamer|DRAGON,DINO
jump|happy|grin||W|joy|JUMP,HOP,DANCE
run|serious|oh|sweat|W|train|RUN,SPRINT,JOG
gym|angry|teeth|sweat|O|train|GYM,LIFT,TRAIN
punch|angry|scream|vein|R|anger|PUNCH,KICK,HIT
music|happy|smile|note|P|joy|MUSIC,SONG,SING
dj|shades|grin|note|P|cool|DJ,BEAT,DISCO
movie|big|oh|spark|W|joy|MOVIE,FILM,TV
shop|dollar|smile|dollars|G|money|SHOP,BUY,SALE
broke|cry|sad|dollars|G|sad|BROKE,POOR,DEBT
bank|dollar|smile|spark|G|money|BANK,SAVE,PRIZE
vip|shades|grin|dollars|Y|money|VIP,LUXURY,GOLD
gift|star|smile|hearts|P|joy|GIFT,PRESENT
lucky|star|grin|stars|Y|joy|LUCKY,LUCK,CLOVER
sad|sad|sad||W|sad|SAD,BLUE,LONELY
miss|sad|tiny|hearts|P|love|MISS,MISSU
hug|smile|smile|hearts|P|love|HUG,CUDDLE
date|heart|smile|blush|P|love|DATE,CRUSH,ROMANCE
jealous|angry|sad|vein|G|anger|JEALOUS,ENVY
proud|star|smirk|spark|Y|joy|PROUD,HERO
brave|serious|smirk|flame|O|gamer|BRAVE,COURAGE
scared|shock|wavy|sweat|C|stress|SCARED,FEAR,HORROR
stress|dizzy|teeth|sweat,vein|R|stress|STRESS,DEADLINE,EXAM
relax|smile|smile||W|calm|SPA,ZEN,PEACE,RELAX
pray|smile|tiny|spark|Y|calm|PRAY,WISH,HOPE
cheer|happy|grin|stars|Y|joy|CHEER,HOORAY,PARTY
smug|serious|smirk||W|cool|SMUG,EZ,EASY
salty|angry|flat|sweat|C|anger|SALTY,BM
error|dead|wavy||R|tired|ERROR,BUG,CRASH
loading|dizzy|flat||W|calm|LOADING,WAIT
virus|dizzy|scream|gloom|G|tired|VIRUS
hack|serious|grin|flame|G|dark|HACKER,CHEAT
queen|shades|smile|hearts,spark|P|love|QUEEN,KING,CROWN
ending|smile|tiny|stars|Y|calm|ENDING,FINISH
"""

def parse_expr(src):
    """The table above -> ({face name: face}, {word: face name})."""
    expr, kw = {}, {}
    for line in src.strip().splitlines():
        n, eyes, mouth, ex, col, cat, kws = line.split("|")
        left, _, right = eyes.partition(",")
        expr[n] = dict(eyes=(left, right or left), mouth=mouth, extras=[x for x in ex.split(",") if x], col=col, cat=cat)
        for k in [k for k in kws.split(",") if k]:
            kw.setdefault(k, n)
    return expr, kw

EXPR, KW = parse_expr(EXPR_SRC)
MAXKW = max(len(k) for k in KW)

# ---- more looks for Omni Moods. They live only in EXPR_ALL: EXPR, KW and the rows above are what the game uses.
PAL.update({"d": (34, 38, 56), "e": (130, 145, 190), "z": (200, 200, 255)})
EYES.update({
    # Ready to Rock: a stern brow over a small bar on each side; the right brow is raised one step higher.
    "rock_l": [".......", "##.....", ".###...", "...###.", ".......", ".#####.", ".#####."],
    "rock_r": ["##.....", ".###...", "...###.", ".......", ".......", ".#####.", ".#####."],
    # sunglasses: a frame, a dark lens and a glint (the bridge and the arms are the "shades2" extra)
    "lens": ["########", "#dddewd#", "#ddewdd#", "#dewddd#", "#dddddd#", ".######."],
    "heart2": [".##.##.", "#######", "#######", ".#####.", "..###..", "...#..."],
    "dot2": [".###.", "#w###", "#####", "#####", ".###."],
    "gt": ["#....", ".##..", "..###", ".##..", "#...."],
    "brow_dot": ["#####", ".....", ".###.", ".###.", "....."],
    "sq": ["#####", "#w###", "#####", "#####", "....."],
    "closed": [".....", ".....", ".....", ".....", "#####", "#####"],
    "specs": [".#####.", "#.....#", "#.###.#", "#.###.#", "#.###.#", "#.....#", ".#####."],
    "oval": [".##.", "####", "####", "####", ".##."],
    "almond": [".......", "###....", ".#####.", "..#####", "...###."],
})
MOUTHS.update({
    "rock": ["........#", "#......#.", ".######.."],
    "mini": ["#.#", ".#."],
    "grill": ["#.#.#.#.#"],
    "bar": ["#########", "#.###...#", "#########"],
})
MOUTH_Y = {"rock": 10, "mini": 11, "bar": 10}

def _rows(p, rows, x, y, col=None):
    """A little picture for EXTRAS: letters from PAL (or `col` for '#'), '.' is empty."""
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch != ".":
                p(x + i, y + j, col if (ch == "#" and col) else PAL.get(ch, col))

EXTRAS.update({
    "shades2": lambda p: [p(x, y, (255, 255, 255)) for x, y in ((11, 3), (12, 3), (1, 3), (2, 3), (21, 3), (22, 3))],
    "heart1": lambda p: _rows(p, ["k.k", "kkk", ".k."], 21, 0),
    "confetti": lambda p: [p(x, y, PAL[c]) for x, y, c in (
        (1, 1, "r"), (5, 0, "y"), (9, 1, "+"), (12, 0, "k"), (15, 1, "G"), (19, 0, "o"), (22, 1, "+"), (0, 6, "y"),
        (23, 7, "k"), (1, 11, "G"), (22, 12, "r"), (3, 14, "+"), (8, 15, "y"), (14, 14, "k"), (20, 15, "G"))],
    "leds": lambda p: [p(x, 0, PAL[c]) for x, c in ((9, "r"), (11, "y"), (13, "G"), (15, "+"))],
    "matrix": lambda p: [p(x, y, (40 + 30 * ((x + y) % 3), 255 - 70 * ((x + y) % 3), 90)) for x in (0, 1, 22, 23)
                         for y in range(0, 16) if (y + x * 2) % 3],
    "spin": lambda p: [p(x, y, c) for x, y, c in ((9, 0, (90, 90, 90)), (12, 0, (160, 160, 160)), (15, 0, (255, 255, 255)))],
    "zzz2": lambda p: (_rows(p, ["#####", "...#.", "..#..", ".#...", "#####"], 19, 0, PAL["z"]),
                       _rows(p, ["###", "..#", "###"], 14, 0, PAL["z"])),
    "drop": lambda p: _rows(p, [".+.", "+++", "+++", ".+."], 0, 0),
    "specs2": lambda p: [p(x, 5, (255, 255, 255)) for x in (10, 11, 12, 13)],
    "whisk": lambda p: [p(x, y, (200, 200, 210)) for x, y in ((0, 9), (1, 9), (0, 11), (1, 11), (22, 9), (23, 9),
                                                              (22, 11), (23, 11))],
    "ears": lambda p: (_rows(p, ["#..", "##.", "###"], 0, 0, (200, 200, 210)),
                       _rows(p, ["..#", ".##", "###"], 21, 0, (200, 200, 210))),
    "wisp": lambda p: [p(x, y, PAL["p"]) for x, y in ((1, 9), (2, 10), (1, 11), (2, 12), (22, 9), (21, 10), (22, 11),
                                                      (21, 12), (11, 15), (12, 14), (13, 15))],
})

MOOD_SRC = """
ready_to_rock|rock_l,rock_r|rock||W|cool|
chilled_out|lens|tiny|shades2|W|cool|
brave2|rock_l|smile|spark|O|cool|
in_love|heart2|mini||W|love|
thanks2|happy|smile|blush,spark|P|love|
hug2|smile|smile|blush,hearts|P|love|
crush|dot2|mini|blush,heart1|P|love|
party_time|happy|grin|confetti|Y|joy|
giggles|gt|grin|blush|W|joy|
focused|brow_dot|flat||C|calm|
study2|specs|mini|specs2,ques|W|brain|
hacking|serious|smirk|matrix|G|dark|
loading2|dot|bar|spin|W|calm|
sleepy2|closed|flat|zzz2|W|sleep|
yawn2|closed|yawn||W|sleep|
stressed2|dizzy|teeth|drop,vein|R|stress|
oops2|dot|wavy|drop|W|stress|
salty2|angry|flat|drop|C|anger|
scared2|shock|wavy|drop|C|stress|
ghost2|oval|o|wisp|V|tired|
alien2|almond|tiny||G|calm|
robot2|sq|grill|leds|C|calm|
cat2|dot2|cat|whisk,ears|W|joy|
"""
EXPR_ALL = dict(EXPR)
EXPR_ALL.update(parse_expr(MOOD_SRC)[0])

def bitmap(cv, rows, x, y, main, mirror=False):
    """Rows of characters as pixels: '#' in the main colour, other letters from PAL, '.' transparent."""
    for r, row in enumerate(rows):
        if mirror:
            row = row[::-1]
        for k, ch in enumerate(row):
            if ch != ".":
                cv.pset(x + k, y + r, main if ch == "#" else PAL.get(ch, main))

def ellipse(cv, cx, cy, rx, ry, colorfn):
    for y in range(int(cy - ry), int(cy + ry) + 1):
        dy = (y - cy) / ry
        if abs(dy) > 1:
            continue
        hw = rx * math.sqrt(1 - dy * dy)
        for x in range(int(round(cx - hw)), int(round(cx + hw)) + 1):
            cv.pset(x, y, colorfn(x, y))

def draw_face(cv, fx, fy, name):
    e = EXPR_ALL.get(name, EXPR["normal"])
    main = MAINC[e["col"]]
    cv.rect(fx, fy, 24, 16, SCREEN_BG)
    right = EYES[e["eyes"][1]]
    bitmap(cv, EYES[e["eyes"][0]], fx + 3, fy + 2, main)
    bitmap(cv, right, fx + 21 - len(right[0]), fy + 2, main, mirror=True)       # (16 for the 5 wide eyes of the game)
    m = MOUTHS.get(e["mouth"])
    if m:
        bitmap(cv, m, fx + (24 - len(m[0])) // 2, fy + MOUTH_Y.get(e["mouth"], 10), main)
    for x in e["extras"]:
        EXTRAS[x](lambda px, py, c: cv.pset(fx + px, fy + py, c))

# ---------------------------------------------------------------- OMNI and his rivals (pixel sprites)
HELM, HELM_HI, HELM_SH, HELM_DK = (205, 205, 215), (240, 240, 248), (150, 150, 165), (95, 75, 120)
HOOD, HOOD_SH, HOOD_HI = (205, 35, 40), (140, 20, 30), (235, 70, 70)
GLOVE, LEG, BOOT, BOOT_SH = (55, 55, 65), (70, 70, 85), (190, 190, 200), (110, 110, 125)
SCREEN_BG, ROGRED = (8, 8, 12), (220, 50, 50)

def draw_omni(cv, ox, oy, face):
    """OMNI, 44 x 57 pixels, top-left at (ox, oy)."""
    cx = ox + 22
    for sx in (0, 35):                                     # ear pods
        cv.rect(ox + sx, oy + 3, 9, 6, HELM)
        cv.rect(ox + sx + 2, oy + 5, 5, 2, ROGRED)
        cv.rect(ox + sx, oy + 8, 9, 1, HELM_DK)

    def hc(x, y):
        if x >= cx + 15 or (x >= cx + 11 and y > oy + 24):
            return HELM_DK
        if x >= cx + 11 or y >= oy + 29:
            return HELM_SH
        if y < oy + 8 and x < cx - 4:
            return HELM_HI
        return HELM
    ellipse(cv, cx, oy + 17, 21, 16, hc)
    cv.rect(cx - 6, oy + 3, 3, 1, ROGRED)
    cv.rect(cx + 3, oy + 3, 3, 1, ROGRED)
    cv.rect(ox + 9, oy + 8, 26, 20, SCREEN_BG)             # face screen
    cv.rect(ox + 8, oy + 9, 28, 18, SCREEN_BG)
    draw_face(cv, ox + 10, oy + 10, face)
    ellipse(cv, cx, oy + 33, 17, 3, lambda x, y: HOOD_SH)  # hood collar
    for y in range(oy + 32, oy + 48):                      # hoodie
        hw = 12 + int((y - (oy + 32)) * 0.35)
        for x in range(cx - hw, cx + hw + 1):
            cv.pset(x, y, HOOD_SH if (x > cx + hw - 4 or y > oy + 45) else HOOD)
    for sx in (-18, 14):                                   # sleeves + gloves
        cv.rect(cx + sx, oy + 35, 5, 12, HOOD)
        cv.rect(cx + sx + (4 if sx > 0 else 0), oy + 35, 1, 12, HOOD_SH)
        cv.rect(cx + sx, oy + 47, 5, 4, GLOVE)
    cv.rect(cx - 7, oy + 41, 14, 4, HOOD_SH)               # pocket
    cv.rect(cx - 6, oy + 41, 12, 1, HOOD_HI)
    cv.rect(cx - 5, oy + 36, 10, 1, WHITE)                 # logo
    cv.rect(cx - 4, oy + 38, 8, 1, WHITE)
    cv.rect(cx - 3, oy + 39, 3, 1, WHITE)
    for sx in (-3, 3):                                     # hood strings
        cv.rect(cx + sx, oy + 33, 1, 2, WHITE)
    for sx in (-9, 3):                                     # legs + boots
        cv.rect(cx + sx, oy + 48, 7, 5, LEG)
        cv.rect(cx + sx - 1, oy + 53, 9, 4, BOOT)
        cv.rect(cx + sx - 1, oy + 55, 9, 2, BOOT_SH)
        cv.rect(cx + sx, oy + 53, 7, 1, ROGRED)
    for dx, dy in ((19, 50), (20, 49), (21, 48), (21, 47), (20, 46)):   # cable tail
        cv.pset(cx + dx, oy + dy, (100, 100, 112))

# ---------------------------------------------------------------- OMNI's head, big (Omni Moods)
class _Zoom:
    """Looks like a Canvas to draw_face, but every pixel becomes sc x sc pixels at (ox, oy) on the real one."""
    def __init__(self, cv, ox, oy, sc):
        self.cv, self.ox, self.oy, self.sc = cv, ox, oy, sc
    def pset(self, x, y, c):
        self.cv.rect(self.ox + x * self.sc, self.oy + y * self.sc, self.sc, self.sc, c)
    def rect(self, x, y, w, h, c):
        self.cv.rect(self.ox + x * self.sc, self.oy + y * self.sc, w * self.sc, h * self.sc, c)

def draw_face_big(cv, x, y, name, scale=3):
    """The 24 x 16 face with its top-left corner at (x, y), every pixel scale x scale (so 72 x 48 at scale 3)."""
    draw_face(_Zoom(cv, x, y, max(1, int(scale))), 0, 0, name)

BIG_RED, BIG_RED_DK, BIG_RED_HI = (214, 38, 44), (110, 16, 26), (255, 150, 140)
BIG_FLASH, BIG_FLASH_HI = (255, 40, 52), (255, 235, 225)
BEZEL = (30, 30, 38)

def omni_big_size(scale=3):
    """(width, height) of draw_omni_big: 112 x 74 at scale 3."""
    sc = max(1, int(scale))
    sw, sh = 24 * sc + 2 * sc, 16 * sc + 2 * sc
    top = int(round(sc * 2.0))
    return sw + 2 * int(round(sc * 14 / 3.0)) + 2 * sc, top + sh + 2 * int(round(sc * 7 / 3.0))

def draw_omni_big(cv, x, y, face_name, scale=3, flash=False):
    """OMNI's head and ear pods with the face on his screen, about 3x the size of draw_omni's. (x, y) is the top-left
    of the box omni_big_size(scale) gives. flash=True lights the ear pods up in ROG red with a halo."""
    sc = max(1, int(scale))
    u = lambda v: int(round(v * sc / 3.0))
    bz = sc
    sw, sh = 24 * sc + 2 * bz, 16 * sc + 2 * bz
    hw, hh = sw + 2 * u(14), sh + 2 * u(7)
    W, H = omni_big_size(sc)
    ty = H - hh
    pr, py_ = u(10), u(10)
    for side in (0, 1):                                     # ear pods, behind the helmet
        px = u(11) if side == 0 else W - u(11)
        if flash:
            cv.dot(x + px, y + py_, pr + u(3), BIG_FLASH, 0.35)
        cv.dot(x + px, y + py_, pr + 1, HELM_SH)
        cv.dot(x + px, y + py_, pr, HELM)
        cv.dot(x + px, y + py_, pr - u(3), BIG_FLASH if flash else BIG_RED_DK)
        cv.dot(x + px, y + py_, pr - u(4), BIG_FLASH if flash else BIG_RED)
        cv.dot(x + px - u(2), y + py_ - u(2), max(1.0, u(2.2)), BIG_FLASH_HI if flash else BIG_RED_HI, 0.85)
    hx, hr = x + (W - hw) // 2, u(30)
    cv.rrect(hx, y + ty, hw, hh, hr, HELM_DK)               # the helmet in layers: shade, body, gloss
    cv.rrect(hx, y + ty, hw - u(2), hh - u(2), hr, HELM_SH)
    cv.rrect(hx + u(1), y + ty + u(1), hw - u(6), hh - u(6), max(1, hr - u(2)), HELM)
    cv.rrect(hx + u(9), y + ty + u(4), u(22), max(2, u(4)), max(1.0, u(2)), HELM_HI, 0.9)
    for dx in (-14, 6):                                     # the two ROG red dashes on top
        cv.rect(x + W // 2 + u(dx), y + ty + u(3), u(8), max(1, u(2)), ROGRED)
    sx, sy = x + (W - sw) // 2, y + ty + (hh - sh) // 2
    cv.rrect(sx, sy, sw, sh, u(6), BEZEL)
    cv.rrect(sx + 1, sy + 1, sw - 2, sh - 2, max(1, u(3)), SCREEN_BG)
    draw_face_big(cv, sx + bz, sy + bz, face_name, sc)
