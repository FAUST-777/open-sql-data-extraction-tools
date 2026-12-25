-- 合併查詢：抓取所有歷史訂單（根據時間欄位判斷訂單狀態）
-- 根據時間欄位是否存在來判斷訂單狀態
-- 條件：
-- 1. 排除測試訂單
-- 2. 只抓取 2026-02-02 00:00:00（台灣時間）之後的訂單
-- 3. 排除訂單金額為 0 的訂單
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
    o.confirmed_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "廠商回填日時間",
    -- 訂單付款時間：undelivered 狀態才有
    min(payments.paid_at) AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "訂單付款時間",
    -- 訂單付款截止時間：unpaid 和 canceled 狀態才有
    o.payment_expired_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "訂單付款截止時間",
    -- 根據時間欄位判斷訂單狀態
    case 
        -- 優先級最高：如果「訂單付款截止時間」有值，則為「已取消」
        when o.payment_expired_at is not null then '已取消'
        -- 如果「送出訂單時間點」+「廠商回填日時間」+「訂單付款時間」都有值，則為「待出貨」
        when o.created_at is not null 
            and o.confirmed_at is not null 
            and min(payments.paid_at) is not null 
        then '待出貨'
        -- 如果「送出訂單時間點」+「廠商回填日時間」有值（但「訂單付款時間」沒有），則為「待付款」
        when o.created_at is not null 
            and o.confirmed_at is not null 
            and min(payments.paid_at) is null
        then '待付款'
        -- 如果只有「送出訂單時間點」有值，則為「待確認」
        when o.created_at is not null 
            and o.confirmed_at is null
            and min(payments.paid_at) is null
            and o.payment_expired_at is null
        then '待確認'
        else '未知狀態'
    end as "訂單狀態"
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
-- 邏輯：如果 store 存在，則必須 is_test = false；如果 store 不存在（null），則包含該訂單
where (supplier_stores.id is null or supplier_stores.is_test = false)
    and (retailer_stores.id is null or retailer_stores.is_test = false)
    -- 只抓取 2026-02-02 00:00:00（台灣時間）之後的訂單
    and o.created_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' >= '2026-02-02 00:00:00'
group by o.id, o.slug, o.created_at, o.confirmed_at, o.payment_expired_at
-- 排除訂單金額為 0 的訂單
having sum(oi.suppliable_quantity * cs.campaign_price) > 0
-- 排序：以「送出訂單時間點」從舊到新
order by o.created_at asc;
