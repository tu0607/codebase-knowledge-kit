---
name: sync
description: プロダクトの構造を再スキャンする。スタックを判定し、ルート/URL 一覧・ディレクトリ構成・言語比率などを機械抽出して KB の raw/generated/ と構造 Wiki ページ（overview-*）を更新する。config.yml に設定があれば外部ソース（Google Drive / Web ページ / Slack / 追加参照 repo / 他ノード）の同期と summary 蒸留も行う。wiki の仕様文は触らない（それは /kb:ingest）。
---

# kb:sync — 構造の再スキャン

プロダクトのコードから**構造の事実**を機械抽出するだけのスキル。**仕様文（summary 等）は生成しない**
（それは `/kb:ingest`）。規約の正本は `rules/schema.md` の「scan」節。

**KB ディレクトリの決め方**（以下 `<KB>`）: 引数で指定されていればそれ。無ければ
`bash "${CLAUDE_PLUGIN_ROOT}/scripts/kb_dirs.sh"` で検出し、1 つならそれ、複数（パターン B）ならユーザーに選んでもらう。
`${CLAUDE_PLUGIN_ROOT}` はこのプラグインのルート（セッション開始時の `[kb] plugin root:` 行でも確認できる）。
**着手前に必ず `${CLAUDE_PLUGIN_ROOT}/rules/schema.md`（規約の正本）と `<KB>/CLAUDE.local.md`（プロダクト固有。あれば優先）を読む（同一セッションで既読なら再読は不要）。**

## 手順

1. `bash "${CLAUDE_PLUGIN_ROOT}/scripts/scan.sh" <KB>` を実行する（cwd はリポジトリのルート）。内部で:
   - 原典（プロダクトのコード）の場所を `config.yml` の `product.path` から確定（パターン B では別 repo の checkout）。
   - 出典ベース URL を原典の `git remote` + scan 時点の commit SHA から確定し、
     `<KB>/raw/generated/_manifest.tsv`（統一スキーマの `canonical_url` 列）に記録。
   - スタックを判定し（Laravel など）、`scripts/scan/*` で構造を `raw/generated/*.json` に抽出。
   - `render_structure.py` で構造 Wiki ページ（`wiki/pages/overview-structure.md`, `overview-routes.md`）を生成し、`wiki/index.md` の「構造（自動生成）」セクションを更新。
2. コネクタ同期（外部ソースの取り込み）: `<KB>` を cwd にして全コネクタを実行する。
   `for s in "${CLAUDE_PLUGIN_ROOT}"/scripts/sync/*.py; do python3 "$s"; done`
   コネクタ契約（`scripts/kb_manifest.py` の docstring が正本）により、`config.yml` に設定が無い
   コネクタは何もせず正常終了する。各コネクタは `raw/<name>/` にミラーと統一スキーマの
   `_manifest.tsv`（出典リンクの引き元）を出力する。
   （Google Drive は環境変数 `GOOGLE_APPLICATION_CREDENTIALS`、Slack の pull は `SLACK_BOT_TOKEN` が必要。
   `slack.mode: mcp` のときは同期対象外＝query 時に MCP で直接参照する）
3. full＋summary の 2 段構えを持つソース（`raw/webpages/` / `raw/slack/` / `raw/nodes/`）を取得した場合は、
   **各 `*-full.md` を読み、高圧縮の `*-summary.md` を生成する**:
   - 人間は読まない前提なので**圧縮率は高め**に。要点・構造・重要な事実だけを残し、冗長な説明・ナビ・定型文は捨てる。
   - 各要点には参照元 URL（full の `<!-- source: URL -->`）を併記し、full の該当箇所を辿れるようにする。
   - 目的は AI がまず summary を読んでコンテキストを節約し、必要時だけ full を開けるようにすること。
4. `git status <KB>` で差分を確認し、変わった構造ページ・件数（ルート数・取得ページ数・要約ドメイン数など）を要約してユーザーに報告する。

## 注意
- Python 依存は 1 ファイルに内包している（スキャンだけなら不要）。未導入時に:
  `pip install -r "${CLAUDE_PLUGIN_ROOT}/scripts/requirements.txt"`（全コネクタ共通）。
- コネクタは増分同期の状態を `raw/<name>/.state.json` に持つ（契約 7 条）。前回から変化した分だけ
  取得し、ソース側で消えたものはミラーからも消える。取得をやり直したいときは `--full` を付けて
  実行する（例: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/sync/gdrive.py" --full`）。状態が壊れていても自動で全再取得に落ちる。
- このスキルはコミットしない。差分はユーザーが確認して通常の git でコミットする。
- **プロダクトのコードと `raw/` は読むだけ**（scan スクリプトのみが `raw/generated/` を書く）。
- 構造ページ `overview-*` はスキャナの生成物。手で書き換えない（再 scan で更新される）。
- `php artisan` が起動できない環境では Laravel ルートは `routes/*.php` の静的解析にフォールバックする。
