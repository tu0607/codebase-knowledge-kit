#!/usr/bin/env bash
# 構造スキャンのオーケストレータ。
# 汎用スキャン（言語/FW を問わず動く）を必ず実行し、既知スタックには高速アダプタも追加で走らせる。
# アダプタは <kit>/scripts/adapters/<stack>/（キット同梱）と <KB>/adapters/<stack>/（プロダクト独自の drop-in）の
# 2 箇所から detect + extract の規約で発見する。同名なら KB ローカルが優先
# （追加はディレクトリを置いて config.yml の scan.adapters に載せるだけ。このファイルの編集は不要。
#   規約は scripts/adapters/README.md）。
# どのアダプタを使うかは config.yml の scan.adapters（ホワイトリスト）で選び、
# **配列の並び順＝detect の優先順**。列挙されなかったアダプタは使われない。
# ここでのスタック判定は「高速アダプタを持っているか」の best-effort なヒューリスティックにすぎない。
# 未知の言語・FW でも汎用スキャン＋ ingest（AI がコードを読んで言語/FW を判定・仕様化）で対応する。
# 出力はすべて raw/generated/*.json（cwd = KB ディレクトリ。scan.sh から呼ばれる）。
#
#   bash <kit>/scripts/scan/structure.sh <product-root>
set -euo pipefail

ROOT="${1:?usage: scan/structure.sh <product-root>}"
KIT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/../.." && pwd)"
mkdir -p raw/generated

# アダプタ名 → ディレクトリ（KB ローカル ./adapters/ が優先、無ければキット同梱）
adapter_dir_of() {
  if [ -d "adapters/$1" ]; then printf 'adapters/%s/' "$1"; else printf '%s/scripts/adapters/%s/' "$KIT" "$1"; fi
}
all_adapters() {  # 両方の置き場のアダプタ名を重複なく名前順に
  { for d in adapters/*/ "$KIT"/scripts/adapters/*/; do [ -d "$d" ] && basename "$d"; done; } 2>/dev/null | sort -u
}

# --- 強制指定（config.yml の scan.stack。通常は空＝自動判定） -----------------
# stack: の値を取り出す。インライン注釈(# ...)・前後の空白・クォートを除去する。
override="$(grep -E '^[[:space:]]*stack:' config.yml 2>/dev/null | head -1 \
  | sed -E 's/^[[:space:]]*stack:[[:space:]]*//; s/[[:space:]]*#.*$//; s/[[:space:]]*$//; s/^["'\'']//; s/["'\'']$//' || true)"

# --- 使うアダプタ（config.yml の scan.adapters） ------------------------------
# キーがあれば列挙が正＝載っていないアダプタは使わない。**配列の並び順＝detect の優先順**。
# キー自体が無ければ全アダプタを名前順に判定する。
# 1 行目の "@" はキー存在の印。以降がアダプタ名（ブロック形式 / インライン [] の両対応）。
adapters_cfg="$(awk '
  /^[[:space:]]*adapters:/ {
    print "@"
    if ($0 ~ /\[/) { s=$0; sub(/^[^[]*\[/,"",s); sub(/\].*/,"",s); n=split(s,a,",")
      for(i=1;i<=n;i++){ g=a[i]; gsub(/[^A-Za-z0-9._-]/,"",g); if(g!="") print g }; exit }
    inlist=1; next
  }
  inlist {
    if ($0 ~ /^[[:space:]]*(#|$)/) next
    if ($0 ~ /^[[:space:]]*-/) { g=$0; sub(/^[[:space:]]*-/,"",g); sub(/#.*/,"",g)
      gsub(/[^A-Za-z0-9._-]/,"",g); if(g!="") print g; next }
    exit
  }
' config.yml 2>/dev/null || true)"
if [ -n "$adapters_cfg" ]; then
  candidates="$(printf '%s\n' "$adapters_cfg" | sed '1d')"
else
  candidates="$(all_adapters)"
fi

# --- 高速アダプタの選択（優先順に detect を試し、最初に一致したものを採用） ----
stack=""
adapter_dir=""
for name in $candidates; do
  d="$(adapter_dir_of "$name")"
  [ -f "${d}detect" ] || continue
  if [ -n "${override:-}" ]; then
    [ "$name" = "$override" ] && { stack="$name"; adapter_dir="$d"; break; }
  elif bash "${d}detect" "$ROOT" >/dev/null 2>&1; then
    stack="$name"; adapter_dir="$d"; break
  fi
done
# 強制指定にアダプタが無い場合もヒントとして .stack に記録する（従来挙動）
[ -n "${override:-}" ] && [ -z "$stack" ] && stack="$override"
stack="${stack:-generic}"  # 未知＝汎用スキャンのみ（言語/FW の判定と仕様化は ingest で AI が行う）
printf '%s' "$stack" > raw/generated/.stack
echo "   adapter = ${stack}（汎用スキャンは全言語で実行）"

# --- 汎用スキャン（言語/FW を問わず必ず実行：ファイル木・言語比率・TODO・依存編集検出） -
python3 "$KIT/scripts/scan/generic.py" "$ROOT"

# --- 高速アダプタ（該当スタックのみ。ルート/依存などを追加抽出） --------------
if [ -n "$adapter_dir" ] && [ -f "${adapter_dir}extract" ]; then
  bash "${adapter_dir}extract" "$ROOT" || echo "   警告: ${stack} アダプタの抽出を一部スキップ" >&2
elif [ -n "$adapter_dir" ]; then
  echo "   ${stack}: 判定のみ（専用抽出なし）→ 汎用スキャンのみ。ルート/依存の把握と仕様化は ingest で AI が行う。"
else
  echo "   専用アダプタなし → 汎用スキャンのみ。ルート/依存の把握と仕様化は ingest で AI が行う。"
fi

echo "   → raw/generated/ に出力完了"
