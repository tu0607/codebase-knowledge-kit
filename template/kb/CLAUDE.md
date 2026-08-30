# knowledgebase — kb プラグインで運用

このディレクトリは Claude Code プラグイン **kb**（codebase-knowledge-kit）が生成・保守する仕様 Wiki です。
操作は `/kb:sync`（構造スキャン）→ `/kb:ingest`（仕様生成）→ `/kb:query` / `/kb:lint` で行う。

- 規約の正本はプラグイン側の `rules/schema.md`（各スキルが着手前に読む。ここにはコピーしない）
- このプロダクト固有の規約・用語集は `CLAUDE.local.md` に書く（規約と矛盾する場合はそちらが優先）
- `wiki/` はスキルの生成物。手で直す前に `/kb:ingest` か `/kb:lint` を使う。`raw/` はローカル限定（コミットしない）
