---
name: lint
description: 仕様 Wiki の健全性チェック。矛盾・孤立ページ・リンク切れ・index 不整合・未カバー領域（コードにあるが Wiki 化されていない）を検出し、修正する。定期メンテやページが増えてきたとき、CI の「KB Health Report」Issue が立ったときに使う。
---

# kb:lint — 健全性チェック

規約の正本は `rules/schema.md` の「lint」節。対象は `<KB>/wiki/` のみ。

**KB ディレクトリの決め方**（以下 `<KB>`）: 引数で指定されていればそれ。無ければ
`bash "${CLAUDE_PLUGIN_ROOT}/scripts/kb_dirs.sh"` で検出し、1 つならそれ、複数（パターン B）ならユーザーに選んでもらう。
`${CLAUDE_PLUGIN_ROOT}` はこのプラグインのルート（セッション開始時の `[kb] plugin root:` 行でも確認できる）。
**着手前に必ず `${CLAUDE_PLUGIN_ROOT}/rules/schema.md`（規約の正本）と `<KB>/CLAUDE.local.md`（プロダクト固有。あれば優先）を読む。**

## 手順

0. CI の起票があれば入力にする: Issue「KB Health Report」（パターン B では「KB Health Report: <KB 名>」。
   kb-health workflow が機械検出した出典の鮮度・構造ドリフト・リンク切れ等）が開いていれば、まずそれを読んで対応対象に含める。
   ローカルで同じ機械チェックを回すには `<KB>` を cwd にして `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/kb_health.py"`。
1. 次を検出する:
   - 矛盾（同じ事柄について食い違う記述）
   - 孤立ページ（どこからもリンクされていない `wiki/pages/`）
   - リンク切れ（`[[...]]` の参照先が存在しない／出典 blob リンクの明らかな破綻）
   - `wiki/index.md` との不整合（未掲載ページ、古い要約）。※`<!-- auto:structure -->` 区間は scan が管理するので触らない
   - **3 段構造の乖離**: `index.md` の「全体マップ」節（常時掲示）と [[map-context]] の食い違い、
     どの L2 サブ索引（`contexts/*.md`）にも載っていないページ、ページ 15 超で L2 未整備
   - **未カバー領域**（構造ページ `overview-*` やコードにあるが仕様ページ化されていない領域）
   - **表示規約違反**（schema.md「表示規約」）: 本文・見出しへの方法論用語（C4 / DDD /
     境界づけられたコンテキスト / L1・L2・L3 / ingest 等）の露出、H1 やリンク表示名への
     slug 併記（例:「◯◯（account-provisioning）」）、セル内の未エスケープ `|` による表の破損
2. 自動修正できるもの（リンク切れ、index 不整合、孤立解消、表示規約違反）は修正する。
3. **log のコンパクション**: `wiki/log.md` の追記ログが目安 100 行を超えていたら、「現在地」節を
   最新の到達フェーズ・カバレッジ・未解決 gap で書き直し、古い行（直近 20 行程度は残す）を
   `wiki/log-archive.md` へ移す（archive は追記のみ）。
4. 判断を要するもの（矛盾の解消方針）はユーザーに提示して確認する。
5. `wiki/log.md` に `YYYY-MM-DD [lint] 検出と対応` を追記する。
6. 修正内容を要約し、承認を得てコミットする。

## 注意
- **プロダクトのコード・`raw/`・構造ページ `overview-*` は変更しない。** 修正対象は LLM 生成の仕様ページのみ。
