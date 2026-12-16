# 快速開始

## 本機視窗版

初次安裝需要 Python 3.11 以上。安裝套件會連網。macOS 或 Linux 在專案根目錄執行以下指令。

```bash
python3 -m venv .venv
.venv/bin/python -m ensurepip
.venv/bin/python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
./Start.command
```

Windows 安裝步驟見 [README](../README.md)。日後在 Mac 雙擊 Start.command，Windows 雙擊 Start.cmd。只在可信任的個人電腦開啟，使用後按 Ctrl+C 停止服務。

1. 建立本機資料，填入目標職稱與技能。新介面預設通用規則，舊設定保留台灣工程師規則。
2. 在「個人資料」貼履歷或選擇文字型 PDF、DOCX、TXT、Markdown。只匯入勾選的資料，請先修改技能與類別。單檔 5 MiB，PDF 最多 30 頁，未支援 OCR。
3. 在「職缺瀏覽」貼上職缺、原始連結與技能，或加入公開 ATS 看板並按連線更新。到「職缺分析」核對條件。
4. 在首頁點「讓 AI 更了解我」。每輪最多五題，可暫停、略過或修改。沒有相關經驗時選 missing。確認後立即重算，舊有每日報告保持原樣。
5. 「投遞管理」更新面試時間、下一步及期限。「面試準備」依日期和優先度列出案例。「趨勢」可保存今日首次排名。
6. 「AI 助理」預設本機規則。Manual 可自行複製提示詞，貼回 JSON。Connected 需要啟動程式前在環境變數設定個人 API 金鑰，逐次確認後才傳送預覽文字。自動遮蔽無法保證去識別化，請自行核對內容。
7. 「資料管理」可用至少 14 字元的密碼匯出含歷史版本的加密檔案，或輸入指定文字刪除本機資料。下載檔、原始履歷、外部備份與供應商留存資料需要另外管理。

可在啟動前透過環境變數 CAREER_AGENT_UI_PASSWORD 設定介面密碼。這不會加密資料庫。建議使用作業系統加密磁碟區，將 CAREER_AGENT_HOME 指向其中的私人目錄。加密匯出檔的離線解密方式見 [安全說明](../SECURITY.md)。

以下為保留的 CLI 與台灣工程師規則操作方式。

## 1. 在目前專案目錄安裝

將專案放在任意位置，進入包含 `README.md`、`scripts/` 的根目錄，執行：

```bash
bash scripts/install-local.sh
./bin/career-agent demo
```

不需要指定安裝目的地，也不需要寫任何人的使用者名稱。安裝器預設原地建立 `.venv/` 與 `bin/career-agent`；執行入口會依自己的位置找出專案根目錄。已經放在開發目錄的專案可以直接使用，同一份安裝器重跑也會檢查並重用健康的環境。

### 如果出現 Python 版本錯誤

需要 Python 3.11 以上。安裝器會檢查 PATH 中的 `python3`、`python3.13`、`python3.12`、`python3.11` 等版本，也會在可使用 Homebrew 時檢查它的 Python 安裝位置。舊版 `python3` 不代表電腦一定沒有其他可用版本。

如果真的沒有符合版本，而且你的 Mac 已安裝 Homebrew：

```bash
brew install python@3.13
CAREER_AGENT_PYTHON="$(brew --prefix python@3.13)/bin/python3.13" bash scripts/install-local.sh
./bin/career-agent demo
```

上面的路徑由 `brew --prefix` 取得，不固定 CPU 架構或使用者目錄。也可指定既有版本：

```bash
CAREER_AGENT_PYTHON=python3.12 bash scripts/install-local.sh
```

