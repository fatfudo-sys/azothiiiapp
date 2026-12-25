# AZOTH Store

ROG AZOTH II 鍵盤螢幕（160×86）的小程式商店：看截圖、讀介紹、一鍵執行、自動更新。

- 商店網頁（GitHub Pages）：<https://fatfudo-sys.github.io/azothiiiapp/>
- 目前上架 146 個程式，可在商店網頁依分類瀏覽或搜尋；全部採黑底、圓角卡片、圓頭字型的統一風格。
- **示範功能**：每個畫面都放在鍵盤螢幕外框裡播放動畫；「展示模式」全螢幕自動輪播（網址加 `#show`，適合展場）、「螢幕牆」一次看全部、主題專區（清單在 `tools/collections.json`）、「隨便看看」和可複製的單一程式連結。
- **「輪播看板」分類**放多合一的程式：完整的「輪播看板」（64 頁），以及 6 個主題版（桌面生活、投資看盤、資訊新聞、電腦監控、放鬆療癒、開發者），打開就能用，頁面與換頁規則都可以在商店頁調整。
- **輪播看板**把多個小工具合成一個程式，在螢幕上輪流顯示（目前 64 頁，每一頁也都有獨立的程式：時間、天氣、資訊、行情、電腦狀態、專注、工具、氛圍）；要顯示哪些頁面和換頁規則（定時、時段、事件插播、閒置）在商店網頁上設定。
- **以 INS 鍵操作**：每個程式都用 INS 控制。單按 INS 是該程式最常用的動作；按住 INS 再按方向鍵、Enter、數字等是其他動作，只有按住 INS 時才會攔截那些鍵，放開後一切照常打字。Ctrl、Shift、Alt＋INS（複製、貼上）不受影響；INS＋Esc 離開。原本的 F9–F12 仍可當備用鍵。各程式的按鍵表在商店介紹頁。
- 做了哪些、哪些沒做與原因：[100 個小工具候選清單](research/widget-ideas.md)。

## 使用方式

網頁不能直接執行你電腦上的程式，所以要在電腦上執行一個很小的「啟動器」（只監聽 `127.0.0.1`）。

1. 電腦需要 **Python 3.8+** 和 **ROG MCP Service**，並把鍵盤螢幕切到 **Custom Widget** 模式。
2. 下載 [`launcher/azoth_launcher.py`](launcher/azoth_launcher.py)，執行：
   ```
   python azoth_launcher.py
   ```
   想開機自動啟動：`python azoth_launcher.py --autostart on`（關閉用 `off`）。
3. 用 Chrome / Edge / Firefox 打開商店網頁，按「安裝並執行」。同一時間只會執行一個程式，因為它們都要使用螢幕。

## 自動更新

啟動器開啟時和之後每 6 小時會讀一次 `catalog.json`，把已安裝程式的新版本下載好（保留上一版當備份）。正在執行的程式不會被打斷，新版在下一次啟動時生效。

啟動器自己也會更新（1.1.0 起）：目錄裡有較新的啟動器時，它會下載、驗證 sha256、確認新檔能啟動，然後換掉自己，並在沒有程式執行時自動重新啟動。被換掉的那一版會留在旁邊的 `azoth_launcher.py.bak`。如果新版在 30 秒內沒有正常啟動，舊的啟動器會把那一版還原回來繼續執行，並且不再嘗試同一個版本。不想讓它自己更新，啟動時加上 `--no-self-update`。更早的啟動器沒有這個功能，需要手動重新下載一次，商店網頁會提示。

## 啟動次數評分

啟動器會記錄每個程式在這台電腦上被啟動的次數，商店網頁把它換算成星等：啟動 1、3、10、30、100 次以上分別是 1–5 顆星。

- 次數存在 `%LOCALAPPDATA%\AzothStore\state.json`，不會上傳，所以每台電腦看到的是自己的評分。
- 移除程式不會清掉它的次數。
- 舊版啟動器不會記錄次數：重新下載 `azoth_launcher.py` 並重新執行即可，已安裝的程式會保留。

## 安全設計

- 商店網頁可以替程式儲存設定（例如輪播看板的頁面與規則）：啟動器只會把它寫成該程式資料夾裡的 `config.json`，大小有上限，並沿用下面的來源檢查。
- 啟動器只綁定 `127.0.0.1`，只接受商店網頁（以及本機 `localhost` 測試）的請求，並檢查 `Origin` 與 `Host`。
- 程式只從目錄所在的主機以 https 下載，並且 sha256 與大小必須和 `catalog.json` 相符才會安裝。
- 啟動器的自動更新走同一套檢查（同一主機、https、sha256 與大小相符），另外會先確認新檔能啟動才替換。
- 程式以 `python -I` 執行；存檔放在 `%LOCALAPPDATA%\AzothStore\data\<程式>\`。
- 因為這是公開倉庫，任何能推送到這個倉庫的人都能讓安裝者執行新程式碼：請替帳號開啟雙重驗證，並對 `main` 設定分支保護。

## 新增或更新程式（維護者）

1. 修改或新增 `apps_src/<id>/app.py` 與 `apps_src/<id>/app.json`，更新 `version`。
2. `python -I tools/build_catalog.py`：產生截圖、sha256、`docs/catalog.json`，並檢查有沒有個人資訊（Email、`C:\Users\<名稱>`、`tools/privacy_terms.local.txt` 內的字詞）。
3. 提交並推送。GitHub Pages 設定為「Deploy from a branch → `main` → `/docs`」。

修改啟動器時：更新 `launcher/azoth_launcher.py` 裡的 `VERSION`，再執行 `python -I tools/build_catalog.py --no-apps`（只重新發布啟動器，不重跑截圖），提交並推送後，使用者的啟動器會自己更新。放在 git checkout 的 `launcher/` 資料夾裡執行的啟動器不會自動更新，請用 `git pull`。

每個程式需支援 `--preview`（見 `app.json` 的 `preview` 欄位），建置時用它來產生截圖。

世界時鐘之後的程式是用 `tools/appkit/` 的製作工具做的：程式自己的邏輯寫在 `apps_src/<id>/body.py`，繪圖、設定、鍵盤、螢幕連線等共用部分在 `tools/appkit/parts/`，由 `asm.py` 組合成 `app.py`。**要改這些程式請改 `body.py`，不要直接改 `app.py`**。`python3 tools/appkit/check.py <id>` 會組裝並跑完所有不需要 Windows 和鍵盤的檢查。做法和規則寫在 [`tools/appkit/README.md`](tools/appkit/README.md)。建置時同一個程式只保留最新的兩個已發布版本。

## 注意

- 鍵盤螢幕一秒只更新約兩次，所以動作類程式採回合制。
- 程式內的 ROG、Omni 等名稱與角色屬於其權利人，使用前請確認可公開。
