-- 合併查詢：抓取所有歷史訂單
-- 訂單狀態直接從 orders 表的 supplier_status 欄位取得
-- 排序：以「送出訂單時間點」從舊到新

select
    o.slug as order_id,
    min(retailer_stores."name") as kol_name,
    sum(oi.suppliable_quantity * cs.campaign_price) as order_amount,
    min(supplier_stores."name") as supplier_name,
    min(campaigns.slug) as campaign_id,
    min(campaigns.title) as campaign_name,
    -- 送出訂單時間點：所有狀態都有
    o.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "送出訂單時間點",
    -- 廠商回填日時間：unpaid 和 undelivered 狀態才有
    case 
        when o.supplier_status in ('unpaid', 'undelivered') 
        then o.confirmed_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei'
        else null
    end as "廠商回填日時間",
    -- 訂單付款時間：undelivered 狀態才有
    case 
        when o.supplier_status = 'undelivered' 
        then min(payments.paid_at) AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei'
        else null
    end as "訂單付款時間",
    -- 訂單付款截止時間：unpaid 和 canceled 狀態才有
    case 
        when o.supplier_status in ('unpaid', 'canceled') 
        then o.payment_expired_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei'
        else null
    end as "訂單付款截止時間",
    -- 訂單狀態：直接從 orders 表的 supplier_status 欄位取得
    o.supplier_status as "訂單狀態"
from orders o
-- order items（用於計算訂單金額）
left join order_items oi on oi.order_id = o.id
left join campaign_sku cs on cs.id = oi.campaign_sku_id 
-- payment（用於取得付款時間）
left join payments on payments.order_id = o.id 
    and payments.paid_at is not null
-- supplier
left join campaign_retailer cr on cr.id = o.campaign_retailer_id
left join campaigns on campaigns.id = cr.campaign_id 
left join suppliers on suppliers.id = campaigns.supplier_id
left join stores supplier_stores on supplier_stores.id = suppliers.store_id
-- retailer(kol)
left join retailers on retailers.id = cr.retailer_id
left join stores retailer_stores on retailer_stores.id = retailers.store_id
-- 排除測試訂單：確保廠商和 KOL 的 store 都不是測試帳號
-- 只抓取 2026-02-02 00:00:00（台灣時間）之後的訂單
where (supplier_stores.id is null or supplier_stores.is_test = false)
    and (retailer_stores.id is null or retailer_stores.is_test = false)
    and o.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' >= '2026-02-02 00:00:00'
group by o.id, o.slug, o.created_at, o.confirmed_at, o.payment_expired_at, o.supplier_status
-- 排除訂單金額為 0 的訂單
having sum(oi.suppliable_quantity * cs.campaign_price) > 0
-- 排序：以「送出訂單時間點」從舊到新
order by o.created_at asc;
