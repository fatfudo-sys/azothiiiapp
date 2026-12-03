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
CUP, CUP_HI, TAB = (52, 54, 64), (104, 106, 120), (40, 40, 50)
METAL_LO, METAL_HI = (96, 96, 110), (228, 228, 238)

def _geo(scale):
    """Sizes of the round head for a scale: R head radius, Rs screen radius, b/a ear half width / half length,
    W, H of the box and (cx, cy) the head centre inside it. Scale 1 is the gallery thumbnail, 2 the big head."""
    sc = max(1, int(scale))
    R = 14.0 if sc == 1 else 17.0 * sc
    g = dict(sc=sc, R=R, Rs=10.5 if sc == 1 else 0.74 * R, b=0.24 * R, a=0.07 * R, d=1.18 * R)
    ext = g["d"] * 0.7071 + g["b"] + g["a"] * 0.7071                  # how far the ear pods reach up and out
    cx = int(math.ceil(max(ext, R + 2.5)))
    cy = int(math.ceil(ext))
    g.update(cx=cx, cy=cy, W=2 * cx, H=cy + int(math.ceil(R)) + (0 if sc == 1 else 2))
    return g

def omni_big_size(scale=2):
    """(width, height) of draw_omni_big: 82 x 76 for the big head (scale 2), 34 x 31 for a gallery thumbnail (scale 1)."""
    g = _geo(scale)
    return g["W"], g["H"]

