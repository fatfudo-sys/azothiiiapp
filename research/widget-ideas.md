# AZOTH II 小工具研究：100 個候選

這份清單回答一個問題：桌面和手機上最熱門、需求最高的小工具裡，哪些適合做成 AZOTH II 鍵盤螢幕的程式？
以全球通用為前提（英文介面、不綁地區），共 100 個候選，依「需求 × 可行性」排序。

## 裝置限制

- 螢幕 160×86，兩側各保留約 20 像素，實際可用 119×86。
- 每秒約 1.8 幀：動作類只能做回合制或步進式。
- 只有鍵盤按鍵，沒有觸控。
- 商店啟動程式時不能帶參數：所有設定都要在程式內用按鍵調整並存檔。
- 只用 Python 標準函式庫，不能要求使用者申請金鑰或登入。
- 內建字型只有大寫英文與數字；長文字放不下。

## 怎麼排序

- **需求**（高 3／中 2／低 1）：依下方的證據判斷。
- **可行性**（易 3／中 2／難 1）：在上述限制下能不能做、好不好做。
- 分數 = 需求 × 可行性；同分時需求高的在前，再來是證據較強的在前。
- **證據等級**：A = 有實測的排名、問卷或銷量；B = 廠商或開發者自述，或多個平台都內建；C = 只有編輯推薦或我自己的判斷。

## 證據有多可靠

先說清楚：**有硬數字的來源很少**。這次調查時多數網站無法直接開啟，下面的數字都是來自搜尋結果的摘要，不是我逐頁核對過的原文。

- 真正量過的只有：Tidbyt 的 App 安裝排名（約四年前的資料，前 7 名可信，之後的名次不確定）、兩三份使用者問卷（多半是 2015 年）、幾個銷量與下載數字。
- 等級 B 的數字是廠商或開發者自己說的。
- 等級 C 沒有數字，佔了清單的一半以上。
- **沒有查到 AZOTH II 原生已內建哪些畫面。** 只查到前幾代（Azoth、Azoth Extreme）有時鐘日期、電量、CPU/GPU 溫度、每秒按鍵數、GIF、音訊視覺化。和原生功能重複的項目，實際價值可能比排名低。

## 各分類的需求強度

| 分類 | 數量 | 需求 | 依據 |
|---|---|---|---|
| 時間與日曆 | 12 | 高 | 時鐘與日期在每一份排名和問卷都是前三 |
| 天氣與環境 | 9 | 高 | 單一最多人要的小工具：Tidbyt 第 1、Android 投票 46%、Apple Watch 78% |
| 電腦狀態 | 12 | 高（PC 使用者） | 相關開源專案星數最高，AIDA64、SteelSeries、iCUE 都內建 |
| 媒體與音訊 | 7 | 高 | 音樂是前三大小工具，但在 Windows 上需要標準函式庫做不到的介面 |
| 金融 | 8 | 中高 | 股票 Tidbyt 第 3、加密貨幣第 7 |
| 專注與效率 | 12 | 中 | Forest 4,800 萬下載，但多數項目沒有數字 |
| 益智小遊戲 | 12 | 每日謎題高，其餘中 | 猜字類一年數十億局；其他只有編輯推薦 |
| 寵物與氛圍 | 5 | 高（商店已有 2 個） | Tamagotchi 出貨 1 億台 |
| 創作者／開發者 | 7 | 中（小眾） | 自製品很多，但大多需要金鑰 |
| 通知與通訊 | 5 | 需求高但做不了 | 98% 的手錶使用者最重視通知，但都需要登入或 WinRT |
| 運動賽事 | 5 | 中（美國較高） | 棒球是 Tidbyt 第 4，但沒有穩定的免金鑰來源 |
| 太空與知識 | 6 | 中低 | 新聞約 Tidbyt 第 8，其餘只有編輯推薦 |

## 100 個候選（依排名）

狀態：**已上架** = 第一輪的 10 個獨立程式；**已上架（輪播頁）** = 做成輪播看板裡的一頁；**已上架（獨立程式）** = 第二輪的獨立程式；**未做** = 需要金鑰、登入、驅動程式或 Windows 專屬介面，標準函式庫做不到或無法通用。

