#!/bin/bash
# 條件觸發同步：不猜時間，改成「連得到 DB 才跑」。
#
# 為什麼不偵測 Pritunl：2026-09-15 實測發現人在公司內網時，DB 走 en0
# 直接就通、Pritunl 顯示 Disconnected。真正的前提是「DB 連不連得到」，
# 不是「VPN 有沒有開」——用連通性當條件，兩種情況都涵蓋。
#
# 流程：時段檢查 → TCP 探測 DB port → 冷卻檢查 → 跑同步
# 連不到就靜靜結束：只做一次 3 秒的 TCP 探測，不會登入 DB、不下任何查詢。
#
# 診斷：最後一次判斷結果寫在 ~/.ms-sync-gate.state（單行覆寫，不會長大）

set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
PY=~/MS_New_BA/.venv/bin/python
STATE="$HOME/.ms-sync-gate.state"
LAST_OK="$HOME/.ms-sync-last-success"

# ── 可調參數 ────────────────────────────────────────────────
ACTIVE_DAYS="1 2"   # date +%u：1=週一、2=週二（想天天跑就改成 "1 2 3 4 5"）
ACTIVE_START=9      # 時段起（含）
ACTIVE_END=18       # 時段迄（不含）
COOLDOWN_MIN=120    # 成功同步後幾分鐘內不重跑
PROBE_TIMEOUT=3     # DB port 探測逾時（秒）
# ───────────────────────────────────────────────────────────

note() { printf '%s | %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" > "$STATE"; }

dow=$(date +%u)
hour=$(date +%H); hour=${hour#0}; [ -z "$hour" ] && hour=0

case " $ACTIVE_DAYS " in
  *" $dow "*) ;;
  *) note "跳過：今天非同步日"; exit 0 ;;
esac

if [ "$hour" -lt "$ACTIVE_START" ] || [ "$hour" -ge "$ACTIVE_END" ]; then
  note "跳過：不在 ${ACTIVE_START}:00~${ACTIVE_END}:00 時段"
  exit 0
fi

# DB 位址從 config.json 讀，不在這裡重複寫死一份
read -r host port <<EOF
$("$PY" -c "
import json, os
c = json.load(open(os.path.join('$HERE', 'config.json')))['db']
print(c['host'], c.get('port', 5432))
" 2>/dev/null)
EOF

if [ -z "${host:-}" ]; then
  note "跳過：讀不到 config.json 的 DB 設定"
  exit 0
fi

if ! nc -z -G "$PROBE_TIMEOUT" "$host" "$port" >/dev/null 2>&1; then
  note "跳過：DB 不可達（VPN 未連或不在公司內網）— 只做了 TCP 探測，未登入 DB"
  exit 0
fi

if [ -f "$LAST_OK" ]; then
  last=$(cat "$LAST_OK" 2>/dev/null || echo 0)
  now=$(date +%s)
  mins=$(( (now - last) / 60 ))
  if [ "$mins" -lt "$COOLDOWN_MIN" ]; then
    note "跳過：DB 可達，但距上次成功同步僅 ${mins} 分鐘（冷卻 ${COOLDOWN_MIN} 分）"
    exit 0
  fi
fi

note "DB 可達，開始同步…"
if "$PY" "$HERE/fetch_and_sync.py"; then
  date +%s > "$LAST_OK"
  note "同步成功（詳見 ms-weekly-sync.log）"
else
  note "同步失敗（詳見 ms-weekly-sync.log）"
fi
