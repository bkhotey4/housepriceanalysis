#!/usr/bin/env bash
# GitHub Actions 的資料更新流程（workflow 只呼叫這支；之後改流程只要改這個檔，不用再動 .github/）。
#   bash tools/ci.sh <push|schedule|workflow_dispatch>
# 每一步的輸出都存到 logs/ci/raw/<步驟>.log；最後由 tools/ci_report.py 整理成
#   web/data/status.json（網站讀取，顯示資料更新狀態）、logs/ci/latest.md（存回專案，git pull 就能在本機看到），
#   有步驟失敗時在 GitHub 開一張 Issue（自動回報）。
set -u
# GitHub Actions 的機器是 UTC：統一用台灣時間（index.json 的建置時間、「今天」的日期、版本號），台灣早上 8 點前才不會差一天
export TZ=Asia/Taipei
EVENT="${1:-push}"
mkdir -p logs/ci/raw
: > logs/ci/steps.tsv

step() {   # step <代號> <說明> <必要 1/0> <指令…>
  local id="$1" title="$2" must="$3"; shift 3
  local log="logs/ci/raw/$id.log" t0=$(date +%s)
  echo "::group::$title"
  "$@" 2>&1 | tee "$log"
  local rc=${PIPESTATUS[0]}
  echo "::endgroup::"
  printf '%s\t%s\t%s\t%s\t%s\n' "$id" "$title" "$rc" "$(( $(date +%s) - t0 ))" "$must" >> logs/ci/steps.tsv
  if [ "$rc" != "0" ]; then echo "::warning title=$title 失敗::結束代碼 $rc，詳見 logs/ci/latest.md"; fi
  return 0
}

if [ "$EVENT" = "push" ]; then ROAD_MIN=10; else ROAD_MIN=45; fi
# 整個流程的時間預算：GitHub Actions 的工作 100 分鐘會被強制停止（之後的部署、快取都不會做）。
# 這裡留 80 分鐘給 ci.sh，前面的步驟花得久，補抓道路的時間就縮短；網路類的步驟各自也有上限。
T0=$(date +%s); BUDGET_MIN=80
left_min() { echo $(( BUDGET_MIN - ($(date +%s) - T0) / 60 )); }

step towns   "全台鄉鎮市區清單"           0 python tools/build_towns.py
step mrt     "台南捷運官方進度與公告"     0 python tools/build_mrt_official.py
git add data/tw/mrt_official.json   # 供週一逐線查證，不直接覆寫 data/mrt.json
step static  "情資、捷運、地標"           1 python tools/export_web.py --no-images
step plvr    "全台實價登錄"               0 timeout 50m python tools/export_tw.py --update     # 第一次補抓較舊的季檔會比較久
step long    "長期房價走勢（近 5 年）"     0 timeout 20m python tools/build_long.py
step bcase   "預售屋建案報備"             0 timeout 10m python tools/build_buildcase.py
step permits "建照與建商案件進度"         0 timeout 10m python tools/build_permits.py          # 要排在預售屋備查後面（會用到剛下載的 zip）
git add data/tw/permits data/tw/landprogress.json 2>/dev/null || true   # 整理結果存回專案（每週情資排程會讀）
step shops   "各區生活機能（稅籍登記）"   0 timeout 15m python tools/build_shops.py
step plans   "規劃中的公共建設（採購公告）" 0 timeout 30m python tools/build_plans.py
git add data/tw/plans.json 2>/dev/null || true       # 採購公告整理結果存回專案（下次接著抓）
git add data/tw/long 2>/dev/null || true              # 舊季檔的摘要存回專案（原始檔不保留）
step pop     "人口成長與年齡結構"          0 timeout 15m python tools/build_population.py
git add data/tw/population.json 2>/dev/null || true   # 戶政司資料整理結果存回專案（超過 25 天才重抓）
step transit "捷運與高鐵路線"             0 timeout 20m python tools/build_transit.py
git add data/tw/transit.json 2>/dev/null || true     # 和鄉鎮清單一起存回專案（每 30 天重抓一次）
ROAD_LEFT=$(( $(left_min) - 8 ))                      # 留 8 分鐘給後面的步驟
if [ "$ROAD_LEFT" -lt "$ROAD_MIN" ]; then ROAD_MIN=$ROAD_LEFT; fi
if [ "$ROAD_MIN" -ge 2 ]; then
  step roads   "各區道路位置（逐步補抓）"    0 timeout $(( ROAD_MIN + 8 ))m python tools/fetch_roads_tw.py --minutes "$ROAD_MIN"
  git add data/tw/roads_fail.json 2>/dev/null || true   # 各區抓不到道路的日子存回專案（跨次累計）
else
  echo "時間不夠，這次不補抓道路位置"
fi
if [ -f web/data/tw/index.json ]; then
  step index "更新道路清單"               0 python tools/export_tw.py --refresh-roads
fi
step check   "資料檢查"                   1 python tools/check_data.py --require-tw 18

# 頁面和離線快取共用同一個發布版本，瀏覽器據此判斷是否需要自動重載。
STAMP="$(git rev-parse --short HEAD 2>/dev/null || echo local)-$(date +%Y%m%d%H%M)"
RELEASE="v16-$STAMP"
sed -i -E "s/^const VERSION = \"[^\"]*\";/const VERSION = \"$RELEASE\";/" web/sw.js
sed -i -E "s/data-release=\"[^\"]*\"/data-release=\"$RELEASE\"/" web/index.html web/trend.html
sed -i -E "s/APP_VER = \"[^\"]*\"/APP_VER = \"$STAMP\"/" web/js/main.js        # 錯誤回報裡的版本號也跟著部署更新

python tools/ci_report.py "$EVENT"
