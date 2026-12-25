# Meta 受眾包：2025-2026 活躍店家

從 OP DB 撈現有**活躍店家主管**，做成 Meta 顧客名單 CSV → 建自訂受眾 → 產**類似受眾（Lookalike）**招募更多相似店家開店。

> ⚠️ 合規：上傳客戶資料前需確認服務條款/隱私政策已涵蓋「行銷使用／提供廣告平台」同意基礎（已於 2026-07 確認）。

## 核心觀念

- **對象是店家主管，不是買家**。種子名單＝現有店家（`store`），用來找「更多像他們的人」。`member`（買家）投錯對象會白花預算。
- **活躍度用「有訂單」定義，不是登入時間**——`user.last_login_datetime` 整欄空的（系統從沒寫入）；改用「2025 起有實際訂單」＝真的有在做生意，訊號更強。
- **價值型 Lookalike**：帶每店 GMV 當 `value`，Meta 會找「像你的**高產值**活躍店家」，拉新品質更好。

## 資料來源

- DB：OP MySQL `<DB_HOST>:3306`，schema `OP_buy_DB`（⚠️ 與 repo 其他 PostgreSQL SQL 不同源）
- 主表 `store`（非測試店家 33,644 家）；活躍過濾 join `group` → `order_list_payment`
- 憑證：`your_db_user` 帳號（存 DBeaver 本機 / private-credentials-vault），**不入 repo**

## 產出規格（Meta 顧客名單）

CSV 標頭：`email,phone,fn,country,extern_id,value`

| 欄位 | 來源 | 清洗 |
|---|---|---|
| email | `store.email` →（空則）`fb_email` | 小寫、去空白、格式驗證 |
| phone | `store.phone` | 轉國碼格式 `886…`（處理 09xx／缺前導0／市話／既有國際號／髒引號）|
| fn | `fb_name` →（空則）`name` | 小寫、正規化空白 |
| country | 固定 `tw` | |
| extern_id | `store.id` | 配對加分 |
| value | 2025 起累計 GMV | 做 value-based lookalike |

實測：1,178 家活躍 → 清洗後 **1,142 筆可上傳**（含 phone 98%、email 70%、兩者皆有 786）。

### 欄位代號說明（Meta 標準）

`email` / `phone` 是主要識別碼（Meta 最低只要其中一個就能配對）；其餘是加分欄，非必填但多給就多一分 match：

- **`fn`（First Name，名字）**：輔助配對線索。Meta 拿資料去對用戶庫時 email/電話是主力，姓名多一欄可把「只有 email 的 40~60% 配對率」往上拉。本專案放**店家名稱**（`fb_name` 優先、否則 `store.name`）；中文名難拆姓/名，故只填 `fn`、`ln` 留空。上傳時 Meta 自動小寫化再 SHA-256 雜湊比對。
- **`extern_id`（External ID，你自己的用戶 ID）**：這裡放 **`store_id`**。兩個作用——(1) **配對加分**：未來若同店家經其他管道（如 Conversions API）回傳同樣 extern_id，Meta 能串成同一人；(2) **去重與回溯**：每列有唯一 store_id，事後要核對「這批名單對到哪些店家／誰進了 Lookalike 種子」時，靠它對回 DB。
- **`country`**：固定 `tw`，兩碼小寫。
- **`value`**：顧客價值，做 value-based lookalike 用（見上表）。

## 執行

```bash
export MYSQL_USER='your_db_user'
export MYSQL_PW='...'          # 從 DBeaver 本機憑證 / private-credentials-vault 取
python3 build_audience.py       # 需 pymysql
```

輸出：`~/Downloads/2025-2026活躍店家受眾包.csv`

## 上傳步驟（Ads Manager）

1. 受眾 → 建立自訂受眾 → **顧客名單** → 上傳 CSV（欄位自動辨識，`value` 標為「顧客價值」）
2. 用它建**類似受眾**（台灣 1%）
3. 廣告投給類似受眾，並把這份自訂受眾設為**排除**（已加入的店家別再投）

上傳為網頁端自動 SHA-256 雜湊，明文不離開本機，不用自己 hash。

## ⚠️ 安全

- **CSV 含店家個資（email/電話），永不進 git**（見 `.gitignore` 的 `*.csv`）。用完上傳後從下載夾移除，勿留雲端同步夾。
- `store` 表有大量高機敏欄位（`fb_token`/`fb_app_secret`/`fb_messager_bot_token`…）——受眾包只 SELECT 識別碼欄位，這些 token 絕不進 CSV。
