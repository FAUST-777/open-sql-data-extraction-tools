# 開發歷程：sql-data-extraction-tools

> 從一個簡單的「抓未付款訂單」需求，演進到完整的訂單狀態流程查詢 + KOL 月結 + 財務報表

---

## 2026-09-15（下午）— 改為條件觸發：不猜時間，改問「DB 連不連得到」

Willie 提到公司 VPN 閒置一陣子就會斷、重連要 OTP，問有沒有「偵測到 VPN 連上就自動同步」的機制。有，而且比原本想的更好做。

### 關鍵發現：條件不該是「VPN 有沒有開」

原本打算偵測 Pritunl（用戶的 VPN 客戶端，兩個設定檔：HandsUP/17media、OP）。實際查下去發現不對：

- `pritunl-client list` 顯示**兩個設定檔都沒連線**
- 但 `nc -z <DB_HOST> 5432` **連得上**
- `route get` 顯示走 **en0、閘道 <DB_HOST>** —— 是公司內網直通，不是 VPN 隧道

也就是說**人在公司內網時根本不需要 VPN**。若去偵測 Pritunl 狀態，這種情況會被誤判成「不能跑」而永遠不同步。真正的前提是「DB 連不連得到」，跟連線是怎麼來的無關。改用 TCP 連通性當條件，VPN 與內網兩種情況都涵蓋，也不會挑錯 VPN 設定檔。

### 做法

新增 `vpn_gate_sync.sh`，判斷順序：**同步日 → 時段 → TCP 探測 DB port → 冷卻 → 跑同步**。launchd 改為 `StartInterval 300`（每 5 分鐘）＋ `WatchPaths: /var/run/resolv.conf`（VPN 連斷會改寫它，做到近乎即時觸發；就算 launchd 因檔案重建而停止監看，5 分鐘輪詢仍是後盾）。原本 5 個 `StartCalendarInterval` 全部移除。

**DB 活動量反而下降**——這正好回應先前「怕增加 DB 活動量」的顧慮：

| | 舊（固定時鐘） | 新（條件觸發） |
|---|---|---|
| 連不到 DB 時 | 硬連、卡滿 15 秒逾時，每週 5 次 | 3 秒 TCP 探測就結束，**不登入 DB** |
| 連得到時 | 只有剛好撞上才跑 | 立刻跑，冷卻 120 分內不重跑 |

參數（同步日、時段 09:00~18:00、冷卻 120 分、探測逾時）都集中在腳本開頭。想改成天天跑只要把 `ACTIVE_DAYS="1 2"` 改成 `"1 2 3 4 5"`。

### 驗證

五條路徑逐一實測：非同步日跳過 ✅／時段外跳過 ✅／**DB 不可達 3.09 秒內結束且未登入 DB** ✅／可達且無冷卻→真的跑完同步 ✅／冷卻期內跳過 ✅。安裝後 `launchctl print` 確認 `run interval = 300`、WatchPaths active、calendarinterval 歸零；14:32:28 launchd 自動驅動一次、結束碼 0，端到端確認。

診斷用單行狀態檔 `~/.ms-sync-gate.state`（覆寫不追加，不會長大），隨時 `cat` 就知道最後一次判斷結果與原因。舊 plist 備份在 scratchpad，要退回隨時可以。

---

## 2026-09-15 — 同步 2 筆；排程時間問題三連撲空，該換觸發方式了

**同步結果：** 銜接視窗 2026-09-13 16:03 ~ 09-15 11:01，DB 抓到 3 筆、去重後**新增 2 筆**（本體 Sheet 235~236 列，訂單 2026-09-14 13:52 與 16:26）。資料 11:01 就位，趕得上 Apps Script 週二中午場與同事 14:00 的死線。

**排程撲空紀錄（改到上班時段後）：**

| 日期 | 排程觸發 | 結果 | 用戶實際連上 VPN |
|---|---|---|---|
| 9/14（一） | 10:00:03 | VPN 未連，失敗 | 約 10:17 |
| 9/15（二） | 10:10:01 ※ | VPN 未連，失敗 | 約 11:01 |
| 9/15（二） | 11:00:02 | VPN 未連，失敗 | 約 11:01（差一分鐘） |

※ 排在 10:00 卻 10:10 才觸發——launchd 遇到機器休眠會等喚醒後才補跑，這也說明**固定時鐘點在這台機器上本來就不可靠**。

**判斷：把時間往後挪只是換一個會猜錯的數字。** 9/15 的 11:00 那班差一分鐘就撞上，正好示範了猜時間的脆弱。VPN 連上的時間本質上是浮動的（人到公司才連），用固定時鐘去對必然長期失準。

**建議改成「條件觸發」：** 週一/二上班時段內每 15~30 分鐘醒來一次，先用 TCP 連通性檢查（`nc -z` 打 DB 的 5432）判斷 VPN 在不在，**不通就直接結束、完全不碰 DB**；通了才跑同步。腳本本身冪等，當天已同步過就是「沒有新資料」空轉，無副作用。這樣既不用猜時間，也回應了先前「怕增加 DB 活動量」的顧慮——沒連 VPN 的時段一次 DB 連線都不會發生。待用戶決定。