| # | 名稱 | 分類 | 螢幕上顯示 | 需求依據 | 證據 | 需要 | 需求 | 可行性 | 可行性說明 | 狀態 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | World Clock | 時間與日曆 | 大時鐘、日期、另外 2 個城市的時間 | 時鐘是 Tidbyt 安裝第 2 名 [T]；Apple Watch 使用者 81% 用日期 [iM]；時鐘是手機前三大小工具 [DL] | A | 離線 | 高 | 易 | 內建城市與日光節約規則即可 | **已上架** |
| 2 | Calendar | 時間與日曆 | 月曆、今天、週數、今年進度 | 行事曆在 2010 手機桌面投票排第 3（14%）[WP]；Fantastical 是 Apple Watch 第 3 名 App [W] | A | 離線 | 高 | 易 | 純計算 | **已上架** |
| 3 | Weather Now | 天氣與環境 | 目前溫度與圖示、體感、未來數小時、降雨機率 | Tidbyt 安裝第 1 名 [T]；Android 讀者投票 46% 最不能沒有 [AA]；Apple Watch 使用者 78% [iM]；Elgato 前五 [EL] | A | 網路（Open-Meteo，免金鑰） | 高 | 易 | 現有 weather 已驗證同一 API | **已上架** |
| 4 | Crypto Ticker | 金融 | 價格、24 小時漲跌、走勢線 | 加密貨幣是 Tidbyt 第 7 名 [T]；ESP32 桌面行情機是常見自製品 | A | 網路（免金鑰行情 API） | 高 | 易 | 公開 API 已實測可用 | **已上架** |
| 5 | Market Watch | 金融 | 全球股票／指數的價格、漲跌、走勢線 | 股票是 Tidbyt 第 3 名 [T] | A | 網路（Yahoo 圖表端點，免金鑰） | 高 | 易 | 現有 stock 已用同一端點 | **已上架** |
| 6 | Word Lock | 益智小遊戲 | 原創猜字遊戲：6 次內猜出 5 個字母的單字，每日一題 | 每日猜字類遊戲 2025 年在紐約時報就有 42 億局 [NY] | A | 離線 | 高 | 易 | 回合制，鍵盤打字最自然 | **已上架** |
| 7 | Rain Radar Lite | 天氣與環境 | 未來兩小時每 15 分鐘的降雨長條 | Dark Sky（一小時降雨）是 Apple Watch 第 1 名 App [W]；AWTRIX 有降雨藍圖 [AW] | A | 網路（Open-Meteo） | 高 | 中 | 15 分鐘資料只在部分地區有 | **已上架（輪播頁）** |
| 8 | PC Monitor | 電腦狀態 | CPU、記憶體、磁碟、開機時間、電池 | LibreHardwareMonitor 約 9,500 顆星 [GH]；Turing Smart Screen 約 2,400 顆星 [GH]；AIDA64、SteelSeries、iCUE 都內建 | A | 電腦（Windows 系統呼叫） | 高 | 中 | ctypes 可做，但我無法實機測試 | **已上架** |
| 9 | Dashboard | 時間與日曆 | 自動輪播：時間、天氣、CPU／記憶體、一檔行情 | AWTRIX、Tidbyt 這類像素螢幕的核心設計就是輪播多個 App [AW]；時間、天氣、行情是 Tidbyt 前三名 [T] | B | 網路＋電腦 | 高 | 中 | 商店一次只能執行一個程式，所以合併成一個很有價值；要等各單項做好再組合 | **已上架（獨立程式）** |
| 10 | Desk Plant | 寵物與氛圍 | 每天長一點的盆栽，要記得澆水 | Tamagotchi 累計出貨 1 億台 [BN]；寵物小工具是 App Store 現有類型（WidgetPet 自述 200 萬下載） | A | 離線 | 中 | 易 | 和現有 cat 同一套存檔做法 | **已上架（輪播頁）** |
| 11 | Countdown | 時間與日曆 | 距離指定日期還有幾天幾小時 | Tidbyt「Time Until」約第 12 名（名次不確定）[T]；AWTRIX 有倒數藍圖 [AW] | B | 離線 | 中 | 易 | 用按鍵設定日期 | **已上架** |
| 12 | Timer | 時間與日曆 | 碼錶、倒數計時，時間到會嗶 | Corsair iCUE 內建 Chronograph [IC]；Pebble 最受好評的工具之一是 Timer（編輯推薦） | B | 離線 | 中 | 易 | 與現有番茄鐘同一套做法 | **已上架** |
| 13 | Clock Faces | 時間與日曆 | 多種錶面：翻頁鐘、二進位、類比 | Divoom 宣稱有上千種時鐘錶面 [DV]；Pebble 錶面 TimeStyle 18 萬次安裝（開發者自述）[TS] | B | 離線 | 中 | 易 | 只是不同畫法 | **已上架（輪播頁）** |
| 14 | Air Quality | 天氣與環境 | AQI、PM2.5、顏色等級 | iCUE、Elgato 都內建 [IC][EL] | B | 網路（Open-Meteo 空氣品質，免金鑰） | 中 | 易 | 同一家 API | **已上架（輪播頁）** |
| 15 | Habit Tracker | 專注與效率 | 今天的打卡格與連續天數 | Habitify 宣稱 300 萬使用者（開發者自述）[HB] | B | 離線 | 中 | 易 | 按鍵切換、存檔 | **已上架（輪播頁）** |
| 16 | Snake | 益智小遊戲 | 一步一步走的貪食蛇 | Pebble 上的小型動作遊戲曾進荷蘭前 10 [PB] | B | 離線 | 中 | 易 | 步進速度剛好等於螢幕更新率 | **已上架（獨立程式）** |
| 17 | LCD Catch | 益智小遊戲 | 固定位置圖案的掌上機風格接物遊戲 | Game & Watch 全系列約 4,340 萬台（未向任天堂查證）[GW] | B | 離線 | 中 | 易 | 原本就是低更新率的玩法 | **已上架（獨立程式）** |
| 18 | Idle Miner | 益智小遊戲 | 放著會自己累積的放置遊戲 | Pixel Miner 被稱為 Pebble Time 2 最受歡迎的 App 之一 [PM] | B | 離線 | 中 | 易 | 不需要即時反應 | **已上架（獨立程式）** |
| 19 | World News | 太空與知識 | 英文新聞標題輪播 | 新聞約 Tidbyt 第 8 名 [T]；微軟小工具主打 [MS] | B | 網路（RSS） | 中 | 易 | 現有 news 改來源即可 | **已上架（輪播頁）** |
| 20 | Temperature Graph | 天氣與環境 | 未來 24 小時氣溫曲線 | 和 Weather Now 同一需求，沒有獨立數字 | C | 網路（Open-Meteo） | 中 | 易 | 畫一條折線 | **已上架（輪播頁）** |
| 21 | FX Rates | 金融 | 一個基準貨幣對多個貨幣的匯率 | 只有編輯推薦與各地匯率 App | C | 網路（免金鑰匯率 API） | 中 | 易 | 單一 JSON | **已上架** |
| 22 | Mines | 益智小遊戲 | 踩地雷式的推理格子 | 只有編輯推薦 | C | 離線 | 中 | 易 | 回合制 | **已上架（獨立程式）** |
| 23 | Merge Tiles | 益智小遊戲 | 方向鍵合併數字方塊 | 只有編輯推薦 | C | 離線 | 中 | 易 | 回合制 | **已上架（獨立程式）** |
| 24 | Focus Tree | 專注與效率 | 專心時樹會長大，分心就枯萎 | Forest 在 Google Play 約 4,800 萬次下載 [FO] | A | 電腦 | 中 | 中 | 要判斷是否分心 | **已上架（輪播頁）** |
| 25 | Pixel Slideshow | 寵物與氛圍 | 輪播資料夾裡的像素圖 | 相片是 Tidbyt 第 5 名 [T]；Divoom 主打像素畫廊 [DV] | A | 離線 | 中 | 中 | 要自己解 PNG；160×86 只適合像素圖 | **已上架（輪播頁）** |
| 26 | Live Scores | 運動賽事 | 支持球隊的即時比分 | 棒球是 Tidbyt 第 4 名，美式足球約第 10、籃球約第 15 [T] | A | 網路（非官方公開端點） | 中 | 中 | 來源不穩定，球隊要用按鍵選 | **已上架（輪播頁）** |
| 27 | Sun Times | 時間與日曆 | 今天的日出、日落、白晝長度 | Tidbyt 排名文開頭點名 Sunrise Sunset（名次未確認）[T] | B | 網路（IP 定位）或離線計算 | 中 | 中 | 要算太陽位置並知道所在地 | **已上架（輪播頁）** |
| 28 | Media Remote | 媒體與音訊 | 用按鍵送出播放／暫停／上下一首 | Elgato 前五的 Spotify 外掛功能 [EL] | B | 電腦 | 中 | 中 | 送出媒體鍵即可，但沒有回饋資訊 | **已上架（輪播頁）** |
| 29 | To-Do | 專注與效率 | 前三件待辦，打勾完成 | AWTRIX 有待辦藍圖 [AW]；Todoist 在 macOS 推薦清單 | B | 離線 | 中 | 中 | 要在小螢幕輸入文字 | **已上架（獨立程式）** |
| 30 | On Air | 通知與通訊 | 偵測到會議軟體時顯示 ON AIR | Zoom 是 Elgato 前五 [EL] | B | 電腦 | 中 | 中 | 只能用行程名稱粗略判斷 | **已上架（輪播頁）** |
| 31 | Net Speed | 電腦狀態 | 目前上傳／下載速度與今日用量 | ESP32 桌面小螢幕常見，沒有數字 | C | 電腦 | 中 | 中 | 要讀網路卡計數器 | **已上架（輪播頁）** |
| 32 | Ping | 電腦狀態 | 到指定伺服器的延遲與掉包 | 只有編輯推薦 | C | 網路 | 中 | 中 | 要呼叫系統 ping 並解析 | **已上架（輪播頁）** |
| 33 | Break Reminder | 專注與效率 | 連續使用多久、該休息了 | 只有編輯推薦 | C | 電腦 | 中 | 中 | 要讀最後一次輸入時間 | **已上架（輪播頁）** |
| 34 | Screen Time | 專注與效率 | 今天各程式用了多久 | macOS 的 Screen Time 小工具在推薦清單 | C | 電腦 | 中 | 中 | 要持續偵測前景視窗 | **已上架（輪播頁）** |
| 35 | Sudoku | 益智小遊戲 | 9×9 數獨，每格 9 像素剛好放得下 | 只有編輯推薦 | C | 離線 | 中 | 中 | 要寫出題與檢查 | **已上架（獨立程式）** |
| 36 | Fans & Temps | 電腦狀態 | 風扇轉速、各感測器溫度 | LibreHardwareMonitor 約 9,500 顆星 [GH]；前幾代 Azoth 原生有 CPU/GPU 溫度 [AZ] | A | 電腦（需另裝感測器軟體） | 高 | 難 | 需要驅動層級的工具 | 未做：風扇轉速與溫度要靠硬體驅動程式 |
| 37 | Now Playing | 媒體與音訊 | 歌名、演出者、進度 | Spotify 是 Tidbyt 第 6 名 [T]、Garmin 下載破千萬 [5K]；音樂是手機前三大小工具 [DL]；Elgato 前五 [EL] | A | 電腦（Windows 媒體工作階段） | 高 | 難 | 需要 WinRT，標準函式庫很難做，且無法實機測試 | 未做：歌名需要 WinRT 媒體介面（媒體遙控頁可控制播放） |
| 38 | Unread Mail | 通知與通訊 | 未讀郵件數 | Apple Watch 使用者 98% 認為通知最重要 [iM] | A | 網路＋帳號密碼 | 高 | 難 | 需要保存帳密，不適合 | 未做：要登入郵件帳號 |
| 39 | Notification Mirror | 通知與通訊 | Windows 通知的來源與數量 | 同 Unread Mail [iM]；AWTRIX 通知功能 [AW] | A | 電腦（WinRT） | 高 | 難 | 需要 WinRT | 未做：要 WinRT 通知權限 |
| 40 | Next Event | 時間與日曆 | 下一個行程的標題與還有多久 | Tidbyt Google Calendar 約第 9 名 [T]；iCUE 有行事曆 [IC] | B | 網路＋登入或 ICS 網址 | 高 | 難 | 需要帳號授權，且無法用按鍵輸入網址 | 未做：要登入行事曆帳號 |
| 41 | GPU Monitor | 電腦狀態 | 顯示卡使用率、溫度、顯示記憶體 | Turing、AIDA64 的主要內容 [GH] | B | 電腦（需 nvidia-smi 等廠商工具） | 高 | 難 | 各家顯卡做法不同 | 未做：要顯示卡廠商的驅動介面 |
| 42 | Disk Space | 電腦狀態 | 每個磁碟的剩餘空間長條 | Turing 內建 [GH] | B | 電腦 | 低 | 易 | 標準函式庫就有 | **已上架（輪播頁）** |
| 43 | Battery | 電腦狀態 | 筆電電量與剩餘時間 | 前幾代 Azoth 原生已有電量 [AZ] | B | 電腦 | 低 | 易 | 單一系統呼叫（PC Monitor 已含） | **已上架（輪播頁）** |
| 44 | Uptime | 電腦狀態 | 開機多久、今天用了多久 | AIDA64 預設範本內建 [AI] | B | 電腦 | 低 | 易 | 單一系統呼叫（PC Monitor 已含） | **已上架（輪播頁）** |
| 45 | Typing Stats | 專注與效率 | 今天的按鍵數、每分鐘字數、最高速度 | 前幾代 Azoth 原生有每秒按鍵數 [AZ] | B | 電腦 | 低 | 易 | 現有 keys 已有 hook | **已上架（輪播頁）** |
| 46 | Message Board | 專注與效率 | 顯示一個文字檔的內容 | AWTRIX 自訂文字 [AW]；前幾代 Azoth 原生有自訂文字 [AZ] | B | 離線 | 低 | 易 | 讀檔顯示 | **已上架（輪播頁）** |
| 47 | Fish Tank | 寵物與氛圍 | 慢慢游的魚缸 | 同上 | B | 離線 | 低 | 易 | 低更新率也可接受 | **已上架（輪播頁）** |
| 48 | Dice & Coin | 寵物與氛圍 | 擲骰、丟硬幣、隨機抽選 | iCUE 內建 Decision Coin [IC] | B | 離線 | 低 | 易 | 最簡單的程式之一 | **已上架（輪播頁）** |
| 49 | Steam Players | 創作者／開發者 | 指定遊戲目前的同時在線人數 | Steam 約 Tidbyt 第 95–105 名 [T] | B | 網路（免金鑰） | 低 | 易 | 內建熱門遊戲清單即可 | **已上架（輪播頁）** |
| 50 | ISS Tracker | 太空與知識 | 國際太空站目前在哪個國家上空、太空中有幾人 | ISS 約 Tidbyt 第 95–105 名、JWST 約第 16 名 [T] | B | 網路（免金鑰） | 低 | 易 | 單一 JSON | **已上架（輪播頁）** |
| 51 | Moon Phase | 時間與日曆 | 月相圖示、照明百分比、下次滿月 | 常見的手錶 complication，沒有數字 | C | 離線 | 低 | 易 | 純計算 | **已上架（輪播頁）** |
| 52 | Word Clock | 時間與日曆 | 用英文單字顯示時間（TEN PAST FOUR） | Tidbyt 社群 README 的示範 App [TC] | C | 離線 | 低 | 易 | 純文字排版 | **已上架（輪播頁）** |
| 53 | Alarm | 時間與日曆 | 指定時間響鈴與提醒文字 | 只有編輯推薦 | C | 離線 | 低 | 易 | 用按鍵設定時間 | **已上架（輪播頁）** |
| 54 | UV Index | 天氣與環境 | 目前與今日最高紫外線 | 只有編輯推薦 | C | 網路（Open-Meteo） | 低 | 易 | 同一家 API | **已上架（輪播頁）** |
| 55 | Earthquakes | 天氣與環境 | 最近一次規模 5 以上地震：規模、地點、時間 | 官方地震 App 存在，沒有下載數字 | C | 網路（USGS 公開資料，免金鑰） | 低 | 易 | 單一 JSON | **已上架（輪播頁）** |
| 56 | Online Status | 電腦狀態 | 網路是否正常、斷線多久 | 只有編輯推薦 | C | 網路 | 低 | 易 | 定時連線測試 | **已上架（輪播頁）** |
| 57 | Commodities | 金融 | 黃金、白銀、原油價格 | 只有編輯推薦 | C | 網路（Yahoo） | 低 | 易 | 和 Market Watch 共用程式 | **已上架（輪播頁）** |
| 58 | Fear & Greed | 金融 | 加密市場恐懼貪婪指數與指針 | 只有編輯推薦 | C | 網路（免金鑰） | 低 | 易 | 單一數字 | **已上架（輪播頁）** |
| 59 | Water Reminder | 專注與效率 | 今天喝了幾杯、定時提醒 | 只有編輯推薦 | C | 離線 | 低 | 易 | 計數加提醒 | **已上架（輪播頁）** |
| 60 | Tally Counter | 專注與效率 | 按一下加一的計數器 | 只有編輯推薦 | C | 離線 | 低 | 易 | 最簡單的程式 | **已上架（輪播頁）** |
| 61 | Work Timer | 專注與效率 | 各專案今天累計的工時 | 只有編輯推薦 | C | 離線 | 低 | 易 | 多個碼錶加存檔 | **已上架（輪播頁）** |
| 62 | Blackjack | 益智小遊戲 | 21 點對莊家 | 只有編輯推薦 | C | 離線 | 低 | 易 | 回合制 | **已上架（獨立程式）** |
| 63 | Memory Match | 益智小遊戲 | 翻牌配對 | 只有編輯推薦 | C | 離線 | 低 | 易 | 回合制 | **已上架（獨立程式）** |
| 64 | Hangman | 益智小遊戲 | 猜字母救小人 | 只有編輯推薦 | C | 離線 | 低 | 易 | 和 Word Lock 共用單字表 | **已上架（獨立程式）** |
| 65 | Life | 寵物與氛圍 | 康威生命遊戲與其他生成圖樣 | 只有編輯推薦 | C | 離線 | 低 | 易 | 每幀一代 | **已上架（輪播頁）** |
| 66 | F1 Next Race | 運動賽事 | 下一站倒數與車手積分 | 只有編輯推薦 | C | 網路（免金鑰） | 低 | 易 | 單一 JSON | **已上架（輪播頁）** |
| 67 | Word of the Day | 太空與知識 | 每日單字與簡短解釋 | 只有編輯推薦 | C | 離線 | 低 | 易 | 內建單字表；字型只有大寫 | **已上架（輪播頁）** |
| 68 | Quotes | 太空與知識 | 每日一句短語 | App Store 有很多名言小工具，沒有下載數字 | C | 離線 | 低 | 易 | 內建短句；長句放不下 | **已上架（輪播頁）** |
| 69 | Launch Countdown | 太空與知識 | 下一次火箭發射的倒數 | 只有編輯推薦 | C | 網路（免金鑰） | 低 | 易 | 單一 JSON | **已上架（輪播頁）** |
| 70 | Spotify Stats | 媒體與音訊 | 正在播放與播放清單 | 同 Now Playing | A | 網路＋Spotify 登入 | 中 | 難 | 需要 OAuth 登入 | 未做：要 Spotify 帳號授權 |
| 71 | Volume | 媒體與音訊 | 音量長條與靜音狀態 | Volume Controller 是 Elgato 前五 [EL] | B | 電腦（Core Audio） | 中 | 難 | 需要 COM 介面 | 未做：音量要透過 COM 介面 |
| 72 | Mic Mute | 媒體與音訊 | 麥克風靜音時顯示大大的 MUTED | Elgato 的 Discord／Zoom 外掛主打 [EL] | B | 電腦（Core Audio） | 中 | 難 | 需要 COM 介面 | 未做：麥克風狀態要透過 COM 介面 |
| 73 | YouTube Counter | 創作者／開發者 | 訂閱數與今日增減 | LaMetric 有官方訂閱計數 App [LM]；YouTube 約 Tidbyt 第 20 名 [T] | B | 網路＋API 金鑰 | 中 | 難 | 官方 API 一定要金鑰 | 未做：要 API 金鑰 |
| 74 | Twitch Status | 創作者／開發者 | 是否開台、觀看人數、追隨數 | Divoom 主打社群計數 [DV] | B | 網路＋登入 | 中 | 難 | 需要 OAuth | 未做：要 API 金鑰 |
| 75 | Discord Status | 通知與通訊 | 誰在說話、未讀數 | SteelSeries GameSense 有官方 Discord 整合 [SS] | B | 電腦＋登入 | 中 | 難 | 需要 OAuth | 未做：要登入或機器人權杖 |
| 76 | OBS Status | 通知與通訊 | 是否正在錄影／直播、時長 | OBS 是 Elgato 直播推薦第一項 [EL] | B | 電腦（OBS WebSocket） | 中 | 難 | 要自己實作 WebSocket | 未做：要 OBS WebSocket 密碼 |
| 77 | Weather Alerts | 天氣與環境 | 颱風、暴雨等警報 | 各國官方 App 都有，沒有使用數字 | C | 網路 | 中 | 難 | 沒有全球通用的免金鑰來源 | 未做：各國警報來源不同，難以全球通用 |
| 78 | FPS Counter | 電腦狀態 | 遊戲目前的 FPS | 只有編輯推薦 | C | 電腦（需掛進遊戲） | 中 | 難 | 標準函式庫做不到 | 未做：要注入遊戲或廠商工具 |
| 79 | Portfolio | 金融 | 持股今日損益 | 只有編輯推薦 | C | 網路 | 中 | 難 | 要用按鍵輸入持股，很不方便 | 未做：要使用者的持股資料與券商帳號 |
| 80 | Football Table | 運動賽事 | 足球聯賽積分榜前 5 名 | 只有編輯推薦 | C | 網路（多半要金鑰） | 中 | 難 | 免金鑰來源少 | 併入 Standings（輪播頁） |
| 81 | GitHub Stars | 創作者／開發者 | 指定 repo 的星數、issue 數 | GitHub 約 Tidbyt 第 22 名 [T] | B | 網路（免金鑰，每小時 60 次） | 低 | 中 | 要輸入 repo 名稱 | **已上架（輪播頁）** |
| 82 | Standings | 運動賽事 | 指定聯盟的排名 | 同 Live Scores | B | 網路（非官方公開端點） | 低 | 中 | 來源不穩定 | **已上架（輪播頁）** |
| 83 | Holidays | 時間與日曆 | 下一個國定假日與還有幾天 | 只有編輯推薦 | C | 網路（免金鑰的假日 API） | 低 | 中 | 要選國家 | **已上架（輪播頁）** |
| 84 | Flights Overhead | 天氣與環境 | 附近上空的航班呼號與高度 | 只有編輯推薦 | C | 網路（OpenSky，有流量限制） | 低 | 中 | 免登入額度很低 | **已上架（輪播頁）** |
| 85 | Top Process | 電腦狀態 | 目前最吃 CPU／記憶體的程式 | 只有編輯推薦 | C | 電腦 | 低 | 中 | 要列舉行程 | **已上架（輪播頁）** |
| 86 | Network Info | 電腦狀態 | Wi-Fi 訊號、區網 IP、對外 IP | 只有編輯推薦 | C | 電腦＋網路 | 低 | 中 | 要呼叫系統指令 | **已上架（輪播頁）** |
| 87 | Currency Calc | 金融 | 輸入金額即時換算 | 只有編輯推薦 | C | 網路 | 低 | 中 | 要攔截數字鍵 | **已上架（獨立程式）** |
| 88 | Clipboard Peek | 專注與效率 | 剛複製的文字開頭 | 只有編輯推薦 | C | 電腦 | 低 | 中 | 要讀剪貼簿；長文字放不下 | **已上架（輪播頁）** |
| 89 | Calculator | 專注與效率 | 計算機與單位換算 | 只有編輯推薦 | C | 離線 | 低 | 中 | 要攔截數字鍵 | **已上架（獨立程式）** |
| 90 | Chess Puzzle | 益智小遊戲 | 每日一題西洋棋 | 只有編輯推薦 | C | 網路（Lichess，免金鑰） | 低 | 中 | 棋盤 80×80 可顯示，輸入走法較麻煩 | **已上架（獨立程式）** |
| 91 | Box Pusher | 益智小遊戲 | 推箱子關卡 | 只有編輯推薦 | C | 離線 | 低 | 中 | 要設計關卡 | **已上架（獨立程式）** |
| 92 | Package Downloads | 創作者／開發者 | npm／PyPI 套件下載量 | 只有編輯推薦 | C | 網路（免金鑰） | 低 | 中 | 要輸入套件名稱 | **已上架（輪播頁）** |
| 93 | Site Monitor | 創作者／開發者 | 網站是否正常、回應時間 | 只有編輯推薦 | C | 網路 | 低 | 中 | 要輸入網址 | **已上架（輪播頁）** |
| 94 | CI Status | 創作者／開發者 | 最近一次建置成功或失敗 | 只有編輯推薦 | C | 網路 | 低 | 中 | 要輸入 repo 名稱 | **已上架（輪播頁）** |
| 95 | On This Day | 太空與知識 | 歷史上的今天 | 只有編輯推薦 | C | 網路（維基百科，免金鑰） | 低 | 中 | 文字偏長 | **已上架（輪播頁）** |
| 96 | Level Meter | 媒體與音訊 | 低更新率的音量表 | 前幾代 Azoth 原生有音訊視覺化 [AZ] | B | 電腦（Core Audio） | 低 | 難 | 每秒 1.8 幀看起來很卡 | 未做：要讀取音訊（WASAPI／COM） |
| 97 | Esports | 運動賽事 | 下一場賽事與比分 | 微軟小工具頁面主打電競 [MS] | B | 網路＋金鑰 | 低 | 難 | 需要金鑰 | 未做：免金鑰的資料來源不穩定 |
| 98 | Pollen | 天氣與環境 | 花粉等級 | 只有編輯推薦 | C | 網路 | 低 | 難 | 免金鑰資料只涵蓋歐洲 | 未做：免金鑰的全球資料只限部分地區 |
| 99 | Output Device | 媒體與音訊 | 目前的音訊輸出裝置 | Elgato Audio Switcher 功能 [EL] | C | 電腦（Core Audio） | 低 | 難 | 需要 COM 介面 | 未做：要 COM 音訊介面 |
| 100 | Gas Fees | 金融 | 以太坊手續費 | 只有編輯推薦 | C | 網路（多半要金鑰） | 低 | 難 | 免金鑰來源不穩定 | 未做：免金鑰的資料來源不穩定 |

