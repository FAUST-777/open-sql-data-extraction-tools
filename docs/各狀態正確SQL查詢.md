# 各狀態正確 SQL 查詢（參考用）

## 1. 待確認（supplier_status = 'init'）

**說明**：KOL 下訂商品數量後，廠商還沒回填的名單

```sql
select
	o.created_at at TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "KOL 送出訂單時間點",
    o.slug as order_id,
    min(retailer_stores."name") as kol_name,
    min(supplier_stores."name") as supplier_name,
    min(campaigns.slug) as campaign_id,
    min(campaigns.title) as campaign_name
from orders o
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
-- two version orders 
where o.supplier_status in ('init')
group by o.id
order by o.created_at asc
;
```

**特點**：
- 沒有 join `order_items`（不需要計算金額）
- 只顯示「KOL 送出訂單時間點」
- 沒有「廠商回填日時間」、「訂單付款時間」、「訂單付款截止時間」

---

## 2. 待付款（supplier_status = 'unpaid'）

**說明**：Supplier 回填後，KOL 還沒付款的訂單

```sql
select
	o.confirmed_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "廠商回填日時間",
	o.payment_expired_at AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "訂單付款截止時間",
    o.slug as order_id,
    min(retailer_stores."name") as kol_name,
    sum(oi.suppliable_quantity*cs.campaign_price) as order_amount,
    min(supplier_stores."name") as supplier_name,
    min(campaigns.slug) as campaign_id,
    min(campaigns.title) as campaign_name
from orders o
-- order items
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
-- two version orders 
where o.supplier_status in ('unpaid')
group by o.id
order by o.confirmed_at asc
;
```

**特點**：
- 有 join `order_items` 和 `campaign_sku`（需要計算金額）
- 顯示「廠商回填日時間」和「訂單付款截止時間」
- 沒有「訂單付款時間」

---

## 3. 待出貨（supplier_status = 'undelivered'）

**說明**：KOL 付款後，品牌商尚未出貨的名單

```sql
select
	min(payments.paid_at) AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "訂單付款時間",
    o.slug as order_id,
    min(retailer_stores."name") as kol_name,
    sum(oi.suppliable_quantity*cs.campaign_price) as order_amount,
    min(supplier_stores."name") as supplier_name,
    min(campaigns.slug) as campaign_id,
    min(campaigns.title) as campaign_name
from orders o
-- order items
join order_items oi on oi.order_id = o.id
join campaign_sku cs on cs.id = oi.campaign_sku_id 
-- payment
join payments on payments.order_id = o.id 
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
-- two version orders 
where o.supplier_status in ('undelivered')
group by o.id
order by min(payments.paid_at) asc
;
```

**特點**：
- 有 join `order_items` 和 `campaign_sku`（需要計算金額）
- 有 join `payments`（需要取得付款時間）
- 顯示「訂單付款時間」
- 沒有「訂單付款截止時間」

---

## 4. 已取消（supplier_status = 'canceled'）

**說明**：KOL 未付款被取消的名單

```sql
select
	o.payment_expired_at  AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei' as "訂單付款截止時間",
    o.slug as order_id,
    min(retailer_stores."name") as kol_name,
    sum(oi.suppliable_quantity*cs.campaign_price) as order_amount,
    min(supplier_stores."name") as supplier_name,
    min(campaigns.slug) as campaign_id,
    min(campaigns.title) as campaign_name
from orders o
-- order items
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
-- two version orders 
where o.supplier_status in ('canceled')
group by o.id
order by o.payment_expired_at asc
;
```

**特點**：
- 有 join `order_items` 和 `campaign_sku`（需要計算金額）
- 沒有 join `payments`（不需要付款時間）
- 顯示「訂單付款截止時間」

---

## 整合注意事項

1. **欄位統一**：需要統一所有欄位，包括：
   - order_id
   - kol_name
   - order_amount（需要 join order_items）
   - supplier_name
   - campaign_id
   - campaign_name
   - 送出訂單時間點
   - 廠商回填日時間
   - 訂單付款時間
   - 訂單付款截止時間
   - 訂單狀態

2. **JOIN 差異**：
   - 待確認：不需要 join order_items
   - 待付款：需要 join order_items（計算金額）
   - 待出貨：待確認
   - 已取消：待確認

3. **測試訂單過濾**：所有查詢都有 `is_test = false` 的條件

4. **狀態判斷**：根據時間欄位是否有值來判斷，而不是直接用 `supplier_status`