---

## 2026-09-14 — 新排程首次驗收 + 同步 5 筆 + Python 端也改稱「本體」

**新排程確認生效：** log 顯示 `[2026-09-14 10:00:03]` 準時觸發——這是 9/8 改 launchd（週一/二 10:00、週二加 11:00）後的第一個週一，**排程本身運作正常**。只是那一刻 VPN 還沒連上，仍是 DB timeout；10:17 手動補跑即成功。

**同步結果：** 銜接視窗 2026-09-07 15:35 ~ 09-14 10:17，DB 抓到 6 筆、去重後**新增 5 筆**（本體 Sheet 230~234 列，訂單 2026-09-08 11:01 ~ 09-13 16:03）。

**時序驗證（首次走完新設計）：** 資料 10:17 進本體 Sheet → Apps Script 週一中午場（12:00~13:00）接手，正是 9/8 設計時預期的乾淨交棒。

**用語統一：** 9/8 只改了 Apps Script，Python 端輸出仍寫「本體 Sheet」以外的舊稱呼，這次把 `fetch_and_sync.py`（11 處）與 `補跑MS同步.command`（1 處）一併替換。**設定鍵 `private_sheet` 維持英文不動**——跟 Apps Script 那次同樣的理由：識別字改名會連帶動到讀取邏輯，而稱呼只是給人看的。`py_compile` 驗過。

**待觀察：** 這半年 Python 端的失敗全卡在「排程觸發時 VPN 還沒連」。排程已移到上班時段，但 10:00 這個點對 Willie 來說似乎仍偏早（今天 10:00 沒連、10:17 才連）。若下週一樣，考慮再往後挪或改用「VPN 連上時自動觸發」。

---

## 2026-09-08 — 修 VPN 下 Google API 卡死（IPv6）+ 補跑同步

手動補跑 `fetch_and_sync.py` 時，VPN 已連、DB port 也通，卻卡在「讀取私人 Sheet 失敗：timed out」，連跑兩次都一樣。

**追查：** curl 打 `oauth2.googleapis.com` 0.2 秒就回，但 Python 卡 60 秒。逐一測 `getaddrinfo` 回傳的位址才發現——DNS 把 IPv6 排在第一個，而**公司 VPN 擋 IPv6**：IPv6 連不上（逾時），IPv4 0.01 秒就通。curl 有 happy-eyeballs 會自動退回 IPv4，但 `httplib2`（google-api-python-client 底層）不會，直接吃滿 socket 逾時就拋錯。錯誤訊息只寫「timed out」，很容易誤判成 VPN 沒連或 Sheet 權限問題。

**解法：** 在 `fetch_and_sync.py` 開頭包一層 `socket.getaddrinfo`，family=0 時強制成 `AF_INET`（只回 IPv4）。DB 連線本來就是走 IP 位址不受影響。

**補跑結果：** 銜接視窗 2026-08-31 12:45 ~ 09-08 10:23，DB 抓到 11 筆、去重後**新增 10 筆**（私人 Sheet 220~229 列，2026-09-03 ~ 09-07）。另外 **2026-09 匯率已出現（0.2017）**——先前擔心的「DB 匯率記錄停在 2026-06-27」看來只是延遲，不是排程掛掉。

**教訓：** 排程失敗看 log 別只看「timeout」字面。DB timeout = VPN 沒連；Google API timeout = VPN 連了但 IPv6 被擋。兩者症狀像、原因完全相反。

### 同日追查：新版 Apps Script 的部署狀態

補跑完資料只到私人 Sheet，Willie 追問第二段何時會接手，貼出公司帳號 Apps Script 編輯器裡的內容比對。

- **比對結果：與 repo `d7ec908` 逐字相同** → 7/28 那版新排程的**程式碼確實已貼進公司編輯器**（先前紀錄一直停在「待用戶貼上」，此處更新）。
- **但「貼上」≠「排程生效」**：觸發器是 `createScheduledTrigger` 執行當下才建立的，光看原始碼無從判斷。要確認只能看 Apps Script 左側時鐘圖示的觸發器清單，或跑一個 `listTriggers()` 把 `ScriptApp.getProjectTriggers()` 印出來。
- **`atHour(h)` 不是準點**：Apps Script 時間觸發器是「該小時內隨機一分鐘」，所以 `atHour(1)` 實際落在 01:00–02:00、`atHour(12)` 落在 12:00–13:00。中午沒準點看到資料不代表故障。（這也是當初凌晨場要避開 `atHour(0)` 的同一個理由——隨機分鐘可能搶在 Python 端 00:00 之前。）
- **當下時序**：資料 9/8（週二）10:23 才進私人 Sheet，而週二凌晨那場 01:00 早就跑完。若六觸發器已生效 → 當天 12:00 那場接手；若仍是舊排程（週一/二 01:00）→ 要等到下週一，這 10 筆會躺一週。結論是不必賭，直接手動跑 `authorizeAndTest` 推過去即可（有交易序號去重，重複跑安全）。

