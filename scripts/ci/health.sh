#!/usr/bin/env bash
# 各 KB ディレクトリの健全性チェック → Issue 起票/更新/クローズ（kb-health が呼ぶ。LLM 不使用）。
#
#   GH_TOKEN=... [PRODUCT_TOKEN=...] bash health.sh [kb_dir ...]
#
# kb_dir を省略すると kb_dirs.sh で自動検出する。KB ごとに:
#   1. config.yml の product.repo があれば（パターン B）clone して KB_PRODUCT_ROOT として渡す。
#      PRODUCT_TOKEN（PAT または workflow が発行した App トークン）があれば使い、無ければ素の clone（public 原典用）。
#      無ければ（パターン A）product.path（既定 ..＝この repo 自身）をそのまま使う。
#   2. scan.sh で構造を再スキャン（ドリフト検出の下準備） → kb_health.py でレポート生成
#   3. 検出あり → Issue を起票/更新、検出なし → 開いていればクローズ。
#      Issue タイトルは A では「KB Health Report」、B では「KB Health Report: <KB 名>」。
# 1 つの KB で失敗しても他の KB は続行し、最後に失敗があれば exit 1。
set -uo pipefail
KIT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/../.." && pwd)"
TOP="$(pwd)"
dirs=("$@")
[ ${#dirs[@]} -gt 0 ] || dirs=($(bash "$KIT/scripts/kb_dirs.sh"))
[ ${#dirs[@]} -gt 0 ] || { echo "KB ディレクトリが見つかりません" >&2; exit 1; }
TMP="${RUNNER_TEMP:-$(mktemp -d)}"
failed=0

issue_sync() {  # <title> <report_file> <detected 0|1>
  local title="$1" file="$2" detected="$3" num
  command -v gh >/dev/null || { echo "   gh が無いため Issue 操作をスキップ"; return; }
  num="$(gh issue list --state open --search "\"$title\" in:title" --json number,title \
         --jq ".[] | select(.title == \"$title\") | .number" | head -1)"
  if [ "$detected" = 1 ]; then
    if [ -n "$num" ]; then
      gh issue edit "$num" --body-file "$file" >/dev/null
      gh issue comment "$num" --body "kb-health: レポートを更新しました（$(date -u +%Y-%m-%d)）" >/dev/null
      echo "   Issue #$num を更新"
    else
      gh issue create --title "$title" --body-file "$file" >/dev/null
      echo "   Issue「${title}」を起票"
    fi
  elif [ -n "$num" ]; then
    gh issue close "$num" --comment "kb-health: 検出がなくなったため自動クローズします" >/dev/null
    echo "   Issue #$num をクローズ"
  fi
}

for d in "${dirs[@]}"; do
  d="${d%/}"; name="$(basename "$d")"
  title="KB Health Report"; [ "$d" = "knowledgebase" ] || title="KB Health Report: $name"
  echo "==> $d"
  repo="$(cd "$TOP/$d" && python3 "$KIT/scripts/kb_product.py" repo)"
  export -n KB_PRODUCT_ROOT 2>/dev/null || true; unset KB_PRODUCT_ROOT
  if [ -n "$repo" ]; then
    dest="$TMP/product/$name"
    if [ ! -d "$dest/.git" ]; then
      if [ -n "${PRODUCT_TOKEN:-}" ]; then
        url="https://x-access-token:${PRODUCT_TOKEN}@github.com/${repo}.git"
      else
        url="https://github.com/${repo}.git"
        echo "   トークン未設定 → 素の clone を試行（public 原典用。private なら PAT か GitHub App の secret を設定する）"
      fi
      # 出典 SHA と HEAD の diff に全履歴が要るので shallow にしない
      git clone --quiet "$url" "$dest" \
        || { echo "   clone 失敗: ${repo}（private の場合は KB_PRODUCT_TOKEN か KB_APP_ID/KB_APP_PRIVATE_KEY を設定）" >&2; failed=1; continue; }
    fi
    export KB_PRODUCT_ROOT="$dest"
  fi
  ( cd "$TOP" && bash "$KIT/scripts/scan.sh" "$d" ) || { echo "   scan 失敗" >&2; failed=1; continue; }
  report="$TMP/kb-health-$name.md"
  ( cd "$TOP/$d" && python3 "$KIT/scripts/kb_health.py" --output "$report" )
  code=$?
  cat "$report"
  case "$code" in
    0|1) issue_sync "$title" "$report" "$code" ;;
    *) echo "   kb_health.py が異常終了（${code}）" >&2; failed=1 ;;
  esac
done
exit $failed