def _mix(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return (c1[0] + (c2[0] - c1[0]) * t, c1[1] + (c2[1] - c1[1]) * t, c1[2] + (c2[2] - c1[2]) * t)

def _helmet(cv, cx, cy, g):
    """The round metal head: light upper left, dark lower right, edge line, grey band, light bezel ring, black screen."""
    R, Rs, th = g["R"], g["Rs"], g["sc"] > 1
    rt, bt = (1.4, 2.0) if th else (1.0, 1.0)                    # bezel ring and grey band thickness
    for yy in range(int(cy - R - 2), int(cy + R + 3)):
        for xx in range(int(cx - R - 2), int(cx + R + 3)):
            dx, dy = xx + 0.5 - cx, yy + 0.5 - cy
            d = (dx * dx + dy * dy) ** 0.5
            a = _cov(R - d)
            if a <= 0:
                continue
            u = (0.5 - 0.5 * (0.6 * dx + 0.8 * dy) / R) if d > 0 else 0.5
            t = 1.0 - max(0.0, min(1.0, u))                      # 1 on the upper left, 0 on the lower right
            body = _mix(METAL_LO, METAL_HI, t ** 1.2)
            col = _mix(body, _mix(METAL_LO, body, 0.55), _cov(d - (R - 1.1)))          # darker edge line
            col = _mix(col, _mix((52, 52, 66), body, 0.4), _cov(Rs + rt + bt - d))     # the grey band
            col = _mix(col, _mix((120, 120, 138), (246, 246, 252), t), _cov(Rs + rt - d))   # the bezel ring
            col = _mix(col, SCREEN_BG, _cov(Rs - d))
            cv.blend(xx, yy, (int(col[0]), int(col[1]), int(col[2])), a)

def _ear(cv, px, py, ux, uy, g, flash):
    """One ear pod: a capsule at (px, py) pointing along (ux, uy), grey housing, light rim, glossy red dome."""
    b, a, big = g["b"], g["a"], g["sc"] > 1
    p0, p1 = (px - ux * a, py - uy * a), (px + ux * a, py + uy * a)
    red, red_dk, hi = (BIG_FLASH, (140, 14, 24), BIG_FLASH_HI) if flash else (BIG_RED, BIG_RED_DK, BIG_RED_HI)
    cv.polyline([p0, p1], 2 * b + (1.4 if big else 1.0), (214, 214, 224))                       # light rim
    cv.polyline([p0, p1], 2 * b - (0.2 if big else 0.0), (128, 128, 144))                       # housing
    cv.polyline([(p0[0] - ux * 0.5, p0[1] - uy * 0.5), p1], 2 * b - (2.6 if big else 2.0), red_dk)   # dark seat
    o = 1.0 if big else 0.6                                                                    # dome, pushed outward
    cv.polyline([(p0[0] + ux * o, p0[1] + uy * o), (p1[0] + ux * o, p1[1] + uy * o)], 2 * b - (4.6 if big else 3.2), red)
    cv.dot(px + ux * o - 0.35 * b, py + uy * o - 0.45 * b, max(0.8, 0.24 * b), hi, 0.85)       # gloss

def _fits(pts, limit):
    return all(max(abs(x - 12), abs(x + 1 - 12)) ** 2 + max(abs(y - 8), abs(y + 1 - 8)) ** 2 <= limit * limit
               for x, y, _ in pts)

def _clusters(pts):
    """Group the pixels of an extra into pieces that touch (within 2 pixels)."""
    out = []
    for p in pts:
        near = [c for c in out if any(abs(p[0] - q[0]) <= 2 and abs(p[1] - q[1]) <= 2 for q in c)]
        for c in near:
            out.remove(c)
        out.append(sum(near, []) + [p])
    return out

def _inward(pts, limit, busy=()):
    """Move each piece of an extra the smallest step towards the middle so it fits the round screen (else clip it)."""
    res = []
    for c in _clusters(pts):
        best = None
        for sx in range(-3, 4):
            for sy in range(-3, 4):
                m = [(x + sx, y + sy, k) for x, y, k in c]
                cost = sx * sx + sy * sy + 30 * sum(1 for x, y, _ in m if (x, y) in busy)
                if _fits(m, limit) and (best is None or cost < best[0]):
                    best = (cost, m)
        res += best[1] if best else [q for q in c if _fits([q], limit)]
    return res

def draw_face_round(cv, fx, fy, name, sc, limit):
    """draw_face for a round screen: the 24 x 16 face at (fx, fy), every pixel sc x sc, extras moved inside the circle
    of radius `limit` (in face pixels) around the face's middle."""
    e = EXPR_ALL.get(name, EXPR["normal"])
    main = MAINC[e["col"]]
    px = lambda x, y, c: cv.rect(fx + x * sc, fy + y * sc, sc, sc, c)
    z = type("Z", (), dict(pset=staticmethod(px), rect=staticmethod(lambda *a: None)))
    busy = set()
    z2 = type("Z2", (), dict(pset=staticmethod(lambda x, y, c: (busy.add((x, y)), px(x, y, c))),
                             rect=staticmethod(lambda *a: None)))
    z = z2
    right = EYES[e["eyes"][1]]
    bitmap(z, EYES[e["eyes"][0]], 3, 2, main)
    bitmap(z, right, 21 - len(right[0]), 2, main, mirror=True)
    m = MOUTHS.get(e["mouth"])
    if m:
        bitmap(z, m, (24 - len(m[0])) // 2, MOUTH_Y.get(e["mouth"], 10), main)
    for k in e["extras"]:
        pts = []
        EXTRAS[k](lambda x, y, c: pts.append((x, y, c)))
        for x, y, c in _inward(pts, limit, busy):
            px(x, y, c)

def draw_omni_big(cv, x, y, face_name, scale=2, flash=False):
    """OMNI's round head like the real mascot: metal sphere, light bezel ring round a black circular screen, two red
    ear pods tilted 45 degrees at the top corners, a dark tab on top and dark cups at the sides. (x, y) is the
    top-left of the box omni_big_size(scale) gives. flash=True lights the ear pods up in ROG red with a halo.
    scale 2 is the big head (the face at 2x), scale 1 a small thumbnail with the face at 1x."""
    g = _geo(scale)
    sc, R, b = g["sc"], g["R"], g["b"]
    cx, cy = x + g["cx"], y + g["cy"]
    big = sc > 1
    ears = [(s * g["d"] * 0.7071, -g["d"] * 0.7071, s * 0.7071, -0.7071) for s in (-1, 1)]
    if flash:
        for ex, ey, _, _ in ears:
            cv.dot(cx + ex, cy + ey, b + (3.5 if big else 2.0), BIG_FLASH, 0.35)
    if big:                                                         # a hint of the red hoodie collar
        cv.rrect(cx - int(0.62 * R), cy + int(R) - 5, int(1.24 * R), 7, 3, (190, 34, 40))
        cv.rrect(cx - int(0.62 * R) + 2, cy + int(R) - 5, int(1.24 * R) - 4, 1, 1, BIG_RED_HI, 0.5)
    _helmet(cv, cx, cy, g)
    tw, th = (int(0.3 * R), 3) if big else (5, 2)                   # tab on top, cups at the sides
    cv.rrect(cx - tw // 2, cy - int(R) - th + 1, tw, th + 1, 1.2, TAB)
    cw, ch = (6, int(0.8 * R)) if big else (3, 11)
    for s in (-1, 1):
        px = cx + s * (R - 0.5) - cw / 2.0 + s * (cw / 2.0 - 0.5)
        cv.rrect(int(round(px)), int(round(cy - ch / 2.0 - 1)), cw, ch, cw / 2.0 if not big else 2.6, CUP)
        cv.rrect(int(round(px + (0 if s < 0 else cw - 1))), int(round(cy - ch / 2.0 + 2)), 1, ch - 6, 0.5, CUP_HI, 0.8)
    for ex, ey, ux, uy in ears:
        _ear(cv, cx + ex, cy + ey, ux, uy, g, flash)
    fx, fy = cx - 12 * sc, cy - 8 * sc
    draw_face_round(cv, fx, fy, face_name, sc, g["Rs"] / sc + 0.15)