### 同日稽核：Python 端排程其實形同虛設

Willie 說「到上週為止觸發機制都正常」，為了確認就把 `ms-weekly-sync.log` 整份統計出來，結果跟直覺相反。

**2026-07-06 ~ 09-08 共 19 次 launchd 排程執行：**

| 結果 | 次數 | 說明 |
|---|---|---|
| 連上 DB | 4 | 7/06、7/07、7/21、7/28 —— **但四次都「沒有新資料」，寫入 0 筆** |
| DB timeout | 13 | VPN 沒連 |
| Google 端失敗 | 2 | 8/17 Sheets 503（暫時性）、8/24 DNS 解析失敗 |

**結論：沒有任何一次排程真的送過資料。** 私人 Sheet 裡的資料**全部來自手動補跑**（7/27 +4、8/11 +4、9/8 +10）。

**根因：** launchd 排在週一/二 **00:00**，而 VPN 是 Willie 上班時間手動連的——那個時間點不可能開著。排程時間與使用現實不符，13/15 的失敗都是這一個原因。

**為什麼一直沒被發現：**
1. `補跑MS同步.command` 手動跑**不寫 log**（只有 launchd 的 `StandardOutPath` 會寫）→ log 看起來全紅，但實際上資料有靠人工補進去，兩邊都失真。
2. Apps Script 那半**很可能一直正常運作**，只是每次醒來都發現「沒有新資料」就安靜結束。「觸發器有跑」跟「資料有進公司 Sheet」是兩個不同的命題，前者正常無法推出後者。

**待決策：** 把 Python 排程移到上班時段（VPN 確定開著的時間），否則這條管線實質上是靠人工在維持。

### 決策與執行：Python 排程改到上班時段

Willie 拍板：**週一/二 × 10:00＋12:00，共 4 次/週**（原本是週一/二 00:00，2 次）。plist 已改、已安裝到 `~/Library/LaunchAgents/`、`launchctl bootout` + `bootstrap` 重新載入，並用 `launchctl print` 確認 launchd 端實際掛上 4 個 calendarinterval（週一 10:00、週一 12:00、週二 10:00、週二 12:00）。job 的 last exit status 也從 1 回到 0。

**次數從 2 增加到 4，但實際 DB 負載反而下降**——原本那 2 次幾乎全是連不上 DB 的失敗重試，現在 4 次都會真的連上、各跑一次輕量查詢。

**⚠️ 遺留的時序毛邊（12:00 那班與 Apps Script 撞點）：** Apps Script 的中午場是 `atHour(12)`，實際落在 12:00–13:00 的隨機一分鐘，跟 Python 的 12:00 是**同一個時間窗、沒有先後保證**。影響：
- **10:00 那班是乾淨的交棒**：資料 10:00 進私人 Sheet，12:00–13:00 的 Apps Script 必定看得到 → 穩穩趕上「同事週二 14:00 看資料」。
- **12:00 那班可能搶不到當天的 Apps Script**：週一 12:00 抓到的資料若沒趕上，會等到週二 01:00 才進公司 Sheet（仍在 14:00 前，無害）；但**週二 12:00 抓到的資料若沒趕上，就要等到下週日 01:00**。
- 結論：**趕 14:00 死線的是 10:00 那班**，12:00 是加分不是保險。若之後覺得這個毛邊礙事，把 Python 的 12:00 移到 11:00 即可讓兩班都乾淨交棒。

**同日追加：週二補一班 11:00（最終 5 次/週）。** Willie 看到上面那個毛邊後決定週二排 10:00＋11:00＋12:00，週一維持 10:00＋12:00。週二是死線日，多這一班的意義在於 **11:00 抓完必定趕得上 Apps Script 的中午場**（`atHour(12)` 落在 12:00~13:00），不像 12:00 那班跟它同窗、沒有先後保證——等於把死線日的交棒從「靠 10:00 那班」加厚成「10:00 和 11:00 兩道保險」。已重載並用 `launchctl print` 逐條確認 5 個 calendarinterval 生效。

最終排程：

| | 10:00 | 11:00 | 12:00 |
|---|---|---|---|
| 週一 | ✓ | | ✓ |
| 週二 | ✓ | ✓ | ✓ |

---

## 2026-07-21 — 受眾包時間窗參數化 + 兩個新窗萃取

Willie 要用不同活躍窗重抽名單。把 `build_audience.py` 參數化（`--start/--end/--out`），並產兩份：
- **只有 2026**（2026-01-01~2027-01-01）：活躍 972 家 → 可上傳 **940 筆**（email 656、phone 926）
- **2025/6~2026/6**（2025-06-01~2026-07-01）：活躍 1,074 家 → 可上傳 **1,040 筆**（email 723、phone 1024）
- 對照原始版（2025 全年起）1,142 筆

窗越近名單越小越新、越寬越大越有量；三份都遠超 Meta 最低 100。value(GMV) 與活躍度同窗計算。CSV 仍不進 git。

---

## 2026-07-17 — Meta 受眾包：2025-2026 活躍店家（新增 `meta-audience-package/`）

