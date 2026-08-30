#!/usr/bin/env bash
# リポジトリ内の KB ディレクトリ（config.yml + mkdocs.yml + wiki/ を持つ）を 1 行ずつ列挙する。
#   bash kb_dirs.sh [root]     （既定 . 。出力は root からの相対パス、名前順）
# パターン A なら "knowledgebase" の 1 行、パターン B なら "products/a" "products/b" … が出る。
set -euo pipefail
root="${1:-.}"
find "$root" -name config.yml -not -path '*/.git/*' -not -path '*/node_modules/*' -not -path '*/raw/*' -not -path '*/.kit/*' -not -path '*/template/*' 2>/dev/null \
  | while read -r c; do
      d="$(dirname "$c")"
      [ -f "$d/mkdocs.yml" ] && [ -d "$d/wiki" ] && printf '%s\n' "${d#./}"
    done | sort
