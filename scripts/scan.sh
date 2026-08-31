#!/usr/bin/env bash
# 構造スキャン → 機械生成の Wiki ページ作成（/kb:sync が呼ぶ。CI の kb-health も同じものを使う）。
#
#   bash <kit>/scripts/scan.sh [kb_dir]
#     kb_dir 省略時: ./knowledgebase があればそれ、無ければカレント（config.yml がある場所）
#
# やること（すべて機械的な処理・LLM 不使用。何度実行しても同じ結果）:
#   1. 原典（プロダクトのコード）の場所を config.yml の product.path（または環境変数 KB_PRODUCT_ROOT）から確定
#   2. 出典ベース URL（blob_base）を原典の git remote + 現在の commit SHA から確定 → raw/generated/_manifest.tsv
#   3. スタックを判定し、ルート一覧・ファイル木・言語比率などを raw/generated/*.json に機械抽出
#   4. それらから構造 Wiki ページ（wiki/pages/overview-*.md）を生成
#
# 仕様文（summary など）の生成は LLM の仕事 → 続けて Claude Code で /kb:ingest を実行する。
set -euo pipefail

KIT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
KB_DIR="${1:-}"
if [ -z "$KB_DIR" ]; then
  if [ -f knowledgebase/config.yml ]; then KB_DIR=knowledgebase; else KB_DIR=.; fi
fi
[ -f "$KB_DIR/config.yml" ] || { echo "KB ディレクトリではありません（config.yml が無い）: $KB_DIR" >&2; exit 1; }
cd "$KB_DIR"                       # 以降 raw/ wiki/ config.yml は KB ディレクトリ相対

# --- 原典（プロダクトのコード）のルートを確定 ---------------------------------
ROOT="$(python3 "$KIT/scripts/kb_product.py" root)"
[ -d "$ROOT" ] || { echo "プロダクトのコードが見つかりません: ${ROOT}（config.yml の product.path か環境変数 KB_PRODUCT_ROOT を確認）" >&2; exit 1; }
echo "==> プロダクトのルート: $ROOT"

# --- 出典ベース URL（blob_base）を確定 --------------------------------------
# ブランチ名ではなく scan 時点の commit SHA で pin する。ブランチはコードの進行とともに動き、
# 行番号付きの出典リンク（#L42）が別の内容を指してしまうため。再 scan のたびに更新される。
git_url="$(git -C "$ROOT" remote get-url origin 2>/dev/null || true)"
ref="$(git -C "$ROOT" rev-parse --verify -q HEAD 2>/dev/null || true)"
if [ -z "$ref" ]; then  # コミットが 1 つも無い場合はブランチ名に退避
  ref="$(git -C "$ROOT" symbolic-ref --short -q HEAD 2>/dev/null || echo main)"
fi
blob_base=""
if [ -n "$git_url" ]; then
  # git@host:org/repo.git / https://host/org/repo(.git) → https://host/org/repo/blob/<commit SHA>
  hostpath="$(printf '%s' "$git_url" \
    | sed -E 's#^git@([^:]+):#\1/#; s#^https?://([^@]+@)?##; s#\.git$##')"
  blob_base="https://${hostpath}/blob/${ref}"
fi
mkdir -p raw/generated wiki/pages   # generated は「なければ作る」。gdrive/webpages/src は各同期スクリプトが必要時に作る
# manifest は全ソース共通の統一スキーマ（scripts/kb_manifest.py 参照）。kind=code なので
# canonical_url は blob ベース URL であり、出典リンクは相対パス（+#L42）を繋いで作る。
{
  printf '# source_id\tkind\ttitle\tpath\tfetched_at\tcanonical_url  （出典は canonical_url。kind=code は相対パスを繋ぐ）\n'
  printf 'product\tcode\t%s\t%s\t%s\t%s\n' "$(basename "$ROOT")" "$ROOT" "$(date +%Y-%m-%d)" "$blob_base"
} > raw/generated/_manifest.tsv
if [ -n "$blob_base" ]; then
  echo "==> 出典ベース: $blob_base"
else
  echo "==> 警告: git remote 未設定。出典は相対パスにフォールバックします" >&2
fi

# --- 構造スキャン（スタック判定 → アダプタ） --------------------------------
echo "==> 構造スキャン"
bash "$KIT/scripts/scan/structure.sh" "$ROOT"

# --- 構造 Wiki ページを生成 --------------------------------------------------
echo "==> 構造 Wiki ページを生成"
python3 "$KIT/scripts/render_structure.py"

# --- wiki の土台（無ければ作る） --------------------------------------------
[ -f wiki/log.md ] || printf '# ログ\n\n## 現在地（コンパクション時に更新）\n\n（未記入）\n\n## 追記ログ\n\n追記専用。`YYYY-MM-DD [種別] 内容`（種別: scan / ingest / query / lint）\n' > wiki/log.md
today="$(git -C "$ROOT" log -1 --format=%cd --date=short 2>/dev/null || echo '')"
kit_ver="$(tr -d '[:space:]' < "$KIT/VERSION" 2>/dev/null || echo '?')"
printf '%s [scan] 構造スキャンを実行（stack=%s, kit=v%s）\n' "${today:-$(date +%Y-%m-%d 2>/dev/null || echo unknown)}" "$(cat raw/generated/.stack 2>/dev/null || echo '?')" "$kit_ver" >> wiki/log.md

cat <<EOS

==> 構造スキャン完了。生成物（$KB_DIR/）:
  - raw/generated/        … 構造の事実(JSON)・_manifest.tsv（出典ベース）
  - wiki/pages/overview-* … ルート一覧・ディレクトリ構成などの構造ページ

次の手順:
  1. Claude Code で /kb:ingest → コードと構造を読み、仕様文（summary/overview）を生成します。
  2. git で commit & push。wiki/ の push で Pages が公開されます。
EOS