### 需求
MKT 要投 FB 廣告招募「開店店家」加入 OP。從 DB 撈現有活躍店家做成受眾包 CSV → 建自訂受眾 → 產類似受眾（Lookalike）。合規已確認。

### 討論脈絡與關鍵決策
1. **釐清對象**：目標是「店家主管」→ 種子表是 `store`，**不是 `member`**（member 是向店家買東西的**買家**，投錯對象白花錢）。這是第一個要打通的觀念。
2. **策略校正**：DB 只有「已加入」的店家 → 他們不是投放對象而是**種子**。正解＝上傳成自訂受眾 → 產 Lookalike 投給「相似的人」，並把種子受眾設「排除」。
3. **資料盤點**：連進 MySQL `OP_buy_DB` schema（與 repo 既有 PostgreSQL 不同源），掃 information_schema 找識別碼欄位。`store` 非測試 33,644 家，phone 覆蓋 97%、email/fb_email 各 2 成多。
4. **活躍度訊號的反轉**（本次最大轉折）：
   - 用戶原想用「登入時間」→ 查證 `user.last_login_datetime` **整欄空的**（0 筆有值，系統從沒寫入）→ 不可用
   - 比較替代訊號：`store.updated_at ≥ 2025`（3,997 家，寬鬆）vs **「2025 起有訂單」（1,178 家，最強）**
   - 結論：用「有訂單」更對——**會登入但不出單的店家對 Lookalike 沒價值，有成交的才是要複製的樣子**
5. **價值型 Lookalike**：帶每店 GMV 當 `value`，讓 Meta 找「像你的高產值店家」。GMV 查詢正好前幾天已寫好可複用。

### 產出
- `active_stores_audience.sql` — 活躍店家查詢（含活躍度訊號比較的決策留痕）
- `build_audience.py` — 清洗+格式化（電話轉 886、email 驗證遞補、去無效列）→ Meta CSV
- 實測：1,178 家活躍 → **1,142 筆可上傳**（phone 98%、email 70%、兩者皆有 786）
- CSV 輸出到 `~/Downloads/2025-2026活躍店家受眾包.csv`（**含個資，不進 git**）

### 踩坑 / 教訓
- **欄位存在 ≠ 有資料**：`last_login_datetime` 有欄位卻整欄空，一定要先 `MIN/MAX/COUNT` 查證再用，否則會做出全空的過濾
- **電話資料很髒**：混國際號、缺前導 0、有殘留引號字元 → 清洗要涵蓋多種 case
- **PII 安全**：CSV 含店家 email/電話 → `.gitignore` 排除 `*.csv`；`store` 表的 fb_token/app_secret 等機敏欄位絕不 SELECT 進 CSV

### 相關
上游同 schema 的 GMV 排名查詢（2026-07 店家 GMV Top 200）；連線用 DBeaver 本機憑證 `your_db_user`

---

## 📌 一句話總結
從業務同事「我要看 KOL 還沒付款的單」一個小需求開始，**4 個 SQL 版本迭代**，最後解出能用「時間欄位有無值」一次判斷訂單目前處在哪個流程階段，並衍生出 KOL 月度統計、財務月結兩個分支報表。

---

## 🎯 最初需求（2026-03）

業務同事提的：
> 想要定期抓取「KOL 下訂後廠商還沒回填的名單」（訂單狀態＝待確認）。

延伸到完整需求：
1. **待確認** — KOL 下訂、廠商未確認
2. **待付款** — 廠商確認、KOL 未付款
3. **待出貨** — KOL 付款、廠商未出貨
4. **已取消** — 過期未付款被自動取消

---

## 🛤️ SQL 迭代歷程

### 版本 1: `合併訂單狀態查詢.sql`
**作法**：用 `supplier_status` 欄位直接判斷
```sql
case 
  when o.supplier_status = 'init' then '待確認'
  when o.supplier_status = 'unpaid' then '待付款'
  when o.supplier_status = 'undelivered' then '待出貨'
  ...
end as "訂單狀態"
```
**問題**：`supplier_status` 不夠精細，有些「待付款」其實沒到過「廠商確認」階段（中途異常）。

### 版本 2: `合併訂單狀態查詢_時間判斷版.sql`
**改進**：改用「時間欄位有無值」判斷
- `created_at` = 送出訂單時間
- `confirmed_at` = 廠商確認時間
- `payments.paid_at` = 付款時間

```sql
-- 若 confirmed_at 為 null → 還沒到「待付款」
-- 若 paid_at 為 null → 還沒付
```

**問題**：已取消的訂單會混在裡面，且取消時間沒被表達出來。

### 版本 3: `整合訂單狀態查詢_完整版.sql`
**改進**：用 `UNION ALL` 分兩部分查
- 第一部分：未取消的訂單（init / unpaid / undelivered）
- 第二部分：已取消的訂單，把「訂單付款截止時間」當作取消時間

**問題**：UNION 排序不穩定，需要外層包子查詢再排序。