## 第一輪的 10 個是怎麼選的

從排名最前面往下挑，並加上兩個條件：每個主要分類至少一個；不需要我無法在 Linux 上驗證的複雜 Windows 介面。

- 選入：World Clock、Calendar、Weather Now、Crypto Ticker、Market Watch、Word Lock、PC Monitor、Countdown、Timer、FX Rates。
- **Now Playing 沒有選入**，雖然需求是最高的一級：它需要 Windows 的 WinRT 媒體介面，標準函式庫很難呼叫，而且這次開發無法在 Windows 或真的鍵盤上測試。它是下一輪最值得投資的項目，前提是能實機測試。
- PC Monitor 選入但風險最高：用到的 Windows 系統呼叫無法在開發環境測試。
- **這 10 個已經上架，但都還沒有在 Windows 和真的鍵盤上執行過。** 畫面和邏輯在開發環境檢查過，網路程式用真實的 API 測過；鍵盤 hook 和送畫面的程式碼沿用現有程式。第一次在真機上跑時請留意，特別是 PC Monitor。

## 第二輪（已完成）

100 個候選裡，可行的 78 個都已上架：

- 第一輪 10 個獨立程式，畫面已改成新的圓角風格（1.1.0）。
- **輪播看板**（Dashboard）把 53 個候選做成頁面，加上第一輪的 9 個程式，共 62 頁在同一個程式裡輪流顯示；要顯示哪些頁面、換頁規則在商店網頁設定。
- 14 個新的獨立程式：遊戲、待辦清單、計算機、匯率換算。
- 有 21 個沒有做（見表格狀態欄的原因），另外 Football Table 併入 Standings。

