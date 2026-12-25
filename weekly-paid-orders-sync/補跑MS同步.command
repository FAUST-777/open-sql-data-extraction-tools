#!/bin/zsh
# 雙擊補跑 MS 同步：先檢查 VPN，通了就跑 fetch_and_sync.py（冪等，隨時可跑）
echo "═══════════════════════════════════"
echo "  🔄 MS 同步補跑"
echo "═══════════════════════════════════"
echo ""

if ! nc -z -G 5 <DB_HOST> 5432 2>/dev/null; then
  echo "❌ 連不到公司資料庫 → VPN 還沒連上"
  echo ""
  echo "請先連公司 VPN，然後再雙擊我一次。"
  osascript -e 'display notification "VPN 還沒連上，連好後再雙擊一次" with title "MS 同步補跑" sound name "Basso"' 2>/dev/null
  echo ""
  read -s -k '?按任意鍵關閉…'
  exit 1
fi

echo "✅ VPN 連線正常，開始同步…"
echo ""
~/MS_New_BA/.venv/bin/python ~/MS_New_BA/.github-staging/sql-data-extraction-tools/weekly-paid-orders-sync/fetch_and_sync.py
code=$?

echo ""
if [ $code -eq 0 ]; then
  osascript -e 'display notification "本體 Sheet 已是最新，公司 Sheet 於下個排程場次接上（週日/一/二 凌晨1點與中午12點）" with title "MS 同步補跑完成 ✅"' 2>/dev/null
else
  osascript -e 'display notification "同步失敗，請看視窗內的錯誤訊息" with title "MS 同步補跑 ❌" sound name "Basso"' 2>/dev/null
fi
read -s -k '?按任意鍵關閉…'
