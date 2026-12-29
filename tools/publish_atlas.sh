#!/usr/bin/env bash
# 只推送產物分支，沿用 checkout 的 GitHub 權限。獨立 index 不影響原工作目錄或 main。
set -euo pipefail
root="$(cd "$1" && pwd)"
test -f "$root/site/index.html"
test -f "$root/site/data/tw/index.json"
test -f "$root/site/js/view3d.js"
test -f "$root/site/js/finder.js"
test -f "$root/site/_redirects"
ref=refs/heads/cf-site
parent=()
if [[ -n "$(git ls-remote --heads origin "$ref")" ]]; then
  git fetch --no-tags --depth=1 origin "$ref"
  parent=(-p "$(git rev-parse FETCH_HEAD)")
fi
export GIT_INDEX_FILE="$root/atlas.index"
git -c core.sparseCheckout=false read-tree --empty
git --work-tree="$root" -c core.sparseCheckout=false -c core.autocrlf=false add -f -- site
tree="$(git write-tree)"
sha="$(git -c user.name=github-actions\[bot\] -c user.email=41898299+github-actions\[bot\]@users.noreply.github.com \
  commit-tree "$tree" "${parent[@]}" -m "台灣房價地圖 ${GITHUB_SHA:0:7}")"
git push origin "$sha:$ref"
