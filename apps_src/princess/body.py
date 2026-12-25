"""ROG AZOTH II Princess Jiaojiao.

A comedy character for people who enjoy being bossed around: Jiaojiao, 24, a self-appointed princess, talks about
herself without end. Demands, shopping lists, self-praise, rules that change while you read them, things that are
somehow your fault, fake tears and, very rarely, one crumb of approval. You never get a word in: the only thing you
can answer is a meek yes, and she finds fault with that too. Her mood meter drops for no reason at all.
Keys: typing is not swallowed; the app only counts that a key went down (never which one), so that she can complain
when you type instead of listening. The exception is INS, which the app takes: the Insert key itself, and letters,
digits, arrows, ENTER, ESC, SPACE, BACKSPACE, DEL and TAB pressed while it is held.
  INS answer yes   INS+ESC quit (Ctrl+Alt+Q too; F12 is not taken)
Saved on this PC: her mood and two counters. No network. Chinese text is drawn with a Windows font (GDI); where that
is not possible the screen is in English.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, random
# uses: cjk
KEYS = {0x7C: "F13"}                               # a chord-only name: no real key is ever swallowed
REPEAT = ()
QUIT_KEY = False                                   # F12 stays with the other programs
INS_KEYS = {"INS": "F13"}

COUNT = [0]                      # key presses since the start: a number only, only the hook writes it

def watch_key(vk):
    """Runs inside the keyboard hook for every key press (never auto-repeat): counts it and forgets which it was.
    The chord-only codes are how the kit reports an INS tap, which on_key handles itself."""
    if not 0x7C <= vk <= 0x7F:
        COUNT[0] += 1

# ---------------------------------------------------------------- what she says
# One screen is (face, Chinese, English). A rant is one or more screens that follow each other. In the Chinese a
# "\n" is the line break; a screen is two lines of nine characters at most (sim() checks every one).
RANTS = {
    "greet": [
        (("smug", "本公主金嬌嬌，\n二十四歲。", "I AM PRINCESS JIAOJIAO, AGE 24."),
         ("talk", "從現在開始，\n你負責聽。", "FROM NOW ON, YOU DO THE LISTENING."),
         ("laugh", "不用講話，\n反正我不聽。", "NO NEED TO TALK. I WON'T HEAR IT.")),
    ],
    "demand": [
        (("talk", "欸，我渴了。\n去幫我倒水。", "I'M THIRSTY. FETCH ME WATER."),
         ("haughty", "要溫的。\n但不要太溫。", "WARM. BUT NOT TOO WARM."),
         ("roll", "這是常識吧？", "ISN'T THAT COMMON SENSE?")),
        (("talk", "現在立刻馬上，\n誇我三句。", "PRAISE ME THREE TIMES. NOW."),),
        (("haughty", "回訊息要秒回，\n最好零點五秒。", "REPLY IN ONE SECOND. HALF IS BETTER."),),
        (("talk", "幫我想晚餐。\n不准問我。", "PICK MY DINNER. DON'T ASK ME."),
         ("pout", "你問了對吧？\n我感覺到了。", "YOU WERE GOING TO ASK. I FELT IT.")),
        (("talk", "我說隨便，\n你不准真的隨便。", "WHEN I SAY WHATEVER, DON'T YOU DARE."),),
        (("talk", "幫我拍照。\n要拍得像仙女。", "TAKE MY PHOTO. MAKE ME A FAIRY."),
         ("haughty", "拍一百張，\n我挑一張。", "SHOOT 100. I WILL KEEP ONE."),
         ("smug", "挑完你要說\n每張都很美。", "THEN SAY ALL 100 WERE LOVELY.")),
        (("talk", "今天是紀念日。", "TODAY IS OUR ANNIVERSARY."),
         ("shock", "你問什麼紀念日？", "WHICH ONE, YOU ASK?"),
         ("haughty", "自己想。\n給你三秒。", "GUESS. YOU HAVE 3 SECONDS."),
         ("angry", "三二一！\n太慢了！", "3, 2, 1! TOO SLOW!")),
        (("talk", "去排限定蛋糕。\n別問要排多久。", "GO QUEUE FOR CAKE. DON'T ASK HOW LONG."),
         ("roll", "我怎麼知道，\n又不是我排。", "HOW WOULD I KNOW? I'M NOT QUEUING.")),
        (("pout", "我腳痠了。\n你幫我走路。", "MY FEET HURT. DO MY WALKING."),),
        (("talk", "冷氣開低一點。", "TURN THE AIR CON DOWN."),
         ("angry", "好冷喔！\n誰開那麼低？", "FREEZING! WHO SET IT SO LOW?"),
         ("haughty", "是我叫你開的？\n不准記這麼清楚。", "I ASKED? STOP REMEMBERING THINGS.")),
        (("haughty", "從今天起，\n叫我公主殿下。", "FROM TODAY CALL ME YOUR HIGHNESS."),
         ("smug", "前面要加\n「最美的」。", "WITH 'MOST BEAUTIFUL' IN FRONT.")),
        (("talk", "記住我生日。\n國曆農曆都要。", "REMEMBER MY BIRTHDAY, BOTH CALENDARS."),
         ("haughty", "還有心情曆。\n每天都可能是。", "AND MY MOOD CALENDAR. ANY DAY.")),
        (("talk", "幫我把太陽\n調暗一點。", "PLEASE DIM THE SUN A LITTLE."),
         ("roll", "辦不到？\n那你會什麼？", "CAN'T? THEN WHAT CAN YOU DO?")),
        (("talk", "幫我開瓶蓋。\n我指甲很忙。", "OPEN THIS. MY NAILS ARE BUSY."),
         ("smug", "忙什麼？\n忙著漂亮啊。", "BUSY DOING WHAT? BEING PRETTY.")),
        (("talk", "晚安要說三次。", "SAY GOODNIGHT THREE TIMES."),
         ("pout", "少一次\n我會失眠。", "ONE SHORT AND I CAN'T SLEEP."),
         ("roll", "多一次\n嫌你吵。", "ONE EXTRA AND YOU'RE NOISY.")),
        (("haughty", "陪我追劇。\n不准先看結局。", "BINGE WITH ME. NO PEEKING AHEAD."),
         ("talk", "不准打瞌睡。", "NO DOZING OFF."),
         ("bored", "……我睏了。\n你幫我看完。", "...I'M SLEEPY. YOU FINISH IT.")),
        (("talk", "我要天上的星星。", "I WANT A STAR FROM THE SKY."),
         ("roll", "太遠？\n那月亮也行。", "TOO FAR? THE MOON WILL DO."),
         ("haughty", "今晚送到，\n謝謝。", "DELIVER IT TONIGHT. THANKS.")),
    ],
    "shop": [
        (("talk", "購物清單來了，\n拿筆記下。", "SHOPPING LIST. WRITE IT DOWN."),
         ("haughty", "第一：\n草莓蛋糕兩個。", "ONE: TWO STRAWBERRY CAKES."),
         ("talk", "第二：\n限量香水一瓶。", "TWO: LIMITED EDITION PERFUME."),
         ("mirror", "第三：\n配我眼睛的包。", "THREE: A BAG THAT MATCHES MY EYES."),
         ("smug", "第四：\n裝那個包的包。", "FOUR: A BAG FOR THAT BAG."),
         ("laugh", "第五：\n驚喜。不准問。", "FIVE: A SURPRISE. NO QUESTIONS.")),
        (("talk", "手搖聽好了：\n珍珠奶茶一杯。", "DRINK ORDER: ONE BUBBLE TEA."),
         ("haughty", "微糖少冰，\n珍珠要剛剛好。", "LIGHT SUGAR, LESS ICE, PERFECT PEARLS."),
         ("roll", "不可以太Ｑ，\n也不准不Ｑ。", "NOT TOO CHEWY. NOT UN-CHEWY."),
         ("smug", "喝到一半\n我會想換口味。", "HALFWAY, I WILL WANT ANOTHER.")),
        (("talk", "週年慶清單：\n口紅十二支。", "SALE LIST: TWELVE LIPSTICKS."),
         ("shock", "哪個色號？\n當然全部啊。", "WHICH SHADE? ALL OF THEM, OBVIOUSLY."),
         ("haughty", "它們差很多。\n看不出來？", "THEY'RE VERY DIFFERENT. CAN'T SEE?"),
         ("roll", "那是你的\n眼睛有問題。", "THEN YOUR EYES ARE THE PROBLEM.")),
        (("talk", "晚餐條件：\n要很好吃。", "DINNER RULES: MUST BE DELICIOUS."),
         ("talk", "不用排隊，\n不用等上菜。", "NO QUEUE. NO WAITING."),
         ("smug", "要很便宜，\n但看起來很貴。", "CHEAP, BUT LOOKING EXPENSIVE.")),
        (("talk", "禮物條件：\n要有驚喜。", "GIFT RULES: SURPRISE ME."),
         ("haughty", "但買之前\n要先問過我。", "BUT CHECK WITH ME FIRST."),
         ("angry", "你問了？\n那就沒驚喜啦！", "YOU ASKED? NOW IT'S NO SURPRISE!")),
        (("talk", "旅行清單：\n頭等艙一張。", "TRIP LIST: ONE FIRST CLASS SEAT."),
         ("haughty", "行李三大箱，\n帽子另外一箱。", "THREE TRUNKS, PLUS ONE FOR HATS."),
         ("laugh", "你負責推，\n我負責漂亮。", "YOU PUSH. I LOOK PRETTY.")),
        (("talk", "超商清單：\n布丁要兩個。", "CORNER SHOP LIST: TWO PUDDINGS."),
         ("smug", "一個現在吃，\n一個看著美。", "ONE TO EAT, ONE TO ADMIRE."),
         ("talk", "茶葉蛋一顆，\n要最圓那顆。", "ONE TEA EGG. THE ROUNDEST."),
         ("roll", "店員瞪你？\n那是你的事。", "THE CLERK STARED? YOUR PROBLEM.")),
        (("talk", "美妝清單：\n面膜一百片。", "BEAUTY LIST: 100 FACE MASKS."),
         ("mirror", "一片敷臉，\n九十九片備用。", "ONE TO WEAR, 99 IN RESERVE."),
         ("haughty", "髮捲專用精華，\n左右各一瓶。", "CURL SERUM. ONE FOR EACH SIDE.")),
        (("talk", "傢俱清單：\n衣櫃再三個。", "FURNITURE: THREE MORE WARDROBES."),
         ("roll", "房間放不下？\n那換房間。", "NO SPACE? GET A BIGGER ROOM."),
         ("smug", "換房子\n我也可以喔。", "A BIGGER HOUSE IS FINE TOO.")),
    ],
    "brag": [
        (("mirror", "鏡子啊鏡子，\n不用回答了。", "MIRROR, MIRROR, DON'T BOTHER."),
         ("smug", "當然是我。", "OBVIOUSLY IT'S ME.")),
        (("mirror", "我今天\n美得有點過分。", "I AM UNFAIRLY PRETTY TODAY."),),
        (("bored", "剛剛自拍，\n手機當掉了。", "MY PHONE FROZE ON A SELFIE."),
         ("smug", "一定是承受不住\n我的美。", "IT COULDN'T HANDLE THE BEAUTY.")),
        (("haughty", "我走在路上，\n紅燈都為我停。", "EVEN TRAFFIC LIGHTS STOP FOR ME."),),
        (("smug", "我不是難搞，\n我是高級。", "I'M NOT DIFFICULT. I'M PREMIUM."),),
        (("laugh", "追我的人\n台北排到高雄。", "MY ADMIRERS QUEUE FOR MILES."),
         ("haughty", "中間還要\n轉一班高鐵。", "THEY NEED A TRAIN TO GET TO THE END.")),
        (("smug", "我的優點\n多到記不完。", "TOO MANY VIRTUES TO COUNT."),
         ("roll", "缺點？\n沒聽過這個詞。", "FLAWS? NEVER HEARD THE WORD.")),
        (("laugh", "呵呵呵呵，\n本公主真聰明。", "OHOHOHO, HOW CLEVER I AM."),),
        (("smug", "我睡覺的樣子\n應該要收門票。", "THEY SHOULD SELL TICKETS TO MY NAPS."),),
        (("haughty", "連我的影子\n都比別人好看。", "EVEN MY SHADOW IS PRETTIER."),),
        (("mirror", "我的每一個捲\n都有名字。", "EVERY CURL OF MINE HAS A NAME."),
         ("smug", "左邊叫優雅，\n右邊叫更優雅。", "LEFT IS GRACE. RIGHT IS MORE GRACE.")),
        (("haughty", "你能看到我，\n這個月值了。", "YOU SAW ME. YOUR MONTH IS MADE."),),
        (("mirror", "今天的瀏海\n完美到想裱框。", "MY BANGS TODAY DESERVE A FRAME."),),
        (("smug", "我連生氣\n都很有氣質。", "EVEN MY RAGE IS ELEGANT."),
         ("angry", "聽到沒有！", "DID YOU HEAR ME!")),
        (("haughty", "貓看到我\n都想學優雅。", "CATS STUDY MY ELEGANCE."),
         ("roll", "牠學了三天，\n放棄了。", "ONE TRIED FOR 3 DAYS. GAVE UP.")),
        (("laugh", "我謙虛起來，\n連自己都怕。", "WHEN I'M HUMBLE IT SCARES EVEN ME."),),
    ],
    "complain": [
        (("pout", "今天好熱。\n天氣在針對我。", "SO HOT. THE WEATHER HATES ME."),),
        (("shock", "我的捲髮塌了！\n世界末日！", "MY CURL DROOPED! END OF THE WORLD!"),),
        (("shock", "手機電量只剩\n百分之九十九！", "ONLY 99% BATTERY LEFT!"),),
        (("angry", "外送已經\n超過三分鐘了！", "THE DELIVERY IS 3 MINUTES LATE!"),),
        (("cry", "蛋糕上的草莓\n歪向左邊了。", "THE CAKE STRAWBERRY IS CROOKED."),),
        (("roll", "你用免費貼圖？\n好寒酸喔。", "FREE STICKERS? HOW HUMBLE."),),
        (("pout", "我打了個哈欠，\n你居然沒關心。", "I YAWNED AND YOU DIDN'T EVEN ASK."),),
        (("roll", "星期一好煩。", "MONDAYS ARE ANNOYING."),
         ("pout", "星期二更煩。", "TUESDAYS ARE WORSE."),
         ("angry", "星期三？\n煩到不想講。", "WEDNESDAY? TOO ANNOYED TO SAY.")),
        (("angry", "今天有風。\n誰准它吹我的？", "WHO ALLOWED THE WIND TO TOUCH ME?"),),
        (("bored", "網路好慢喔，\n是不是針對我。", "SLOW INTERNET. IT'S PERSONAL."),),
        (("pout", "鞋子很美，\n可是很難走。", "PRETTY SHOES. HARD TO WALK."),
         ("haughty", "所以是\n路的錯。", "SO THE ROAD IS AT FAULT.")),
        (("bored", "我週末行程\n全部空白。", "MY WEEKEND IS COMPLETELY EMPTY."),
         ("angry", "都沒有人約我！", "NOBODY INVITED ME!"),
         ("shy", "約了我也\n不一定去啦。", "NOT THAT I'D NECESSARILY GO.")),
        (("pout", "被子不讓我走，\n它好黏人。", "MY BLANKET WON'T LET ME GO."),),
        (("angry", "電梯居然\n要我自己按？", "I HAVE TO PRESS THE BUTTON MYSELF?"),),
        (("shock", "今天只有一個人\n說我漂亮。", "ONLY ONE PERSON CALLED ME PRETTY."),
         ("roll", "那個人還是我。", "AND THAT PERSON WAS ME.")),
        (("bored", "好無聊喔。", "I'M SO BORED."),
         ("talk", "快表演點什麼。", "PERFORM SOMETHING. QUICK."),
         ("roll", "就這樣？\n更無聊了。", "THAT'S IT? NOW I'M MORE BORED.")),
    ],
    "rules": [
        (("talk", "我想吃火鍋。", "I WANT HOTPOT."),
         ("roll", "不，改吃拉麵。", "NO. RAMEN."),
         ("angry", "你怎麼不勸我\n吃火鍋？", "WHY DIDN'T YOU TALK ME INTO HOTPOT?")),
        (("haughty", "誇我要有新意。", "YOUR PRAISE MUST BE ORIGINAL."),
         ("roll", "漂亮？\n用過了。", "'PRETTY'? USED."),
         ("roll", "可愛？\n上週用過了。", "'CUTE'? USED LAST WEEK."),
         ("smug", "自己造一個詞，\n還要押韻。", "INVENT A WORD. MAKE IT RHYME.")),
        (("haughty", "我說不用買了。", "I SAID DON'T BUY IT."),
         ("shock", "你真的沒買？！", "YOU REALLY DIDN'T?!"),
         ("angry", "我的不用\n就是快去買！", "MY 'DON'T' MEANS 'HURRY UP'!")),
        (("talk", "昨天的規定\n今天作廢。", "YESTERDAY'S RULES ARE CANCELLED."),
         ("smug", "今天的規定\n明天才公布。", "TODAY'S RULES ARE OUT TOMORROW.")),
        (("haughty", "合格標準\n提高百分之兩百。", "THE PASS MARK IS NOW UP 200%."),),
        (("pout", "我生氣的原因？\n剛剛是Ａ。", "WHY AM I MAD? A MOMENT AGO: A."),
         ("angry", "現在是Ｂ。", "NOW IT IS B."),
         ("smug", "等一下\n會變成Ｃ。", "SHORTLY IT WILL BE C.")),
        (("talk", "我穿這樣\n好看嗎？", "DOES THIS LOOK GOOD ON ME?"),
         ("roll", "好看？\n你根本沒看。", "YES? YOU DIDN'T EVEN LOOK."),
         ("shock", "不好看？\n好大的膽子。", "NO? HOW DARE YOU."),
         ("angry", "不說話？\n那就是默認！", "SILENT? THEN YOU ADMIT IT!")),
        (("talk", "限你五分鐘到。", "BE HERE IN FIVE MINUTES."),
         ("angry", "你早到了？\n我還沒弄好！", "EARLY? I'M NOT READY YET!")),
        (("talk", "老實說沒關係，\n我不會生氣。", "BE HONEST. I WON'T GET MAD."),
         ("angry", "不是叫你\n這麼老實！", "NOT THAT HONEST!")),
        (("talk", "猜拳決定誰洗碗。", "ROCK PAPER SCISSORS FOR THE DISHES."),
         ("haughty", "我出布。\n你要出石頭。", "I PLAY PAPER. YOU PLAY ROCK."),
         ("angry", "你出剪刀？\n你背叛我！", "SCISSORS? TRAITOR!")),
        (("talk", "一到十，\n你給我打幾分？", "SCORE ME FROM ONE TO TEN."),
         ("shock", "十分？\n滿分是一百耶！", "TEN? IT'S OUT OF A HUNDRED!")),
        (("haughty", "我生氣時\n別講道理。", "NO LOGIC WHEN I'M ANGRY."),
         ("pout", "也不准\n不講道理。", "BUT DON'T BE ILLOGICAL."),
         ("smug", "講我愛聽的\n那種道理。", "USE THE LOGIC I LIKE.")),
    ],
    "blame": [
        (("pout", "我睡過頭了，\n都是你的錯。", "I OVERSLEPT. YOUR FAULT."),
         ("haughty", "你沒有在夢裡\n叫我起床。", "YOU DIDN'T WAKE ME IN MY DREAM.")),
        (("angry", "外面在下雨，\n是你帶來的吧？", "IT'S RAINING. DID YOU BRING IT?"),),
        (("pout", "我忘了帶傘，\n你怎麼不記得？", "I FORGOT MY UMBRELLA. WHERE WERE YOU?"),),
        (("cry", "我追劇到三點，\n你怎麼沒阻止？", "I BINGED TILL 3 AND YOU LET ME?"),
         ("smug", "你敢阻止我，\n我也會生氣啦。", "IF YOU'D STOPPED ME I'D BE MAD TOO.")),
        (("roll", "我心情不好，\n你看起來太爽。", "I'M GLOOMY. YOU LOOK TOO HAPPY."),),
        (("cry", "蛋糕吃完了，\n是你買得不夠。", "THE CAKE IS GONE. YOU BOUGHT TOO LITTLE."),),
        (("angry", "我剛剛打噴嚏，\n一定是你害的。", "I SNEEZED. THAT WAS YOU."),),
        (("shock", "我忘記\n為什麼生氣了。", "I FORGOT WHY I WAS MAD."),
         ("haughty", "反正是你的錯。", "ANYWAY, IT WAS YOUR FAULT.")),
        (("angry", "我手機掉地上，\n你沒用念力接住。", "MY PHONE FELL. NO MIND POWERS?"),),
        (("pout", "我剛剛迷路了，\n你怎麼不是導航？", "I GOT LOST. WHY AREN'T YOU A MAP?"),),
        (("shock", "我耳環不見了！\n你快道歉。", "MY EARRING IS GONE! APOLOGIZE."),
         ("bored", "喔，\n在耳朵上。", "OH. IT'S ON MY EAR."),
         ("haughty", "道歉還是\n要繼續。", "KEEP APOLOGIZING ANYWAY.")),
        (("angry", "我夢到你\n沒買蛋糕。", "I DREAMED YOU BOUGHT NO CAKE."),
         ("haughty", "所以現實裡\n要賠我兩個。", "SO IN REAL LIFE YOU OWE ME TWO.")),
    ],
    "drama": [
        (("cry", "嗚嗚……\n你不愛我了。", "BOO HOO, YOU DON'T LOVE ME."),
         ("cry", "嗚嗚嗚嗚……\n（偷看你）", "SOB, SOB... (PEEKS AT YOU)"),
         ("smug", "有沒有很心疼？", "FEELING SORRY YET?")),
        (("cry", "人家好可憐喔，\n沒有人懂我。", "POOR ME. NOBODY GETS ME."),
         ("shy", "只有珍奶懂我。", "ONLY BUBBLE TEA GETS ME.")),
        (("shock", "你居然\n先吃了一口！", "YOU TOOK THE FIRST BITE!"),
         ("cry", "我的第一口\n再也回不來了。", "MY FIRST BITE IS GONE FOREVER.")),
        (("cry", "我要哭了喔。\n真的要哭了喔。", "I'LL CRY. I REALLY WILL."),
         ("haughty", "睫毛膏很貴，\n所以只哭一滴。", "MASCARA ISN'T CHEAP. ONE TEAR ONLY.")),
        (("cry", "我換了指甲，\n你沒發現！", "NEW NAILS AND YOU MISSED IT!"),
         ("smug", "雖然顏色\n跟昨天一樣。", "SAME COLOUR AS YESTERDAY, BUT STILL.")),
        (("cry", "沒關係，\n你去忙吧。", "IT'S FINE. GO, BE BUSY."),
         ("cry", "反正我只是\n一個小公主。", "I'M ONLY ONE LITTLE PRINCESS."),
         ("angry", "還不快留下來？", "WHY AREN'T YOU STAYING?")),
        (("cry", "你剛剛眨眼了，\n是嫌我煩嗎？", "YOU BLINKED. AM I BORING YOU?"),
         ("haughty", "以後眨眼\n要先申請。", "APPLY BEFORE BLINKING.")),
    ],
    "phone": [
        (("bored", "等一下，\n我先滑個手機。", "HOLD ON, LET ME SCROLL."),
         ("bored", "……", "..."),
         ("talk", "好了。\n剛剛講到哪？", "OK. WHERE WAS I?"),
         ("smug", "喔對，\n講到我很完美。", "AH YES. HOW PERFECT I AM.")),
        (("bored", "這張自拍\n幾個讚了？", "HOW MANY LIKES ON THAT SELFIE?"),
         ("pout", "才一萬？\n太少了吧。", "ONLY TEN THOUSAND? TRAGIC.")),
        (("bored", "我傳訊息給你了，\n怎麼不回？", "I TEXTED YOU. WHY NO REPLY?"),
         ("angry", "面對面\n也要回啊！", "FACE TO FACE STILL COUNTS!")),
        (("haughty", "已讀不回\n是重罪喔。", "LEAVING ME ON READ IS A CRIME."),),
        (("shock", "你的桌布\n怎麼不是我？", "WHY AM I NOT YOUR WALLPAPER?"),),
        (("bored", "我發了限時動態，\n你怎麼才看？", "YOU SAW MY STORY SO LATE?"),),
        (("bored", "幫我按讚。", "LIKE MY POST."),
         ("talk", "按完取消，\n再按一次。", "UNLIKE IT. LIKE IT AGAIN."),
         ("smug", "這樣我就有\n兩次通知。", "NOW I GET TWO ALERTS.")),
    ],
    "typing": [
        (("angry", "打字那麼快，\n回我怎麼那麼慢？", "SO FAST AT TYPING, SO SLOW FOR ME?"),),
        (("pout", "鍵盤比我重要\n是不是？", "IS THE KEYBOARD MORE IMPORTANT?"),),
        (("haughty", "停！\n本公主在說話。", "STOP! A PRINCESS IS SPEAKING."),),
        (("smug", "你在打什麼？\n是在誇我嗎？", "TYPING SOMETHING NICE ABOUT ME?"),),
        (("roll", "噠噠噠噠的，\n吵到我的美貌了。", "CLACK CLACK. YOU'RE DISTURBING MY BEAUTY."),),
        (("cry", "你對鍵盤\n比對我溫柔。", "YOU'RE GENTLER WITH THE KEYS."),),
        (("bored", "你打的那些字\n有我好看嗎？", "ARE THOSE WORDS PRETTIER THAN ME?"),),
        (("talk", "順便幫我打：\n公主最美。", "WHILE YOU'RE AT IT, TYPE MY PRAISE."),),
        (("angry", "手指停一下！\n眼睛看這邊。", "FINGERS OFF! EYES OVER HERE."),),
    ],
    "crumb": [
        (("shy", "哼。\n你今天……還行。", "HMPH. YOU'RE... ACCEPTABLE TODAY."),),
        (("shy", "剛剛那個……\n謝啦。就一次。", "ABOUT EARLIER... THANKS. ONCE."),),
        (("shy", "你有在聽啊？\n算你有心。", "YOU WERE LISTENING? NOT BAD."),),
        (("shy", "其實有你在，\n也不錯啦。", "HAVING YOU AROUND IS... FINE."),
         ("angry", "我什麼都沒說！", "I SAID NOTHING!")),
        (("haughty", "給你打六十分。", "YOU SCORE 60."),
         ("shy", "滿分？\n……先不告訴你。", "OUT OF WHAT? ...NOT TELLING.")),
        (("shy", "好啦，\n准你多看我一眼。", "FINE. ONE EXTRA LOOK AT ME."),),
        (("shy", "你選的蛋糕\n還不錯嘛。", "THE CAKE YOU PICKED WAS NICE."),),
        (("shy", "今天特別准你\n叫我嬌嬌。", "TODAY YOU MAY CALL ME JIAOJIAO."),),
        (("shy", "辛苦了。", "GOOD WORK."),
         ("haughty", "我是說\n我的嘴辛苦了。", "I MEANT MY MOUTH. ALL THIS TALKING.")),
        (("shy", "你笑起來……\n沒那麼礙眼。", "YOUR SMILE ISN'T... TOO ANNOYING."),),
        (("shy", "蛋糕分你一口。\n小口的那種。", "HAVE A BITE OF MY CAKE. A SMALL ONE."),),
        (("shy", "你不在的話，\n是有點無聊。", "IT'S A BIT DULL WITHOUT YOU."),
         ("angry", "只有一點點！", "ONLY A TINY BIT!")),
    ],
    "tantrum": [
        (("angry", "夠了！\n本公主生氣了！", "ENOUGH! THE PRINCESS IS FURIOUS!"),
         ("pout", "我要跟你\n冷戰三秒！", "SILENT TREATMENT. THREE SECONDS!"),
         ("haughty", "一、二、三。\n好，原諒你了。", "ONE, TWO, THREE. YOU'RE FORGIVEN.")),
        (("angry", "心情歸零了！\n全部怪你！", "MOOD AT ZERO! ALL YOUR FAULT!"),
         ("talk", "快去準備\n和好蛋糕！", "GO FETCH THE MAKE-UP CAKE!"),
         ("smug", "看在蛋糕份上，\n先放過你。", "FOR THE CAKE'S SAKE, YOU'RE SPARED.")),
        (("pout", "我不理你了。", "I'M NOT TALKING TO YOU."),
         ("bored", "……", "..."),
         ("angry", "欸！\n你怎麼不哄我！", "HEY! WHY AREN'T YOU COAXING ME!")),
        (("angry", "生氣倒數：\n十、九、八……", "RAGE COUNTDOWN: TEN, NINE, EIGHT..."),
         ("bored", "七到一省略。", "SKIPPING THE REST."),
         ("shock", "反正很氣！", "ANYWAY, I'M FURIOUS!")),
        (("cry", "我要回娘家！", "I'M GOING HOME TO MOTHER!"),
         ("roll", "……娘家\n就在隔壁房。", "...SHE'S IN THE NEXT ROOM."),
         ("haughty", "走過去好累，\n不回了。", "TOO FAR TO WALK. I'LL STAY.")),
    ],
    "reply": [
        (("roll", "好的？\n就這樣？", "'YES'? THAT'S IT?"),),
        (("pout", "波浪號什麼意思？\n很敷衍喔。", "THAT LITTLE WAVY TONE? HOW LAZY."),),
        (("haughty", "聲音太小，\n聽起來沒誠意。", "TOO QUIET. NOT SINCERE AT ALL."),),
        (("angry", "回那麼快，\n根本沒思考！", "THAT FAST? YOU DIDN'T EVEN THINK!"),),
        (("haughty", "要說\n「好的，公主」！", "IT'S 'YES, PRINCESS'!"),
         ("roll", "算了，\n沒有重來的機會。", "NEVER MIND. NO SECOND CHANCES.")),
        (("shock", "我有叫你\n說話嗎？", "DID I ASK YOU TO SPEAK?"),),
        (("roll", "又是好的。\n你是客服嗎？", "'YES' AGAIN. ARE YOU A CALL CENTRE?"),),
        (("angry", "好什麼好？\n我還沒說完。", "YES TO WHAT? I'M NOT DONE."),),
        (("smug", "很好。\n清單再加十項。", "GOOD. TEN MORE THINGS ON THE LIST."),),
        (("haughty", "語氣不對。\n要有崇拜感。", "WRONG TONE. ADD SOME WORSHIP."),),
        (("pout", "你嘴角沒上揚，\n我看到了。", "YOU DIDN'T SMILE. I SAW THAT."),),
        (("smug", "好的是吧？\n我記下來了。", "YES, IS IT? I'M WRITING THAT DOWN."),
         ("laugh", "以後就是\n呈堂證供。", "IT WILL BE USED AS EVIDENCE.")),
        (("smug", "所以你承認\n是你的錯了？", "SO YOU ADMIT IT WAS YOUR FAULT?"),
         ("laugh", "很好，\n道歉我收下了。", "GOOD. APOLOGY ACCEPTED.")),
        (("talk", "那我剛剛\n說了什麼？", "THEN WHAT DID I JUST SAY?"),
         ("angry", "答不出來？\n果然沒在聽！", "NO ANSWER? YOU WEREN'T LISTENING!")),
        (("roll", "嘴上說好的，\n心裡在想晚餐。", "YOU SAY YES AND THINK ABOUT DINNER."),),
        (("bored", "好的好的好的，\n你跳針了喔。", "YES, YES, YES. IS YOUR RECORD STUCK?"),),
        (("mirror", "不用說好的，\n說好美就行了。", "DON'T SAY YES. SAY 'GORGEOUS'."),),
        (("pout", "敷衍一次，\n罰蛋糕一個。", "ONE LAZY YES COSTS ONE CAKE."),),
        (("roll", "你就只會\n這一句嗎？", "IS THAT THE ONLY LINE YOU KNOW?"),),
        (("haughty", "好的之後呢？\n行動呢？", "YES, AND THEN? WHERE'S THE ACTION?"),),
        (("smug", "既然你說好的，\n今晚你請客。", "SINCE YOU SAID YES, DINNER'S ON YOU."),),
        (("angry", "剛剛那句\n不可以說好的！", "THAT ONE WAS NOT A YES QUESTION!"),),
    ],
    "interrupt": [
        (("angry", "插嘴！\n本公主還沒說完。", "DON'T INTERRUPT! I'M NOT FINISHED."),),
        (("roll", "一次就夠了，\n不要洗版。", "ONCE IS ENOUGH. STOP SPAMMING."),),
        (("smug", "按那麼多下，\n很想我喔？", "PRESSING SO MUCH. MISS ME?"),),
        (("haughty", "排隊。\n你的好的在後面。", "GET IN LINE WITH YOUR YES."),),
        (("shock", "一直按一直按，\n鍵盤會痛耶。", "POOR KEYBOARD. STOP POKING IT."),),
        (("pout", "你催我喔？\n那我講更慢。", "RUSHING ME? I'LL TALK SLOWER."),),
        (("bored", "已讀。\n不回。", "SEEN. NOT REPLYING."),),
        (("talk", "知道你在啦。\n安靜地在。", "I KNOW YOU'RE THERE. BE THERE QUIETLY."),),
    ],
}
# rants she brings up by herself; the other kinds answer something that happened
IDLE_KINDS = ("demand", "shop", "brag", "complain", "rules", "blame", "drama", "phone")
# why her mood just dropped (three characters at most)
REASONS = (("沒原因", "NO CAUSE"), ("星期二", "TUESDAY"), ("天氣熱", "TOO HOT"), ("你呼吸", "BREATH"),
           ("瀏海翹", "BANGS"), ("想太多", "IDEAS"), ("風太大", "WINDY"), ("突然的", "SUDDEN"),
           ("餓了啦", "HUNGRY"), ("夢到的", "A DREAM"), ("指甲油", "NAILS"), ("不知道", "UNKNOWN"),
           ("星期一", "MONDAY"), ("剛睡醒", "WOKE UP"))
ANSWER = ("好的～", "YES, DEAR!")
# the fixed words on screen: key -> (Chinese, English, size)
LABELS = {"mood": ("心情", "MOOD", 12), "you": ("你", "YOU", 12), "answer": (ANSWER[0], ANSWER[1], 16),
          "crumb": ("被誇了", "PRAISE!", 12)}

# ---------------------------------------------------------------- the app
COLS = 9                          # full-width characters on one line at 12 px
LINE_S = 4.5                      # how long one screen of hers stays
YOU_S = 2.2                       # your one line
DROP_EVERY = (25.0, 55.0)         # seconds between mood drops
DROP_SHOW = 8.0
TYPE_WINDOW = 10.0                # this many presses within the window: she complains about your typing
TYPE_PRESSES = 30
TYPE_COOLDOWN = 120.0
CRUMB_EVERY = (9, 14)             # one rare kind word after this many rants
SAVE_EVERY = 15.0                 # your answers and her kind words
MOOD_SAVE_EVERY = 300.0           # her mood alone moves all day long: written far less often
RECENT = 40                       # topics that do not come back right after the bag is refilled
MOST = 999999                     # no counter from a damaged save file grows past this
DIM_AFTER = 600.0                 # nothing pressed this long: dimmed, kind to an OLED panel
DEFAULTS = {"mood": 72, "replies": 0, "praise": 0}

class App:
    def __init__(self, persist=True, mono=time.monotonic, rng=None, count=lambda: COUNT[0], load=None, save=None,
                 text=None):
        """count() -> presses since the start; load/save: the saved numbers; text: a GdiText-like object (None: made
        on Windows when needed)."""
        self.mono, self.count, self.rng = mono, count, rng or random.Random()
        self.load = load or (load_settings if persist else dict)
        self.save = save or (save_settings if persist else lambda d: None)
        self.words = Words(text)
        d = self.load(dict(DEFAULTS))
        self.mood = max(0, min(100, d.get("mood", DEFAULTS["mood"])))
        self.replies = max(0, min(MOST, d.get("replies", 0)))
        self.praise = max(0, min(MOST, d.get("praise", 0)))
        t = mono()
        self.written, self.saved_at = self.state(), t
        self.bag, self.bags, self.used, self.recent = [], {}, {}, []
        self.until_crumb = self.rng.randint(*CRUMB_EVERY)
        self.kind, self.rant, self.at, self.until = "", (), 0, t
        self.held = None                                     # her monologue, set aside while she answers you
        self.drop, self.drop_until, self.next_drop = None, 0.0, t + self.rng.uniform(*DROP_EVERY)
        self.seen, self.window_at, self.window_n, self.typing_ok = count(), t, 0, t + 30.0
        self.annoyed = False
        self.active = t
        self.begin("greet", RANTS["greet"][0], t)
    def start(self):
        pass
    def stop(self):
        self.write()
    def state(self):
        return {"mood": self.mood, "replies": self.replies, "praise": self.praise}
    def write(self):
        d = self.state()
        if d != self.written:
            self.save(d)
            self.written, self.saved_at = d, self.mono()

    # ---- what she says next
    def begin(self, kind, rant, t):
        self.kind, self.rant, self.at = kind, rant, 0
        self.until = t + (YOU_S if kind == "you" else LINE_S)
        if kind == "crumb":
            self.praise = min(MOST, self.praise + 1)
            self.mood = min(100, self.mood + 10)
        elif kind == "brag":                                 # talking about herself cheers her up
            self.mood = min(100, self.mood + 4)
        if kind in ("crumb", "brag"):
            self.drop_until = t                              # cheered up: the "-12" goes (and "100 -12" has no room)
    def pick(self, kind):
        """A rant of a kind, from a shuffled bag: all of them are heard before one comes back."""
        pool, bag = RANTS[kind], self.bags.get(kind)
        if not bag:
            bag = self.bags[kind] = list(range(len(pool)))
            self.rng.shuffle(bag)
            if len(bag) > 1 and bag[-1] == self.used.get(kind):
                bag[0], bag[-1] = bag[-1], bag[0]
        i = self.used[kind] = bag.pop()
        return pool[i]
    def next_idle(self):
        """Her own topics come from one shuffled bag too. What she said last goes to the bottom of a new bag, and she
        changes the kind of topic when she can."""
        if not self.bag:
            self.bag = [(k, i) for k in IDLE_KINDS for i in range(len(RANTS[k]))]
            self.rng.shuffle(self.bag)
            self.bag.sort(key=lambda x: x not in self.recent)     # popped from the end: the recent ones last
        last = self.recent[-1][0] if self.recent else ""
        top = len(self.bag) - 1
        j = next((j for j in range(top, max(-1, top - 6), -1) if self.bag[j][0] != last), top)
        k, i = self.bag.pop(j)
        self.recent = (self.recent + [(k, i)])[-RECENT:]
        return k, RANTS[k][i]
    def advance(self, t):
        if self.at + 1 < len(self.rant):
            self.at += 1
            self.until = t + LINE_S
            return
        done = self.kind
        if done == "you":
            self.begin("reply", self.pick("reply"), t)
            return
        if done == "tantrum":
            self.mood = 65                                   # she forgives you, being so generous
        if self.held:                                        # back to what she was saying
            (self.kind, self.rant, self.at), self.held = self.held, None
            self.until = t + LINE_S
        elif self.mood <= 10:
            self.begin("tantrum", self.pick("tantrum"), t)
        elif self.annoyed:
            self.typing_ok, self.annoyed = t + TYPE_COOLDOWN, False
            self.begin("typing", self.pick("typing"), t)
        elif self.until_crumb <= 0:
            self.until_crumb = self.rng.randint(*CRUMB_EVERY)
            self.begin("crumb", self.pick("crumb"), t)
        else:
            self.until_crumb -= 1
            self.begin(*self.next_idle(), t)

    def tick(self):
        t = self.mono()
        now = self.count()
        n, self.seen = now - self.seen, now
        if t - self.window_at >= TYPE_WINDOW:
            self.window_at, self.window_n = t, 0
        if n > 0:
            self.window_n += n
            self.active = t
            if self.window_n >= TYPE_PRESSES and t >= self.typing_ok:
                self.annoyed = True                          # she brings it up when her sentence is over
        if t >= self.next_drop:                              # for no reason at all
            self.next_drop = t + self.rng.uniform(*DROP_EVERY)
            amount = min(self.mood, self.rng.randint(4, 12))
            if amount:
                self.mood -= amount
                self.drop, self.drop_until = (amount, self.rng.randrange(len(REASONS))), t + DROP_SHOW
        if t >= self.until:                                  # one screen per call: after a sleep nothing is skipped
            self.advance(t)
        d = self.state()
        if d != self.written:
            counted = (d["replies"], d["praise"]) != (self.written["replies"], self.written["praise"])
            if t - self.saved_at >= (SAVE_EVERY if counted else MOOD_SAVE_EVERY):
                self.write()
        return t

    def on_key(self, key):
        if key != "F13":
            return
        t = self.active = self.mono()                        # no tick: you answer the screen you see, not the next one
        if self.kind == "you":
            return                                           # still saying it
        if self.kind in ("reply", "interrupt"):
            self.begin("interrupt", self.pick("interrupt"), t)
            return
        if self.kind != "tantrum" and self.at + 1 < len(self.rant):
            self.held = (self.kind, self.rant, self.at + 1)
        self.replies = min(MOST, self.replies + 1)
        self.begin("you", (("shock", ANSWER[0], ANSWER[1]),), t)

    def label(self, key):
        return self.words(*LABELS[key])

    def snapshot(self):
        t = self.tick()
        face, zh, en = self.rant[self.at]
        if self.kind == "you":
            face, lines = "shock", [self.label("answer")]
        else:
            rows = cjk_wrap(zh, COLS)
            first = self.words(rows[0], en, 12)
            lines = [first] if first[0] == "S" else [first] + [self.words(r, "", 12) for r in rows[1:]]
        drop = None
        if t < self.drop_until and self.drop:
            zh_why, en_why = REASONS[self.drop[1]]
            drop = (self.drop[0], self.words(zh_why, en_why, 12))
        if drop is None:
            n = min(self.praise, 9999)                       # the column is 45 px: a long count drops a character
            zh_n, en_n = ("被誇 %d" if n < 100 else "誇%d") % n, "NICE %d" % min(n, 999)
            note = self.label("crumb") if self.kind == "crumb" else self.words(zh_n, en_n, 12)
        else:
            note = None
        return dict(kind=self.kind, face=face, lines=lines, more=self.at + 1 < len(self.rant) or self.held is not None,
                    mood=self.mood, drop=drop, note=note, title=self.label("mood"), you=self.label("you"),
                    dim=t - self.active >= DIM_AFTER)

# ---------------------------------------------------------------- drawing: shapes
def fill(cv, pts, c, a=1.0):
    """Anti-aliased filled polygon (even-odd), four sub-rows a pixel, clipped to the safe area."""
    ys = [p[1] for p in pts]
    n = len(pts)
    edges = [(pts[i], pts[(i + 1) % n]) for i in range(n)]
    for yy in range(max(0, int(min(ys))), min(H, int(max(ys)) + 1)):
        cov = {}
        for sub in (0.125, 0.375, 0.625, 0.875):
            y = yy + sub
            xs = sorted(ax + (y - ay) * (bx - ax) / (by - ay) for (ax, ay), (bx, by) in edges
                        if ay <= y < by or by <= y < ay)
            for xa, xb in zip(xs[::2], xs[1::2]):
                xa, xb = max(xa, X0), min(xb, X1 + 1)
                if xb <= xa:
                    continue
                i, j = int(xa), int(xb)
                if i == j:
                    cov[i] = cov.get(i, 0.0) + (xb - xa) * 0.25
                    continue
                cov[i] = cov.get(i, 0.0) + (i + 1 - xa) * 0.25
                for k in range(i + 1, j):
                    cov[k] = cov.get(k, 0.0) + 0.25
                if xb > j:
                    cov[j] = cov.get(j, 0.0) + (xb - j) * 0.25
        for x, v in cov.items():
            cv.blend(x, yy, c, a * min(1.0, v))

def curve(pts, steps=5):
    """A closed smooth outline through the control points (Catmull-Rom)."""
    out, n = [], len(pts)
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        for s in range(steps):
            u = s / steps
            out.append(tuple(0.5 * (2 * p1[k] + (p2[k] - p0[k]) * u + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * u * u
                                    + (3 * p1[k] - p0[k] - 3 * p2[k] + p3[k]) * u * u * u) for k in (0, 1)))
    return out

def oval(cx, cy, rx, ry, tilt=0.0, n=24):
    """Points of an ellipse, turned by `tilt` degrees."""
    ct, st = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))
    out = []
    for i in range(n):
        a = 2 * math.pi * i / n
        x, y = rx * math.cos(a), ry * math.sin(a)
        out.append((cx + x * ct - y * st, cy + x * st + y * ct))
    return out

def sparkle(cv, x, y, r, c):
    fill(cv, [(x, y - r), (x + r * 0.22, y - r * 0.22), (x + r, y), (x + r * 0.22, y + r * 0.22),
              (x, y + r), (x - r * 0.22, y + r * 0.22), (x - r, y), (x - r * 0.22, y - r * 0.22)], c)

# ---------------------------------------------------------------- drawing: the princess
HAIR, HAIR_HI, HAIR_LO, HAIR_DEEP = (246, 184, 66), (255, 232, 148), (196, 122, 32), (140, 80, 22)
SKIN, SKIN_LO, BLUSH = (255, 222, 200), (232, 176, 156), (255, 96, 128)
LASH, BROW, IRIS, IRIS_HI, LIP = (58, 24, 36), (150, 88, 30), (128, 56, 186), (214, 130, 250), (222, 46, 98)
GOLD, GOLD_LO, RUBY = (255, 214, 72), (206, 144, 24), (232, 28, 96)
DRESS, DRESS_LO, FRILL = (226, 40, 120), (156, 18, 82), (255, 236, 244)
FX = 60                           # the middle of her face

def mirrored(pts):
    return [(2 * FX - x, y) for x, y in pts]

def draw_curl(cv, side):
    """One big drill curl; side -1 left, 1 right. Steep turns, each narrower than the one above it, drawn from the tip
    up so that every turn hangs over the next one like the thread of a screw."""
    turns = ((17.5, 20.0, 7.0, 7.4), (20.0, 26.6, 8.8, 7.8), (20.4, 33.6, 8.0, 7.2), (21.2, 40.0, 6.2, 6.2),
             (22.0, 45.2, 4.2, 4.4))
    tip = FX + side * 23
    cv.polyline([(tip - side * 1.0, 47.5), (tip, 49.0), (tip + side * 2.4, 49.4), (tip + side * 3.4, 47.6)], 1.9, HAIR_LO)
    for dx, y, w, h in reversed(turns):
        x = FX + side * dx
        def shape(pts, grow=0.0):                          # u runs outwards from the face, the outer end sits higher
            return curve([(x + side * u * (1 + grow / w), y + v + (grow if v > 0 else -grow)) for u, v in pts], 4)
        turn = ((-w, 1.0), (-w * 0.2, -2.4), (w * 0.65, -5.4), (w + 1.0, -3.6), (w * 0.95, 1.2), (w * 0.15, h * 0.62),
                (-w * 0.7, h * 0.95), (-w - 0.9, h * 0.62))
        fill(cv, shape(turn, 0.9), HAIR_DEEP)
        fill(cv, shape(turn), HAIR_LO)
        fill(cv, shape(((-w + 0.6, 1.0), (-w * 0.2, -2.1), (w * 0.65, -4.9), (w * 0.95, -3.0), (w * 0.6, -0.4),
                        (-w * 0.1, h * 0.3), (-w * 0.75, h * 0.48))), HAIR)
        cv.polyline([(x - side * w * 0.62, y + h * 0.22), (x - side * w * 0.12, y - 0.4), (x + side * w * 0.48, y - 2.8)],
                    1.4, HAIR_HI, 0.95)

def draw_back(cv):
    fill(cv, curve([(60, 3), (73, 5), (79, 14), (78, 27), (74, 38), (66, 42), (54, 42), (46, 38), (42, 27), (41, 14),
                    (47, 5)]), HAIR_LO)
    draw_curl(cv, -1)
    draw_curl(cv, 1)

def draw_body(cv):
    fill(cv, [(55.8, 36), (64.2, 36), (65, 47), (55, 47)], SKIN_LO)
    fill(cv, curve([(49, 45.5), (55, 43.5), (60, 45), (65, 43.5), (71, 45.5), (76, 52), (60, 55), (44, 52)]), SKIN)
    fill(cv, [(50, 46), (55, 46), (60, 49.5), (65, 46), (70, 46), (73, 53), (47, 53)], DRESS)
    for sx in (-1, 1):                                                    # puffed sleeves
        x = FX + sx * 14
        fill(cv, oval(x, 49.5, 7.5, 5.5, sx * 22), DRESS_LO)
        fill(cv, oval(x - sx * 0.5, 48.6, 6.4, 4.4, sx * 22), DRESS)
        cv.dot(x - sx * 1.5, 47.2, 1.3, (255, 130, 184))
    for x, y in ((50, 46.6), (53, 46.6), (55.6, 47.8), (58, 49.5), (62, 49.5), (64.4, 47.8), (67, 46.6), (70, 46.6)):
        cv.dot(x, y, 1.7, FRILL)
    cv.polyline([(56, 41.5), (58, 44), (60, 45), (62, 44), (64, 41.5)], 1.0, GOLD)
    cv.dot(60, 46, 1.7, RUBY)
    cv.dot(59.6, 45.5, 0.6, FRILL)

def draw_head(cv):
    for sx in (-1, 1):
        cv.dot(FX + sx * 13, 27, 2.6, SKIN)
    face = curve([(48, 17), (52, 11), (60, 9), (68, 11), (72, 17), (72.3, 26), (69.8, 32.5), (65, 37.8), (60, 40.2),
                  (55, 37.8), (50.2, 32.5), (47.7, 26)])
    fill(cv, face, SKIN)
    for sx in (-1, 1):                                                    # earrings
        x = FX + sx * 13.6
        cv.dot(x, 30.5, 1.3, GOLD)
        fill(cv, [(x, 31.5), (x + 1.8, 34.6), (x, 36.4), (x - 1.8, 34.6)], RUBY)

def draw_bangs(cv):
    # a side parting on the right, one long sweep across the forehead and a lock framing each cheek
    fill(cv, curve([(66, 8.5), (60, 15), (54, 17.5), (50, 20), (48.6, 25), (48.4, 31), (46.2, 26), (44.6, 17),
                    (48, 8), (56, 4.5), (64, 4.5)], 4), HAIR)
    fill(cv, curve([(65, 8.5), (69, 13), (71.2, 19), (71.6, 25), (71.4, 31), (73.8, 27), (75.6, 18), (73, 9),
                    (66, 4.8)], 4), HAIR)
    cv.polyline([(65.5, 8), (60.5, 13.6), (54.5, 16.2), (50.6, 19.6), (49.4, 24)], 0.9, HAIR_LO)
    cv.polyline([(48.6, 16), (53, 9.5), (60, 7.2)], 1.4, HAIR_HI, 0.95)
    cv.polyline([(68, 8), (72, 12), (73.2, 18)], 1.2, HAIR_HI, 0.9)

def draw_tiara(cv):
    outline = [(49.5, 10.5), (50, 3.6), (55, 6.8), (60, 0.8), (65, 6.8), (70, 3.6), (70.5, 10.5), (65, 8.6),
               (60, 8), (55, 8.6)]
    fill(cv, outline, GOLD)
    cv.polyline([(50, 10), (55, 8.4), (60, 7.8), (65, 8.4), (70, 10)], 1.2, GOLD_LO)
    for x, y in ((50, 3.2), (70, 3.2), (60, 1.2)):
        cv.dot(x, y, 1.3, (255, 246, 200))
    fill(cv, [(60, 2.6), (62.3, 5), (60, 7.4), (57.7, 5)], RUBY)
    cv.dot(59.4, 4.4, 0.6, FRILL)
    cv.dot(54.5, 8.1, 0.8, (120, 220, 255))
    cv.dot(65.5, 8.1, 0.8, (120, 220, 255))

def draw_eye(cv, sx, lid=0.0, look=(0.0, 0.0), wide=False, iris=2.5):
    """One open eye; sx -1 left, 1 right. `lid` 0..1 is how far the upper lid is let down."""
    x, y = FX + sx * 6.3, 24.6
    top = y - (3.6 if wide else 3.0)
    upper = top + (y + 1.2 - top) * lid
    shape = curve([(x - sx * 3.8, y + 0.2), (x - sx * 2.0, upper + 0.4), (x + sx * 1.6, upper), (x + sx * 4.3, upper + 1.6),
                   (x + sx * 2.4, y + 2.3), (x - sx * 1.6, y + 2.5)], 4)
    fill(cv, shape, (255, 252, 252))
    ix, iy = x + look[0], y + 0.1 + look[1]
    for r, c in ((iris, IRIS), (iris * 0.52, LASH)):
        fill(cv, [(px, max(upper + 0.3, min(y + 2.3, py))) for px, py in oval(ix, iy, r * 0.95, r * 1.08)], c)
    cv.dot(ix, min(y + 1.8, iy + iris * 0.55), 0.8, IRIS_HI)
    cv.dot(ix - 0.9, max(upper + 1.0, iy - 0.9), 0.85, (255, 255, 255))
    cv.polyline([(x - sx * 3.9, y - 0.2), (x - sx * 2.0, upper + 0.2), (x + sx * 1.6, upper - 0.1), (x + sx * 4.0, upper + 1.0),
                 (x + sx * 5.4, upper - 0.2)], 1.45, LASH)

def draw_shut(cv, sx, style):
    """A closed eye: "happy" an arch, "proud" a lowered lid, "squeeze" a chevron pointing inwards."""
    x, y = FX + sx * 6.3, 25.2
    if style == "proud":
        cv.polyline([(x - 3.8, y - 1.2), (x - 1.9, y + 0.5), (x, y + 0.9), (x + 1.9, y + 0.5), (x + 3.8, y - 1.2)], 1.5, LASH)
        cv.polyline([(x + sx * 3.6, y - 0.9), (x + sx * 5.4, y - 2.4)], 1.2, LASH)
        cv.polyline([(x - 3.0, y - 2.8), (x, y - 2.1), (x + 3.0, y - 2.9)], 0.7, (206, 110, 190), 0.8)    # eye shadow
    elif style == "happy":
        cv.polyline([(x - 3.6, y + 1.0), (x - 1.8, y - 1.0), (x, y - 1.6), (x + 1.8, y - 1.0), (x + 3.6, y + 1.0)], 1.5, LASH)
        cv.polyline([(x + sx * 3.4, y + 0.6), (x + sx * 5.0, y - 0.4)], 1.1, LASH)
    else:
        cv.polyline([(x + sx * 3.4, y - 2.2), (x - sx * 2.6, y), (x + sx * 3.4, y + 2.0)], 1.5, LASH)

def draw_brow(cv, sx, inner, outer, lift=0.0, thick=1.1):
    """Heights of the inner and outer end (smaller is higher)."""
    x = FX + sx * 6.3
    cv.polyline([(x - sx * 3.4, inner), (x + sx * 0.4, (inner + outer) / 2.0 - 0.9 - lift), (x + sx * 4.0, outer)], thick, BROW)

def draw_mouth(cv, mouth):
    x, y = FX, 34.6
    dark = (120, 22, 50)
    if mouth == "smirk":
        cv.polyline([(x - 3, y + 0.6), (x, y + 1.0), (x + 2.2, y + 0.2), (x + 3.6, y - 1.2)], 1.3, LIP)
    elif mouth == "flat":
        cv.polyline([(x - 2.6, y + 0.8), (x + 2.6, y + 0.4)], 1.3, LIP)
    elif mouth == "pout":
        cv.polyline([(x - 2.4, y + 1.6), (x - 0.8, y - 0.2), (x + 0.8, y - 0.2), (x + 2.4, y + 1.6)], 1.5, LIP)
    elif mouth == "cat":
        cv.polyline([(x - 3.8, y - 0.2), (x - 2.2, y + 1.4), (x, y + 0.2), (x + 2.2, y + 1.4), (x + 3.8, y - 0.2)], 1.2, LIP)
    elif mouth == "smile":
        cv.polyline([(x - 3, y), (x - 1.4, y + 1.4), (x + 1.4, y + 1.4), (x + 3, y)], 1.4, LIP)
    elif mouth == "wobble":
        cv.polyline([(x - 3, y + 0.8), (x - 1.5, y), (x, y + 0.9), (x + 1.5, y), (x + 3, y + 0.8)], 1.1, LIP)
    elif mouth == "o":
        fill(cv, oval(x, y + 1.0, 2.1, 2.6), LIP)
        fill(cv, oval(x, y + 1.2, 1.0, 1.5), dark)
    elif mouth in ("shout", "wail"):                                     # open with the corners down
        wide, deep = (4.0, 4.6) if mouth == "shout" else (3.8, 4.4)
        lips = curve([(x - wide, y + deep * 0.85), (x - wide * 0.6, y + 0.4), (x, y - 0.8), (x + wide * 0.6, y + 0.4),
                      (x + wide, y + deep * 0.85), (x, y + deep * 0.7)], 4)
        fill(cv, lips, dark)
        if mouth == "shout":                                             # teeth
            fill(cv, [(x - 1.8, y - 0.1), (x + 1.8, y - 0.1), (x + 2.4, y + 1.3), (x - 2.4, y + 1.3)], (255, 255, 255))
        cv.polyline(lips + lips[:1], 0.9, LIP)
    else:                                                                # open: talking, laughing
        wide, deep = {"talk": (3.0, 3.6), "big": (4.0, 4.4)}[mouth]
        lips = curve([(x - wide, y - 0.6), (x, y + 0.1), (x + wide, y - 0.6), (x + wide * 0.55, y + deep * 0.75),
                      (x, y + deep), (x - wide * 0.55, y + deep * 0.75)], 4)
        fill(cv, lips, dark)
        fill(cv, oval(x, y + deep - 1.3, wide * 0.5, 1.0), (255, 120, 140))
        cv.polyline(lips + lips[:1], 0.9, LIP)

def blush(cv, a, rx=3.4):
    for sx in (-1, 1):
        for k, share in ((1.0, 0.5), (0.65, 0.6)):
            fill(cv, oval(FX + sx * 8.4, 30.6, rx * k, 1.9 * k), BLUSH, a * share)

def anger(cv, x, y):
    for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
        cv.polyline([(x + sx * 4.2, y + sy * 1.3), (x + sx * 1.6, y + sy * 1.6), (x + sx * 1.3, y + sy * 4.2)], 1.6, SYS_RED)

def tear(cv, x, y, r):
    fill(cv, [(x, y - r * 2.1), (x + r * 0.9, y - r * 0.4), (x, y + r), (x - r * 0.9, y - r * 0.4)], (120, 208, 255))
    cv.dot(x, y, r, (120, 208, 255))
    cv.dot(x - r * 0.35, y - r * 0.2, r * 0.35, (235, 250, 255))

def hand(cv, x, y, tilt=0):
    fill(cv, oval(x, y, 3.9, 3.0, tilt), SKIN_LO)
    fill(cv, oval(x - 0.3, y - 0.4, 3.3, 2.4, tilt), SKIN)
    for k in (-1.4, 0.6):
        cv.polyline([(x + k, y - 1.6), (x + k + 1.0, y + 0.8)], 0.7, SKIN_LO)

def draw_fan(cv):
    """Her folding fan, open in front of the laughing mouth."""
    px, py, r = 63.0, 52.0, 23.0
    angles = [math.radians(200 + i * 14) for i in range(11)]
    rim = [(px + r * math.cos(a), py + r * math.sin(a)) for a in angles]
    fill(cv, [(px, py)] + rim, (132, 66, 190))
    inner = [(px + (r - 2.6) * math.cos(a), py + (r - 2.6) * math.sin(a)) for a in angles]
    fill(cv, [(px, py)] + inner, (198, 132, 240))
    for i in range(1, 10, 2):
        fill(cv, [(px, py), inner[i], inner[i + 1]], (224, 178, 252))
    for p in inner:
        cv.polyline([(px, py), p], 0.7, (110, 48, 164))
    for a in angles[:-1]:                                                 # lace
        b = a + math.radians(7)
        cv.dot(px + r * math.cos(b), py + r * math.sin(b), 1.6, FRILL)
    cv.polyline([(px, py), rim[0]], 1.8, GOLD)
    cv.polyline([(px, py), rim[-1]], 1.8, GOLD)
    sparkle(cv, 63, 36, 3.2, GOLD)
    hand(cv, 63, 48.5, -12)

def draw_phone(cv):
    fill(cv, curve([(77, 29), (87.5, 27.5), (89, 29), (91, 47), (90, 48.5), (80, 50), (78.5, 48.5), (76.2, 30.5)], 3),
         (255, 140, 190))
    cv.dot(80.3, 31.8, 1.7, (60, 20, 40))
    cv.dot(79.9, 31.4, 0.6, (160, 220, 255))
    fill(cv, [(80.6, 40.5), (81.6, 36), (83.6, 38.4), (84.9, 34.8), (86.6, 38), (88.4, 35.4), (88.2, 40.2)], GOLD)
    hand(cv, 80, 47, 20)
    hand(cv, 87, 48, -20)

def draw_mirror(cv):
    cv.polyline([(84, 32), (81.5, 48)], 3.4, GOLD_LO)
    cv.polyline([(83.6, 32), (81.1, 48)], 1.4, GOLD)
    fill(cv, oval(84.5, 22, 9.4, 11.4, 8), GOLD_LO)
    fill(cv, oval(84.2, 21.6, 8.6, 10.6, 8), GOLD)
    fill(cv, oval(84.5, 22, 6.6, 8.6, 8), (150, 214, 244))
    cv.polyline([(81, 20), (85.5, 15.5)], 1.6, (240, 252, 255))
    cv.polyline([(82.5, 25), (84.5, 23)], 1.2, (240, 252, 255))
    cv.dot(84.5, 10.6, 1.8, RUBY)
    hand(cv, 82, 43, 70)

# face -> (eyes, lid, look, brows (inner, outer, lift), mouth, blush)
FACES = {
    "talk": ("open", 0.08, (0.0, 0.0), (19.0, 19.4, 0.6), "talk", 0.45),
    "haughty": ("proud", 0.0, (0.0, 0.0), (18.0, 18.0, 1.4), "smirk", 0.45),
    "roll": ("open", 0.0, (1.3, -1.8), (18.0, 18.6, 0.2), "flat", 0.25),
    "pout": ("open", 0.3, (-1.7, 0.2), (20.6, 18.6, -0.2), "pout", 0.85),
    "laugh": ("happy", 0.0, (0.0, 0.0), (18.0, 19.0, 0.9), "big", 0.6),
    "cry": ("cry", 0.1, (0.0, 0.3), (17.6, 20.4, -0.2), "wail", 0.6),
    "smug": ("open", 0.48, (1.4, 0.3), (19.8, 19.4, 0.0), "cat", 0.45),
    "angry": ("open", 0.22, (0.0, 0.0), (21.6, 17.0, -0.6), "shout", 0.6),
    "shock": ("wide", 0.0, (0.0, 0.0), (16.6, 18.0, 0.8), "o", 0.3),
    "shy": ("open", 0.25, (-1.7, 0.8), (18.6, 20.2, 0.4), "wobble", 1.0),
    "bored": ("open", 0.5, (1.6, 1.0), (19.6, 19.8, 0.0), "flat", 0.25),
    "mirror": ("open", 0.15, (1.8, -0.2), (18.4, 19.0, 0.8), "smile", 0.55),
}

def draw_princess(cv, face):
    eyes, lid, look, (inner, outer, lift), mouth, rouge = FACES[face]
    draw_back(cv)
    draw_body(cv)
    draw_head(cv)
    if face == "pout":                                                    # puffed cheeks widen the face
        for sx in (-1, 1):
            fill(cv, oval(FX + sx * 10.2, 31.8, 3.8, 3.9), SKIN)
    blush(cv, rouge, 4.6 if face in ("pout", "shy") else 3.4)
    for sx in (-1, 1):
        if eyes in ("happy", "proud"):
            draw_shut(cv, sx, eyes)
        elif eyes == "cry" and sx == -1:                                  # one eye peeks: the tears are fake
            draw_shut(cv, sx, "squeeze")
        else:
            draw_eye(cv, sx, lid, look, eyes == "wide", {"shock": 1.9, "roll": 2.1}.get(face, 2.5))
    cv.polyline([(60.4, 28.6), (61.2, 30.8), (59.8, 31.3)], 0.8, SKIN_LO)
    draw_mouth(cv, mouth)
    cv.dot(FX + 5.6, 34.6, 0.7, (150, 90, 80))                           # beauty mark
    draw_bangs(cv)
    draw_tiara(cv)
    thick = 1.7 if face == "angry" else 1.1
    draw_brow(cv, -1, inner, outer, lift, thick)
    if face == "smug":                                                    # one brow up
        draw_brow(cv, 1, 17.6, 17.6, 1.2)
    else:
        draw_brow(cv, 1, inner, outer, lift, thick)
    if face == "pout":
        anger(cv, 80, 9)
    elif face == "angry":
        anger(cv, 80, 9)
        anger(cv, 38, 13)
    elif face == "cry":
        cv.polyline([(52.0, 28), (51.2, 33), (51.6, 37)], 2.0, (120, 208, 255), 0.9)
        tear(cv, 51.8, 38, 1.9)
        tear(cv, 71.5, 31.5, 1.7)
        tear(cv, 37.5, 12, 1.6)
        tear(cv, 33, 19, 1.2)
    elif face == "laugh":
        draw_fan(cv)
        sparkle(cv, 33, 12, 4.0, GOLD)
        sparkle(cv, 87, 16, 2.8, FRILL)
    elif face == "bored":
        draw_phone(cv)
    elif face == "mirror":
        draw_mirror(cv)
        sparkle(cv, 35, 13, 4.2, GOLD)
        sparkle(cv, 30, 30, 2.6, FRILL)
    elif face == "smug":
        sparkle(cv, 83, 13, 4.2, GOLD)
        sparkle(cv, 36, 11, 2.8, FRILL)
    elif face == "haughty":
        sparkle(cv, 83, 11, 3.2, GOLD)
    elif face == "roll":
        for i, x in enumerate((78, 82.5, 87)):
            cv.dot(x, 12 - i * 2.4, 1.0 + i * 0.3, LABEL2)
    elif face == "shock":
        for x0, y0, x1, y1 in ((79, 15, 85, 11), (80, 21, 88, 20), (41, 15, 35, 11), (40, 21, 32, 20)):
            cv.polyline([(x0, y0), (x1, y1)], 1.6, GOLD)
    elif face == "shy":
        for sx in (-1, 1):
            for k in range(3):
                x = FX + sx * 8.4 + (k - 1) * 2.3
                cv.polyline([(x + 0.8, 29.4), (x - 0.8, 31.8)], 0.7, (232, 60, 100))
        for x, y, r in ((82, 12, 2.6), (37, 17, 2.0)):                    # little hearts
            cv.dot(x - r * 0.55, y, r * 0.66, BLUSH)
            cv.dot(x + r * 0.55, y, r * 0.66, BLUSH)
            fill(cv, [(x - r * 1.18, y + 0.2), (x + r * 1.18, y + 0.2), (x, y + r * 1.6)], BLUSH)

_portraits = {}

def portrait(face):
    """The finished picture of a face; drawn once, then copied."""
    px = _portraits.get(face)
    if px is None:
        cv = Canvas()
        draw_princess(cv, face)
        px = _portraits[face] = bytes(cv.px)
    cv = Canvas()
    cv.px = bytearray(px)
    return cv

# ---------------------------------------------------------------- drawing: the screen
BOX_Y = 51
COL = 117                         # middle of the mood column
PINK = (255, 112, 176)

def wrap_px(s, size, max_w):
    """Words into lines at most max_w pixels wide in the smooth typeface."""
    lines = []
    for word in s.split():
        if lines and smooth_width(lines[-1] + " " + word, size) <= max_w:
            lines[-1] += " " + word
        else:
            lines.append(word)
    return lines

def put(cv, item, x, y, color, sizes=(8, 7)):
    """A Words() item centred on x; an English one is set in the largest of `sizes` that fits the column."""
    if item[0] == "R":
        cjk_draw(cv, item, x, y, color)
    else:
        size = fit_size(item[1], 2 * min(x - X0, X1 - x) + 1, sizes)
        csmooth(cv, item[1], y + 2, size, color, 0.16, x)

def draw_box(cv, s):
    kind = s["kind"]
    fill_c, edge = {"you": ((10, 36, 66), SYS_CYAN), "crumb": ((60, 40, 4), GOLD),
                    "tantrum": ((74, 8, 8), SYS_RED)}.get(kind, ((40, 10, 28), PINK))
    cv.rrect(X0, BOX_Y, X1 - X0 + 1, H - BOX_Y, 8, fill_c)
    cv.rframe(X0, BOX_Y, X1 - X0 + 1, H - BOX_Y, 8, edge, 1.2)
    lines = s["lines"]
    if kind == "you":
        if s["you"][0] == "R":
            cv.dot(33, 68.5, 8.5, SYS_CYAN)
        else:
            cv.rrect(23, 61, 21, 15, 7, SYS_CYAN)          # "YOU" is wider than the round badge
        put(cv, s["you"], 33, 62, BLACK, (7,))
        if lines[0][0] == "R":
            cjk_draw(cv, lines[0], 87, 60, LABEL)
        else:
            csmooth(cv, lines[0][1], 64, 9, LABEL, 0.17, 87)
        return
    if lines[0][0] == "R":
        ys = (62,) if len(lines) == 1 else (55, 70)
        for item, y in zip(lines, ys):
            cjk_draw(cv, item, CX, y, LABEL)
    else:
        rows = wrap_px(lines[0][1], 7, X1 - X0 - 7)
        top = 69 - (len(rows) * 10 - 3) // 2
        for i, row in enumerate(rows):
            csmooth(cv, row, top + i * 10, 7, LABEL, 0.16)
    if s["more"]:
        fill(cv, [(133.5, 81), (138, 81), (135.75, 84)], GOLD)

def mood_color(m):
    return SYS_GREEN if m >= 60 else SYS_YELLOW if m >= 30 else SYS_RED

def draw_meter(cv, s):
    put(cv, s["title"], COL, 1, PINK)
    color = mood_color(s["mood"])
    csmooth(cv, str(s["mood"]), 16, 14, color, 0.18, COL - 9 if s["drop"] else COL)      # makes room for "-12"
    bar(cv, COL - 19, 32, 39, 4, s["mood"] / 100.0, color)
    if s["drop"]:
        amount, why = s["drop"]
        rsmooth(cv, "-%d" % amount, X1 - 1, 16, 7, SYS_RED, 0.18)
        put(cv, why, COL, 37, SYS_RED, (7,))
    else:
        put(cv, s["note"], COL, 37, GOLD if s["kind"] == "crumb" else LABEL2, (7,))

def render(s):
    cv = portrait(s["face"])
    draw_meter(cv, s)
    draw_box(cv, s)
    if s["dim"]:
        cv.px = bytearray(v * 2 // 5 for v in cv.px)
    return cv

# ---------------------------------------------------------------- sample screens and checks
# glyphs of the sample screens' Chinese (WenQuanYi Zen Hei, anti-aliased), so that the previews can show Chinese
CJK_GLYPHS = (
    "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"
)
# the rants the previews and demo show: (kind, number)
SAMPLES = (("greet", 0), ("shop", 0), ("rules", 1), ("reply", 1), ("reply", 6), ("crumb", 0), ("drama", 0))

def glyph_texts():
    """Every (size, text) the previews and demo draw with Words()."""
    out = [(px, zh) for zh, _, px in LABELS.values()]
    out += [(12, zh) for zh, _ in REASONS]
    out += [(12, "被誇 0123456789")]                     # the counter, with every digit
    out += [(12, zh) for k, i in SAMPLES for _, zh, _ in RANTS[k][i]]
    return out

def preview_text():
    return cjk_table(CJK_GLYPHS)

def sample(kind, number, screen=0, mood=72, praise=0, drop=None, held=False, text=None):
    """A snapshot of one screen of one rant, made by the app itself."""
    a = App(persist=False, mono=lambda: 0.0, rng=random.Random(1), count=lambda: 0, text=text or preview_text())
    a.mood, a.praise = mood, praise
    if kind == "you":
        a.kind, a.rant, a.at = "you", (("shock", ANSWER[0], ANSWER[1]),), 0
    else:
        a.kind, a.rant, a.at = kind, RANTS[kind][number], screen
    if held:
        a.held = ("shop", RANTS["shop"][0], 1)
    if drop:
        a.drop, a.drop_until = drop, 1.0
    return a.snapshot()

def previews():
    return [("1_orders.png", sample("shop", 0, 1, 72, 1)),
            ("2_answer.png", sample("reply", 1, 0, 34, 1, drop=(8, 0))),
            ("3_crumb.png", sample("crumb", 0, 0, 82, 2))]

def demo():
    """She introduces herself, reads out her shopping list, you say yes, it is wrong, her mood drops, a crumb."""
    return [sample("greet", 0, 0), sample("greet", 0, 1), sample("greet", 0, 2),
            sample("shop", 0, 0), sample("shop", 0, 1), sample("shop", 0, 2),
            sample("you", 0, 0, 72), sample("reply", 1, 0, 72, held=True),
            sample("shop", 0, 3, 72), sample("shop", 0, 4, 63, drop=(9, 3)),
            sample("rules", 1, 0, 63, drop=(9, 3)), sample("rules", 1, 1, 63), sample("rules", 1, 3, 51, drop=(12, 0)),
            sample("drama", 0, 0, 51), sample("drama", 0, 1, 51), sample("drama", 0, 2, 51),
            sample("you", 0, 0, 51), sample("reply", 6, 0, 40, drop=(11, 8)),
            sample("crumb", 0, 0, 50, 1)]

class FakeText:
    """Worst case widths for the checks: everything but ASCII is a full square."""
    def raster(self, s, px):
        w = sum(px // 2 + 1 if ord(ch) < 128 else px for ch in s)
        return w, tuple("0" * w if y in (0, px - 1) else "f" * w for y in range(px + 2))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False
            print("FAIL %s: got %r want %r" % (name, got, want))
    # every line she can say fits, in Chinese and in English
    screens = [(k, i, j, sc) for k, pool in RANTS.items() for i, rant in enumerate(pool) for j, sc in enumerate(rant)]
    check("at least 120 lines", len(screens) >= 120, True)
    check("no line twice in a row in a rant", [(k, i) for k, i, j, sc in screens
                                               if j and RANTS[k][i][j - 1][1] == sc[1] and sc[1] != "……"], [])
    bad = []
    for k, i, j, (face, zh, en) in screens:
        rows = cjk_wrap(zh, COLS)
        if face not in FACES or len(rows) > 2 or any(not r or len(r) > COLS for r in rows):
            bad.append((k, i, j, zh))
        erows = wrap_px(en, 7, X1 - X0 - 7)
        if len(erows) > 3 or any(smooth_width(r, 7) > X1 - X0 - 7 for r in erows) or any(c not in GLYPHS for c in en):
            bad.append((k, i, j, en))
    check("lines that do not fit", bad, [])
    check("reasons are short", [z for z, e in REASONS if len(z) > 3 or smooth_width(e, 7) > 46], [])
    for name, pool in RANTS.items():
        check(name + " has rants", len(pool) > 0, True)
    def outside(cv):
        return any(any(cv.px[y * W * 3:(y * W + X0) * 3]) or any(cv.px[(y * W + X1 + 1) * 3:(y + 1) * W * 3])
                   for y in range(H))
    wrong = []
    for k, i, j, _ in screens:
        sn = sample(k, i, j, 100, 9999, text=FakeText())
        widest = max(it[1] for it in sn["lines"])
        if outside(render(sn)) or widest > X1 - X0 - 7:
            wrong.append((k, i, j, widest))
    check("every screen renders inside the box", wrong[:3], [])
    a = App(persist=False, mono=lambda: 0.0, count=lambda: 0)
    a.words.ready = True                                                 # English, as without a Windows font
    english = []
    for k, i, j, _ in screens[::7]:
        a.kind, a.rant, a.at = k, RANTS[k][i], j
        a.until = 9.0
        if outside(render(a.snapshot())):
            english.append((k, i, j))
    check("English screens stay inside", english[:3], [])
    for face in FACES:
        check("face " + face, outside(portrait(face)), False)
    check("the faces differ", len({bytes(portrait(f).px) for f in FACES}), len(FACES))
    # the story: greeting, answering, being told off, going back to the monologue
    clock, keys, saved = [0.0], [0], []
    def make(stored=None, seed=3):
        return App(mono=lambda: clock[0], rng=random.Random(seed), count=lambda: keys[0], text=FakeText(),
                   load=lambda d: dict(d, **(stored or {})), save=lambda d: saved.append(dict(d)))
    a = make()
    a.next_drop = 1e9
    check("starts with the greeting", (a.kind, a.at), ("greet", 0))
    s1 = a.snapshot()
    clock[0] = 1.0
    check("a screen stays put", a.snapshot() == s1, True)
    a.on_key("F13")
    check("your one line", (a.kind, a.replies, a.held is not None), ("you", 1, True))
    a.on_key("F13")
    check("no second word while you say it", (a.kind, a.replies), ("you", 1))
    render(a.snapshot())
    clock[0] += YOU_S + 0.1
    a.snapshot()
    check("she finds fault", a.kind, "reply")
    a.on_key("F13")
    check("interrupting is noted", (a.kind, a.replies), ("interrupt", 1))
    clock[0] += LINE_S + 0.1
    a.snapshot()
    check("then she goes on where she was", (a.kind, a.at, a.held), ("greet", 1, None))
    # a long run: everything she raises by herself comes up, with a rare crumb, and nothing is skipped
    a = make()
    a.next_drop = 1e9
    heard, order = set(), []
    for _ in range(700):
        clock[0] += LINE_S + 0.1
        a.snapshot()
        heard.add((a.kind, a.rant))
        if a.at == 0:
            order.append(a.kind)
    idle = sum(len(RANTS[k]) for k in IDLE_KINDS)
    check("every topic of hers comes up", len([h for h in heard if h[0] in IDLE_KINDS]), idle)
    crumbs = order.count("crumb")
    check("crumbs are rare", 0 < crumbs <= len(order) // 9, True)
    check("crumbs are counted", a.praise, crumbs)
    # her mood drops by itself, with a reason, and at the bottom she throws a tantrum and forgives
    a = make({"mood": 14})
    a.next_drop = clock[0] + 1.0
    clock[0] += 1.0
    s = a.snapshot()
    check("mood dropped for no reason", (a.mood < 14, s["drop"] is not None, s["note"]), (True, True, None))
    render(s)
    clock[0] += DROP_SHOW + 0.1
    a.next_drop = 1e9
    check("the reason goes away", a.snapshot()["drop"], None)
    a.mood = 4
    for _ in range(12):
        clock[0] += LINE_S + 0.1
        a.snapshot()
        if a.kind == "tantrum":
            break
    check("tantrum at the bottom", a.kind, "tantrum")
    render(a.snapshot())
    a.on_key("F13")
    check("answering a tantrum still works", a.kind, "you")
    a.kind, a.rant, a.at = "tantrum", RANTS["tantrum"][0], len(RANTS["tantrum"][0]) - 1
    clock[0] = a.until + 0.1
    a.snapshot()
    check("she forgives you", (a.mood >= 65, a.kind != "tantrum"), (True, True))
    a.mood, a.next_drop = 0, clock[0]
    a.snapshot()
    check("mood never below zero", a.mood, 0)
    # typing: only counted; a burst makes her complain, then she leaves it alone for a while
    a = make()
    a.next_drop = 1e9
    clock[0] += 31.0
    a.snapshot()
    kinds = []
    for _ in range(12):
        clock[0] += 2.0
        keys[0] += 20
        a.snapshot()
        if a.at == 0 and (not kinds or kinds[-1] != a.kind):
            kinds.append(a.kind)
    check("she complains about typing once", kinds.count("typing"), 1)
    a = make()
    before = COUNT[0]
    for vk in (0x41, 0x20, 0x7C):
        watch_key(vk)
    check("watch_key only counts, not the INS tap", COUNT[0] - before, 2)
    a.active = clock[0]
    clock[0] += DIM_AFTER + 1
    check("dims when nobody is there", a.snapshot()["dim"], True)
    # saving: throttled, restored, clamped; persist=False writes nothing
    del saved[:]
    clock[0] += 100.0
    a = make()
    a.next_drop = 1e9
    a.on_key("F13")
    check("not saved at once", saved, [])
    clock[0] += SAVE_EVERY + 0.1
    a.snapshot()
    check("saved later", [d["replies"] for d in saved], [1])
    a.snapshot()
    check("only when something changed", len(saved), 1)
    a.mood = 33
    clock[0] += SAVE_EVERY + 0.1
    a.next_drop = 1e9
    a.until = 1e9
    a.snapshot()
    check("her mood alone is not written so often", len(saved), 1)
    a.stop()
    check("saved on exit", saved[-1]["mood"], 33)
    b = make({"mood": 500, "replies": -3, "praise": 7})
    check("saved numbers are clamped", (b.mood, b.replies, b.praise), (100, 0, 7))
    real = globals()["save_settings"]
    writes = []
    globals()["save_settings"] = writes.append
    try:
        q = App(persist=False, mono=lambda: clock[0], count=lambda: 0, text=FakeText())
        q.on_key("F13"); q.stop()
    finally:
        globals()["save_settings"] = real
    check("persist=False writes nothing", writes, [])
    # a day of her: the file is written rarely, nothing piles up, nothing comes back too soon
    del saved[:]
    a = make()
    start, gaps, last, n = clock[0], [], {}, 0
    while clock[0] - start < 86400.0:
        clock[0] += LINE_S + 0.1
        a.snapshot()
        if a.at == 0 and a.kind in IDLE_KINDS:
            n += 1
            if a.rant in last:
                gaps.append(n - last[a.rant])
            last[a.rant] = n
    check("a day of saving", len(saved) <= 86400 / SAVE_EVERY / 4, True)
    check("topics do not come back soon", min(gaps) > RECENT // 2, True)
    check("the lists stay short", (len(a.recent) <= RECENT, len(a.bag) <= len(last)), (True, True))
    a = make()
    a.kind, a.rant, a.at, a.until = "shop", RANTS["shop"][0], 1, clock[0] - 1.0
    a.on_key("F13")
    check("you answer the screen you saw", a.held, ("shop", RANTS["shop"][0], 2))
    # the mood column is 45 px: every reason and every count fits it, in both languages
    a = make()
    a.drop, a.drop_until = (4, 0), clock[0] + 9.0
    a.begin("brag", RANTS["brag"][0], clock[0])
    check("cheering up clears the drop", a.snapshot()["drop"], None)
    wide = []
    for words in (Words(FakeText()), Words()):
        words.ready = True
        items = [words(z, e, 12) for z, e in REASONS] + [words(*LABELS[k]) for k in ("mood", "crumb")]
        for count in (0, 99, 100, 9999, MOST):
            b = App(persist=False, mono=lambda: 0.0, count=lambda: 0, text=words.text)
            b.words.ready, b.praise = True, count
            items.append(b.snapshot()["note"])
        wide += [i[1] for i in items if (i[1] if i[0] == "R" else smooth_width(i[1], 7, 0.16)) > 2 * (X1 - COL) + 1]
    check("the mood column fits", wide, [])
    # the samples: three different screenshots, a demo, all glyphs present
    check("three screenshots", len({bytes(render(s).px) for _, s in previews()}), 3)
    frames = [bytes(render(s).px) for s in demo()]
    check("demo frames", 16 <= len(frames) <= 32, True)
    check("every demo frame differs from the one before", all(x != y for x, y in zip(frames, frames[1:])), True)
    table = preview_text().t
    check("every character of the sample screens has a glyph",
          sorted({(px, c) for px, text in glyph_texts() for c in text if c != "\n" and c not in table.get(str(px), {})}), [])
    print("princess sim:", "ok" if ok else "FAILED")
    return ok