沒有 Homebrew 的使用者可自行從 [Python 官方網站](https://www.python.org/downloads/) 安裝 Python 3.11 以上。程式不會自行安裝 Python 或變更系統預設版本。Homebrew 的 [python@3.13 安裝方式](https://formulae.brew.sh/formula/python@3.13) 已於 2026-12-07 查閱。

### 如果找不到 bin/career-agent

通常是安裝步驟未成功完成，因此入口尚未產生。先確認 `bash scripts/install-local.sh` 成功，再執行 `./bin/career-agent demo`；只換成相對路徑不會自動建立不存在的檔案。

安裝器會保留不認得的自訂入口或損壞環境並回報，不直接覆蓋。只有想另外複製一份專案時才提供目的地：`bash scripts/install-local.sh /path/to/new/checkout`。另一個已有內容的目錄仍會被拒絕覆寫。

示範使用虛構內容，不是真實可投遞職缺；報告位置會由程式印出。示範不需要 API key、不讀真實個人設定、不會發送訊息。

## 2. 建立個人設定

```bash
./bin/career-agent init
```

依提示填入目標職位、技能、年資、地點與保障年薪條件。建立的設定不在公開 repo 裡。macOS 預設放在：

```text
~/Library/Application Support/career-agent/default/
```

另一個使用者或另一種求職方向可使用獨立 profile：

```bash
./bin/career-agent --profile sample init
```

`--profile` 與 `--home` 是全域參數，放在 `init`、`collect` 等子指令之前。設定使用 JSON，基本功能不需要額外安裝 YAML 套件。

## 3. 加入官方職缺來源

先從雇主自己的 Careers 頁面確認 ATS 廠商與 board slug。下面的公司名稱和 slug 是佔位範例，請換成實際來源：

```bash
./bin/career-agent sources add \
  --provider greenhouse --board sample-company --company "Sample Company"

./bin/career-agent collect
```

目前支援 Greenhouse、Lever、Ashby 公開招募 API。這個版本不會自動搜尋整個網路，也不會登入 LinkedIn、104 或其他私人帳號。抓取失敗不會被當作職缺關閉。

## 4. 補齊可核實證據

公開 JD 經常沒有完整保障薪資、實際雇用法人或長期在台遠端條件。程式會把缺少證據的職缺留在待確認，而不是自行猜測。

這個 MVP 的預設薪資門檻是 `verified_only`：有來源的最低保障年薪必須達標，只有市場估值或待遇潛力的職缺會留在待確認。正選可以是零筆，不會為了湊滿名額自動放寬條件。

```bash
./bin/career-agent review export \
  --output "$HOME/career-review.json"
```

在專案外編輯匯出的檔案，依範本補上已查證資料、來源及日期；不知道的欄位保持未知。不要把網路估薪寫成雇主保障，不要把 Remote APAC 當成台灣可聘僱。完成後：

```bash
./bin/career-agent review import "$HOME/career-review.json"
./bin/career-agent analyze
./bin/career-agent report
```

匯出內容的主要欄位如下：

| 欄位 | 如何填寫 |
|---|---|
| `facts` | 布林條件用 `true`、`false` 或未知的 `null`；附 `source_url`、`checked_on`、`note`。員工數另填實際人數與口徑，不借用母集團人數抵銷不明的小型聘僱主體。 |
| `salary` | 填來源幣別與最低保障年薪，或月薪 × 固定月數＋保障獎金。變動 bonus、股票與 crypto 放在不同欄位。外幣需另提供匯率與查證日期。 |
| `scores` | 各項填 0–100 分及理由，程式才套用權重。共有八個儲存欄位，因為企業背景 15% 拆成治理、穩定性、科技產品核心各 5%。 |
| `remote_scores` | 獨立的海外遠端推薦評分，不會取代原分數與資格門檻。 |
| `career_ceiling`、`hiring_difficulty` | 使用者評估及理由，不是雇主保證或統計錄取機率；沒有證據可保持空白。 |
| `metadata` | 補學歷、同等經驗、英文、Live Coding、工時等細節；未確認就不要寫成必考或保證。 |

來源網址必須是 HTTPS，日期使用 `YYYY-MM-DD`。`key`、`content_hash` 與 `profile_context_hash` 由程式產生，請勿手動改寫來套用舊評估；JD 或個人設定中的角色、技能、年資、目標地區變動後，要重新匯出並核對證據。初始設定的事實評估有效期是 30 天，職缺開放狀態仍須當日重新核實。匯入只檢查結構與一致性，不會自動驗證你填的外部內容。可參考完全虛構的 [設定範例](../examples/profile.example.json) 與 [review 範例](../examples/review.example.json)，不要將示範證據當作真實公司資料。

每天第一次產生的報告是不可覆寫快照；同日後續抓取、review 或投遞更新會保留在本機狀態，供下一期報告使用，不會回溯修改當日已發布的結果。

`analyze` 預設使用本機 mock provider。它提供可重現的輔助說明，不會呼叫付費模型，也不會替你認定錄取機率。

## 5. 記錄投遞狀態

從報告或 `review export` 的輸出取得職缺的穩定 job key；`status` 只顯示筆數與狀態概覽。只有你確實投遞後，才將該筆狀態設為 `applied`：

```bash
./bin/career-agent applications add \
  --job-key "greenhouse:sample-company:example-id" \
  --status applied --date 2026-01-15 --note "Submitted through the employer ATS."
```

範例 key 不是實際職缺。真實投遞紀錄保存在個人資料目錄，職缺退出推薦或消失不等於刪除投遞紀錄。這個程式不會代投履歷或寄出招募信。

## 6. 選用 AI 與 Slack

只想整理職缺、算分與追蹤變動，不需要連線 AI。需要模型協助解釋 JD 時，先設定 `OPENAI_API_KEY`，選擇帳號可使用的模型，再明確同意遠端傳送：

```bash
./bin/career-agent analyze \
  --provider openai --model YOUR_AVAILABLE_MODEL --allow-remote-ai
```

呼叫 API 可能另外計費。模型只取得程式允許的技能、年資與公開 JD，不會得到整份履歷、投遞資料庫或 Slack 憑證。最小化仍不是完全匿名，詳見 [隱私說明](privacy.md)。

Slack 使用 `SLACK_BOT_TOKEN` 與 `CAREER_AGENT_SLACK_CHANNEL` 環境變數。先確認 Bot 有權限存取指定對話，再預覽：

```bash
./bin/career-agent notify
```

確認目的地與訊息後才執行：

```bash
./bin/career-agent notify --confirm-send
```

沒有送出確認旗標就不會發送。若網路中斷導致結果不明，先在 Slack 查是否已收到；不要只因畫面顯示逾時就連續重送。

## 7. 排程是獨立安裝步驟

先手動成功跑過 `run`，再產生 macOS launchd 設定：

```bash
./bin/career-agent schedule \
  --hour 8 --minute 0 --output "$HOME/career-agent.plist"
```

這個指令只產生設定檔，不會自動載入 launchd，也不會修改 ChatGPT 現有任務。檢查產生的執行路徑、設定 profile、輸出路徑及時區說明後，才按照本機系統管理方式安裝。Mac 關機或無網路時，不能保證準時研究與發送。

`StartCalendarInterval` 使用 Mac 系統時區，請讓它與求職設定的時區一致；程式報告日期才使用 profile 時區。產生的設定不包含 API key，launchd 也不會自動取得互動式 shell 裡的憑證。預設排程只產生本機報告；加上 `schedule --notify` 才會把 Slack 發送旗標寫入設定，仍需另行設定目的地及憑證。

## 8. 給面試官或其他使用者

面試展示只用 `demo` 與離線測試：

```bash
./.venv/bin/python -m unittest discover -s tests -v
./.venv/bin/python scripts/privacy-check.py
```

可以展示證據門檻、加權排序、跨日比較、資料保留與發送去重。公開前還是要人工檢查 Git 歷史、截圖及測試資料。不要把自己真實紀錄改個名字，就當作匿名示範資料。