### 版本 4: `整合訂單狀態查詢_最終版.sql` ⭐ 推薦
**最終解**：
```sql
select * from (
  -- Part A: 待確認 / 待付款 / 待出貨
  select ..., null as 訂單付款截止時間 from orders o
  where o.supplier_status in ('init', 'unpaid', 'undelivered')
  
  union all
  
  -- Part B: 已取消
  select ..., o.cancelled_at as 訂單付款截止時間 from orders o
  where o.supplier_status = 'cancelled'
) sub
order by 送出訂單時間點 asc;
```

特性：
- 排除 `is_test = true` 的測試店家
- 只抓 `2026-01-01` 之後的訂單
- 用台北時區呈現所有時間欄位
- 從舊到新排序

---

## 🌿 分支需求 1: KOL 月度統計

`kol_monthly_statistics.sql`

**業務問題**：要看每個 KOL 每個月帶來多少訂單金額、占比多少、誰是第一名。

**SQL 結構（CTE）**：
```sql
with kol_monthly as (
  -- 月份 + KOL 加總
  select to_char(p.paid_at, 'YYYY-MM') as 月份,
         min(retailer_stores.name) as KOL名稱,
         count(distinct o.id) as 當月訂單數量,
         sum(oi.suppliable_quantity * cs.campaign_price) as 金額加總
  ...
  group by 月份, retailer
),
month_total as (
  -- 月份總金額
  select 月份, sum(金額加總) as 當月全KOL加總金額 ...
),
ranked as (
  -- 排名
  select *, rank() over(partition by 月份 order by 金額加總 desc) as 排行名次
  from kol_monthly join month_total using(月份)
)
select 排行名次, 月份, KOL名稱, 當月訂單數量, 金額加總,
       round(金額加總 * 100.0 / 當月全KOL加總金額, 2) as 該KOL當月總額占比,
       當月全KOL加總金額
from ranked
order by 月份 desc, 排行名次 asc;
```

---

## 🌿 分支需求 2: KOL 財務月結報表

來自 [KOL Billing SQL](<id>)

**需求**：給財務看「2026-02 整月」每筆 KOL 訂單付款明細，並**預留兩個空欄位 (`billing_1`, `billing_2`) 給財務手動填寫**。

**SQL 設計重點**：
```sql
select
  p.paid_at at time zone 'UTC' at time zone 'Asia/Taipei' as paid_at,
  p.transaction_id,
  o.slug,
  min(r_store.name) as kol_name,
  -- ↓ 預留給財務手動填寫
  null::text as billing_1,
  null::text as billing_2,
  sum(oi.suppliable_quantity * cs.campaign_price) as order_amount,
  min(s_store.name) as supplier_name
from public.payments p
join public.orders o on o.id = p.order_id
...
where p.status = 'paid'
  and p.paid_at >= '2026-02-01 00:00:00+08'::timestamptz
  and p.paid_at <  '2026-03-01 00:00:00+08'::timestamptz
group by p.paid_at, p.transaction_id, o.slug
order by p.paid_at asc;
```

**設計巧思**：
- 用 `payments.order_id` 對 `orders.id`（不要從 orders join 過去）
- 時間範圍用 `[start, end)` 半開區間避免月底重疊
- `null::text` 明確標型別，避免 spread 到 CSV 時欄位順序亂掉

---

## 🌿 分支需求 3: 訂單篩選器 UI 原型

對話中還產出了 3 個 HTML 原型，給內部團隊一個視覺化的篩選介面：
- `訂單篩選器_Bootstrap方案.html` — 第 1 版（純表格）
- `訂單篩選器_Bootstrap_Row方案.html` — 第 2 版（橫向卡片佈局）
- `訂單篩選器_Bootstrap_Row改良版.html` — 第 3 版（自動換行 + 顏色分流）

**目的**：給業務同事一個 mockup 看，討論後決定要不要做正式內部工具。

---

## 🌿 分支需求 4: 每週自動同步（weekly-paid-orders-sync）（2026-06 ~ 07）

把分支需求 2 的「KOL 財務月結 SQL」從手動跑進化成**每週一 00:00 全自動**：
抓 PostgreSQL → 寫入私人 Google Sheet（中繼站）→ Apps Script 以公司帳號身份 append 進公司 Sheet。

### 遇到的難題與方案評估

**難題 1：公司 Google Workspace 封鎖外部 service account 直寫公司 Sheet**
- 方案 A：申請公司核准 service account → 流程長、不一定過
- 方案 B ✅：**私人 Sheet 當中繼站**。Python + service account 寫私人 Sheet（可寫），私人 Sheet 分享給公司帳號，再用 Apps Script（公司帳號身份、內建時間觸發器）從私人 Sheet append 進公司 Sheet — 不需要任何額外核准

**難題 2：排程工具選擇**
- 方案 A：n8n → 用戶明確不要
- 方案 B ✅：**Mac launchd/cron 跑 Python + Apps Script 內建觸發器**，零額外依賴

**難題 3：DB 帳號**
- `n8n-auto-ms`（自動化專用帳號）對 orders 表沒 SELECT 權限（42501），等同事 GRANT
- 決定：**先用 `willie` 帳號**上線，權限開通後再切換

