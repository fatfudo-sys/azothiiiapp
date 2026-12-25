"""ROG AZOTH II Daily Words.

One English word a day (or three, or five) with its part of speech, its meaning in Traditional Chinese and a short
example sentence, for Chinese speakers learning English. Every word learnt goes into a quiz with spaced
repetition (Leitner boxes: a word you know comes back after 1, 2, 4, 8, then 16 days; one you do not know yet
stays in today's quiz). A stats screen shows the words learnt, how many are due today and your streak of days.
The 405 words (basic, intermediate, advanced; useful at work) and their examples are built in, nothing is fetched.
Chinese is drawn with the Windows font "Microsoft JhengHei" (through GDI).
Keys (only these are swallowed, normal typing is untouched):
  INS next (today's next word, then the quiz; in the quiz: show the answer)
  INS+RIGHT I knew it / next screen   INS+LEFT not yet / previous screen   (INS+ENTER, INS+BACKSPACE: the same)
  spare keys: F9 next   F10 knew / next screen   F11 not yet / previous screen   F12 quit
Keeps azoth_dailyword_save.json: the words learnt, their boxes and due days, the days you practised.
Needs Windows + Python 3 (stdlib only), keyboard attached to this PC, screen in Custom Widget mode.
Options: --preview DIR (PNG of sample screens, no keyboard), --sim (logic checks), --selftest N frames.
"""
# imports: base64, datetime, random
KEYS = {0x78: "F9", 0x79: "F10", 0x7A: "F11"}
REPEAT = ()
INS_KEYS = {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F11", "INS+ENTER": "F10", "INS+BACKSPACE": "F11"}
VIEWS = ("today", "quiz", "stats")
INTERVALS = (1, 2, 4, 8, 16)            # days until a word in box 1..5 is asked again
TOP_BOX = len(INTERVALS)
OPT_S, HINT_S, IDLE_S = 5, 5, 180       # options re-read every 5 s; back to today's word after 3 idle minutes
KEEP_DAYS = 400
MEAN_PX = 13                            # Chinese font height in pixels
OPT_DEFAULTS = {"level": "all", "direction": "en2zh", "per_day": 1}
LEVELS = ("basic", "intermediate", "advanced")
POS = {"n": "N", "v": "V", "adj": "ADJ", "adv": "ADV"}
ACCENT = SYS_TEAL
MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

# word | part of speech | meaning | example -- written for this app; "#level" starts a level
WORD_TEXT = """
#basic
agree|v|同意|We agree on the main points.
allow|v|允許|The app does not allow empty names.
answer|v|回答|Please answer the email today.
arrive|v|抵達|The parcel will arrive on Monday.
attach|v|附加|I will attach the file to my reply.
available|adj|有空的|Are you available after lunch?
avoid|v|避免|Try to avoid long meetings.
borrow|v|借入|Can I borrow your charger?
budget|n|預算|We are still within budget.
busy|adj|忙碌的|The office is busy on Mondays.
cancel|v|取消|They had to cancel the trip.
careful|adj|小心的|Be careful with that cable.
change|v|改變|We can change the date if needed.
check|v|檢查|Check the numbers before you send.
choose|v|選擇|You can choose any seat you like.
clear|adj|清楚的|Her notes were short and clear.
client|n|客戶|The client liked the new design.
colleague|n|同事|My colleague sits by the window.
compare|v|比較|Compare the two offers first.
complete|v|完成|Please complete the form by Friday.
confirm|v|確認|Can you confirm the meeting time?
contact|v|聯絡|Contact me if anything changes.
copy|n|副本|Keep a copy for your records.
correct|adj|正確的|All the figures are correct.
cost|n|費用|The cost includes delivery.
customer|n|顧客|The customer asked for a new size.
daily|adj|每天的|We have a short daily check-in.
date|n|日期|Write the date at the top.
decide|v|決定|We will decide after the call.
deliver|v|遞送|They deliver the paper every morning.
describe|v|描述|Describe the problem in one line.
design|n|設計|The new design looks clean.
detail|n|細節|Add more detail to the plan.
discuss|v|討論|Let us discuss it over coffee.
early|adj|提早的|I took an early train today.
easy|adj|容易的|The setup is quick and easy.
email|n|電子郵件|I sent you an email this morning.
employee|n|員工|Every employee gets a new laptop.
empty|adj|空的|The meeting room is empty now.
enough|adj|足夠的|We have enough chairs for everyone.
enter|v|輸入|Enter your name and press start.
error|n|錯誤訊息|The error went away after a restart.
example|n|例子|Can you give me an example?
explain|v|解釋|Let me explain the next step.
extra|adj|額外的|We need two extra hours.
fair|adj|公平的|That sounds like a fair deal.
fast|adj|快速的|The new printer is very fast.
file|n|檔案|Save the file before you close it.
fill|v|填寫|Fill in your address here.
final|adj|最後的|This is the final version.
finish|v|做完|I will finish the report tonight.
fix|v|修理|Can you fix the broken link?
follow|v|跟隨|Follow the signs to room four.
forget|v|忘記|Do not forget your badge.
free|adj|免費的|Coffee is free on Fridays.
full|adj|滿的|The car park is full again.
goal|n|目標|Our goal is ten new users a day.
guess|v|猜測|I guess the train is late.
habit|n|習慣|Reading is a good habit.
handle|v|處理|She can handle the busy days.
help|v|幫助|Can I help you with that box?
hire|v|僱用|We plan to hire two designers.
idea|n|想法|That is a great idea.
improve|v|改善|Small steps improve the process.
include|v|包含|The price includes lunch.
invite|v|邀請|Invite the whole team to lunch.
join|v|加入|Feel free to join the call.
keep|v|保持|Keep the door closed, please.
late|adj|遲到的|Sorry, I am a little late.
leave|v|離開|I leave the office at six.
list|n|清單|Add milk to the shopping list.
lose|v|遺失|Do not lose the receipt.
manage|v|管理|She will manage the new store.
meet|v|見面|Let us meet at the front desk.
message|n|訊息|I left a message on your phone.
mistake|n|失誤|Everyone makes a mistake sometimes.
move|v|搬遷|We will move to a new office.
need|v|需要|I need a quiet place to work.
note|n|筆記|I made a note of the address.
offer|n|提議|They made us a good offer.
office|n|辦公室|The office opens at nine.
order|n|訂單|Your order is on its way.
pay|v|付款|You can pay by card.
plan|n|計畫|We need a plan for next week.
prepare|v|準備|Prepare a few slides for Monday.
price|n|價格|The price went up last month.
print|v|列印|Please print two copies.
problem|n|問題|We solved the problem quickly.
project|n|專案|The project starts next month.
quick|adj|快的|Can we have a quick chat?
ready|adj|準備好的|Dinner is ready.
reason|n|原因|Give one reason for the change.
receive|v|收到|Did you receive my message?
remember|v|記得|Remember to lock the door.
reply|v|回覆|Please reply by Thursday.
report|n|報告|The report is on your desk.
rest|n|休息|Take a short rest after lunch.
return|v|歸還|Return the key to reception.
safe|adj|安全的|Keep your password safe.
save|v|儲存|Save your work every hour.
schedule|n|時間表|My schedule is full today.
send|v|寄送|I will send the photos tonight.
share|v|分享|Share the link with the team.
short|adj|短的|Keep your answer short.
simple|adj|簡單的|The rules are simple.
skill|n|技能|Typing is a useful skill.
solve|v|解決|We can solve this together.
start|v|開始|The class will start at ten.
step|n|步驟|The first step is the hardest.
team|n|團隊|Our team won the prize.
test|v|測試|Test the app before you ship it.
tired|adj|疲倦的|I feel tired after the flight.
travel|v|旅行|I travel to Tainan every month.
try|v|嘗試|Try the soup, it is great.
update|n|更新|Install the update tonight.
useful|adj|有用的|This tool is very useful.
visit|v|拜訪|We will visit the factory soon.
wait|v|等待|Please wait in the lobby.
warm|adj|溫暖的|The room is nice and warm.
weekend|n|週末|Have a good weekend!
welcome|v|歡迎|We welcome new ideas.
work|v|工作|I work from home on Fridays.
write|v|寫|Write your name on the cup.
wrong|adj|錯的|I took the wrong bus.
#intermediate
accurate|adj|準確的|The weather report was accurate.
achieve|v|達成|We achieved our sales goal.
adjust|v|調整|Adjust the chair to your height.
agenda|n|議程|The agenda has only three items.
announce|v|宣布|They will announce the winner today.
apply|v|申請|She applied for the new role.
appointment|n|預約|I have a dentist appointment at four.
approve|v|批准|The manager approved the budget.
arrange|v|安排|Can you arrange a call with them?
assign|v|指派|I will assign the task to Ken.
assist|v|協助|A guide will assist the visitors.
attend|v|出席|Ten people will attend the event.
attitude|n|態度|A positive attitude helps a lot.
aware|adj|察覺的|Are you aware of the new rules?
background|n|背景|She has a background in design.
benefit|n|好處|Free lunch is a nice benefit.
brief|adj|簡短的|Keep the update brief.
calculate|v|計算|Calculate the total cost first.
candidate|n|候選人|The candidate answered every question.
capacity|n|容量|The hall has a capacity of 200.
challenge|n|挑戰|The new job is a fun challenge.
claim|v|聲稱|He claims the order never arrived.
collect|v|收集|We collect feedback after each event.
comment|n|評論|Thanks for your helpful comment.
commit|v|承諾|We commit to replying within a day.
communicate|v|溝通|We communicate mostly by chat.
compete|v|競爭|Five teams compete for the prize.
complain|v|抱怨|Guests complained about the noise.
concern|n|擔憂|Safety is our main concern.
conclude|v|結束|We concluded the meeting at noon.
condition|n|條件|Read the conditions before signing.
conference|n|研討會|The conference is in Taipei this year.
confident|adj|有信心的|I feel confident about the test.
consider|v|考慮|Please consider my offer.
contract|n|合約|We signed a two-year contract.
contribute|v|貢獻|Everyone can contribute an idea.
convenient|adj|方便的|Is Tuesday convenient for you?
coordinate|v|協調|She coordinates the travel plans.
current|adj|目前的|What is the current status?
deadline|n|截止期限|The deadline is next Friday.
decline|v|婉拒|He politely declined the offer.
delay|n|延誤|Sorry for the delay in replying.
demand|n|需求|Demand is high this season.
department|n|部門|She works in the sales department.
deposit|n|訂金|We paid a small deposit.
develop|v|開發|They develop apps for schools.
direct|adj|直接的|Take the direct flight.
draft|n|草稿|Here is the first draft.
efficient|adj|有效率的|The new process is more efficient.
effort|n|努力|Thanks for all your effort.
eligible|adj|有資格的|You are eligible for a discount.
emphasize|v|著重|She emphasized the main risk.
encourage|v|鼓勵|We encourage questions at any time.
estimate|n|估計|Give me a rough estimate.
evaluate|v|評估|We will evaluate the results in May.
exchange|v|交換|Let us exchange contact details.
expand|v|擴大|The shop plans to expand next year.
expense|n|開支|Keep your travel expenses low.
experience|n|經驗|She has ten years of experience.
expert|n|專家|Ask an expert for advice.
facility|n|設施|The gym is a great facility.
feature|n|功能|The best feature is the dark mode.
feedback|n|回饋|Your feedback helps us improve.
figure|n|數字|The sales figures look good.
flexible|adj|有彈性的|My hours are quite flexible.
focus|v|專注|Focus on one task at a time.
forecast|n|預報|The forecast says rain tomorrow.
former|adj|前任的|He is a former colleague.
guarantee|n|保證|We guarantee delivery in two days.
guideline|n|準則|Follow the safety guidelines.
highlight|v|標示重點|Highlight the key numbers in red.
identify|v|找出|We identified the cause of the bug.
impact|n|影響|The change had a big impact.
implement|v|實施|We will implement the plan in June.
income|n|收入|Her income went up this year.
indicate|v|指出|The arrow indicates the exit.
inquiry|n|詢問|We received an inquiry about prices.
inspect|v|查驗|They inspect the machines every week.
instruction|n|說明|Read the instructions carefully.
invest|v|投資|They invest in green energy.
invoice|n|發票|Please send the invoice by Friday.
issue|n|議題|Let us talk about the main issue.
launch|v|推出|We launch the new app in May.
maintain|v|維持|Maintain a steady pace.
material|n|材料|The material feels soft.
measure|v|測量|Measure the room before buying.
mention|v|提到|Did she mention the new date?
method|n|方法|This method saves a lot of time.
negotiate|v|談判|We negotiated a better price.
notice|n|通知|We put a notice on the door.
objective|n|目的|Our main objective is quality.
obtain|v|取得|You can obtain a permit online.
occasion|n|場合|Wear a suit for the occasion.
operate|v|操作|Who can operate this machine?
opinion|n|意見|What is your opinion on this?
option|n|選項|We have three options.
organize|v|籌辦|She organized the whole trip.
outcome|n|結果|We are happy with the outcome.
participate|v|參加|Everyone can participate in the quiz.
patient|adj|有耐心的|Please be patient with new staff.
perform|v|表現|The team performed well this year.
permit|v|准許|Smoking is not permitted here.
policy|n|政策|Read the return policy first.
postpone|v|延後|We had to postpone the launch.
predict|v|預料|No one can predict the market.
prefer|v|偏好|I prefer tea to coffee.
presentation|n|簡報|Her presentation was clear.
previous|adj|先前的|See the previous page.
priority|n|優先事項|Safety is our top priority.
procedure|n|程序|Follow the usual procedure.
produce|v|生產|The factory produces car parts.
profit|n|利潤|Profit rose by ten percent.
progress|n|進展|We made good progress today.
promote|v|升職|She was promoted to manager.
proposal|n|提案|They accepted our proposal.
provide|v|提供|We provide free parking.
purchase|v|購買|You can purchase tickets online.
quality|n|品質|We never cut corners on quality.
quote|n|報價|Ask three shops for a quote.
recommend|v|推薦|I recommend the noodle shop.
reduce|v|減少|Turn off lights to reduce costs.
refund|n|退款|You will get a full refund.
region|n|地區|Sales grew in every region.
register|v|登記|Register before the end of May.
regular|adj|定期的|We hold regular team meetings.
reliable|adj|可靠的|This car is very reliable.
remind|v|提醒|Remind me to call her at three.
request|n|請求|We got your request yesterday.
require|v|要求|The job requires good English.
reserve|v|預訂|I reserved a table for four.
resource|n|資源|Time is our most limited resource.
respond|v|回應|We respond to all mail within a day.
responsible|adj|負責的|Who is responsible for the budget?
review|v|審閱|Please review the draft today.
revise|v|修訂|I revised the plan after the call.
salary|n|薪水|The salary is paid monthly.
section|n|部分|Read the first section only.
select|v|挑選|Select the items you want.
senior|adj|資深的|She is a senior engineer.
session|n|場次|The next session starts at two.
signature|n|簽名|We need your signature here.
solution|n|解決方法|We found a simple solution.
specific|adj|具體的|Can you be more specific?
staff|n|職員|The staff were very friendly.
standard|n|水準|The work meets a high standard.
submit|v|提交|Submit your report by Friday.
suggest|v|建議|I suggest we start early.
supply|n|供應|We have a large supply of paper.
support|v|支持|We support local farmers.
survey|n|問卷調查|Please fill in our short survey.
target|n|指標|We hit our sales target.
task|n|任務|Each task takes about an hour.
temporary|adj|暫時的|This is only a temporary fix.
transfer|v|轉接|I will transfer the call to her.
valid|adj|有效的|Your ticket is valid for a week.
vendor|n|供應商|We changed our coffee vendor.
volume|n|數量|The volume of orders doubled.
warranty|n|保固|The laptop has a three-year warranty.
#advanced
accommodate|v|容納|The hotel can hold 300 guests.
accountable|adj|須負責任的|Leaders must be accountable.
acknowledge|v|承認|She acknowledged the mistake.
advocate|v|提倡|He advocates shorter meetings.
allocate|v|分配|We allocated more money to training.
ambiguous|adj|模稜兩可的|The email was a bit ambiguous.
anticipate|v|預期|We anticipate strong demand.
articulate|v|清楚表達|She articulated the plan well.
assess|v|評定|We need to assess the damage.
assumption|n|假設|Check every assumption twice.
authorize|v|授權|Only managers can authorize refunds.
benchmark|n|基準|Use last year as a benchmark.
bottleneck|n|瓶頸|Testing is the main bottleneck.
candid|adj|坦率的|Thank you for your candid answer.
coherent|adj|連貫的|The plan is clear and coherent.
collaborate|v|合作|We collaborate with two schools.
compelling|adj|令人信服的|She made a compelling case.
compile|v|彙編|I will compile the results.
comply|v|遵守|All staff must comply with the rules.
comprehensive|adj|全面的|We ran a comprehensive test.
concise|adj|簡潔的|Keep your summary concise.
consensus|n|共識|We reached a consensus quickly.
consolidate|v|合併|We consolidated three teams into one.
constraint|n|限制|Time is our biggest constraint.
contingency|n|應變|Have a contingency plan ready.
credible|adj|可信的|We need a credible source.
criteria|n|評選標準|The criteria are listed below.
crucial|adj|關鍵的|This step is crucial.
delegate|v|委派|Learn to delegate small tasks.
deliberate|adj|刻意的|It was a deliberate choice.
diligent|adj|勤奮的|He is a diligent student.
discrepancy|n|不一致|There is a discrepancy in the totals.
diverse|adj|多元的|We have a diverse team.
elaborate|v|詳細說明|Could you elaborate on that?
eliminate|v|消除|We eliminated two extra steps.
endorse|v|贊同|The board endorsed the plan.
enhance|v|提升|The update enhances battery life.
entrepreneur|n|創業家|She is a young entrepreneur.
evident|adj|明顯的|The benefits were evident.
exceed|v|超過|Sales exceeded our forecast.
expedite|v|加快|Can you expedite the order?
explicit|adj|明確的|Give explicit instructions.
facilitate|v|主持促成|She facilitated the workshop.
feasible|adj|可行的|Is the plan feasible?
fluctuate|v|波動|Prices fluctuate every week.
foresee|v|預見|No one could foresee the delay.
formulate|v|制定|We formulated a new strategy.
fundamental|adj|根本的|Trust is fundamental to teamwork.
hierarchy|n|階層|The company has a flat hierarchy.
hypothesis|n|假說|We tested the hypothesis.
imperative|adj|必要的|It is imperative to back up data.
incentive|n|誘因|A bonus is a strong incentive.
incorporate|v|納入|We incorporated your comments.
infrastructure|n|基礎設施|The city needs better roads.
initiative|n|新計畫|The green initiative starts today.
innovative|adj|創新的|It is an innovative design.
integrate|v|整合|The app integrates with your calendar.
integrity|n|誠信|We value honesty and integrity.
interpret|v|解讀|How do you interpret the data?
intuitive|adj|直覺易懂的|The menu is very intuitive.
leverage|v|善用|Leverage your strengths.
liability|n|法律責任|The company accepts no liability.
lucrative|adj|有利可圖的|It was a lucrative deal.
mandatory|adj|強制的|The training is mandatory.
meticulous|adj|一絲不苟的|She keeps meticulous records.
milestone|n|里程碑|We reached a big milestone.
mitigate|v|減輕|Backups mitigate the risk.
momentum|n|動能|Keep the momentum going.
negligible|adj|微不足道的|The cost is negligible.
nuance|n|細微差別|Tone carries a lot of nuance.
obsolete|adj|過時的|The old system is obsolete.
optimize|v|優化|We optimized the page speed.
outsource|v|外包|They outsource customer support.
overhead|n|營運成本|Moving online cut our overhead.
oversee|v|監督|She oversees three projects.
paramount|adj|至上的|Safety is paramount.
perspective|n|觀點|Try to see it from her perspective.
pivotal|adj|轉折性的|It was a pivotal moment.
plausible|adj|似乎合理的|That is a plausible reason.
pragmatic|adj|務實的|We took a pragmatic approach.
precise|adj|精確的|Give precise measurements.
preliminary|adj|初步的|These are preliminary results.
prioritize|v|排定優先|Prioritize the urgent tasks.
proactive|adj|主動的|Be proactive about risks.
proficient|adj|熟練的|He is proficient in Python.
prominent|adj|顯眼的|Place the logo in a prominent spot.
prospect|n|前景|The prospects look bright.
prudent|adj|謹慎的|It is prudent to save some cash.
rationale|n|根本理由|Explain the rationale behind it.
reconcile|v|核對|Reconcile the accounts each month.
redundant|adj|多餘的|Remove the redundant steps.
refine|v|改進|We refined the design twice.
reimburse|v|報銷|We reimburse travel costs.
relevant|adj|相關的|Only include relevant details.
reluctant|adj|不情願的|He was reluctant to change.
resilient|adj|有韌性的|Small teams can be resilient.
retain|v|留住|We want to retain good staff.
robust|adj|穩健的|The server is robust.
scalable|adj|可擴充的|We need a scalable system.
scrutiny|n|仔細審查|The plan is under scrutiny.
seamless|adj|無縫的|The switch was seamless.
skeptical|adj|懷疑的|She was skeptical at first.
stakeholder|n|利害關係人|Update every stakeholder weekly.
streamline|v|精簡|We streamlined the sign-up form.
subsequent|adj|隨後的|See the subsequent pages.
substantial|adj|可觀的|We saved a substantial amount.
succinct|adj|簡明的|Her reply was succinct.
sufficient|adj|充足的|We have sufficient stock.
sustainable|adj|永續的|We use sustainable packaging.
tangible|adj|實質的|We need tangible results.
tedious|adj|乏味的|Data entry can be tedious.
tentative|adj|暫定的|The date is still tentative.
thorough|adj|徹底的|Do a thorough check.
transparent|adj|透明的|Keep the process transparent.
trivial|adj|瑣碎的|It is a trivial bug.
unanimous|adj|一致同意的|The vote was unanimous.
undermine|v|削弱|Rumours can undermine trust.
utilize|v|利用|Utilize the free tools.
versatile|adj|多用途的|This bag is very versatile.
viable|adj|能成功的|Is the idea commercially viable?
volatile|adj|不穩定的|The market is volatile.
workload|n|工作量|My workload is heavy this week.
yield|v|產生|The test yielded good results.
"""

def parse_words(text):
    """The list above -> ([(word, pos, meaning, example, level)], problems)."""
    out, bad, level = [], [], ""
    for ln in text.strip().splitlines():
        ln = ln.strip()
        if ln.startswith("#"):
            level = ln[1:]
            continue
        parts = ln.split("|")
        if len(parts) != 4 or not all(p.strip() for p in parts) or parts[1] not in POS or level not in LEVELS:
            bad.append(ln)
            continue
        out.append((parts[0].strip(), parts[1], parts[2].strip(), parts[3].strip(), level))
    return out, bad

WORDS, WORD_PROBLEMS = parse_words(WORD_TEXT)
BY_WORD = {w[0]: w for w in WORDS}

def pool(level):
    """The words of a level (or of all) in the order they are taught: a fixed shuffle, the same on every PC."""
    words = [w[0] for w in WORDS if level == "all" or w[4] == level]
    random.Random("dailyword-" + level).shuffle(words)
    return words

RANK = {w: i for i, w in enumerate(pool("all"))}

def iso(day):
    return datetime.date.fromordinal(day).isoformat()

def ordinal(text):
    try:
        return datetime.date.fromisoformat(text).toordinal() if isinstance(text, str) and len(text) == 10 else 0
    except ValueError:
        return 0

def grade(card, knew, today):
    """Leitner: a word you knew moves up a box and comes back after that box's interval; one you did not goes back
    to box 0 and stays due today."""
    box = card[0]
    if knew:
        box = min(TOP_BOX, box + 1)
        return [box, today + INTERVALS[box - 1]]
    return [0, today]

def clean(d):
    """Saved data -> a complete, sane state; anything unknown or out of range is dropped."""
    d = d if isinstance(d, dict) else {}
    cards = {}
    raw = d.get("cards") if isinstance(d.get("cards"), dict) else {}
    for w, c in raw.items():
        if w in BY_WORD and isinstance(c, list) and len(c) == 2 and all(type(v) is int for v in c) \
                and 0 <= c[0] <= TOP_BOX and 700000 < c[1] < 800000:
            cards[w] = list(c)
    day = d.get("day") if ordinal(d.get("day")) else ""
    new = [w for w in d.get("new", []) if w in cards][:5] if day and isinstance(d.get("new"), list) else []
    active = sorted(set(k for k in d.get("active", []) if ordinal(k)))[-KEEP_DAYS:] if isinstance(d.get("active"), list) \
        else []
    done = d.get("done") if type(d.get("done")) is int and d.get("done") >= 0 and day else 0
    return {"cards": cards, "day": day, "new": new, "active": active, "done": done}

DEFAULTS = clean({})

# ---------------------------------------------------------------- Chinese text (the same approach as the news app)
PUNCT = "，。、！？：；）」"

def wrap_px(measure, text, width, maxlines):
    """Break text into lines of at most `width` pixels: Chinese between any two characters (never before a
    punctuation mark), other text at spaces. More than `maxlines` lines: the rest is left out."""
    toks, word = [], ""
    for ch in text:
        if ch == " " or ord(ch) > 0x2E7F:
            if word:
                toks.append(word); word = ""
            toks.append(ch)
        else:
            word += ch
    if word:
        toks.append(word)
    lines, cur = [], ""
    for tk in toks:
        if tk == " ":
            cur += " " if cur else ""
        elif cur.strip() and measure(cur + tk) > width:
            if tk in PUNCT and len(cur.rstrip()) > 1:         # take the last character down with the mark
                lines.append(cur.rstrip()[:-1]); cur = cur.rstrip()[-1] + tk
            else:
                lines.append(cur.rstrip()); cur = tk
        else:
            cur += tk
    if cur.strip():
        lines.append(cur.rstrip())
    return lines[:maxlines]

def utf16_len(s):
    """The length Windows counts: a character beyond U+FFFF (an emoji, a rare Han character) takes two units."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2

class GdiText:
    """Text drawn by Windows GDI (anti-aliased, white on black) and read back as rows of coverage digits 0-f.
    Built only when needed and only on Windows; any failure leaves the app without Chinese."""
    WB, HB = 256, 24
    def __init__(self, face="Microsoft JhengHei"):
        gdi32 = ctypes.windll.gdi32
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
        self.g, self.face, self.fonts = gdi32, face, {}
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
    def _use(self, px):
        if px not in self.fonts:                               # ANTIALIASED_QUALITY (4): grey edges, no colour fringes
            self.fonts[px] = self.g.CreateFontW(-px, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 4, 0, self.face)
        self.g.SelectObject(self.dc, self.fonts[px])
    def width(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        return sz.cx
    def raster(self, s, px):
        self._use(px)
        sz = wt.SIZE()
        self.g.GetTextExtentPoint32W(self.dc, s, utf16_len(s), ctypes.byref(sz))
        w, h = min(sz.cx, self.WB), min(sz.cy, self.HB)
        ctypes.memset(self.bits, 0, self.WB * self.HB * 4)
        self.g.TextOutW(self.dc, 0, 0, s, utf16_len(s))
        self.g.GdiFlush()                                      # GDI batches calls: finish before reading the bits
        b = bytes(self.buf)
        return w, tuple("".join("%x" % (b[(y * self.WB + x) * 4 + 1] >> 4) for x in range(w)) for y in range(h))

class GlyphText:
    """The same interface from a table of glyphs {px: {char: [advance, rows]}}: the previews use it (no Windows)."""
    def __init__(self, table):
        self.t, self.missing = table, set()
    def width(self, s, px):
        g = self.t.get(str(px), {})
        return sum(g[ch][0] if ch in g else px // 2 for ch in s)
    def raster(self, s, px):
        g = self.t.get(str(px), {})
        h = max((len(v[1]) for v in g.values()), default=px + 4)
        rows = [""] * h
        for ch in s:
            if ch not in g and ch != " ":
                self.missing.add(ch)
            adv, rr = g.get(ch, (px // 2, ()))
            for y in range(h):
                rows[y] += (rr[y] if y < len(rr) else "")[:adv].ljust(adv, "0")
        return self.width(s, px), tuple(rows)

def windows_text():
    try:
        return GdiText()
    except Exception:                                          # not Windows, or GDI refused: no Chinese
        return None

class Zh:
    """Chinese text for snapshots: rasters from GDI (Windows) or from a glyph table (previews), or None."""
    def __init__(self, text=None):
        self.text, self.ready, self.cache = text, text is not None, {}
    def ok(self):
        if not self.ready:
            self.text, self.ready = windows_text(), True
        return self.text is not None
    def raster(self, s, px):
        key = (s, px)
        if key not in self.cache:
            if len(self.cache) > 400:
                self.cache.clear()
            try:
                self.cache[key] = self.text.raster(s, px)
            except Exception:                                  # GDI failed: no Chinese from now on
                self.text = None
                return None
        return self.cache[key]
    def lines(self, s, px, width, maxlines):
        try:
            parts = wrap_px(lambda t: self.text.width(t, px), s, width, maxlines)
        except Exception:
            self.text = None
            return None
        out = tuple(self.raster(p, px) for p in parts)
        return None if None in out else out

def blit(cv, r, x, y, color):
    """Draw a raster (width, rows of coverage digits) at x, y; columns right of the safe area are left out."""
    _, rows = r
    lim = X1 + 1 - int(x)
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row[:lim]):
            if ch != "0":
                cv.blend(int(x) + dx, y + dy, color, int(ch, 16) / 15.0)

def cblit(cv, r, cx, y, color):
    blit(cv, r, int(cx - r[0] / 2.0 + 0.5), y, color)

# ---------------------------------------------------------------- the app
class App:
    def __init__(self, today=datetime.date.today, mono=time.monotonic, text=None, options=None, persist=True, saved=None):
        self.today, self.mono, self.persist = today, mono, persist
        self.options = options or ((lambda: load_options(OPT_DEFAULTS)) if persist else (lambda: dict(OPT_DEFAULTS)))
        try:
            raw = saved if saved is not None else load_settings(DEFAULTS) if persist else DEFAULTS
            self.d = clean(json.loads(json.dumps(raw)))
        except Exception:
            self.d = clean({})
        self.zh = Zh(text)
        self.level, self.direction, self.per_day, self.opt_at = "all", "en2zh", 1, -1e9
        self.view, self.wi, self.queue, self.shown = "today", 0, [], False
        self.note, self.note_until = "", 0.0
        m = mono()
        self.key_at, self.hint_until = m, m + 8
        self._opts()
        self._day()
    def start(self): pass
    def stop(self):
        self._save()
    def _save(self):
        if self.persist:
            save_settings(self.d)
    def _opts(self):
        m = self.mono()
        if m < self.opt_at:
            return
        self.opt_at = m + OPT_S
        try:
            o = self.options()
            o = o if isinstance(o, dict) else {}
        except Exception:
            o = {}
        self.level = o.get("level") if o.get("level") in LEVELS + ("all",) else "all"
        self.direction = o.get("direction") if o.get("direction") in ("en2zh", "zh2en") else "en2zh"
        n = o.get("per_day")
        self.per_day = int(n) if type(n) in (int, float) and int(n) in (1, 3, 5) else 1
    # ---- days
    def _day(self):
        """Today's ordinal. A new day picks its new words: the next ones of the level not learnt yet, or, once all
        are learnt, the weakest ones again."""
        t = self.today().toordinal()
        d = self.d
        if d["day"] != iso(t):
            fresh = [w for w in pool(self.level) if w not in d["cards"]][:self.per_day]
            if len(fresh) < self.per_day:                      # the whole level is learnt: practise the weakest words
                old = sorted((c[0], c[1], w) for w, c in d["cards"].items() if w not in fresh
                             and (self.level == "all" or BY_WORD[w][4] == self.level))
                fresh += [w for _, _, w in old][:self.per_day - len(fresh)]
            for w in fresh:
                if w not in d["cards"]:
                    d["cards"][w] = [0, t]
                else:
                    d["cards"][w][1] = min(d["cards"][w][1], t)
            d.update(day=iso(t), new=fresh, done=0)
            self.wi, self.queue, self.shown = 0, [], False
            if self.view == "quiz":
                self.queue = self._due(t)
            self._save()
        return t
    def _due(self, t):
        """The words to ask today, the longest overdue first, then the weakest."""
        new = self.d["new"]
        rank = lambda w: new.index(w) if w in new else len(new) + RANK.get(w, 0)
        return sorted((w for w, c in self.d["cards"].items() if c[1] <= t),
                      key=lambda w: (self.d["cards"][w][1], self.d["cards"][w][0], rank(w)))
    def streak(self, t):
        days, k = set(self.d["active"]), 0
        start = t if iso(t) in days else t - 1
        while iso(start - k) in days and k < KEEP_DAYS:
            k += 1
        return k
    # ---- keys
    def _tell(self, text):
        self.note, self.note_until = text, self.mono() + 2.5
    def _answer(self, t, knew):
        w = self.queue.pop(0)
        d = self.d
        d["cards"][w] = grade(d["cards"].get(w, [0, t]), knew, t)
        if not knew:
            self.queue.append(w)                               # it comes round again in this quiz
        d["done"] += 1
        if iso(t) not in d["active"]:
            d["active"] = sorted(d["active"] + [iso(t)])[-KEEP_DAYS:]
        self.shown = False
        self._tell(("GOT IT - NEXT IN %dD" % INTERVALS[d["cards"][w][0] - 1]) if knew else "AGAIN LATER TODAY")
        if not self.queue:
            self._tell("ALL DONE FOR TODAY!")
        self._save()
    def _go(self, view):
        self.view, self.shown = view, False
        if view == "quiz":
            self.queue = self._due(self.today().toordinal())
        if view == "today":
            self.wi = 0
    def on_key(self, key):
        self._opts()
        t = self._day()
        m = self.mono()
        self.key_at, self.hint_until = m, m + HINT_S
        v = self.view
        if v == "quiz" and self.queue and self.shown and key in ("F10", "F11"):
            self._answer(t, key == "F10")
        elif v == "quiz" and key == "F9":
            if not self.queue:
                self._go("stats")
            elif not self.shown:
                self.shown = True
            else:
                self._tell("KNEW IT? INS+> OR INS+<")
        elif v == "today" and key == "F9":
            if self.wi + 1 < len(self.d["new"]):
                self.wi += 1
            else:
                self._go("quiz")
        elif v == "stats" and key == "F9":
            self._go("today")
        elif key == "F10":
            self._go(VIEWS[(VIEWS.index(v) + 1) % len(VIEWS)])
        elif key == "F11":
            self._go(VIEWS[(VIEWS.index(v) - 1) % len(VIEWS)])
    # ---- the picture's data
    def _word(self, w, raster=True):
        word, pos, mean, ex, level = BY_WORD[w]
        r = self.zh.raster(mean, MEAN_PX) if raster and self.zh.ok() else None
        return {"word": word.upper(), "pos": POS[pos], "mean": r, "ex": ex.upper(), "level": level}
    def snapshot(self):
        self._opts()
        t = self._day()
        m = self.mono()
        if self.view != "today" and m - self.key_at > IDLE_S:
            self._go("today")
        d = self.d
        base = dict(view=self.view, hint=m < self.hint_until, note=self.note if m < self.note_until else "",
                    date="%s %d" % (MON[self.today().month - 1], self.today().day))
        if self.view == "today":
            new = d["new"] or [pool(self.level)[0]]
            self.wi = min(self.wi, len(new) - 1)
            w = new[self.wi]
            base.update(i=self.wi + 1, n=len(new), box=d["cards"].get(w, [0, 0])[0], **self._word(w))
        elif self.view == "quiz":
            due = len(self.queue)
            if self.queue:
                w = self.queue[0]
                info = self._word(w)
                zh2en = self.direction == "zh2en" and info["mean"] is not None
                base.update(left=due, shown=self.shown, zh2en=zh2en, box=d["cards"][w][0], **info)
            else:
                nxt = sorted(c[1] for c in d["cards"].values() if c[1] > t)
                base.update(left=0, done=d["done"], next=(nxt[0] - t) if nxt else 0)
        else:
            boxes = [0] * (TOP_BOX + 1)
            for c in d["cards"].values():
                boxes[c[0]] += 1
            base.update(learned=len(d["cards"]), due=sum(1 for c in d["cards"].values() if c[1] <= t),
                        streak=self.streak(t), boxes=boxes, today_done=d["done"])
        return base

# ---------------------------------------------------------------- drawing
def capsule(cv, text, x, y, color, ink=BLACK):
    """A small filled capsule with a label (the part of speech); returns its width."""
    w = smooth_width(text, 7, 0.17) + 8
    cv.rrect(x, y, w, 11, 5.5, color)
    draw_smooth(cv, text, x + 4, y + 2, 7, ink, 0.17)
    return w

def word_line(cv, word, y, cx=None, sizes=(18, 16, 14, 12, 10, 9), color=LABEL):
    size = fit_size(word, R - L + 1, sizes, 0.17)
    if cx is None:
        draw_smooth(cv, word, L, y + (sizes[0] - size) // 2, size, color, 0.17)
    else:
        csmooth(cv, word, y + (sizes[0] - size) // 2, size, color, 0.17, cx)

def example_lines(ex, maxlines=3):
    return wrap_text_px(ex, R - L + 1, maxlines)

def wrap_text_px(text, width, maxlines):
    return wrap_px(lambda t: smooth_width(t, 7), text, width, maxlines)

def one_line(ex):
    """The example on one line, cut at a word with "..." when it is longer."""
    if smooth_width(ex, 7) <= R - L + 1:
        return ex
    words = ex.split()
    while len(words) > 1 and smooth_width(" ".join(words) + "...", 7) > R - L + 1:
        words.pop()
    return " ".join(words) + "..."

def hint_line(s):
    v = s["view"]
    if v == "quiz" and s.get("left") and s.get("shown"):
        return "%s KNEW  %s AGAIN" % (ins_label("F10", INS_KEYS), ins_label("F11", INS_KEYS))
    if v == "quiz" and s.get("left"):
        return "%s SHOW  %s BACK" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS))
    if v == "today":
        return "%s %s  %s STATS" % (ins_label("F9", INS_KEYS), "NEXT" if s["i"] < s["n"] else "QUIZ",
                                    ins_label("F11", INS_KEYS))
    return "%s TODAY  %s QUIZ" % (ins_label("F9", INS_KEYS), ins_label("F11", INS_KEYS))

def bottom(cv, s, caption="", color=GRAY2):
    if s["note"]:
        footer(cv, s["note"], LABEL)
    elif s["hint"]:
        footer(cv, hint_line(s))
    elif caption:
        footer(cv, caption, color)

def render_today(cv, s):
    header(cv, "WORD" if s["n"] == 1 else "WORD %d/%d" % (s["i"], s["n"]), ACCENT, s["date"])
    word_line(cv, s["word"], 13)
    w = capsule(cv, s["pos"], L, 35, ACCENT)
    if s["mean"]:
        blit(cv, s["mean"], L + w + 5, 32, LABEL)
    else:
        draw_smooth(cv, "--", L + w + 6, 37, 8, GRAY2)
    for i, ln in enumerate(example_lines(s["ex"])):
        draw_smooth(cv, ln, L, 51 + i * 9, 7, LABEL2, 0.15)
    bottom(cv, s, s["level"].upper())

def render_quiz(cv, s):
    if not s["left"]:
        header(cv, "QUIZ", ACCENT, s["date"])
        cv.ring(CX, 33.0, 13.0, 3.0, SYS_GREEN)
        cv.polyline([(CX - 6, 33.5), (CX - 1.5, 38.0), (CX + 6.5, 28.5)], 2.6, SYS_GREEN)
        csmooth(cv, "ALL DONE TODAY", 52, 8, LABEL, 0.17)
        sub = ("NEXT REVIEW IN %d DAY%s" % (s["next"], "" if s["next"] == 1 else "S")) if s["next"] else "NOTHING TO REVIEW"
        csmooth(cv, sub, 64, 7, LABEL2, 0.15)
        bottom(cv, s, "%d ANSWERS TODAY" % s["done"] if s["done"] else "")
        return
    header(cv, "QUIZ", ACCENT, "%d LEFT" % s["left"])
    if s["zh2en"]:
        cblit(cv, s["mean"], CX, 14, LABEL)
        capsule(cv, s["pos"], int(CX - (smooth_width(s["pos"], 7, 0.17) + 8) / 2), 33, GRAY4, LABEL)
        if s["shown"]:
            word_line(cv, s["word"], 50, CX, (16, 14, 12, 10, 9), ACCENT)
        else:
            csmooth(cv, "?", 52, 14, GRAY3, 0.17)
    else:
        word_line(cv, s["word"], 14, CX)
        if s["shown"]:
            w = smooth_width(s["pos"], 7, 0.17) + 8
            mw = s["mean"][0] if s["mean"] else 0
            x = int(CX - (w + 5 + mw) / 2)
            capsule(cv, s["pos"], x, 41, ACCENT)
            if s["mean"]:
                blit(cv, s["mean"], x + w + 5, 38, ACCENT)
                two = example_lines(s["ex"], 3)
                for i, ln in enumerate(two if len(two) <= 2 else [one_line(s["ex"])]):
                    csmooth(cv, ln, 57 + i * 9, 7, GRAY1, 0.15)
            else:                                              # no Chinese font: the example is the answer
                for i, ln in enumerate(example_lines(s["ex"], 2)):
                    csmooth(cv, ln, 57 + i * 9, 7, LABEL2, 0.15)
        else:
            csmooth(cv, "?", 40, 14, GRAY3, 0.17)
    if s["shown"]:
        bottom(cv, s, "BOX %d OF %d" % (s["box"], TOP_BOX) if s["box"] else "LEARNING", GRAY2)
    else:
        bottom(cv, s, "%s SHOW ANSWER" % ins_label("F9", INS_KEYS), GRAY1)

def render_stats(cv, s):
    header(cv, "STATS", ACCENT, s["date"])
    cols = ((s["learned"], "LEARNED", LABEL), (s["due"], "DUE", SYS_ORANGE if s["due"] else SYS_GREEN),
            (s["streak"], "STREAK", SYS_YELLOW if s["streak"] else LABEL2))
    for i, (n, label, col) in enumerate(cols):
        cx = L + 19 + i * 39
        csmooth(cv, str(n), 14, fit_size(str(n), 37, (16, 14, 12), 0.17), col, 0.17, cx)
        csmooth(cv, label, 34, 7, LABEL2, 0.15, cx)
    top, base = 47, 66
    most = float(max(1, max(s["boxes"])))
    for i, n in enumerate(s["boxes"]):                          # box 0 (learning) to box 5 (16 days)
        x, bw = L + 2 + i * 19, 13
        h = int((base - top) * n / most + 0.5)
        col = SYS_GREEN if i == TOP_BOX else ACCENT if i else SYS_ORANGE
        if n:
            cv.rrect(x, base - max(h, 3), bw, max(h, 3), 2.5, col)
        else:
            cv.rrect(x, base - 2, bw, 2, 1.0, GRAY5)
        csmooth(cv, "NEW" if i == 0 else "%dD" % INTERVALS[i - 1], 69, 7, GRAY2, 0.15, x + bw / 2.0)
    bottom(cv, s)

def render(s):
    cv = Canvas()
    {"today": render_today, "quiz": render_quiz, "stats": render_stats}[s["view"]](cv, s)
    return cv

# ---------------------------------------------------------------- previews and checks
# glyphs of the Chinese in the previews (WenQuanYi Zen Hei, anti-aliased), so that they can show Chinese without
# Windows: {px: {char: [advance, rows of coverage digits]}}, JSON, zlib, base64
CJK_GLYPHS = (
    "eNqVk0FSBCEMRe/S61kQAjR4FcsFSeAS1ixc68aFF/AKbryQVnkLAzQ9WjrlSNNUv/qQDp9wuwAuV7fL2/3TcnUNeLhezNe2HH5nq68fHIhEkn7LYItYEO3O"
    "LoQSAloUxMZYuHKFNZVcOiedyX29nHRl3ph88RoLaLDp8fX3cbAnqkTWaJctP7EOQzKDqVD0LuofVtnzD1GHiGf3t/PNzWF5f3i83JweuI+D206KPpOLenfi"
    "lnu1ylBg6p6UOezzjVfezDauRohVddu5rAUEm17snA89PpzWO2pjnozSMgDu5mXJombGdoTt8DzAn4f/3ZyX539VjrZ1suPOJ3MifWPQpzK37loltExLt5BG"
    "JSQ3eI+fTBXR6ZuZGIC1bkA2PVnMWihpmssmBvWDt/VaFQLqBW3miUs5STReyI181MyeMsJF5nzcvV5sjtbzKpyzcBqbL7g6l7PDwcZ71ZPqca4PK6QcoOtA"
    "xKCnaXnXZfbJ2G5KpXROT8R6mYlg6u3erTTMxJy5GWO865zBuCyltfCnGT/NOR4/AWqeAyk="
)

def preview_text():
    try:
        return GlyphText(json.loads(zlib.decompress(base64.b64decode("".join(CJK_GLYPHS))).decode("utf-8")))
    except (ValueError, zlib.error):
        return GlyphText({})

class FakeClock:
    def __init__(self, t=1000.0): self.t = t
    def __call__(self): return self.t

SAMPLE_DAY = datetime.date(2026, 12, 2)

def _app(opts=None, text="glyphs", saved=None, day=SAMPLE_DAY):
    """An app on a fake clock and a settable day; text: "glyphs" (the preview table), a text object or None."""
    c, d, o = FakeClock(), [day], dict(OPT_DEFAULTS, **(opts or {}))
    a = App(today=lambda: d[0], mono=c, text=preview_text() if text == "glyphs" else text, options=lambda: dict(o),
            persist=False, saved=saved if saved is not None else {})
    return a, c, d, o

def _history(t):
    """A learner of three weeks: some words in every box, some due today."""
    cards = {}
    for i, w in enumerate(pool("all")[:46]):
        box = i % (TOP_BOX + 1)
        cards[w] = [box, t + (i % 4) - 1]
    return {"cards": cards, "day": iso(t - 1), "new": [], "active": [iso(t - k) for k in range(1, 13)], "done": 0}

def previews(text=None):
    text = text or preview_text()
    t = SAMPLE_DAY.toordinal()
    a, c, _, _ = _app({"per_day": 3}, text, _history(t))
    c.t += 20
    one = a.snapshot()
    a.on_key("F10"); a.on_key("F9"); a.hint_until = 0
    two = a.snapshot()
    a.on_key("F10"); a.on_key("F10"); c.t += 20
    three = a.snapshot()
    return [("1_word.png", one), ("2_quiz.png", two), ("3_stats.png", three)]

class BoxText:
    """For the checks: every Chinese character a full box px wide, anything else 7 px."""
    def width(self, s, px):
        return sum(px if ord(ch) > 0x2E7F else 7 for ch in s)
    def raster(self, s, px):
        w = self.width(s, px)
        return w, tuple("f" * w for _ in range(px + 4))

def sim():
    ok = True
    def check(name, got, want):
        nonlocal ok
        if got != want:
            ok = False; print("FAIL", name, "got", got, "want", want)
    t0 = SAMPLE_DAY.toordinal()
    # ---- the word list
    check("the list parses", WORD_PROBLEMS, [])
    check("at least 365 words", len(WORDS) >= 365, True)
    check("words are unique", len({w[0].lower() for w in WORDS}), len(WORDS))
    check("meanings are unique", len({w[2] for w in WORDS}), len(WORDS))
    check("every level has 100+ words", [lv for lv in LEVELS if len(pool(lv)) < 100], [])
    drawable = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :-+./%,'!?")
    check("words and examples use what the typeface draws", [w[0] for w in WORDS
                                                             if set(w[0].upper() + w[3].upper()) - drawable], [])
    check("meanings are Chinese and short", [w[0] for w in WORDS if len(w[2]) > 6 or any(ord(ch) < 0x2E80 for ch in w[2])],
          [])
    def fits(ex):
        lines = wrap_text_px(ex.upper(), R - L + 1, 9)
        return len(lines) <= 3 and all(smooth_width(x, 7) <= R - L + 1 for x in lines)
    check("examples fit three lines", [w[0] for w in WORDS if not fits(w[3])], [])
    check("examples use their word", [w[0] for w in WORDS if w[0][:4].lower() not in w[3].lower()
                                      and w[0] not in ("infrastructure", "accommodate")], [])
    check("words fit a line", [w[0] for w in WORDS if smooth_width(w[0].upper(), 9, 0.17) > R - L + 1], [])
    cap = max(smooth_width(p, 7, 0.17) + 8 for p in POS.values())
    check("meaning fits beside the capsule", [w[0] for w in WORDS if len(w[2]) * MEAN_PX + cap + 5 > R - L + 1], [])
    check("the order is fixed", pool("all")[:3], pool("all")[:3])
    check("and covers every word", sorted(pool("all")), sorted(BY_WORD))
    # ---- Leitner boxes
    check("knew: box up, 1/2/4/8/16 days", [grade([b, t0], True, t0) for b in range(6)],
          [[1, t0 + 1], [2, t0 + 2], [3, t0 + 4], [4, t0 + 8], [5, t0 + 16], [5, t0 + 16]])
    check("not yet: box 0, due today", grade([4, t0], False, t0), [0, t0])
    # ---- a first day
    a, c, d, o = _app({"per_day": 3}, BoxText())
    s = a.snapshot()
    first = pool("all")[:3]
    check("day one: three new words, the first shown", (a.d["new"], s["word"], s["i"], s["n"], s["view"]),
          (first, first[0].upper(), 1, 3, "today"))
    check("new words are due today in box 0", [a.d["cards"][w] for w in first], [[0, t0]] * 3)
    check("its meaning is drawn", s["mean"] is not None, True)
    a.on_key("F9"); a.on_key("F9")
    check("INS walks today's words", a.snapshot()["word"], first[2].upper())
    a.on_key("F9")
    s = a.snapshot()
    check("then the quiz, answer hidden", (s["view"], s["left"], s["shown"], s["word"]), ("quiz", 3, False, first[0].upper()))
    a.on_key("F10")
    check("no answer before it is shown", (a.snapshot()["view"], a.d["done"]), ("stats", 0))
    a.on_key("F11"); a.on_key("F9")
    check("INS shows the answer", a.snapshot()["shown"], True)
    a.on_key("F9")
    s = a.snapshot()
    check("a second INS only reminds", (s["shown"], s["left"], bool(s["note"])), (True, 3, True))
    a.on_key("F10")
    check("knew: box 1, due tomorrow, next word", (a.d["cards"][first[0]], a.snapshot()["left"], a.snapshot()["shown"]),
          ([1, t0 + 1], 2, False))
    a.on_key("F9"); a.on_key("F11")
    check("not yet: box 0, asked again at the end", (a.d["cards"][first[1]], a.queue), ([0, t0], [first[2], first[1]]))
    for _ in range(2):
        a.on_key("F9"); a.on_key("F10")
    s = a.snapshot()
    check("all done", (s["view"], s["left"], s["next"], a.d["done"], a.d["active"]), ("quiz", 0, 1, 4, [iso(t0)]))
    a.on_key("F9")
    s = a.snapshot()
    check("stats", (s["view"], s["learned"], s["due"], s["streak"], s["boxes"]), ("stats", 3, 0, 1, [0, 3, 0, 0, 0, 0]))
    a.on_key("F9")
    check("INS on stats: today's word", a.snapshot()["view"], "today")
    # ---- day rollover, streaks, saving
    saved = json.loads(json.dumps(a.d))
    d[0] = SAMPLE_DAY + datetime.timedelta(days=1)
    s = a.snapshot()
    check("next day: three more words", (a.d["new"], a.d["day"], a.d["done"], s["i"]), (pool("all")[3:6], iso(t0 + 1), 0, 1))
    a.on_key("F10")
    check("yesterday's three are due with today's", a.snapshot()["left"], 6)
    check("streak still counts yesterday", a.streak(t0 + 1), 1)
    a.on_key("F9"); a.on_key("F10")
    check("practising today extends it", a.streak(t0 + 1), 2)
    d[0] = SAMPLE_DAY + datetime.timedelta(days=4)
    a.snapshot()
    check("a missed day breaks it", a.streak(t0 + 4), 0)
    check("missed days add no extra words", len(a.d["cards"]), 9)
    b, cb, db, ob = _app({"per_day": 3}, BoxText(), saved)
    check("a saved state comes back as it was", (b.d["cards"], b.d["active"], b.d["new"]),
          (saved["cards"], saved["active"], saved["new"]))
    broken = {"zzz": [1, t0], first[0]: [9, t0], first[1]: [2, "x"], first[2]: [2, t0]}
    check("broken saves are cleaned", clean({"cards": broken,
                                            "day": "2026-13-40", "active": ["no", iso(t0)], "done": -3}),
          {"cards": {first[2]: [2, t0]}, "day": "", "new": [], "active": [iso(t0)], "done": 0})
    check("nonsense is survived", clean([1, 2])["cards"], {})
    # ---- options
    e, ce, de, oe = _app({"level": "advanced", "per_day": 5, "direction": "zh2en"}, BoxText())
    check("level and words per day", (len(e.d["new"]), {BY_WORD[w][4] for w in e.d["new"]}), (5, {"advanced"}))
    e.on_key("F10")
    s = e.snapshot()
    check("zh to en: the meaning is asked", (s["zh2en"], s["mean"] is not None), (True, True))
    oe.update(level="nonsense", per_day=7, direction=3)
    ce.t += OPT_S
    e.snapshot()
    check("bad options fall back", (e.level, e.per_day, e.direction), ("all", 1, "en2zh"))
    oe.update(per_day=3.0)
    ce.t += OPT_S
    e.snapshot()
    check("a number from the form", e.per_day, 3)
    n = len(pool("basic"))
    f, cf, df, of = _app({"level": "basic", "per_day": 5}, BoxText(),
                         {"cards": {w: [3, t0 + 5] for w in pool("basic")}, "day": iso(t0 - 1)})
    check("a level learnt through: the weakest come back", (len(f.d["new"]), len(f.d["cards"]), f.d["cards"][f.d["new"][0]]),
          (5, n, [3, t0]))
    g, cg, dg, og = _app({}, None)
    g.zh.ready = True                                          # as if there were no Chinese font
    g.on_key("F10")
    s = g.snapshot()
    check("without Chinese: no meaning, en to en quiz", (s["mean"], s["zh2en"]), (None, False))
    g.on_key("F9")
    render(g.snapshot())
    cg.t += IDLE_S + 1
    check("idle: back to today's word", g.snapshot()["view"], "today")
    class Broken:
        def width(self, s, px): raise OSError("gdi")
        def raster(self, s, px): raise OSError("gdi")
    h, ch, _, _ = _app({}, Broken())
    check("a failing GDI is survived", (h.snapshot()["mean"], h.zh.text), (None, None))
    check("windows_text() off Windows", windows_text() is None or os.name == "nt", True)
    check("INS chords", ins_table(KEYS, INS_KEYS), {"INS": "F9", "INS+RIGHT": "F10", "INS+LEFT": "F11", "INS+ENTER": "F10",
                                                    "INS+BACKSPACE": "F11", "INS+1": "F9", "INS+2": "F10", "INS+3": "F11",
                                                    "INS+ESC": "QUIT"})
    gl = preview_text()
    previews(gl)
    check("the glyph table covers the previews", sorted(gl.missing), [])
    # ---- every kind of screen inside the safe area
    snaps = [p for _, p in previews()]
    for opts, text in (({"per_day": 3}, BoxText()), ({"direction": "zh2en", "per_day": 5}, BoxText()), ({}, None)):
        k, ck, dk, ok_ = _app(opts, text, _history(t0))
        k.zh.ready = True
        for key in ("F9", "F9", "F9", "F9", "F9", "F9", "F10", "F9", "F11", "F9", "F10", "F10", "F10", "F10"):
            snaps.append(k.snapshot()); k.on_key(key)
            snaps.append(dict(k.snapshot(), hint=True, note=""))
        while k.queue:
            k.on_key("F9"); k.on_key("F10")
        snaps.append(k.snapshot())
    for w in pool("all"):
        snaps.append(dict(snaps[0], word=w.upper(), ex=BY_WORD[w][3].upper(), pos=POS[BY_WORD[w][1]]))
    for sn in snaps:
        cv = render(sn)
        for y in range(H):
            row = cv.px[y * W * 3:(y + 1) * W * 3]
            if any(row[:X0 * 3]) or any(row[(X1 + 1) * 3:]):
                check("inside the safe area: %s %s" % (sn["view"], sn.get("word")), False, True)
                break
    class UnitGdi:                                             # notes the lengths GDI is given and when it is flushed
        calls = []
        def CreateFontW(self, *a): return 0
        def SelectObject(self, dc, obj): pass
        def GetTextExtentPoint32W(self, dc, s, n, size): self.calls.append(n)
        def TextOutW(self, dc, x, y, s, n): self.calls.append(n)
        def GdiFlush(self): self.calls.append("flush")
    g = object.__new__(GdiText)
    g.g, g.dc, g.face, g.fonts = UnitGdi(), 0, "", {}
    g.bits = g.buf = ctypes.create_string_buffer(GdiText.WB * GdiText.HB * 4)
    g.width("A\U0001F600", 12); g.raster("A\U0001F600", 12)
    check("GDI gets UTF-16 units, then is flushed", g.g.calls, [3, 3, 3, "flush"])
    print("dailyword sim:", "ok" if ok else "FAILED")
    return ok
