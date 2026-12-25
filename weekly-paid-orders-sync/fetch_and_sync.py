#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KOL 已付款訂單 → 本體 Google Sheet（銜接 append 模式）

流程：
  1. 讀本體 Sheet，找出「最後一筆資料的付款時間」與所有已存在的交易序號
  2. 用 willie 帳號連 PostgreSQL（跑前請先手動連公司 VPN）
     - 連線失敗 → 跳 Mac 系統通知提醒你檢查 VPN，然後結束
  3. 抓「最後一筆時間 ~ 現在」的已付款訂單 + 每月匯率
     （匯率規則：currencies 表 name='TWD'、該月 created_at 最早的一筆 = 當月統一匯率）
  4. 既有資料列 I 欄（匯率）空白的 → 依付款月份補上；已有值的一律不動
  5. 新資料用交易序號去重後，插入在「最新一筆資料的正下方」，I 欄一併帶入當月匯率
     （不清空、不覆蓋舊資料；不用 append 表尾，因為主資料區下方還有
      死公式殘留區與手動保留的舊資料區塊）
  5. 之後由公司帳號的 Apps Script 從本體 Sheet append 進公司正式 Sheet

特性：每次執行都是「從最後一筆銜接到最新」——排程漏跑幾週也會自動補齊，
且重跑不會重複寫入（交易序號去重）。

本體 Sheet 欄位（A~J）：
  A 付款時間 | B 交易序號(商店訂單編號) | C 訂單編號(order_id/slug) | D KOL名稱
  E Billing Name | F Billing Address | G 訂單金額(TWD) | H 供應商名稱
  I 匯率(當月第一筆 TWD，程式自動填，只補空格) | J cancele price（手動維護，不碰）

設定：複製 config.example.json → config.json，填入 DB 密碼與金鑰路徑。
執行：~/MS_New_BA/.venv/bin/python fetch_and_sync.py
"""

import json
import os
import socket
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta

import psycopg2
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build

# 公司 VPN 會擋 IPv6，但 DNS 仍把 googleapis.com 的 IPv6 位址排在前面，
# 而 httplib2 不會像 curl 那樣自動退回 IPv4 —— 結果是每次呼叫都卡滿 60 秒逾時。
# 只回 IPv4 位址，讓 Google API 在 VPN 下也能連。
_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_only_getaddrinfo(host, port, family=0, *args, **kwargs):
    if family == 0:
        family = socket.AF_INET
    return _orig_getaddrinfo(host, port, family, *args, **kwargs)


socket.getaddrinfo = _ipv4_only_getaddrinfo

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

# Google Sheets 日期 serial 的起算日
SHEETS_EPOCH = datetime(1899, 12, 30)

# 抓取 SQL；{start}/{end} 由程式代入完整時間戳（+08）
SQL_TEMPLATE = """
select
    p.paid_at at time zone 'UTC' at time zone 'Asia/Taipei' as paid_at,
    p.transaction_id,
    o.slug,
    min(r_store.name) as kol_name,
    null::text as billing_1,
    null::text as billing_2,
    sum(oi.suppliable_quantity * cs.campaign_price) as order_amount,
    min(s_store.name) as supplier_name
from public.payments p
join public.orders o on o.id = p.order_id
join public.order_items oi on oi.order_id = o.id
join public.campaign_sku cs on cs.id = oi.campaign_sku_id
left join public.campaign_retailer cr on cr.id = o.campaign_retailer_id
left join public.campaigns c on c.id = cr.campaign_id
left join public.suppliers s on s.id = c.supplier_id
join public.stores s_store on s_store.id = s.store_id and s_store.is_test = false
left join public.retailers r on r.id = cr.retailer_id
join public.stores r_store on r_store.id = r.store_id and r_store.is_test = false
where p.status = 'paid'
  and p.paid_at >= '{start}+08'::timestamptz
  and p.paid_at <  '{end}+08'::timestamptz