**難題 4：DB 在公司內網，需 VPN**
- 用戶排程前手動連 VPN；腳本連線失敗時用 **osascript 跳 Mac 系統通知**提醒檢查 VPN

### 日期視窗設計
每週一抓「上週一 ~ 上週日」，半開區間 `[上週一 00:00, 本週一 00:00)`（+08）：
- `end` = 用 weekday 回推「最近的週一 00:00」（不是執行當下時間 → 晚跑也不偏移）
- `start` = end − 7 天
- 上週的 end == 本週的 start → 首尾相接，零縫隙零重疊

### 產出
- `weekly-paid-orders-sync/fetch_and_sync.py` — 日期視窗計算、連 DB、跑 SQL、寫私人 Sheet、失敗 Mac 通知
- `weekly-paid-orders-sync/config.example.json` — 設定範本（真值 `config.json` 已 gitignore，含 DB 密碼）
- `.gitignore` 補強：`config.json`、`*service_account*.json`

### 驗證紀錄
- 2026-07-01：日期視窗計算正確（週三跑 → 正確算出 6/22~6/28）；VPN 未連時正確跳 Mac 失敗通知
- 2026-07-03：**VPN 實跑成功** — 抓到 7 筆，寫入私人 Sheet「工作表1」✅

### 2026-07-03 重大改版：覆蓋模式 → 銜接 append 模式

**背景**：用戶把私人 Sheet 還原成「完整歷史表」（2025-12 起的對帳資料），並提出新需求：
> 讀 Sheet 確認最後一筆資料 → 從 DB 抓那之後到今天的資料補上 → **不要清空，要銜接**。

原本的「每週清空重寫」邏輯從此作廢（再跑一次就會毀掉還原的歷史資料），整支改寫成銜接模式：

1. 讀 Sheet 找**全表最大付款時間**當銜接起點 + 收集所有已存在的交易序號
2. 抓 DB `[最大時間(含), 現在)` 的已付款訂單
3. 用交易序號去重後 append 到尾端，**永遠不清空**

**實測發現的坑（讀了真實資料才知道）**：
- 還原的表**不是按日期排序的**：實體最後一列是 2/26，但表中散落 113 筆 3~6 月資料（11 個亂序點）→ 銜接點必須取「全表最大日期」，不能取實體最後一列
- 表內有**手動維護結構**：分隔線文字列（「--分隔線 下方是…」）、標記「<-舊的資料-> (先保留 怕要對資料)」的保留區塊（18 筆與上方重複）、842 列只剩 J 欄 `#N/A` 的死公式殘留 → 日期解析失敗的列直接略過；去重集合收「所有 B 欄有值的列」
- Sheet 日期底層是 serial number（epoch 1899-12-30）、金額是純數字套 NT$ 格式 → 用 UNFORMATTED_VALUE 讀、USER_ENTERED 寫字串日期+數字金額即可無縫銜接

**執行結果（2026-07-03）**：
- 銜接視窗 2/26 20:46 ~ 7/3，DB 抓到 125 筆，113 筆已存在（散落的 3~6 月資料），**實補 12 筆**（6/11~6/30），append 在表尾 1039~1050 列
- 重跑驗證冪等 ✅：銜接點自動變 6/30 17:28，0 筆新增、0 筆重複

**副作用（好處）**：每次執行都是「從最後一筆接到最新」，排程漏跑幾週會自動補齊，重跑也不會重複——比原本的固定週視窗更強韌。

**第二段 Apps Script 完成（2026-07-03）：私人 Sheet → 公司 Sheet「付款成功list」**
- `weekly-paid-orders-sync/apps_script/同步公司Sheet_Code.gs`，綁在公司 Sheet 上以公司帳號身份執行（繞過 Workspace 對外部 service account 的封鎖）
- 與 Python 端同一套防護：交易序號去重（含同批去重，擋私人 Sheet 的「舊的資料」刻意重複）、插入在最新一筆正下方（不用 appendRow 加表尾）、只寫 A~H、永不清空
- 來源列過濾：A 欄要能解析成日期＋B 欄要是純英數 15 字以上，自動略過分隔線／標記／殘留列
- 防呆：公司 Sheet B 欄表頭不像交易序號欄位就中止，避免貼錯分頁寫壞資料；失敗寄 email 通知
- 排程：`createScheduledTrigger()` 建每週一 01:00 觸發（Python 端 00:00 先跑，01:00 接力）
- 部署需用戶手動：公司帳號開公司 Sheet → 擴充功能 → Apps Script → 貼上 → 跑 authorizeAndTest 授權 → 跑 createScheduledTrigger

