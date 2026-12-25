-- 店家 GMV 排名（2026 上半年 Top N）— MySQL OP_buy_DB schema
-- 用途：找高產值店家；GMV 可回填當 Meta 受眾包的 value 欄位
-- 全部取整數、只算 TWD、排除加總<=0、按 GMV 加總排序取前 200
SELECT
    s.id AS store_id,
    s.name AS store_name,
    sk.name AS store_kind_name,
    IF(
        sk.fb_group_id = '',
        '',
        CASE
            WHEN sk.kind = 0 THEN CONCAT('https://www.facebook.com/groups/', sk.fb_group_id)
            WHEN sk.kind = 1 THEN CONCAT('https://www.facebook.com/', sk.fb_group_id)
            WHEN sk.kind = 6 THEN CONCAT('https://www.instagram.com/', sk.name)
            ELSE ''
        END
    ) AS fb_url,
    COALESCE(sp.currency, 'TWD') AS currency,
    ROUND(SUM(CASE WHEN DATE_FORMAT(olp.created_at, '%Y%m') = '202601' THEN olp.price ELSE 0 END)) AS gmv_202601,
    ROUND(SUM(CASE WHEN DATE_FORMAT(olp.created_at, '%Y%m') = '202602' THEN olp.price ELSE 0 END)) AS gmv_202602,
    ROUND(SUM(CASE WHEN DATE_FORMAT(olp.created_at, '%Y%m') = '202603' THEN olp.price ELSE 0 END)) AS gmv_202603,
    ROUND(SUM(CASE WHEN DATE_FORMAT(olp.created_at, '%Y%m') = '202604' THEN olp.price ELSE 0 END)) AS gmv_202604,
    ROUND(SUM(CASE WHEN DATE_FORMAT(olp.created_at, '%Y%m') = '202605' THEN olp.price ELSE 0 END)) AS gmv_202605,
    ROUND(SUM(CASE WHEN DATE_FORMAT(olp.created_at, '%Y%m') = '202606' THEN olp.price ELSE 0 END)) AS gmv_202606,
    ROUND(SUM(olp.price) / 6) AS GMV_AVG,
    ROUND(SUM(olp.price))     AS GMV_Total
FROM order_list_payment olp
JOIN `group` g ON g.id = olp.group_id
JOIN store s ON s.id = g.store_id
JOIN store_kind sk ON sk.id = g.store_kind_id
LEFT JOIN store_profiles sp ON sp.store_id = s.id
WHERE olp.created_at >= '2026-01-01'
  AND olp.created_at <  '2026-07-01'
  AND s.is_test = 0
  AND COALESCE(sp.currency, 'TWD') = 'TWD'
GROUP BY s.id, sk.id
HAVING GMV_Total > 0
ORDER BY GMV_Total DESC
LIMIT 200;
