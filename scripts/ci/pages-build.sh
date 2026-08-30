#!/usr/bin/env bash
# 各 KB ディレクトリを MkDocs でビルドし、llms.txt を生成して 1 つの出力ディレクトリにまとめる（kb-pages が呼ぶ）。
#
#   SITE_URL=https://org.github.io/repo bash pages-build.sh <out_dir> [kb_dir ...]
#
# kb_dir を省略すると kb_dirs.sh で自動検出する。配置ルール:
#   - KB が "knowledgebase" 1 つだけ（パターン A） → サイトルートに置く（従来どおりの URL）
#   - それ以外（パターン B）                      → <out>/<KB 名>/ に並べ、ルートに一覧 index.html を置く
#     各 KB の llms.txt は <SITE_URL>/<KB 名>/llms.txt になる（上位ノードの nodes: にそのまま書ける）
set -euo pipefail
KIT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/../.." && pwd)"
mkdir -p "$1"; OUT="$(cd "$1" && pwd)"; shift
dirs=("$@")
[ ${#dirs[@]} -gt 0 ] || dirs=($(bash "$KIT/scripts/kb_dirs.sh"))
[ ${#dirs[@]} -gt 0 ] || { echo "KB ディレクトリが見つかりません（config.yml + mkdocs.yml + wiki/）" >&2; exit 1; }
SITE_URL="${SITE_URL:-}"

build_one() {  # <kb_dir> <site_dir> <site_url>
  ( cd "$1" && mkdocs build --strict --site-dir "$2" \
    && SITE_URL="$3" python3 "$KIT/scripts/gen_llms_txt.py" "$2" )
}

if [ ${#dirs[@]} -eq 1 ] && [ "${dirs[0]%/}" = "knowledgebase" ]; then
  build_one knowledgebase "$OUT" "$SITE_URL"
else
  { echo "<!doctype html><meta charset=utf-8><title>Knowledge Base</title><h1>Knowledge Base</h1><ul>"; } > "$OUT/index.html"
  for d in "${dirs[@]}"; do
    name="$(basename "${d%/}")"
    build_one "$d" "$OUT/$name" "${SITE_URL%/}${SITE_URL:+/}$name"
    echo "<li><a href=\"$name/\">$name</a>（<a href=\"$name/llms.txt\">llms.txt</a>）</li>" >> "$OUT/index.html"
  done
  echo "</ul>" >> "$OUT/index.html"
fi
echo "built: ${dirs[*]} → $OUT"
