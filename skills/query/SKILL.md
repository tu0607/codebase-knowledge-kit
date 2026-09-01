---
name: query
description: 仕様 Wiki に質問して回答する。KB の wiki/index.md から関連ページを辿り、不足はプロダクトのコードを直接参照して合成回答する。再利用価値の高い回答はページ化する。プロダクトの仕様や挙動を調べたいときに使う。
---

# kb:query — 仕様 Wiki への質問

規約の正本は `rules/schema.md` の「query」節。

**KB ディレクトリの決め方**（以下 `<KB>`）: 引数で指定されていればそれ。無ければ
`bash "${CLAUDE_PLUGIN_ROOT}/scripts/kb_dirs.sh"` で検出し、1 つならそれ、複数（パターン B）ならユーザーに選んでもらう。
`${CLAUDE_PLUGIN_ROOT}` はこのプラグインのルート（セッション開始時の `[kb] plugin root:` 行でも確認できる）。
**着手前に必ず `${CLAUDE_PLUGIN_ROOT}/rules/schema.md`（規約の正本）と `<KB>/CLAUDE.local.md`（プロダクト固有。あれば優先）を読む（同一セッションで既読なら再読は不要）。**

## 手順

1. `<KB>/wiki/index.md`（L1・全景）を読み、「全体マップ」節で当たりを付けてから
   `contexts/*.md`（L2）→ 個別ページ（L3・構造ページ `overview-*` 含む）と降りて読む
   （L2 が無い小規模 Wiki は index から直接）。
2. Wiki だけで不足する場合は**プロダクトのコードを直接参照**し（場所は `config.yml` の `product.path`、
   または `raw/generated/_manifest.tsv` の `product` 行）、出典（コードへの blob リンク）を明示して合成回答する。
3. さらに不足する場合、`<KB>/config.yml` に `mode: mcp` のソース（例: slack）があれば、
   該当の MCP ツール（ToolSearch で検索して読み込む）で直接検索して補完する。
   出典はツール結果の permalink / URL を貼る（schema.md「出典の書き方」のライブ参照由来）。
4. 回答後、**再利用価値が高い**と判断したら新規ページを `<KB>/wiki/pages/` に保存し、
   `wiki/index.md` と `wiki/log.md`（`YYYY-MM-DD [query] ...`）を更新する。
   - ページ化するか迷う場合はユーザーに確認する。**このスキルはコミットしない**（ユーザーが行う）。

## 注意
- Wiki にもコードにも根拠が無い事柄は、断定せず gap として log に記録する。
- 出典は必ずコードへの blob リンク（`raw/generated/_manifest.tsv` の `canonical_url` 由来）で示す。
