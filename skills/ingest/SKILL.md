---
name: ingest
description: プロダクトのコードと構造スキャン結果（KB の raw/generated/）を読み、規約の ingest 節に従って仕様 Wiki（KB の wiki/）を生成・更新する。コードから仕様書を起こしたいときに使う。構造スキャンは事前に /kb:sync で行う。
---

# kb:ingest — 仕様 Wiki の生成

**プロダクトのコードを真実の源(SoT)** として、`<KB>/wiki/` の仕様ページを生成・更新するスキル。
構造スキャンはしない（必要なら先に `/kb:sync`）。コミットは通常の git でユーザーが行う。
規約の正本は `rules/schema.md` の「ingest」節。

**KB ディレクトリの決め方**（以下 `<KB>`）: 引数で指定されていればそれ。無ければ
`bash "${CLAUDE_PLUGIN_ROOT}/scripts/kb_dirs.sh"` で検出し、1 つならそれ、複数（パターン B）ならユーザーに選んでもらう。
`${CLAUDE_PLUGIN_ROOT}` はこのプラグインのルート（セッション開始時の `[kb] plugin root:` 行でも確認できる）。
**着手前に必ず `${CLAUDE_PLUGIN_ROOT}/rules/schema.md`（規約の正本）と `<KB>/CLAUDE.local.md`（プロダクト固有。あれば優先）を読む。**

## 手順（schema.md の ingest 節に厳密に従う）

まず `<KB>/wiki/log.md` の「現在地」節（無ければ追記ログ末尾）で前回の到達フェーズを
確認し（`git diff --stat` 併用）、
`<KB>/raw/generated/_manifest.tsv` の `product` 行から**原典のパス**（`path` 列。ここのコードを読む）と
**出典ベース URL**（`canonical_url` 列）を得る。
**大規模コードは 1 回で終わらせず**、次を順に進める:

- **フェーズ A: 依存関係マップ** — `overview-dependencies`（`deps.json`）を起点に、モジュール/クラス間の
  依存構造を `map-dependencies` ページにまとめる。**最初に必ず作る。** まだ詳細仕様は書かない。
- **フェーズ B: コンテキストマップ** — 依存構造から **DDD の境界づけられたコンテキスト**を抽出し
  `map-context` を作る。**同時に L1/L2 を整える**: `index.md` の「概要」節と
  「全体マップ」節（＝コンテキストマップの常時掲示）を同期し、L2 サブ索引 `contexts/<名>.md` を作る
  （小規模なら L2 省略可）。残りのスキャンを計画し、log に計画を残す。
- **フェーズ C: コンテキスト単位の仕様化（複数回反復）** — 1 コンテキストずつコードを読み `summary` を作る。
  並行して **`spec-url-catalog`（URL・各パラメータ一覧）** を育てる。`overview-routes` を起点に、
  動的/カスタムルートや取りこぼしを**コードの挙動を読んで補完**する（FW で取れなくても全スキャンしてでも作る）。

各ページ末尾に `## 出典` を置き、読んだコードへの blob リンクを必ず併記する
（`- [path#L42](<canonical_url>/path#L42)`。書き方の正本は schema.md「出典の書き方」）。
所属コンテキストの `contexts/*.md`（L2）と `wiki/index.md`（L1。`<!-- auto:structure -->` 区間は触らない）と
`wiki/log.md`（`YYYY-MM-DD [ingest] フェーズ/コンテキストと更新ページ`）を更新し、要点を 2〜3 行で報告する。

## 必須成果物（省略不可）
- `spec-url-catalog` … URL 一覧・各パラメータ一覧
- `map-dependencies` … ソースコード依存関係マップ
- `map-context` … コンテキストマップ（DDD 境界づけられたコンテキスト）

## 鉄則
- **表示は人間の読者向け**（schema.md「表示規約」）: 方法論用語（C4 / DDD / L1・L2・L3 / ingest 等）を
  Wiki 本文・見出しに書かない。H1 とリンク表示名は人間向けの日本語名のみ（slug を括弧書きしない）。
  AI 向けメモは `<!-- AI: ... -->` コメントに。表のセル内 `|` は `\|` にエスケープ。
- **プロダクトのコード・`raw/`・構造ページ `overview-*` は編集・削除しない。**
- **命名を信用しない。** 名前から機能を推測せず、必ず中身の挙動で判断する（コピペ由来の誤命名が多い）。
- **`vendor`/`library` の改変箇所も本体と同じ重みで仕様化する**（`dependency_status` 参照）。
- 確信度を区別し、未確認は gap として log に記録する。**裏取りできない記述は書かない。**