**匯率自動填入（2026-07-06）：I 欄「December exchange rate」**
- 需求：每列依付款月份填「當月統一匯率」＝ `public.currencies` 中 `name='TWD'`、該月 `created_at` 最早的一筆 `exchange_rate`；填過就不再更新
- 實作：`RATES_SQL` 用 `distinct on (date_trunc('month', created_at))` 一次撈全部月份；既有列「I 欄空白才補」（batchUpdate、連續列合併 range）；新插入列直接帶 I 欄；該月 DB 還沒匯率就留空、下次跑自動補
- Apps Script 的 `DATA_COLUMNS` 8 → 9，匯率一併流到公司 Sheet
- 實測：補 184 格全數正確（抽驗 2025-12 ~ 2026-06 每月值）；22 格原有手填值未動，其中 14 格與「當月第一筆」規則略有出入（如 12 月手填 0.2005 vs 規則值 0.2004）——保留原值，屬財務手填
- 發現：DB 的 TWD 匯率記錄停在 2026-06-27，7 月尚無記錄 → 7 月新單 I 欄暫空，等 DB 有記錄後下次執行自動補

**部署完成（2026-07-06）：整條 pipeline 上線**
- Apps Script 已部署到公司 Sheet 並實測成功：插入 1 筆到「付款成功list」第 192 列（6 月資料公司 Sheet 本來就有，去重全擋掉，只補真正缺的 7/6 新單）——與同事既有的 `syncPaidOrders`（HandsUP GO API 增量同步，寫 `list` 分頁、狀態存 `rd專用`C2~C5，疑已停擺）**共存不互動**：貼在同專案的新腳本檔，函式/觸發器互不衝突
- launchd 排程上線：`launchd/com.example.ms-weekly-sync.plist` → `~/Library/LaunchAgents/`，每週一 00:00 跑 Python；log 在 `MS_New_BA/logs/`；`launchctl start` 實測通過
- 分工：Python（週一 00:00，需 VPN）DB → 私人 Sheet；Apps Script（週一 01:00）私人 Sheet → 公司 Sheet
- 注意：同事的 syncPaidOrders 若復活，它沒去重，公司 Sheet 可能重複（我方有去重不受影響）

**匯率稽核 + Slack 通知（2026-07-07）**
- 全表稽核 I 欄：程式填的格子 100% 符合「當月第一筆 TWD」規則；不符的全是手動遺留（手填匯率 14 格 + I 欄裡的月份標題文字列「January exchange rate」等），程式按設計不碰。稽核也確認 DB 匯率排程 7/7 復活（2026-07 = 0.1969）
- 加 Slack 通知（沿用 social-platform-toolkit TikTok 週報的 Incoming Webhook 模式）：
  - 成功訊息：新訂單筆數（時間範圍）、匯率補填格數、**跨月新匯率**提示（該月在 Sheet 首次出現匯率時）、缺匯率月份警示
  - 失敗走雙通道：Mac 通知 + Slack（`notify_fail`）
  - `config.json` 新增 `slack_webhook_url`（選填，留空靜默跳過；已 gitignore 不入 repo）
  - 跨月偵測邏輯：本次寫出的匯率月份 − Sheet 原本已有數字匯率的月份（I 欄文字標題不算）
  - webhook 已設定完成並實測（2026-07-07，Slack 回 200、用戶確認收到）：沿用既有 Slack App「GitHub Notify」的 Incoming Webhook，與 TikTok 週報同頻道；URL 只存在 gitignore 的 config.json
  - 費用確認：Incoming Webhooks 免費、無訊息量計費，速率限制約 1 則/秒，本專案每週個位數訊息遠低於限制

**追加修正（同日）：append 表尾 → 插入在最新一筆正下方**
- 用戶回報「資料只到 6/11 沒更新」——其實有更新，但 `values().append` 把 12 筆加在實體表尾（1039~1050 列），主資料區（~179 列）下方隔著 800 多列死公式殘留＋舊資料保留區，看不到
- 已把那 12 筆搬到主資料區正後方（180~191 列），並把腳本改成 `insertDimension`（在最新一筆所在列的正下方插列，`inheritFromBefore` 繼承日期/NT$ 格式）＋ `values().update` 寫入
- 教訓：**表中有手動維護的區塊時，append 表尾 ≠ 銜接主資料區**，要追蹤「最新一筆的實體列號」當插入錨點

**排程密度改版（2026-07-27）：Apps Script 週一/二 01:00 → 每小時**
- 背景：7/27（週一）00:00 Python 因 VPN 未連而失敗（log 顯示 7/13、7/14、7/20 也曾同因失敗），用戶當晚連上 VPN 手動補跑成功（補 4 筆 7/23 訂單，插在私人 Sheet 199~202 列）
- 用戶提問：「Apps Script 是不是要定密度高一點？這次現在才連 VPN，甚至可能明天才想到」
- 分析：現行設計（週一+週二 01:00）只保到「週二凌晨前補跑」；若週二 01:00 後才補跑 Python，公司 Sheet 要**等下週一**才更新——真實漏洞
- 決策：Apps Script 端**不需 VPN、有交易序號去重、沒新資料就直接結束**，密度拉高零成本 → 改 `everyHours(1)` 每小時跑；Python 端維持週一+週二 00:00 不變（用戶先前已拒絕每天跑，因需要手動連 VPN）
- 配套：加失敗通知冷卻 `NOTIFY_COOLDOWN_HOURS: 6`（Script Properties 記上次寄信時間），避免改每小時後持續故障每小時寄一封信；補跑捷徑完成通知文字同步改「公司 Sheet 最慢 1 小時內自動接上」（repo + 桌面兩份）
- ⚠️ **部署待用戶手動**：公司帳號開公司 Sheet → 擴充功能 → Apps Script → 貼上新版 `同步公司Sheet_Code.gs` → 執行 `createScheduledTrigger`（會自動清掉舊觸發器再重建）。未部署前舊排程（週一/二 01:00）照常運作，本次補的 4 筆會在 7/28（週二）01:00 自動進公司 Sheet

