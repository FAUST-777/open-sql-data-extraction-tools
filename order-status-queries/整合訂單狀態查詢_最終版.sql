-- 整合查詢：抓取所有訂單並顯示歷史進程
-- 根據時間欄位判斷訂單狀態
-- 條件：
-- 1. 排除測試訂單
-- 2. 只抓取 2026-01-01 00:00:00（台灣時間）之後的訂單
-- 3. 顯示所有時間欄位（送出訂單時間點、廠商回填日時間、訂單付款時間、訂單付款截止時間）
-- 4. 邏輯：先抓取待確認/待付款/待出貨，再獨立抓取已取消訂單的「訂單付款截止時間」來覆蓋
-- 排序：以「送出訂單時間點」從舊到新

-- 用子查詢包裝整個 UNION ALL 查詢，然後在外面排序
select * from (
-- 第一部分：抓取待確認、待付款、待出貨的訂單（不包含已取消）
select
    o.slug as order_id,
    min(retailer_stores."name") as kol_name,
    sum(oi.suppliable_quantity * cs.campaign_price) as order_amount,
    min(supplier_stores."name") as supplier_name,
    min(campaigns.slug) as campaign_id,
    min(campaigns.title) as campaign_name,
    -- 送出訂單時間點（待確認）：所有訂單都有
    o.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "送出訂單時間點",
    -- 廠商回填日時間（待付款）：待付款和待出貨狀態才有
    o.confirmed_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "廠商回填日時間",
    -- 訂單付款時間（待出貨）：待出貨狀態才有
    min(payments.paid_at) AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "訂單付款時間",
    -- 訂單付款截止時間：第一次查詢不顯示（null）
    null::timestamp with time zone as "訂單付款截止時間",
    -- 根據 supplier_status 和時間欄位判斷訂單狀態
    case 
        -- 待出貨：supplier_status = 'undelivered' 且「訂單付款時間」有值
        when o.supplier_status = 'undelivered' and min(payments.paid_at) is not null then '待出貨'
        -- 待付款：supplier_status = 'unpaid' 且「廠商回填日時間」有值
        when o.supplier_status = 'unpaid' and o.confirmed_at is not null then '待付款'
        -- 待確認：supplier_status = 'init' 且只有「送出訂單時間點」有值
        when o.supplier_status = 'init' and o.created_at is not null then '待確認'
        else '未知狀態'
    end as "訂單狀態"
from orders o
-- order items（用於計算訂單金額）
left join order_items oi on oi.order_id = o.id
left join campaign_sku cs on cs.id = oi.campaign_sku_id 
-- payment（用於取得付款時間，待出貨需要）
left join payments on payments.order_id = o.id 
    and payments.paid_at is not null
-- supplier
left join campaign_retailer cr on cr.id = o.campaign_retailer_id
left join campaigns on campaigns.id = cr.campaign_id 
left join suppliers on suppliers.id = campaigns.supplier_id
join stores supplier_stores on supplier_stores.id = suppliers.store_id
    and supplier_stores.is_test = false
-- retailer(kol)
left join retailers on retailers.id = cr.retailer_id
join stores retailer_stores on retailer_stores.id = retailers.store_id  
    and retailer_stores.is_test = false
-- 排除測試訂單：確保廠商和 KOL 的 store 都不是測試帳號
-- 只抓取 2026-01-01 00:00:00（台灣時間）之後的訂單
-- 排除已取消的訂單（已取消會在第二部分單獨處理）
where o.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' >= '2026-01-01 00:00:00'
    and o.supplier_status in ('init', 'unpaid', 'undelivered')
group by o.id, o.slug, o.created_at, o.confirmed_at, o.supplier_status

union all

-- 第二部分：獨立抓取已取消的訂單，只顯示「訂單付款截止時間」
select
    o.slug as order_id,
    min(retailer_stores."name") as kol_name,
    sum(oi.suppliable_quantity * cs.campaign_price) as order_amount,
    min(supplier_stores."name") as supplier_name,
    min(campaigns.slug) as campaign_id,
    min(campaigns.title) as campaign_name,
    o.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "送出訂單時間點",
    o.confirmed_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "廠商回填日時間",
    null::timestamp with time zone as "訂單付款時間",
    o.payment_expired_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "訂單付款截止時間",
    '已取消' as "訂單狀態"
from orders o
-- order items（用於計算訂單金額）
join order_items oi on oi.order_id = o.id
join campaign_sku cs on cs.id = oi.campaign_sku_id 
-- supplier
left join campaign_retailer cr on cr.id = o.campaign_retailer_id
left join campaigns on campaigns.id = cr.campaign_id 
left join suppliers on suppliers.id = campaigns.supplier_id
join stores supplier_stores on supplier_stores.id = suppliers.store_id
    and supplier_stores.is_test = false
-- retailer(kol)
left join retailers on retailers.id = cr.retailer_id
join stores retailer_stores on retailer_stores.id = retailers.store_id  
    and retailer_stores.is_test = false
-- 只抓取已取消的訂單
where o.supplier_status = 'canceled'
    and o.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' >= '2026-01-01 00:00:00'
group by o.id, o.slug, o.created_at, o.confirmed_at, o.payment_expired_at
) as combined_orders
order by 7 asc;