group by p.paid_at, p.transaction_id, o.slug
order by p.paid_at asc;
"""

# 每月統一匯率：該月 created_at 最早的一筆 TWD
RATES_SQL = """
select distinct on (date_trunc('month', created_at))
       to_char(date_trunc('month', created_at), 'YYYY-MM') as month,
       exchange_rate
from public.currencies
where name = 'TWD'
order by date_trunc('month', created_at), created_at asc;
"""


def mac_notify(title, message):
    """跳 macOS 系統通知（失敗提醒用）。"""
    try:
        safe_msg = message.replace('"', "'")
        safe_title = title.replace('"', "'")
        subprocess.run(
            ["osascript", "-e",
             f'display notification "{safe_msg}" with title "{safe_title}" sound name "Basso"'],
            check=False,
        )
    except Exception:
        pass  # 通知失敗不應影響主流程的錯誤回報


_SLACK_WEBHOOK = None  # main() 讀完 config 後填入


def slack_notify(text):
    """發 Slack 通知（config 沒填 slack_webhook_url 就靜默跳過）。"""
    if not _SLACK_WEBHOOK:
        return
    try:
        req = urllib.request.Request(
            _SLACK_WEBHOOK,
            data=json.dumps({"text": text}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=15)
    except Exception as e:
        print(f"⚠️ Slack 通知發送失敗（不影響同步）：{e}")


def notify_fail(title, message):
    """失敗雙通道：Mac 通知 + Slack。"""
    mac_notify(title, message)
    slack_notify(f"❌ *{title}*\n{message}")


def load_config():
    if not os.path.isfile(CONFIG_PATH):
        raise FileNotFoundError(
            f"找不到 {CONFIG_PATH}，請複製 config.example.json 為 config.json 並填值"
        )
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def parse_sheet_datetime(value):
    """把 Sheet 儲存格的日期（serial 數字或文字）轉成 datetime。"""
    if isinstance(value, (int, float)):
        dt = SHEETS_EPOCH + timedelta(days=float(value))
        # serial 是浮點數，秒數會有微小誤差 → 四捨五入到整秒
        return (dt + timedelta(microseconds=500000)).replace(microsecond=0)
    s = str(value).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise ValueError(f"看不懂的日期格式：{value!r}")


def build_sheets_service(sa_json_path):
    creds = Credentials.from_service_account_file(sa_json_path, scopes=SCOPES)
    return build("sheets", "v4", credentials=creds)


def get_sheet_title_by_gid(service, spreadsheet_id, gid):
    res = service.spreadsheets().get(
        spreadsheetId=spreadsheet_id,
        fields="sheets(properties(sheetId,title))",
    ).execute()
    for s in res.get("sheets", []):
        if s["properties"].get("sheetId") == gid:
            return s["properties"].get("title", "")
    return None


def read_sheet_state(service, spreadsheet_id, title):
    """讀 A欄(付款時間) + B欄(交易序號) + I欄(匯率)，回傳
    (最新付款時間, 已存在交易序號集合, 有日期的資料筆數, 最新一筆所在列號,
     待補匯率的目標 [(列號, 'YYYY-MM'), ...]＝有日期但 I 欄空白的列,
     I 欄已有數字匯率的月份集合＝判斷「跨月新匯率」用)。

    這張表可能不按日期排序、夾著分隔線文字列與手動保留的舊資料區塊，所以：
    - 銜接點取「全表最大日期」而非實體最後一列
    - 去重集合收「所有 B 欄有值的列」（不管 A 欄有沒有日期）
    - 解析不了的 A 欄（分隔線等文字列）直接略過
    """
    q = title.replace("'", "''")
    res = service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id,
        range=f"'{q}'!A:I",
        valueRenderOption="UNFORMATTED_VALUE",
    ).execute()
    values = res.get("values", [])

    last_dt = None
    anchor_row = None  # 最新一筆所在的實體列號（1-based）；同時間取較下面的列
    n_dated = 0
    txn_set = set()
    rate_targets = []
    months_with_rate = set()
    for rownum, r in enumerate(values[1:], start=2):
        if not r:
            continue
        if len(r) > 1 and str(r[1]).strip():
            txn_set.add(str(r[1]).strip())
        a = str(r[0]).strip() if r[0] is not None else ""
        if a == "":
            continue
        try:
            dt = parse_sheet_datetime(r[0])
        except ValueError:
            continue  # 分隔線之類的文字列
        n_dated += 1
        if last_dt is None or dt >= last_dt:
            last_dt = dt
            anchor_row = rownum
        i_val = r[8] if len(r) > 8 else ""
        month = f"{dt.year:04d}-{dt.month:02d}"
        if str(i_val).strip() == "":
            rate_targets.append((rownum, month))
        elif isinstance(i_val, (int, float)):
            # 只認數字（I 欄還有「January exchange rate」之類的手動月份標題文字）
            months_with_rate.add(month)
    return last_dt, txn_set, n_dated, anchor_row, rate_targets, months_with_rate


def db_connect(db_cfg):
    return psycopg2.connect(
        host=db_cfg["host"], port=db_cfg["port"], dbname=db_cfg["dbname"],
        user=db_cfg["user"], password=db_cfg["password"], connect_timeout=15,
    )


def fetch_rows(conn, start_dt, end_dt):
    """跑訂單 SQL，回傳 list[dict]（含付款月份，供 I 欄帶匯率用）。"""
    sql = SQL_TEMPLATE.format(
        start=start_dt.strftime("%Y-%m-%d %H:%M:%S"),
        end=end_dt.strftime("%Y-%m-%d %H:%M:%S"),
    )
    with conn.cursor() as cur:
        cur.execute(sql)
        raw = cur.fetchall()

    rows = []
    for r in raw:
        paid_at, txn, slug, kol, b1, b2, amount, supplier = r
        rows.append({
            "txn": (txn or "").strip(),
            "month": f"{paid_at.year:04d}-{paid_at.month:02d}" if isinstance(paid_at, datetime) else "",
            "values": [
                paid_at.strftime("%Y-%m-%d %H:%M:%S") if isinstance(paid_at, datetime) else (paid_at or ""),
                txn or "",
                slug or "",
                kol or "",
                b1 if b1 is not None else "",
                b2 if b2 is not None else "",
                float(amount) if amount is not None else "",
                supplier or "",
            ],
        })
    return rows


def fetch_month_rates(conn):
    """回傳 {'YYYY-MM': 匯率}（每月第一筆 TWD）。"""
    with conn.cursor() as cur:
        cur.execute(RATES_SQL)
        return {month: float(rate) for month, rate in cur.fetchall()}


def backfill_rates(service, spreadsheet_id, title, rate_targets, month_rates):
    """把既有資料列空白的 I 欄補上該付款月份的匯率；已有值的列不在 targets 內，永不覆蓋。
    回傳 (補了幾格, 缺匯率的月份集合, 有補到的月份集合)。"""
    updates = []
    missing_months = set()
    filled_months = set()
    for rownum, month in rate_targets:
        rate = month_rates.get(month)
        if rate is None:
            missing_months.add(month)
        else:
            updates.append((rownum, rate))
            filled_months.add(month)
    if not updates:
        return 0, missing_months, filled_months

    updates.sort()
    q = title.replace("'", "''")
    data = []
    i = 0
    while i < len(updates):  # 連續列合併成同一個 range，減少 API 負擔
        j = i
        while j + 1 < len(updates) and updates[j + 1][0] == updates[j][0] + 1:
            j += 1
        chunk = updates[i:j + 1]
        data.append({
            "range": f"'{q}'!I{chunk[0][0]}:I{chunk[-1][0]}",
            "values": [[rate] for _, rate in chunk],
        })
        i = j + 1
    service.spreadsheets().values().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body={"valueInputOption": "USER_ENTERED", "data": data},
    ).execute()
    return len(updates), missing_months, filled_months


def insert_rows_after(service, spreadsheet_id, gid, title, anchor_row, data_rows):
    """在 anchor_row（最新一筆所在列）正下方插入新列並寫入資料（寫 A~I，J 不碰）。

    不用 values().append：它只會加在整張表的實體尾端，但這張表主資料區
    下方還有死公式殘留區與手動保留的舊資料區塊，新資料必須緊接主資料區。"""
    service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": [{
        "insertDimension": {
            "range": {"sheetId": gid, "dimension": "ROWS",
                      "startIndex": anchor_row, "endIndex": anchor_row + len(data_rows)},
            "inheritFromBefore": True,  # 繼承上方資料列的格式（日期/NT$ 格式）
        }
    }]}).execute()
    q = title.replace("'", "''")
    service.spreadsheets().values().update(
        spreadsheetId=spreadsheet_id,
        range=f"'{q}'!A{anchor_row + 1}",
        valueInputOption="USER_ENTERED",
        body={"values": data_rows},
    ).execute()


def build_slack_summary(n_new, first_dt, last_dt, n_rate_filled, new_month_rates, missing_months):
    """組 Slack 成功訊息：新訂單數、匯率補填數、跨月新匯率提示。"""
    lines = ["✅ *MS 同步完成*（" + datetime.now().strftime("%Y-%m-%d %H:%M") + "）"]
    if n_new:
        lines.append(f"🧾 新訂單：{n_new} 筆（{first_dt} ~ {last_dt}）")
    else:
        lines.append("🧾 新訂單：0 筆（Sheet 已是最新）")
    if n_rate_filled:
        lines.append(f"💱 匯率補填：{n_rate_filled} 格")
    if new_month_rates:
        lines.append("🆕 跨月新匯率：" +
                     "、".join(f"{m} = {v}" for m, v in new_month_rates.items()))
    if missing_months:
        lines.append("⚠️ 這些月份 DB 還沒有 TWD 匯率，已先留空：" + "、".join(sorted(missing_months)))
    lines.append("　→ 公司 Sheet 由 Apps Script 於 01:00 接力")
    return "\n".join(lines)


def main():
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print("=" * 60)
    print(f"[{stamp}] 已付款訂單銜接同步開始")
    print("=" * 60)

    global _SLACK_WEBHOOK
    try:
        cfg = load_config()
        _SLACK_WEBHOOK = str(cfg.get("slack_webhook_url", "") or "").strip()
    except Exception as e:
        print(f"❌ 設定載入失敗：{e}")
        mac_notify("MS 同步失敗", f"設定檔問題：{e}")
        sys.exit(1)

    # 1) 讀本體 Sheet 現況：最後一筆時間 + 已存在的交易序號
    try:
        service = build_sheets_service(cfg["service_account_json"])
        spreadsheet_id = cfg["private_sheet"]["spreadsheet_id"]
        gid = cfg["private_sheet"].get("gid", 0)
        title = get_sheet_title_by_gid(service, spreadsheet_id, gid)
        if not title:
            raise RuntimeError(f"本體 Sheet 找不到 gid={gid} 的工作表")
        (last_dt, txn_set, n_existing, anchor_row,
         rate_targets, months_with_rate) = read_sheet_state(service, spreadsheet_id, title)
    except Exception as e:
        print(f"❌ 讀取本體 Sheet 失敗：{e}")
        notify_fail("MS 同步失敗", f"讀取 Sheet 錯誤：{type(e).__name__}")
        sys.exit(1)

    if last_dt is None:
        # 空表不猜起點，避免誤抓全歷史；請人工確認後再跑
        print("❌ 本體 Sheet 沒有任何資料列，無法決定銜接起點。")
        notify_fail("MS 同步失敗", "本體 Sheet 是空的，無法決定銜接起點")
        sys.exit(1)

    end_dt = datetime.now().replace(microsecond=0)
    print(f"📄 Sheet「{title}」現有 {n_existing} 筆有日期的資料，最新一筆：{last_dt}")
    print(f"📅 銜接視窗：{last_dt} ~ {end_dt}（交易序號去重）")

    # 2) 連 DB 抓「最後一筆時間(含) ~ 現在」+ 每月匯率（連線失敗 → Mac 通知提醒 VPN）
    try:
        print("📡 連線 PostgreSQL（帳號 willie）…")
        conn = db_connect(cfg["db"])
        try:
            fetched = fetch_rows(conn, last_dt, end_dt)
            month_rates = fetch_month_rates(conn)
        finally:
            conn.close()
        print(f"✅ DB 連線成功，視窗內抓到 {len(fetched)} 筆；匯率表 {len(month_rates)} 個月")
    except psycopg2.OperationalError as e:
        # 連不上：多半是沒開 VPN
        print(f"❌ 資料庫連線失敗：{e}")
        notify_fail("MS 同步失敗：連不上資料庫",
                    "請確認公司 VPN 已連線，再重跑一次。")
        sys.exit(1)
    except Exception as e:
        print(f"❌ 抓取資料失敗：{e}")
        notify_fail("MS 同步失敗", f"抓資料錯誤：{type(e).__name__}")
        sys.exit(1)

    # 2.5) 既有列的 I 欄（匯率）空白的 → 補上該月匯率（趁列號還沒被插入動到，先補）
    try:
        n_filled, missing, filled_months = backfill_rates(
            service, spreadsheet_id, title, rate_targets, month_rates)
        if n_filled:
            print(f"✅ 已補 {n_filled} 格匯率（I 欄，只填空格）")
        if missing:
            print(f"⚠️ 這些月份 DB 還沒有 TWD 匯率，I 欄先留空：{sorted(missing)}")
    except Exception as e:
        print(f"❌ 補匯率失敗：{e}")
        notify_fail("MS 同步失敗", f"補匯率錯誤：{type(e).__name__}")
        sys.exit(1)

    # 3) 去重：丟掉 Sheet 已有的交易序號（邊界那筆 + 重跑都靠這裡擋掉）
    #    新列的 I 欄一併帶入該付款月份的匯率（該月還沒匯率就留空，下次跑會自動補）
    fresh = [r for r in fetched if r["txn"] not in txn_set]
    new_rows = [r["values"] + [month_rates.get(r["month"], "")] for r in fresh]
    dup = len(fetched) - len(new_rows)
    if dup:
        print(f"🔁 其中 {dup} 筆已存在於 Sheet（交易序號重複），略過")

    # 跨月新匯率：這次寫出去的月份中，Sheet 原本一格匯率都沒有的
    months_written = set(filled_months)
    months_written.update(r["month"] for r in fresh if r["month"] in month_rates)
    new_month_rates = {m: month_rates[m]
                       for m in sorted(months_written - months_with_rate)}
    if new_month_rates:
        print("🆕 跨月新匯率：" + "、".join(f"{m}={v}" for m, v in new_month_rates.items()))

    if not new_rows:
        print("✅ 沒有新資料需要補，Sheet 已是最新狀態。")
        slack_notify(build_slack_summary(0, None, None, n_filled, new_month_rates, missing))
        return

    # 4) 插入在最新一筆的正下方（不清空、不動其他列）
    try:
        insert_rows_after(service, spreadsheet_id, gid, title, anchor_row, new_rows)
        print(f"✅ 已插入 {len(new_rows)} 筆到「{title}」第 {anchor_row + 1}~{anchor_row + len(new_rows)} 列"
              f"（{new_rows[0][0]} ~ {new_rows[-1][0]}）")
    except Exception as e:
        print(f"❌ 寫入本體 Sheet 失敗：{e}")
        notify_fail("MS 同步失敗", f"寫入 Sheet 錯誤：{type(e).__name__}")
        sys.exit(1)

    slack_notify(build_slack_summary(
        len(new_rows), new_rows[0][0], new_rows[-1][0], n_filled, new_month_rates, missing))

    print("=" * 60)
    print("✅ Python 端完成。接著由 Apps Script 從本體 Sheet append 進公司 Sheet。")
    print("=" * 60)


if __name__ == "__main__":
    main()
