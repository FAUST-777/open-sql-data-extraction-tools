#!/usr/bin/env python3
"""
Meta 受眾包產生器：2025-2026 活躍店家 → Meta 可上傳 CSV

用途：撈 OP 現有活躍店家，清洗成 Meta 顧客名單格式，
      用來建自訂受眾 → 產類似受眾（Lookalike）招募更多相似店家。

連線憑證（不寫死在 code）：從環境變數讀，執行前先設定
    export MYSQL_USER='your_db_user'
    export MYSQL_PW='...'          # 存於 DBeaver 本機 / private-credentials-vault

活躍時間窗可調（--start 起、--end 迄，皆含起不含迄）：
    python3 build_audience.py                                  # 預設 2025-01-01 起至今
    python3 build_audience.py --start 2026-01-01 --end 2027-01-01   # 只有 2026
    python3 build_audience.py --start 2025-06-01 --end 2026-07-01   # 2025/6~2026/6
    python3 build_audience.py --start 2026-01-01 --out 2026活躍店家受眾包

輸出：~/Downloads/<檔名>.csv（含個資，勿進 git / 雲端同步）
value(GMV) 與活躍度用同一時間窗計算。
"""
import os
import re
import csv
import argparse
from datetime import date
import pymysql
from pathlib import Path

DB = dict(host="<DB_HOST>", port=3306, database="OP_buy_DB",
          user=os.environ["MYSQL_USER"], password=os.environ["MYSQL_PW"],
          connect_timeout=25, charset="utf8mb4")

# 活躍店家 + 窗內累計 GMV（時間窗由 --start/--end 帶入）
QUERY = """
  SELECT s.id AS store_id, s.name AS store_name, s.fb_name,
         s.email, s.fb_email, s.phone,
         ROUND(SUM(olp.price)) AS gmv
  FROM store s
  JOIN `group` g ON g.store_id = s.id
  JOIN order_list_payment olp ON olp.group_id = g.id
  WHERE s.is_test = 0
    AND olp.created_at >= %s
    AND olp.created_at <  %s
  GROUP BY s.id
"""

EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def clean_email(*vals):
    """小寫、去空白/引號、格式驗證；email 沒有就用 fb_email 遞補"""
    for v in vals:
        if not v:
            continue
        e = str(v).strip().lower().strip('"\' ')
        if EMAIL_RE.match(e):
            return e
    return ""


def clean_phone(v):
    """轉成 Meta 要的「國碼+號碼」純數字格式"""
    if not v:
        return ""
    s = str(v).strip()
    plus = s.lstrip().startswith('+')
    d = re.sub(r'\D', '', s)                       # 只留數字（順便去掉髒引號）
    if not d:
        return ""
    if plus:                                       # 本來就有國碼（+886../+1..）
        return d
    if d.startswith('886'):                        # 已含台灣國碼
        return d
    if d.startswith('09') and len(d) == 10:        # 台灣手機 09xxxxxxxx
        return '886' + d[1:]
    if d.startswith('9') and len(d) == 9:          # 台灣手機缺前導 0
        return '886' + d
    if d.startswith('0') and 9 <= len(d) <= 10:    # 台灣市話 0x...
        return '886' + d[1:]
    if len(d) >= 11:                               # 看似已含某國國碼，原樣保留
        return d
    return ''                                      # 太短/無法判斷 → 丟棄


def clean_name(*vals):
    for v in vals:
        if v and str(v).strip():
            return re.sub(r'\s+', ' ', str(v).strip().lower())
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2025-01-01", help="活躍窗起日（含），YYYY-MM-DD")
    ap.add_argument("--end", default=date.today().replace(year=date.today().year + 1, month=1, day=1).isoformat(),
                    help="活躍窗迄日（不含），YYYY-MM-DD；預設明年 1/1（＝至今）")
    ap.add_argument("--out", default=None, help="輸出檔名（不含 .csv），預設依時間窗自動命名")
    args = ap.parse_args()

    conn = pymysql.connect(**DB)
    cur = conn.cursor(pymysql.cursors.DictCursor)
    cur.execute(QUERY, (args.start, args.end))
    rows = cur.fetchall()
    conn.close()
    print(f"撈到 {args.start} ~ {args.end} 有訂單的活躍店家：{len(rows)} 家")

    name = args.out or f"活躍店家受眾包_{args.start}_{args.end}"
    out = Path.home() / "Downloads" / f"{name}.csv"
    headers = ["email", "phone", "fn", "country", "extern_id", "value"]
    n = n_email = n_phone = n_both = 0
    # 純 UTF-8（不加 BOM）——BOM 會污染第一個標頭 email，Meta 會辨識不到
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for r in rows:
            email = clean_email(r["email"], r["fb_email"])
            phone = clean_phone(r["phone"])
            if not email and not phone:            # 兩識別碼都無 → 對 Meta 無用
                continue
            fn = clean_name(r["fb_name"], r["store_name"])
            gmv = r["gmv"]
            value = int(gmv) if gmv and gmv > 0 else ""
            w.writerow([email, phone, fn, "tw", r["store_id"], value])
            n += 1
            n_email += bool(email)
            n_phone += bool(phone)
            n_both += bool(email and phone)

    print(f"✅ {out}")
    print(f"  可上傳筆數：{n}｜含email {n_email}｜含phone {n_phone}｜兩者皆有 {n_both}")


if __name__ == "__main__":
    main()
