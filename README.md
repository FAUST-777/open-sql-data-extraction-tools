# sql-data-extraction-tools

> 公司資料庫的 SQL 查詢工具集：訂單狀態、KOL 月度統計、財務月結報表

## 🎯 用途

從公司資料庫撈出業務報表需要的數據：
- **訂單狀態查詢**（PostgreSQL）— 待確認 / 待付款 / 待出貨 / 已取消的完整訂單分流
- **KOL 月度統計** — 每月 KOL 排行、訂單金額占比
- **財務月結報表** — KOL 付款明細 + 預留 billing 欄位給財務手填
- **Meta 受眾包**（`meta-audience-package/`，MySQL OP_buy_DB）— 活躍店家 → FB 廣告類似受眾種子 + 店家 GMV 排名

## 🗂️ 結構

```
sql-data-extraction-tools/
├── order-status-queries/        # 訂單狀態系列 SQL（4 個迭代版本）
│   ├── 合併訂單狀態查詢.sql
│   ├── 合併訂單狀態查詢_時間判斷版.sql
│   ├── 整合訂單狀態查詢_完整版.sql
│   └── 整合訂單狀態查詢_最終版.sql       ← ✅ 推薦使用
├── kol-monthly-stats/           # KOL 月度統計
│   └── kol_monthly_statistics.sql
├── ui-prototypes/               # 篩選器 UI 原型（HTML/Bootstrap）
│   ├── 訂單篩選器_Bootstrap方案.html
│   ├── 訂單篩選器_Bootstrap_Row方案.html
│   └── 訂單篩選器_Bootstrap_Row改良版.html
└── docs/                        # 需求文件 + 技術說明
    ├── 訂單狀態資料抓取需求.md
    ├── 各狀態正確SQL查詢.md
    ├── 整合訂單狀態查詢設計.md (若有)
    ├── 測試訂單判斷說明.md
    ├── 訂單篩選器_技術說明.md
    └── 訂單篩選器狀態紀錄.md
```

## 🗄️ 資料庫 Schema

PostgreSQL，主要 table：

| Table | 用途 |
|---|---|
| `orders` | 訂單主檔 (`slug`, `supplier_status`, `created_at`, `confirmed_at`) |
| `order_items` | 訂單明細 (`suppliable_quantity`) |
| `payments` | 付款 (`paid_at`, `transaction_id`, `status`) |
| `campaign_sku` | 活動商品 (`campaign_price`) |
| `campaign_retailer` | 活動 + KOL 關聯 |
| `campaigns` | 活動 (`slug`, `title`) |
| `retailers` ↔ `stores` | KOL 資訊 |
| `suppliers` ↔ `stores` | 供應商資訊 |

## 🚀 使用方式

```bash
# 1. 連到公司 PostgreSQL（DBeaver / TablePlus / psql）
# 2. 開對應 .sql 檔
# 3. 視需求改時間範圍 / KOL 名稱 / supplier_status
# 4. 執行 → 匯出 CSV
# 5. (可選) 把 CSV 餵給 marketing-insights-pipeline 的 Apps Script 自動覆蓋 Sheet
```

## ⚠️ 注意

- 所有 SQL **預設排除 `is_test = false`** 的店家
- 時間欄位都從 UTC 轉 Asia/Taipei（`AT TIME ZONE`）
- 訂單金額 = `suppliable_quantity * campaign_price`
- **不要把 production DB credentials commit 進來**

## 📜 開發歷程

完整的設計決策、踩坑紀錄、SQL 迭代過程 → 看 [HISTORY.md](./HISTORY.md)

## 🔗 相關專案

- [`marketing-insights-pipeline`](https://github.com/FAUST-777/marketing-insights-pipeline) — 把 SQL 結果寫進 Google Sheet
- [`sql-data-analysis-models`](https://github.com/FAUST-777/sql-data-analysis-models) — 後續分析建模
- [`n8n-marketing-workflows`](https://github.com/FAUST-777/n8n-marketing-workflows) — 用 n8n 排程跑這些 SQL
