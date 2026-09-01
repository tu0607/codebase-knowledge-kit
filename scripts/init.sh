#!/usr/bin/env bash
# KB ディレクトリを scaffold する（/kb:init が呼ぶ。何度実行しても安全＝既存ファイルは一切上書きしない）。
#
#   bash init.sh [kb_dir] [--product-path <相対パス>] [--product-repo <owner/name>]
#
#   kb_dir          … 作る場所（既定 knowledgebase。パターン B なら products/<name> など）
#   --product-path  … 原典（プロダクトのコード）の場所。kb_dir からの相対（既定 ".." = パターン A）
#   --product-repo  … 原典の GitHub owner/name。パターン B で CI（kb-health）が clone するときに使う
#
# 置くもの:
#   <kb_dir>/                      … template/kb/ 一式（config.yml / CLAUDE.md / CLAUDE.local.md / mkdocs.yml / hooks.py / wiki/ / raw/）
#   .github/workflows/kb-*.yml     … 呼び出し側 workflow（本体はキット側の reusable workflow）
# --product-* は config.yml を新規に作ったときだけ書き込む（既存の config.yml は触らない）。
set -euo pipefail

KIT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
KB_DIR="knowledgebase"; PPATH=""; PREPO=""
while [ $# -gt 0 ]; do
  case "$1" in
    --product-path) PPATH="$2"; shift 2 ;;
    --product-repo) PREPO="$2"; shift 2 ;;
    -*) echo "不明なオプション: $1" >&2; exit 1 ;;
    *) KB_DIR="$1"; shift ;;
  esac
done

TOP="$(git rev-parse --show-toplevel 2>/dev/null || true)"
[ -n "$TOP" ] || { echo "git リポジトリの中で実行してください（workflow を .github/workflows/ に置くため）" >&2; exit 1; }

new_config=0; [ -f "$KB_DIR/config.yml" ] || new_config=1
mkdir -p "$KB_DIR"
rsync -a --ignore-existing --exclude '__pycache__' "$KIT/template/kb/" "$KB_DIR/"
echo "==> KB ディレクトリ: $KB_DIR $([ $new_config = 1 ] && echo '(新規)' || echo '(既存。不足分だけ補完)')"

if [ $new_config = 1 ] && { [ -n "$PPATH" ] || [ -n "$PREPO" ]; }; then
  # 新規 config.yml の product: ブロックだけを書き換える（値は行単位で置換）
  [ -n "$PPATH" ] && sed -i.bak -E "s#^(  path:).*#\1 \"$PPATH\"#" "$KB_DIR/config.yml"
  [ -n "$PREPO" ] && sed -i.bak -E "s#^(  repo:).*#\1 \"$PREPO\"#" "$KB_DIR/config.yml"
  rm -f "$KB_DIR/config.yml.bak"
  echo "==> config.yml の product: path=${PPATH:-..} repo=${PREPO:-}"
elif [ $new_config = 0 ] && { [ -n "$PPATH" ] || [ -n "$PREPO" ]; }; then
  echo "==> config.yml は既存のため --product-* は反映していません。手で product: を編集してください" >&2
fi

mkdir -p "$TOP/.github/workflows"
for f in kb-pages.yml kb-health.yml; do
  if [ -f "$TOP/.github/workflows/$f" ]; then
    echo "==> .github/workflows/$f は既存（そのまま）"
  else
    cp "$KIT/template/workflows/$f" "$TOP/.github/workflows/$f"
    echo "==> .github/workflows/$f を配置"
  fi
done

cat <<EOS

==> 完了。次の手順:
  1. /kb:sync ${KB_DIR}      → 構造スキャン（機械生成の Wiki ページ）
  2. /kb:ingest ${KB_DIR}    → 仕様文を生成
  3. commit & push          → wiki/ の push で kb-pages workflow が GitHub Pages へ公開
  GitHub: Settings → Pages → Source を「GitHub Actions」に設定してください。
EOS
if [ -n "$PREPO" ]; then
  echo "  パターン B: 原典 ${PREPO} が private の場合、kb-health が clone できるよう KB repo の secret に"
  echo "  KB_PRODUCT_TOKEN（PAT）か KB_APP_ID + KB_APP_PRIVATE_KEY（GitHub App）を設定してください"
  echo "  （手順は README「原典が private のとき」）。public なら不要です。"
fi
