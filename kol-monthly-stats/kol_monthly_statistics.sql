-- KOL 每月訂單金額統計（依付款時間）
-- 欄位：最後抓取時間 / 月份 / 排行名次 / KOL名稱 / 金額加總 / 該KOL當月總額占比% / 當月全KOL加總金額

with kol_monthly as (
    select
        -- 月份（從付款時間提取，轉成台北時間）
        to_char(
            p.paid_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei',
            'YYYY-MM'
        ) as "月份",
        -- KOL 名稱
        min(retailer_stores."name") as "KOL名稱",
        -- 該 KOL 當月訂單數量
        count(distinct o.id) as "當月訂單數量",
        -- 該 KOL 當月總金額
        sum(oi.suppliable_quantity * cs.campaign_price) as "金額加總"
    from orders o
    join order_items oi on oi.order_id = o.id
    join campaign_sku cs on cs.id = oi.campaign_sku_id
    join payments p on p.order_id = o.id and p.paid_at is not null
    left join campaign_retailer cr on cr.id = o.campaign_retailer_id
    left join retailers on retailers.id = cr.retailer_id
    join stores retailer_stores on retailer_stores.id = retailers.store_id
        and retailer_stores.is_test = false
    where p.paid_at >= '2026-01-01 00:00:00'::timestamp
    group by
        to_char(
            p.paid_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei',
            'YYYY-MM'
        ),
        retailer_stores."name"
),
monthly_totals as (
    -- 計算每個月的全 KOL 加總金額
    select
        "月份",
        sum("金額加總") as "當月全KOL加總金額"
    from kol_monthly
    group by "月份"
),
ranked_kol as (
    -- 計算每個月內每個 KOL 的排行名次
    select
        km."月份",
        km."KOL名稱",
        km."當月訂單數量",
        km."金額加總",
        mt."當月全KOL加總金額",
        -- 排行名次（金額由高到低，相同金額相同名次）
        dense_rank() over (
            partition by km."月份"
            order by km."金額加總" desc
        ) as "排行名次"
    from kol_monthly km
    join monthly_totals mt on mt."月份" = km."月份"
)
select
    -- 最後抓取時間（當前時間，轉成台北時間）
    current_timestamp AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "最後抓取時間",
    rk."月份",
    rk."排行名次",
    rk."KOL名稱",
    rk."當月訂單數量",
    rk."金額加總",
    -- 該 KOL 當月總額占比（四捨五入到小數點後 2 位）
    round(
        (rk."金額加總"::numeric / rk."當月全KOL加總金額"::numeric * 100)::numeric,
        2
    ) as "該KOL當月總額占比%",
    rk."當月全KOL加總金額"
from ranked_kol rk
order by rk."月份" asc, rk."排行名次" asc
;
