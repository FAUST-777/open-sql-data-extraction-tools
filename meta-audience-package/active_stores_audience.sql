-- =====================================================================
-- Meta 受眾包：2025-2026 活躍店家（招募 FB 開店店家用的類似受眾種子）
-- 資料庫：OP MySQL（OP_buy_DB schema，<DB_HOST>:3306）
--   ⚠️ 注意：本 repo 其他 SQL 是 PostgreSQL；這支是 MySQL OP_buy_DB DB
-- 對象：現有活躍「店家主管」→ 做 Lookalike 找更多相似店家
--   ❌ 不是 member（那是向店家買東西的買家，投錯對象）
-- 活躍定義：2025-01-01 起有實際訂單（比登入時間可靠——
--   last_login_datetime 整欄是空的，系統從沒寫入，不能用）
-- =====================================================================

SELECT
    s.id          AS store_id,     -- → Meta extern_id
    s.name        AS store_name,   -- → fn（fb_name 優先，見清洗腳本）
    s.fb_name,
    s.email,                       -- → email（優先）
    s.fb_email,                    -- → email（遞補）
    s.phone,                       -- → phone（需清洗轉 886，見腳本）
    ROUND(SUM(olp.price)) AS gmv   -- → value（2025 起累計 GMV，做 value-based lookalike）
FROM store s
JOIN `group` g            ON g.store_id = s.id
JOIN order_list_payment olp ON olp.group_id = g.id
WHERE s.is_test = 0
  AND olp.created_at >= '2025-01-01'
GROUP BY s.id;

-- 產出：1,178 家活躍店家（清洗剔除無識別碼者後 1,142 筆可上傳）
-- CSV 格式化與清洗交給 build_audience.py（電話轉 886、email 驗證、去無效列）

-- ---------------------------------------------------------------------
-- 決策留痕：活躍度訊號比較（為什麼選「有訂單」而非「登入時間」）
-- ---------------------------------------------------------------------
-- 登入時間（不可用，整欄空）：
--   SELECT MIN(last_login_datetime), MAX(last_login_datetime),
--          SUM(last_login_datetime IS NOT NULL) FROM user;   -- → NULL, NULL, 0
--
-- store 資料異動（寬鬆，3,997 家）：
--   SELECT SUM(is_test=0 AND updated_at >= '2025-01-01') FROM store;
--
-- 有訂單（最強，1,178 家）← 採用：
--   SELECT COUNT(DISTINCT s.id) FROM store s
--   JOIN `group` g ON g.store_id=s.id
--   JOIN order_list_payment olp ON olp.group_id=g.id
--   WHERE s.is_test=0 AND olp.created_at >= '2025-01-01';