**全部都還沒有在 Windows 和真的鍵盤上執行過。** 讀取 Windows 系統資訊的頁面（網路速度、磁碟、最耗資源的程式、電池、剪貼簿、媒體遙控、使用時間等）只照文件寫成，最需要實機確認。Flights Overhead、GitHub Stars、CI Status 的資料來源從開發環境連不上，沒有實測。

## 商店現有的 11 個程式

不計入上面的 100 個。

| 分類 | 程式 |
|---|---|
| 專注與效率 | pomodoro（番茄鐘）、keys（按鍵顯示） |
| 天氣與環境 | weather（七日天氣，預設台北） |
| 金融 | stock（台股） |
| 太空與知識 | news（台灣新聞） |
| 益智小遊戲 | dino、shooter、typing、omni |
| 寵物與氛圍 | cat、chicken |

## 熱門但不適合這塊螢幕的類型

| 類型 | 原因 |
|---|---|
| 影片、直播預覽、GIF 動畫、流暢的視覺化效果 | 每秒只有 1.8 幀 |
| 需要即時反應的動作遊戲、節奏遊戲 | 同上；只有回合制或步進式可行 |
| 新聞全文、郵件內容、歌詞、電子書 | 119 像素寬放不下長文字，捲動又太慢 |
| 多日行事曆、長待辦清單、多面板儀表板 | 資訊量超過 160×86 |
| 觸控按鈕格（Stream Deck 式）、智慧家庭控制面板 | 沒有觸控，只有少數幾個按鍵 |
| 步數、心率、睡眠、活動圓環 | 電腦沒有這些感測器 |
| 導航、附近的店家、跑步紀錄 | 沒有 GPS，桌機也不會移動 |
| 相片分享（Locket 類）、高解析專輯封面 | 86 像素高只夠顯示圖示 |
| 大眾運輸到站時間 | 需求在都會區很高，但每個城市的資料來源都不同，無法做成全球通用 |
| 長時間靜止不動的畫面 | 如果是 OLED 面板有烙印風險（前幾代 Azoth 有使用者回報） |