**排程再修正（2026-07-28）：每小時 → 週日/一/二 × 凌晨+中午（6 次/週）**
- 用戶看過每小時版後改主意：「不要每小時，會增加我們 DB 活動量。週日+週一+週二：午夜/中午各跑一次」
- 已向用戶說明：Apps Script 這段其實**不碰 DB**（只讀私人 Sheet、寫公司 Sheet），連 DB 的只有 Python 端——但尊重用戶決定，照 6 次/週實作（此事實已寫進 CONFIG 註解留痕）
- 實作：`SCHEDULE_WEEKDAYS: [SUNDAY, MONDAY, TUESDAY]` × `SCHEDULE_HOURS: [1, 12]`，`createScheduledTrigger` 雙迴圈建 6 個每週觸發器
- 凌晨場定 **01:00 不是 00:00**：週一/二要接在 Python 端 00:00 之後（Apps Script `atHour(0)` 會在 0~1 點間隨機分鐘觸發，可能搶在 Python 寫完之前）；中午場 12:00
- 失敗通知冷卻 6 小時保留（凌晨+中午連續故障只寄一封）
- 涵蓋範圍：漏跑後只要在**週二中午前**補跑都接得上同事 14:00 看表；若週三以後才補跑，公司 Sheet 等到週日凌晨接上（比每小時版慢，但用戶接受）
- 補跑捷徑通知文字再更新（repo + 桌面）；部署方式同上（貼上 + 重跑 createScheduledTrigger）

---

## 💡 關鍵決策回顧

| 時間 | 決策 | 為什麼 |
|---|---|---|
| 2026-03 | SQL 用「時間欄位有無值」而非 `status` | 跨流程節點更精確 |
| 2026-03 | UNION ALL 分流取消訂單 | 取消時間獨立呈現 |
| 2026-03 | 外層子查詢 + ORDER BY | UNION 後排序穩定 |
| 2026-03 | KOL 月度用 CTE 三段 | 可讀性 + 占比計算 |
| 2026-04 | 加 `billing_1/billing_2` 空欄 | 配合財務作業流程 |
| 2026-04 | `null::text` 明確型別 | CSV 匯出穩定 |
| 2026-06 | 私人 Sheet 當中繼站 + Apps Script 二段式寫入 | 公司 Workspace 封鎖外部 service account 直寫 |
| 2026-06 | 排程用 launchd/cron，不用 n8n | 用戶決定，零額外依賴 |
| 2026-06 | 日期視窗用 weekday 回推最近週一 | 晚跑也不偏移，零縫隙零重疊 |
| 2026-07 | DB 帳號先用 willie | n8n-auto-ms 的 SELECT 權限還在等 GRANT |
| 2026-07 | 覆蓋模式改銜接 append 模式 | 私人 Sheet 還原成完整歷史表，不能再清空 |
| 2026-07 | 銜接點取全表最大日期 + 交易序號全表去重 | 表不按日期排序、夾雜手動分隔線與保留區塊 |

---

## 🧯 踩坑 Top 6

1. **`supplier_status` 不夠精細** — 改用時間欄位有無值
2. **UNION ALL 不排序** — 包子查詢再 order by
3. **時區沒轉 → 報表時間亂** — 一律 `at time zone 'UTC' at time zone 'Asia/Taipei'`
4. **測試店家會混進來** — 必加 `and stores.is_test = false`
5. **半開區間 `[start, end)`** — 月底重疊問題
6. **`payments.order_id` vs `orders.id` 方向** — 用 payments 過來 join，不要反過來

---

## 📚 完整對話索引

- [KOL Billing SQL（加 billing 欄位）](<id>)
- [Meta + SQL KOL 統計（中段）](<id>) — KOL 月度統計起源

---

## 🚧 未完成 / 未來想做

- [ ] weekly-paid-orders-sync：Apps Script 第二段（私人 Sheet → 公司 Sheet append + 去重，等公司 Sheet tab 名稱）
- [ ] weekly-paid-orders-sync：launchd 排程（每週一 00:00）+ Apps Script 時間觸發器
- [ ] weekly-paid-orders-sync：n8n-auto-ms 權限開通後把 DB 帳號從 willie 切過去
- [ ] 把 SQL 包進 stored procedure 或 view
- [ ] 加 unit test（用 sample data）
- [ ] 整合 dbt 做版本化資料模型
- [ ] 改成 view 後接 Google Sheet 直連
- [ ] 訂單篩選器 UI 從 prototype 變正式工具（Vue / React）
- [ ] 加 row-level security（KOL 只能看自己的單）
