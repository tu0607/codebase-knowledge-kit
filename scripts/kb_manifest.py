#!/usr/bin/env python3
"""コネクタ契約 — 外部ソース取り込みの統一ルールと manifest 書き出しヘルパ。

このキットで「コネクタ」とは、外部ソース（Google Drive / Web ページ / 外部 repo など）を
raw/ にミラーするスクリプトのこと。ソースを追加するときは、次の契約を満たす
`scripts/sync/<name>.py` を 1 つ置くだけでよい:

  1. 実体は scripts/sync/<name>.py（単体で実行可能。cwd = KB ディレクトリを想定）。
  2. config.yml の自分のセクションを読み、未設定なら何もせず正常終了する（exit 0）。
     これにより kb-sync は「scripts/sync/*.py を全部実行する」だけで済む。
  3. ミラーは raw/<name>/ 配下だけに書く（raw/ はローカル限定・コミットされない）。
  4. 取り込んだ原典の一覧を raw/<name>/_manifest.tsv に統一スキーマ（下記 COLUMNS）で出力する。
     Wiki の出典リンクは常に manifest の canonical_url から引く（CLAUDE.md「出典の書き方」）。
  5. 追加依存が要るなら requirements.txt に追記し、未導入時は導入コマンドを案内して終了する。
  6. LLM による後処理（蒸留など）が要る場合は kb-sync スキルに手順を書く
     （例: webpages の <ドメイン>-summary.md 生成）。
  7. 増分同期: 取得済みの状態は raw/<name>/.state.json に置く（load_state / save_state を使う）。
     状態が無い・壊れている場合は**全再取得にフォールバック**する。`--full` 引数
     （または .state.json の削除）で明示的に全再取得できるようにする。
     ※ 対象が小規模で全再取得が安価なコネクタ（例: webpages は max_pages 上限つき）は増分を省略してよい。
  8. 取得モード: ソースによっては config.yml の mode で pull（ミラー）と mcp（query 時に
     MCP ツールで直接参照）を選べるようにしてよい（例: slack）。**両モードは併用しない**。
     mode=mcp のとき sync スクリプトはその旨を表示して正常終了し、ミラーも manifest も作らない。
     参照は kb-query が MCP ツールで行い、出典はツール結果の URL / permalink を使う。

manifest の統一スキーマ（TSV・1 行 = 出典 1 件）:
  source_id     ソース内で安定な ID（Drive の fileId / ページ URL / repo 名 など）
  kind          code = canonical_url は blob ベース URL。リポジトリルートからの相対パス
                       （と行番号 #L42）を繋いで出典リンクにする
                doc  = canonical_url をそのまま出典リンクとして貼る
  title         人間可読な名前
  path          ミラーの置き場所（KB ディレクトリからの相対パス。AI がローカルで読む先）
  fetched_at    取得日（YYYY-MM-DD）
  canonical_url 出典として Wiki に貼る URL
"""
import datetime
import json
import pathlib

COLUMNS = ("source_id", "kind", "title", "path", "fetched_at", "canonical_url")
HEADER = "# " + "\t".join(COLUMNS) + "  （出典は canonical_url。kind=code は相対パスを繋ぐ）"
STATE_FILE = ".state.json"


def pip_hint():
    """依存の導入コマンド。`<kit>` をこのキットの実パスに展開して返す（そのまま貼れるように）。"""
    return f'pip install -r "{pathlib.Path(__file__).resolve().parent / "requirements.txt"}"'


def today():
    return datetime.date.today().isoformat()


def write_manifest(dest_dir, rows):
    """raw/<name>/_manifest.tsv を統一スキーマで書き出す。

    rows: dict の列。キーは COLUMNS（欠けは空文字で埋める）。
    値に含まれるタブ・改行は TSV を壊さないよう空白に置換する。
    """
    dest = pathlib.Path(dest_dir) / "_manifest.tsv"
    lines = [HEADER]
    for r in rows:
        lines.append("\t".join(
            str(r.get(c, "")).replace("\t", " ").replace("\n", " ") for c in COLUMNS))
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest


def load_state(dest_dir):
    """raw/<name>/.state.json（増分同期の状態）を読む。
    無い・壊れている場合は {} を返す＝呼び出し側は全再取得にフォールバックする。"""
    p = pathlib.Path(dest_dir) / STATE_FILE
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(dest_dir, state):
    """増分同期の状態を raw/<name>/.state.json に保存する（ローカル限定・コミットされない）。"""
    pathlib.Path(dest_dir).mkdir(parents=True, exist_ok=True)
    p = pathlib.Path(dest_dir) / STATE_FILE
    p.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True),
                 encoding="utf-8")
    return p