## 來源

數字取自搜尋結果摘要；標示「未確認」的地方請以原始頁面為準。

- **[T]** Tidbyt App 安裝排名（論壇貼文，約四年前；前 7 名：Weather、Clock、Stocks、Baseball、Photo、Spotify、Cryptocurrency；之後的名次不確定）https://discuss.tidbyt.com/t/app-ranking/3333
- **[TC]** Tidbyt 社群 App 倉庫 https://github.com/tidbyt/community
- **[AA]** Android Authority 讀者投票：最不能沒有的小工具，天氣 46%（約 3,200 票）https://www.androidauthority.com/widgets-android-poll-results-3096206/
- **[DL]** Droid-Life 引用的研究：使用者主要放天氣、時鐘、音樂，其他類型不到 10%（原始研究未確認）https://droid-life.com/?p=100528
- **[WP]** Windows Phone 2010 桌面必備投票：行事曆第 3（14%）https://blogs.windows.com/devices/2010/12/16/poll-results-what-are-your-homescreen-essentials/
- **[iM]** iMore 2015 Apple Watch 使用者調查：日期 81%、天氣 78%、活動 71%、98% 最重視通知 https://www.imore.com/apple-watch-usage-survey-study-2015-q2
- **[W]** Wristly 2015 調查（約 1,300 人）：最常用的第三方 App 是 Dark Sky、Overcast、Fantastical https://macdailynews.com/2015/08/25/dark-sky-the-most-popular-third-party-apple-watch-app-by-far
- **[5K]** the5krunner Garmin Connect IQ 排行：Spotify 下載破千萬 https://the5krunner.com/2026/01/15/top-100-garmin-connect-iq-apps/
- **[EL]** Elgato 官方 Stream Deck 入門前五外掛：Volume Controller、Spotify、Weather、Window Mover、Zoom https://www.elgato.com/us/en/explorer/products/stream-deck/top-5-stream-deck-plugins-for-getting-started/
- **[MS]** 微軟 Windows 小工具介紹：天氣、交通、待辦、行事曆、新聞、運動與電競 https://microsoft.com/en-us/windows/learning-center/top-windows-Widgets-to-know-about
- **[IC]** Corsair iCUE 小工具：時鐘、天氣、行事曆、硬幣、碼錶、空氣品質、感測器 https://www.corsair.com/us/cf/explorer/diy-builder/accessories/xeneon-edge-widgets-explained/
- **[SS]** SteelSeries GameSense 的 Discord 整合 https://steelseries.com/blog/steelseries-discord-gamesense-115
- **[AI]** AIDA64 SensorPanel 預設範本 https://www.aida64.com/user-manual/sensorpanel/sensorpanel-core-template
- **[AW]** AWTRIX 3（約 2,300 顆星）https://github.com/Blueforcer/awtrix3 與 Home Assistant 藍圖 https://github.com/smarthomejunkie/Ulanzi-Awtrix-BluePrints
- **[DV]** Divoom 官方說明（時鐘錶面、社群計數、行情；廠商自述）https://divoom.com/blogs/app-guide/divoom-clock-weather-widget-setup
- **[LM]** LaMetric YouTube 訂閱計數 App https://lametric.com/legal/apps/subscriber-counter-youtube-user-data-policy
- **[GH]** GitHub 星數：LibreHardwareMonitor 約 9,500 https://github.com/LibreHardwareMonitor/LibreHardwareMonitor ；turing-smart-screen-python 約 2,400 https://github.com/mathoudebine/turing-smart-screen-python
- **[AZ]** 前幾代 Azoth 螢幕的原生功能（評測）https://www.tomshardware.com/reviews/asus-rog-azoth 、https://reviewed.com/gaming/content/asus-rog-azoth-review
- **[BN]** Bandai Namco：Tamagotchi 累計出貨 1 億台 https://www.bandainamco.co.jp/en/ir/library/newsletter82_special.html
- **[NY]** 紐約時報遊戲 2025 年度回顧：Wordle 42 億局（Engadget 報導）https://www.engadget.com/gaming/nyt-games-has-a-year-in-review-thing-now-too-203000878.html
- **[FO]** Forest：Google Play 約 4,800 萬次下載（AppBrain 估計）https://www.appbrain.com/app/forest-focus-for-productivity/cc.forestapp
- **[HB]** Habitify：300 萬以上使用者（開發者自述）https://apps.apple.com/us/app/habitify-routine-habit-tracker/id1111447047
- **[TS]** TimeStyle Pebble 錶面：18 萬次安裝（開發者自述）https://dantilden.com/projects/timestyle
- **[PB]** 荷蘭 Pebble 前 20 名 App https://www.iculture.nl/nieuws/top-20-populairste-pebble-apps-nederland/
- **[PM]** TechCrunch 的 Pebble Time 2 評測提到 Pixel Miner https://techcrunch.com/2026/08/21/the-225-pebble-time-2-is-a-refreshingly-fun-smartwatch/
- **[GW]** Game & Watch 銷量（VGChartz 維基，未向任天堂查證）https://vgsales.fandom.com/wiki/Best-selling_handheld_consoles
